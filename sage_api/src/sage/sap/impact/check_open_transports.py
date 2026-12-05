"""Find unreleased CTS requests and tasks with entries for add-on objects."""

from collections import defaultdict

from sage.sap.impact.base import MAX_ROWS, Component, Impact, read_all
from sage.tasks.sap_read_table import ReadTable

NAME = "open_transports"
TITLE = "Open transports"
HEADERS = ("Request or task", "Parent request", "Status code", "Program ID", "Entry type",
           "Entry name", "Add-on object type", "Add-on object name")
TABLES = ("E070", "E071", "ENLFDIR")
TASKS = (ReadTable,)

# E070.TRSTATUS D and L are modifiable. O is release in progress. R and N are released.
_OPEN_STATUSES = ("D", "L", "O")
_BATCH_SIZE = 25
_CLASS_NAME_LENGTH = 30
_SAME_NAME_PARENTS = {
    "TABD": "TABL", "TABT": "TABL",
    "REPS": "PROG", "REPT": "PROG", "CUAD": "PROG",
    "CLSD": "CLAS", "CPUB": "CLAS", "CPRO": "CLAS", "CPRI": "CLAS", "INTD": "INTF",
}
_PROGRAM_PARTS = {"REPS", "REPT", "CUAD", "DYNP"}


def _repository_key(pgmid: str, kind: str, name: str, groups: dict[str, str]) -> tuple[str, str] | None:
    """Resolve transport keys with a known repository parent."""
    if pgmid == "R3TR":
        return ("TABL" if kind == "TABU" else kind, name)
    if kind == "FUNC":
        group = groups.get(name)
        return ("FUGR", group) if group else None
    if kind == "METH":
        if len(name) <= _CLASS_NAME_LENGTH:
            return None
        return "CLAS", name[:_CLASS_NAME_LENGTH].rstrip()
    if kind == "CINC":
        if len(name) <= _CLASS_NAME_LENGTH:
            return None
        return "CLAS", name[:_CLASS_NAME_LENGTH].rstrip("=")
    if kind == "DYNP":
        program, screen = name[:-4].rstrip(), name[-4:]
        return ("PROG", program) if program and screen.isdecimal() else None
    parent_type = _SAME_NAME_PARENTS.get(kind)
    return (parent_type, name) if parent_type else None


async def run(ctx, components: tuple[Component, ...]) -> dict[str, Impact]:
    """Read open headers, their object lists and relevant function group ownership."""
    owners = defaultdict(set)
    for component in components:
        for key in component.objects:
            owners[key].add(component.name)

    headers, cut_statuses = [], []
    if owners:
        headers, cut_statuses = await read_all(
            ctx, "E070", ["TRKORR", "STRKORR", "TRSTATUS"], "TRSTATUS", list(_OPEN_STATUSES), _BATCH_SIZE,
        )
    open_headers = {row["TRKORR"]: row for row in headers if row["TRSTATUS"] in _OPEN_STATUSES}
    entries, cut_transports = await read_all(
        ctx, "E071", ["TRKORR", "PGMID", "OBJECT", "OBJ_NAME"],
        "TRKORR", sorted(open_headers), _BATCH_SIZE,
    )
    function_groups = {component.name for component in components if any(t == "FUGR" for t, _ in component.objects)}
    functions = sorted({row["OBJ_NAME"] for row in entries if row["PGMID"] == "LIMU" and row["OBJECT"] == "FUNC"})
    memberships, cut_functions = await read_all(
        ctx, "ENLFDIR", ["FUNCNAME", "AREA"], "FUNCNAME", functions if function_groups else [], _BATCH_SIZE,
    )
    groups = {row["FUNCNAME"]: row["AREA"] for row in memberships}
    evidence = defaultdict(set)
    unresolved = set()
    program_parts = set()
    for row in entries:
        pgmid, kind, name = row["PGMID"], row["OBJECT"], row["OBJ_NAME"]
        if pgmid not in {"R3TR", "LIMU"}:
            continue
        key = _repository_key(pgmid, kind, name, groups)
        if pgmid == "LIMU":
            if key is None:
                unresolved.add(kind)
            if kind in _PROGRAM_PARTS:
                program_parts.add(kind)
        if key not in owners:
            continue
        number = row["TRKORR"]
        header = open_headers[number]
        match = (number, header["STRKORR"], header["TRSTATUS"], pgmid, kind, name, *key)
        for owner in owners[key]:
            evidence[owner].add(match)

    read_gaps = []
    if cut_statuses:
        read_gaps.append("The E070 header read reached the RFC row cap.")
    if cut_transports:
        read_gaps.append("The E071 object list read reached the RFC row cap.")
    if cut_functions:
        read_gaps.append("The ENLFDIR function group read reached the RFC row cap.")
    unresolved_types = unresolved - {"FUNC"}
    # A program part may belong to a function group even when its key looks like a program.
    unresolved_for_groups = unresolved | program_parts

    results = {}
    for component in components:
        reasons = list(read_gaps)
        if not component.objects_complete:
            reasons.append("The add-on's object inventory is incomplete.")
        unverified = unresolved_for_groups if component.name in function_groups else unresolved_types
        if unverified and component.objects:
            reasons.append(f"Some E071 sub-object owners are unresolved ({', '.join(sorted(unverified))}).")
        rows = sorted(evidence[component.name])
        if rows:
            count = len({row[0] for row in rows})
            label = "request or task" if count == 1 else "requests or tasks"
            lower_bound = "at least " if reasons else ""
            if reasons:
                reasons.append("The request, task and matching entry counts are minimums.")
            results[component.name] = Impact(
                status="found", summary=f"Matching objects in {lower_bound}{count} {label}.", total=len(rows),
                rows=[list(row) for row in rows[:MAX_ROWS]], truncated=bool(reasons), reason=" ".join(reasons),
            )
        elif reasons:
            results[component.name] = Impact(status="not_checked", truncated=True, reason=" ".join(reasons))
        else:
            results[component.name] = Impact(status="none", summary="No matching open requests or tasks.")
    return results
