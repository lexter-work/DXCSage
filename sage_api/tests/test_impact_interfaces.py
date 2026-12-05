from contextlib import closing
from sqlite3 import connect

import pytest

from sage.sap.impact import Component, ProbeImpactTable, discover_checks, run_checks
from sage.sap.rfc import RfcError, split_where
from sage.tasks.sap_read_table import ReadTable, ReadTableOut


PARENT = "DFFAEATGKMFLCDXQ04F0J7FXK"
OTHER_PARENT = "EFFAEATGKMFLCDXQ04F0J7FXK"
SERVICE = f"{'ZAPI':15}{PARENT}"


class LocalTasks:
    """Apply the actual RFC filters to fixture rows without connecting to SAP."""

    def __init__(self, *, cut=None, fail=None):
        self.calls = []
        self.cut, self.fail = cut, fail
        self.tables = {
            "ENLFDIR": (("AREA", "FUNCNAME"), [
                ("/ADD/TOOLS", "/ADD/REMOTE"), ("/ADD/TOOLS", "/ADD/LOCAL"), ("OTHER", "OTHER_REMOTE"),
            ]),
            "TFDIR": (("FUNCNAME", "FMODE"), [
                ("/ADD/REMOTE", "R"), ("/ADD/LOCAL", " "), ("OTHER_REMOTE", "R"),
            ]),
            "ICFSERVICE": (("ICF_NAME", "ICFPARGUID"), [("ZAPI", PARENT), ("ZAPI", OTHER_PARENT)]),
            "ICFSERVLOC": (("ICF_NAME", "ICFPARGUID", "ICFACTIVE"), [
                ("ZAPI", PARENT, "X"), ("ZAPI", OTHER_PARENT, "X"),
            ]),
        }

    async def task(self, task_cls, data, *, replay_rfc_error=False):
        if task_cls is ProbeImpactTable:
            assert data.table in self.tables
            return task_cls.Output()
        assert task_cls is ReadTable
        self.calls.append(data)
        if data.table == self.fail:
            raise RfcError("AUTH", f"Cannot read {data.table}")
        columns, values = self.tables[data.table]
        where = "".join(line["TEXT"] for line in split_where(data.where))
        with closing(connect(":memory:")) as conn:
            conn.execute(f"CREATE TABLE {data.table} ({', '.join(columns)})")
            conn.executemany(f"INSERT INTO {data.table} VALUES ({', '.join('?' for _ in columns)})", values)
            rows = conn.execute(f"SELECT {', '.join(data.fields)} FROM {data.table} WHERE {where}").fetchall()
        return ReadTableOut(rows=[dict(zip(data.fields, row)) for row in rows], truncated=data.table == self.cut)


@pytest.fixture
def interfaces():
    return next(check for check in discover_checks() if check.NAME == "interfaces")


def component(*objects, complete=True):
    return Component("ADDON", objects, (), complete)


async def test_reports_remote_modules_and_exact_sicf_keys(interfaces):
    ctx = LocalTasks()
    addon = component(("SICF", SERVICE), ("FUGR", "/ADD/TOOLS"), ("SICF", SERVICE))
    other = Component("OTHER_ADDON", (("SICF", f"{'ZAPI':15}{OTHER_PARENT}"),), (), True)

    result = await interfaces.run(ctx, (addon, other))

    assert result["ADDON"].status == "found"
    assert result["ADDON"].total == 2
    assert result["ADDON"].rows == [["RFC function module", "/ADD/REMOTE", "/ADD/TOOLS"],
                                     ["ICF service", "ZAPI", PARENT]]
    assert result["OTHER_ADDON"].rows == [["ICF service", "ZAPI", OTHER_PARENT]]
    assert "External callers cannot be seen" in result["ADDON"].summary
    assert not result["ADDON"].truncated


async def test_complete_search_excludes_local_module_and_other_parents(interfaces):
    ctx = LocalTasks()
    ctx.tables["TFDIR"][1].pop(0)
    ctx.tables["ICFSERVLOC"][1][0] = ("ZAPI", PARENT, " ")

    result = (await interfaces.run(ctx, (component(("FUGR", "/ADD/TOOLS"), ("SICF", SERVICE)),)))["ADDON"]

    assert result.status == "none"
    assert result.total == 0 and not result.truncated


@pytest.mark.parametrize("key", ["ZAPI", f"{'ZOTHER':15}{PARENT}"])
async def test_unresolved_sicf_key_is_not_checked(interfaces, key):
    result = (await interfaces.run(LocalTasks(), (component(("SICF", key)),)))["ADDON"]

    assert result.status == "not_checked"
    assert "ICF services" in result.reason


async def test_unresolved_sicf_key_keeps_rfc_evidence(interfaces):
    addon = component(("SICF", "ZAPI"), ("FUGR", "/ADD/TOOLS"))
    result = (await interfaces.run(LocalTasks(), (addon,)))["ADDON"]

    assert result.status == "found" and result.total == 1 and result.truncated
    assert "minimum" in result.reason and "ICF services" in result.reason


@pytest.mark.parametrize("table", ["ENLFDIR", "TFDIR", "ICFSERVICE", "ICFSERVLOC"])
async def test_capped_read_cannot_establish_absence(interfaces, table):
    ctx = LocalTasks(cut=table)
    ctx.tables["TFDIR"][1].pop(0)
    ctx.tables["ICFSERVLOC"][1].pop(0)
    addon = component(("FUGR", "/ADD/TOOLS"), ("SICF", SERVICE))

    result = (await interfaces.run(ctx, (addon,)))["ADDON"]

    assert result.status == "not_checked" and result.truncated
    assert table in result.reason


@pytest.mark.parametrize("objects, status", [((), "not_checked"), ((("SICF", SERVICE),), "found")])
async def test_partial_inventory(interfaces, objects, status):
    result = (await interfaces.run(LocalTasks(), (component(*objects, complete=False),)))["ADDON"]

    assert result.status == status and result.truncated
    assert "inventory is incomplete" in result.reason


async def test_failed_read_is_not_checked_in_workflow(interfaces):
    addon = component(("SICF", SERVICE))
    [check] = await run_checks(LocalTasks(fail="ICFSERVLOC"), (interfaces,), (addon,))

    assert check.components["ADDON"].status == "not_checked"
    assert "ICFSERVLOC" in check.components["ADDON"].reason
