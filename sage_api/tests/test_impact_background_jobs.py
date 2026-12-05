import re

import pytest

from sage.sap.impact import ProbeImpactTable, ProbeOut, discover_checks, run_checks
from sage.sap.impact.base import Component
from sage.sap.rfc import RfcError
from sage.tasks.sap_read_table import ReadTable, ReadTableOut


class JobContext:
    """Apply the check's equality filters to local job rows and simulate the RFC cap."""

    def __init__(self, steps=(), headers=(), caps=None, failed_table=None):
        self.tables = {"TBTCP": steps, "TBTCO": headers}
        self.caps = caps or {}
        self.failed_table = failed_table
        self.calls = []

    async def task(self, task_cls, data, **kwargs):
        if task_cls is ProbeImpactTable:
            return ProbeOut()
        assert task_cls is ReadTable
        self.calls.append(data)
        if data.table == self.failed_table:
            raise RfcError("AUTH", "Read denied")
        filters = {}
        for field, value in re.findall(r"(\w+) = '((?:''|[^'])*)'", data.where):
            filters.setdefault(field, set()).add(value.replace("''", "'"))
        rows = [{field: row[field] for field in data.fields} for row in self.tables[data.table]
                if all(row[field] in values for field, values in filters.items())]
        cap = self.caps.get(data.table, len(rows))
        return ReadTableOut(rows=rows[:cap], truncated=len(rows) > cap)


@pytest.fixture
def check():
    module = next((candidate for candidate in discover_checks() if candidate.NAME == "background_jobs"), None)
    assert module is not None, "The workflow must discover the background jobs check"
    return module


def component(name, *programs, complete=True):
    return Component(name, tuple(("PROG", program) for program in programs), (), complete)


def step(job, count, number="1", program="/ADD/REPORT"):
    return {"JOBNAME": job, "JOBCOUNT": count, "STEPCOUNT": number, "PROGNAME": program}


def header(job, count, status):
    return {"JOBNAME": job, "JOBCOUNT": count, "STATUS": status}


async def test_matches_program_steps_with_exact_job_identity_and_live_status(check):
    steps = [step("SAME", "00000001", "10"), step("SAME", "00000001", "2"),
             step("SAME", "00000002"), step("READY", "00000003"), step("ACTIVE", "00000004"),
             step("SAME", "00000005"), step("OTHER", "00000006", program="ZNOT_A_PROGRAM")]
    headers = [header("SAME", "00000001", "P"), header("SAME", "00000002", "S"),
               header("READY", "00000003", "Y"), header("ACTIVE", "00000004", "R"),
               header("SAME", "00000005", "F"), header("DECOY", "00000005", "R"),
               header("OTHER", "00000006", "A")]
    ctx = JobContext(steps, headers)
    addon = Component("ADD", (("PROG", "/ADD/REPORT"), ("CLAS", "ZNOT_A_PROGRAM")), (), True)
    results = await check.run(ctx, (addon, component("ALSO", "/ADD/REPORT")))

    result = results["ADD"]
    assert results["ALSO"] == result
    assert result.status == "found"
    assert result.total == 5
    assert "4 jobs" in result.summary
    assert result.rows == [
        ["ACTIVE", "00000004", 1, "/ADD/REPORT", "Running"],
        ["READY", "00000003", 1, "/ADD/REPORT", "Ready"],
        ["SAME", "00000001", 2, "/ADD/REPORT", "Scheduled"],
        ["SAME", "00000001", 10, "/ADD/REPORT", "Scheduled"],
        ["SAME", "00000002", 1, "/ADD/REPORT", "Released"],
    ]
    assert len(ctx.calls) == 2
    assert "ZNOT_A_PROGRAM" not in ctx.calls[0].where


async def test_complete_empty_inventory_and_finished_jobs_allow_none(check):
    ctx = JobContext([step("JOB", "00000001")], [header("JOB", "00000001", "F")])
    results = await check.run(ctx, (component("ADD", "/ADD/REPORT"), component("EMPTY")))
    assert all(result.status == "none" for result in results.values())


@pytest.mark.parametrize("overlap", [False, True])
async def test_incomplete_inventory_cannot_establish_absence_or_exact_count(check, overlap):
    ctx = JobContext([step("JOB", "00000001")], [header("JOB", "00000001", "S")])
    programs = ("/ADD/REPORT",) if overlap else ()
    result = (await check.run(ctx, (component("ADD", *programs, complete=False),)))["ADD"]

    assert result.status == ("found" if overlap else "not_checked")
    assert result.truncated
    assert "inventory" in result.reason
    if overlap:
        assert "minimum" in result.reason


@pytest.mark.parametrize("table", ["TBTCP", "TBTCO"])
@pytest.mark.parametrize("overlap", [False, True])
async def test_capped_reads_only_make_affected_components_incomplete(check, table, overlap):
    steps = [step("DECOY", "00000001"), step("JOB", "00000001"),
             step("OTHER", "00000002", program="ZOTHER")]
    headers = [header("DECOY", "00000001", "S"), header("JOB", "00000001", "R")]
    if not overlap:
        steps = steps[1:] if table == "TBTCO" else steps
        headers = headers[1:] if table == "TBTCP" else headers
    ctx = JobContext(steps, headers, {table: 1})
    results = await check.run(ctx, (component("ADD", "/ADD/REPORT"), component("OTHER", "ZOTHER")))

    assert results["OTHER"].status == "none"
    result = results["ADD"]
    assert result.status == ("found" if overlap else "not_checked")
    assert result.truncated
    assert table in result.reason
    if overlap:
        assert result.total == 1
        assert "minimum" in result.reason


@pytest.mark.parametrize("table", ["TBTCP", "TBTCO"])
async def test_failed_read_is_reported_by_workflow(check, table):
    ctx = JobContext([step("JOB", "00000001")], failed_table=table)
    (result,) = await run_checks(ctx, (check,), (component("ADD", "/ADD/REPORT"),))

    assert result.components["ADD"].status == "not_checked"
    assert "Read denied" in result.components["ADD"].reason


async def test_sampling_keeps_full_total_and_numeric_step_order(check):
    steps = [step("JOB", "00000001", str(number)) for number in range(53, 0, -1)]
    ctx = JobContext(steps, [header("JOB", "00000001", "R")])
    result = (await check.run(ctx, (component("ADD", "/ADD/REPORT"),)))["ADD"]

    assert result.total == 53
    assert result.truncated
    assert not result.reason
    assert [row[2] for row in result.rows] == list(range(1, 51))
