import re

import pytest

from sage.sap.impact import ProbeImpactTable, ProbeOut, discover_checks, run_checks
from sage.sap.impact.base import Component
from sage.sap.rfc import RfcError
from sage.tasks.sap_read_table import ReadTable, ReadTableOut


class DictionaryContext:
    """Apply the check's DD02L equality filters to local definitions."""

    def __init__(self, rows=(), *, cap=None, fail=False):
        self.rows = rows
        self.cap = cap
        self.fail = fail
        self.calls = []

    async def task(self, task_cls, data, **kwargs):
        if task_cls is ProbeImpactTable:
            return ProbeOut()
        assert task_cls is ReadTable and data.table == "DD02L"
        self.calls.append(data)
        if self.fail:
            raise RfcError("AUTH", "Read denied")
        filters = {}
        for field, value in re.findall(r"(\w+) = '([^']*)'", data.where):
            filters.setdefault(field, set()).add(value)
        rows = [
            {field: row[field] for field in data.fields}
            for row in self.rows if all(row[field] in values for field, values in filters.items())
        ]
        sample = rows[:self.cap]
        return ReadTableOut(rows=sample, truncated=len(sample) < len(rows))


@pytest.fixture
def check():
    return next(check for check in discover_checks() if check.NAME == "append_structures")


def definition(name, category="TRANSP", *, target="", state="A", version="0000"):
    return dict(TABNAME=name, TABCLASS=category, SQLTAB=target, AS4LOCAL=state, AS4VERS=version)


def component(*names, name="ADD", complete=True):
    return Component(name, tuple(("TABL", item) for item in names), (), complete)


async def test_only_active_appends_to_external_tables_are_reported(check):
    ctx = DictionaryContext([
        definition("Z_B", "APPEND", target="MARA"),
        definition("Z_A", "APPEND", target="MARA"),
        definition("Z_INTERNAL", "APPEND", target="Z_OWN"),
        definition("Z_INCLUDE_APPEND", "APPEND", target="Z_INCLUDE"),
        definition("Z_INACTIVE", "APPEND", target="MARA", state="N"),
        definition("Z_OLD", "APPEND", target="MARA", version="0001"),
        definition("Z_OTHER", "APPEND", target="MARA"),
        definition("Z_OWN"),
        definition("MARA"),
        definition("Z_INCLUDE", "INTTAB"),
    ])
    addon = component("Z_B", "Z_A", "Z_INTERNAL", "Z_INCLUDE_APPEND", "Z_INACTIVE", "Z_OLD", "Z_OWN")
    other = Component("OTHER", (("PROG", "Z_OTHER"),), (), True)
    results = await check.run(ctx, (addon, other))

    assert results["ADD"].status == "found"
    assert results["ADD"].total == 2
    assert results["ADD"].rows == [["Z_A", "MARA"], ["Z_B", "MARA"]]
    assert results["OTHER"].status == "none"
    assert len(ctx.calls) == 3


async def test_complete_inventory_without_external_appends_allows_none(check):
    ctx = DictionaryContext([definition("Z_TABLE")])
    result = (await check.run(ctx, (component("Z_TABLE"),)))["ADD"]

    assert result.status == "none"
    assert [call.fields for call in ctx.calls] == [["TABNAME"]]


async def test_incomplete_inventory_cannot_establish_external_ownership(check):
    ctx = DictionaryContext([definition("Z_APPEND", "APPEND", target="MARA"), definition("MARA")])
    result = (await check.run(ctx, (component("Z_APPEND", complete=False),)))["ADD"]

    assert result.status == "not_checked"
    assert result.truncated
    assert "inventory" in result.reason


@pytest.mark.parametrize("cut_stage", ["append", "target"])
@pytest.mark.parametrize("cap", [0, 1])
async def test_cut_reads_never_report_none(check, cut_stage, cap):
    append = definition("Z_APPEND", "APPEND", target="MARA")
    table = definition("MARA")
    # Duplicate definitions simulate a cap on a single key after the batch is split.
    rows = [append, append, table] if cut_stage == "append" else [append, table, table]
    extra = component("ABSENT", name="OTHER")
    results = await check.run(DictionaryContext(rows, cap=cap), (component("Z_APPEND"), extra))

    result = results["ADD"]
    assert result.status == ("found" if cap else "not_checked")
    assert result.truncated
    assert "DD02L" in result.reason
    if cap:
        assert result.total == 1
        assert "minimum" in result.reason
    assert results["OTHER"].status == "none"


@pytest.mark.parametrize("target", ["", "MISSING"])
async def test_unresolved_target_prevents_a_none_result(check, target):
    ctx = DictionaryContext([definition("Z_APPEND", "APPEND", target=target)])
    result = (await check.run(ctx, (component("Z_APPEND"),)))["ADD"]

    assert result.status == "not_checked"
    assert "target" in result.reason


async def test_failed_dd02l_read_is_reported_by_workflow(check):
    (result,) = await run_checks(DictionaryContext(fail=True), (check,), (component("Z_APPEND"),))
    assert result.components["ADD"].status == "not_checked"
    assert "Read denied" in result.components["ADD"].reason


async def test_sampling_preserves_full_count_and_recovers_split_batches(check):
    names = [f"Z_APPEND_{index:02}" for index in range(53)]
    rows = [definition(name, "APPEND", target="MARA") for name in reversed(names)]
    result = (await check.run(DictionaryContext([*rows, definition("MARA")], cap=12), (component(*names),)))["ADD"]

    assert result.total == 53
    assert result.truncated
    assert not result.reason
    assert result.rows == [[name, "MARA"] for name in names[:50]]
