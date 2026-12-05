import re

import pytest

from sage.sap.impact import ProbeImpactTable, ProbeOut, discover_checks, run_checks
from sage.sap.impact.base import Component
from sage.sap.rfc import RfcError
from sage.tasks.sap_read_table import ReadTable, ReadTableOut


class TransportContext:
    """Apply the recorded RFC equality filters to local SAP table fixtures."""

    def __init__(self, headers=(), entries=(), functions=(), caps=None, failed_table=None):
        self.tables = {"E070": headers, "E071": entries, "ENLFDIR": functions}
        self.caps = caps or {}
        self.failed_table = failed_table
        self.calls = []

    async def task(self, task_cls, data, **kwargs):
        if task_cls is ProbeImpactTable:
            return ProbeOut()
        assert task_cls is ReadTable
        self.calls.append(data)
        if data.table == self.failed_table:
            raise RfcError("AUTH", f"Read denied for {data.table}")
        terms = {}
        for field, value in re.findall(r"(\w+) = '((?:''|[^'])*)'", data.where):
            terms.setdefault(field, set()).add(value.replace("''", "'"))
        rows = [{field: row[field] for field in data.fields} for row in self.tables[data.table]
                if all(row[field] in values for field, values in terms.items())]
        cap = self.caps.get(data.table, len(rows))
        return ReadTableOut(rows=rows[:cap], truncated=len(rows) > cap)


@pytest.fixture
def check():
    module = next((candidate for candidate in discover_checks() if candidate.NAME == "open_transports"), None)
    assert module is not None, "The workflow must discover the open transports check"
    return module


def header(number, status="D", parent=""):
    return {"TRKORR": number, "TRSTATUS": status, "STRKORR": parent}


def entry(number, kind="PROG", name="/ADD/REPORT", pgmid="R3TR"):
    return {"TRKORR": number, "PGMID": pgmid, "OBJECT": kind, "OBJ_NAME": name}


def component(*objects, name="ADD", complete=True):
    return Component(name, objects, (), complete)


async def test_unreleased_requests_and_tasks_with_whole_objects_and_subobjects(check):
    method = f"{'/ADD/CLASS':30}GET_DATA"
    headers = [header("REQ"), header("TASK", "L", "REQ"), header("RELEASING", "O"),
               header("RELEASED", "R", "REQ"), header("PROTECTED", "N")]
    entries = [
        entry("REQ"), entry("REQ"), entry("TASK", "TABD", "/ADD/TABLE", "LIMU"),
        entry("TASK", "METH", method, "LIMU"), entry("TASK", "FUNC", "/ADD/LOOKUP", "LIMU"),
        entry("TASK", "METH", f"{'/ADD/CLASS_OTHER':30}GET_DATA", "LIMU"),
        entry("TASK", "TABD", "/ADD/TABLE_OTHER", "LIMU"),
        entry("RELEASING", "TABT", "/ADD/TABLE", "LIMU"),
        entry("RELEASED"), entry("PROTECTED"), entry("REQ", "TABL"), entry("REQ", pgmid="CORR"),
    ]
    ctx = TransportContext(headers, entries, [{"FUNCNAME": "/ADD/LOOKUP", "AREA": "/ADD/GROUP"}])
    objects = (("PROG", "/ADD/REPORT"), ("TABL", "/ADD/TABLE"),
               ("CLAS", "/ADD/CLASS"), ("FUGR", "/ADD/GROUP"))
    results = await check.run(ctx, (component(*objects), component(*objects, name="ALSO")))
    result = results["ADD"]

    assert results["ALSO"] == result
    assert result.status == "found"
    assert result.total == 5
    assert not result.truncated
    assert "3 requests or tasks" in result.summary
    assert result.rows == [
        ["RELEASING", "", "O", "LIMU", "TABT", "/ADD/TABLE", "TABL", "/ADD/TABLE"],
        ["REQ", "", "D", "R3TR", "PROG", "/ADD/REPORT", "PROG", "/ADD/REPORT"],
        ["TASK", "REQ", "L", "LIMU", "FUNC", "/ADD/LOOKUP", "FUGR", "/ADD/GROUP"],
        ["TASK", "REQ", "L", "LIMU", "METH", method, "CLAS", "/ADD/CLASS"],
        ["TASK", "REQ", "L", "LIMU", "TABD", "/ADD/TABLE", "TABL", "/ADD/TABLE"],
    ]
    assert [call.table for call in ctx.calls] == ["E070", "E071", "ENLFDIR"]


