from contextlib import closing
from datetime import date
from sqlite3 import connect
from types import SimpleNamespace

import pytest

from sage.sap.impact import Component, discover_checks, run_checks
from sage.sap.rfc import RfcError, TableResult
from tests.test_readiness import Clock, make_ctx


class RoleTables:
    """Apply the actual WHERE clauses locally, with an optional RFC cap or failure."""

    def __init__(self, *, cap=100, fail=None):
        self.cap, self.fail = cap, fail
        self.tables = {
            "AGR_TCODES": (
                ("AGR_NAME", "TYPE", "TCODE"),
                [("MENU", "TR", "ZADD_A"), ("BOTH", "TR", "ZADD_A"), ("REPORT", "RE", "ZADD_A")],
            ),
            "AGR_1251": (
                ("AGR_NAME", "OBJECT", "FIELD", "LOW", "HIGH", "DELETED"),
                [(role, "S_TCODE", "TCD", low, high, deleted) for role, low, high, deleted in (
                    ("BOTH", "ZADD_A", "", " "), ("EXACT", "ZADD_A", "", " "),
                    ("RANGE", "ZADD_0", "ZADD_Z", " "), ("PREFIX", "ZADD*TAIL", "", " "),
                    ("UPPER", "ZADD_0", "ZADD*", " "), ("DELETED", "ZADD_A", "", "X"),
                    ("OTHER", "ZOTHER*", "", " "),
                )],
            ),
            "AGR_USERS": (
                ("AGR_NAME", "UNAME", "FROM_DAT", "TO_DAT"),
                [("BOTH", "PRIVATE_ONE", "20260101", "20261231"),
                 ("BOTH", "PRIVATE_ONE", "20261205", "20261205"),
                 ("BOTH", "PRIVATE_TWO", "20261205", "20261205"),
                 ("BOTH", "PRIVATE_PAST", "20260101", "20261204"),
                 ("BOTH", "PRIVATE_NEXT", "20261206", "99991231"),
                 ("MENU", "PRIVATE_ONE", "20260101", "99991231")],
            ),
        }

    async def probe_table(self, system_id, table):
        assert table in self.tables

    async def read_table(self, system_id, table, fields, where, rows=None):
        if table == self.fail:
            raise RfcError("AUTH", "Read failed for PRIVATE_ONE")
        columns, values = self.tables[table]
        with closing(connect(":memory:")) as conn:
            conn.execute(f"CREATE TABLE {table} ({', '.join(columns)})")
            conn.executemany(f"INSERT INTO {table} VALUES ({', '.join('?' for _ in columns)})", values)
            matched = conn.execute(f"SELECT {', '.join(fields)} FROM {table} WHERE {where}").fetchall()
        return TableResult(rows=[dict(zip(fields, row)) for row in matched[:self.cap]],
                           truncated=len(matched) > self.cap)


class LocalTasks:
    def __init__(self, rfc):
        self.ctx = SimpleNamespace(rfc=rfc, system_id=1)

    async def task(self, task_cls, data):
        return await task_cls().run(self.ctx, data)


def component(tcode="ZADD_A", *, complete=True):
    objects = (("TRAN", tcode),) if tcode else (("PROG", "ZADD_A"),)
    return Component("ADDON", objects, (), complete)


@pytest.fixture
def check(monkeypatch):
    module = next((check for check in discover_checks() if check.NAME == "roles_and_users"), None)
    if module is not None:
        monkeypatch.setattr(module, "_today", lambda: date(2026, 12, 5))
    return module


async def test_check_is_discovered_and_logs_only_role_counts(check, db, audit, settings_store, tmp_path):
    assert check is not None
    ctx = await make_ctx(db, audit, RoleTables(), settings_store, tmp_path, Clock())
    results = await run_checks(ctx, (check,), (component(),))
    impact = results[0].components["ADDON"]
    assert impact.status == "found" and not impact.truncated
    assert impact.rows == [["BOTH", 2], ["EXACT", 0], ["MENU", 1], ["PREFIX", 0], ["RANGE", 0], ["UPPER", 0]]
    steps = await db.fetchall("SELECT input, output, error FROM tool_steps")
    entries = await db.fetchall("SELECT detail FROM audit_log WHERE event = 'tool.step'")
    assert "PRIVATE_" not in repr([dict(row) for row in (*steps, *entries)])

    ctx._seq = 0
    ctx.task_ctx.rfc = None
    assert await run_checks(ctx, (check,), (component(),)) == results


@pytest.mark.parametrize(("code", "complete", "cap", "status"), [
    (None, True, 100, "none"),
    (None, False, 100, "not_checked"),
    ("UNMATCHED", True, 100, "none"),
    ("UNMATCHED", True, 1, "not_checked"),
    ("ZADD_A", False, 100, "found"),
    ("ZADD_A", True, 1, "found"),
])
async def test_coverage_and_cut_counts(check, code, complete, cap, status):
    assert check is not None
    result = (await check.run(LocalTasks(RoleTables(cap=cap)), (component(code, complete=complete),)))["ADDON"]
    assert result.status == status
    assert result.truncated == (not complete or cap == 1)
    if cap == 1 and status == "found":
        assert ["BOTH", None] in result.rows
        assert "AGR_USERS" in result.reason


async def test_assignment_failure_is_sanitized_and_never_reported_as_none(check, db, audit, settings_store, tmp_path):
    assert check is not None
    ctx = await make_ctx(db, audit, RoleTables(fail="AGR_USERS"), settings_store, tmp_path, Clock())
    results = await run_checks(ctx, (check,), (component(),))
    result = results[0].components["ADDON"]
    assert result.status == "not_checked" and "AGR_USERS" in result.reason
    rows = await db.fetchall("SELECT error, output FROM tool_steps WHERE status = 'error'")
    entries = await db.fetchall("SELECT detail FROM audit_log WHERE event = 'tool.step'")
    assert rows and "PRIVATE_" not in repr([dict(row) for row in (*rows, *entries)])
