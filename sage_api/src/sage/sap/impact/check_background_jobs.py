"""Find live background jobs whose ABAP steps reference add-on programs."""

from collections import defaultdict

from sage.sap.impact.base import MAX_ROWS, Component, Impact, any_value, read_all
from sage.tasks.sap_read_table import ReadTable

NAME = "background_jobs"
TITLE = "Background jobs"
HEADERS = ("Job name", "Job count", "Step", "ABAP program", "Job status")
TABLES = ("TBTCP", "TBTCO")
TASKS = (ReadTable,)

_STATUS = {"P": "Scheduled", "S": "Released", "Y": "Ready", "R": "Running"}
_BATCH_SIZE = 25


async def run(ctx, components: tuple[Component, ...]) -> dict[str, Impact]:
    """Read matching steps and current job headers once across all components."""
    programs_by_component = {
        component.name: {name for object_type, name in component.objects if object_type == "PROG"}
        for component in components
    }
    programs = set().union(*programs_by_component.values())
    steps, capped_programs = await read_all(
        ctx, "TBTCP", ["JOBNAME", "JOBCOUNT", "STEPCOUNT", "PROGNAME"],
        "PROGNAME", sorted(programs), _BATCH_SIZE,
    )
    headers, capped_counts = await read_all(
        ctx, "TBTCO", ["JOBNAME", "JOBCOUNT", "STATUS"], "JOBCOUNT",
        sorted({step["JOBCOUNT"] for step in steps}), _BATCH_SIZE,
        where=f"( {any_value('STATUS', _STATUS)} )",
    )
    # SAP's job identity includes both columns, even though the read batches by count.
    status_by_job = {
        (header["JOBNAME"], header["JOBCOUNT"]): _STATUS[header["STATUS"]]
        for header in headers if header["STATUS"] in _STATUS
    }
    cut_counts = set(capped_counts)
    incomplete_headers = set()
    matches_by_program = defaultdict(set)
    for step in steps:
        name, count, program = step["JOBNAME"], step["JOBCOUNT"], step["PROGNAME"]
        if count in cut_counts:
            incomplete_headers.add(program)
        status = status_by_job.get((name, count))
        if status:
            matches_by_program[program].add((name, count, int(step["STEPCOUNT"]), program, status))

    cut_programs = set(capped_programs)
    results = {}
    for component in components:
        programs = programs_by_component[component.name]
        rows = sorted(row for program in programs for row in matches_by_program.get(program, ()))
        reasons = []
        if not component.objects_complete:
            reasons.append("The add-on's program inventory is incomplete.")
        if programs & cut_programs:
            reasons.append("The TBTCP step read reached the RFC row cap.")
        if programs & incomplete_headers:
            reasons.append("The TBTCO job header read reached the RFC row cap.")

        if rows:
            job_count = len({(row[0], row[1]) for row in rows})
            jobs = "job" if job_count == 1 else "jobs"
            lower_bound = "at least " if reasons else ""
            if reasons:
                reasons.append("The job and matching step counts are minimums.")
            results[component.name] = Impact(
                status="found", summary=f"Matching steps in {lower_bound}{job_count} {jobs}.", total=len(rows),
                rows=[list(row) for row in rows[:MAX_ROWS]], truncated=bool(reasons), reason=" ".join(reasons),
            )
        elif reasons:
            results[component.name] = Impact(status="not_checked", truncated=True, reason=" ".join(reasons))
        else:
            results[component.name] = Impact(status="none", summary="No matching background jobs.")
    return results