async def test_complete_scan_can_report_none(check):
    ctx = TransportContext([header("OPEN"), header("CLOSED", "R")],
                           [entry("OPEN", "TABL"), entry("CLOSED")])
    results = await check.run(ctx, (component(("PROG", "/ADD/REPORT")), component(name="EMPTY")))

    assert all(result.status == "none" for result in results.values())


async def test_name_formats_for_program_parts_and_class_includes(check):
    full_class = "Z" * 30
    include = f"{full_class}CCIMP"
    screen = f"{'/ADD/REPORT':40}0100"
    entries = [entry("REQ", "CINC", include, "LIMU"), entry("REQ", "DYNP", screen, "LIMU"),
               entry("REQ", "REPS", "/ADD/REPORT", "LIMU"), entry("REQ", "TABU", "/ADD/TABLE")]
    ctx = TransportContext([header("REQ")], entries)
    addon = component(("CLAS", full_class), ("PROG", "/ADD/REPORT"), ("TABL", "/ADD/TABLE"))

    result = (await check.run(ctx, (addon,)))["ADD"]

    assert result.status == "found"
    assert result.total == 4
    assert not result.truncated
    assert result.rows[0][-2:] == ["CLAS", full_class]
    assert result.rows[1][-2:] == ["PROG", "/ADD/REPORT"]


@pytest.mark.parametrize("capped", [False, True])
async def test_missing_function_owner_leaves_function_group_coverage_incomplete(check, capped):
    ctx = TransportContext(
        [header("REQ")], [entry("REQ", "FUNC", "LOOKUP", "LIMU")],
        [{"FUNCNAME": "LOOKUP", "AREA": "/ADD/GROUP"}] if capped else [],
        caps={"ENLFDIR": 0} if capped else {},
    )
    addon = component(("FUGR", "/ADD/GROUP"))
    other = component(("TABL", "/ADD/TABLE"), name="OTHER")

    results = await check.run(ctx, (addon, other))

    assert results["ADD"].status == "not_checked"
    assert results["ADD"].truncated
    assert ("ENLFDIR" if capped else "unresolved") in results["ADD"].reason
    assert results["OTHER"].status == ("not_checked" if capped else "none")


@pytest.mark.parametrize("gap", ["E070", "E071", "inventory", "unresolved"])
@pytest.mark.parametrize("match", [False, True])
async def test_incomplete_coverage_cannot_report_none(check, gap, match):
    first = entry("FIRST") if match else entry("FIRST", name="OTHER")
    headers = [header("FIRST"), header("SECOND")]
    entries = [first, entry("SECOND")]
    caps = {}
    if gap == "E070":
        caps = {"E070": 1}
    elif gap == "E071":
        entries[1] = entry("FIRST", name="SECOND_OBJECT")
        caps = {"E071": 1}
    elif gap == "inventory":
        entries = [first]
    else:
        entries[1] = entry("SECOND", "UNKN", "OPAQUE", "LIMU")
    ctx = TransportContext(headers, entries, caps=caps)
    result = (await check.run(ctx, (component(("PROG", "/ADD/REPORT"), complete=gap != "inventory"),)))["ADD"]

    assert result.status == ("found" if match else "not_checked")
    assert result.truncated
    assert gap in result.reason
    if match:
        assert result.total == 1
        assert "minimum" in result.reason


@pytest.mark.parametrize("table", ["E070", "E071", "ENLFDIR"])
async def test_failed_read_is_reported_by_workflow(check, table):
    ctx = TransportContext([header("REQ")], [entry("REQ", "FUNC", "LOOKUP", "LIMU")], failed_table=table)
    (result,) = await run_checks(ctx, (check,), (component(("FUGR", "/ADD/GROUP")),))

    assert result.components["ADD"].status == "not_checked"
    assert f"Read denied for {table}" in result.components["ADD"].reason


async def test_sampling_retains_the_total_and_batch_splitting_recovers_coverage(check):
    ids = [f"REQ{i:03}" for i in range(54, 0, -1)]
    ctx = TransportContext([header(number) for number in ids], [entry(number) for number in ids], caps={"E071": 3})

    result = (await check.run(ctx, (component(("PROG", "/ADD/REPORT")),)))["ADD"]

    assert result.total == 54
    assert result.truncated
    assert not result.reason
    assert [row[0] for row in result.rows] == sorted(ids)[:50]
