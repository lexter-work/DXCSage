"""Find indexed ABAP references from external customer code into an add-on."""

import re
from collections import defaultdict, deque

from sage.sap.addon import is_custom
from sage.sap.impact.base import MAX_ROWS, Component, Impact, read_all
from sage.sap.rfc import RfcError
from sage.tasks.sap_read_table import ReadTable, ReadTableIn

NAME = "custom_code"
TITLE = "Custom code"
HEADERS = ("Caller type", "Caller", "Add-on object type", "Add-on object", "SAP indexes")
TABLES = ("WBCROSSGT", "CROSS", "D010TAB", "D010INC", "TFDIR", "TADIR", "TDEVC")
TASKS = (ReadTable,)

BATCH_SIZE = 100
LIKE_BATCH = 40        # LIKE conditions are longer than equalities
GLOBAL_TYPES = frozenset({"CLAS", "INTF", "TABL", "VIEW", "DTEL", "TTYP"})
SUPPORTED_TYPES = GLOBAL_TYPES | {"FUGR", "FUNC", "PROG"}
# ABAP code cannot depend on these by name, so not looking them up leaves no gap. Every other type, known or not, does.
UNREFERENCEABLE = frozenset({
    "DOCT", "DOCV", "DSYS", "NOTE", "SOTR", "SOTS",                           # documentation, notes, texts
    "AVAS", "CINS", "CUS0", "CUS1", "CUS2", "VCLS",                           # customizing and delivery bookkeeping
    "SMIM", "WAPA", "WDCA", "WDCC", "UIAD", "UIAC", "LRCC", "ADVC", "CCAC",   # UI and launchpad content
    "DOMA",                                                                   # code uses data elements
})
FUNCTION_FIELDS = ["FUNCNAME", "PNAME", "INCLUDE"]
POOL = re.compile(r"(/[^/]+/)?SAPL(.+)")
FUNCTION_INCLUDE = re.compile(r"(/[^/]+/)?L(.+)U[A-Z0-9]{2}")
CLASS_SUFFIX = re.compile(r"C(?:P|U|O|I|M[A-Z0-9]{3}|C[A-Z0-9]+)")

Object = tuple[str, str]
Candidate = tuple[Object, Object]
References = dict[tuple[Object, str], set[str]]


class IndexReads:
    """Read batches in replay order and remember indexes with unrecovered row caps."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.capped = set()

    async def by_key(self, table, fields, key, values, where=""):
        rows, cut = await read_all(self.ctx, table, fields, key, sorted(set(values)), BATCH_SIZE, where)
        if cut:
            self.capped.add(table)
        return rows

    async def type_members(self, names):
        """Read qualified names such as CLASS\\ME:METHOD and TABLE\\TY:FIELD."""
        pending = deque(names[i:i + LIKE_BATCH] for i in range(0, len(names), LIKE_BATCH))
        while pending:
            batch = pending.popleft()
            patterns = [name.replace("'", "''").replace("#", "##").replace("_", "#_").replace("%", "#%")
                        for name in batch]
            where = " OR ".join(f"NAME LIKE '{pattern}\\%' ESCAPE '#'" for pattern in patterns)
            found = await self.ctx.task(ReadTable, ReadTableIn(
                table="WBCROSSGT", fields=["NAME", "INCLUDE"], where=where,
            ))
            if found.truncated and len(batch) > 1:
                middle = len(batch) // 2
                pending.appendleft(batch[middle:])
                pending.appendleft(batch[:middle])
                continue
            if found.truncated:
                self.capped.add("WBCROSSGT")
            for row in found.rows:
                yield row


def _pool_name(group: str) -> str:
    namespace, separator, local = group.rpartition("/")
    return f"{namespace}{separator}SAPL{local}"


async def _references(reads: IndexReads, objects: set[Object]) -> References:
    references = defaultdict(set)
    types = defaultdict(set)
    for kind, name in objects:
        if kind in GLOBAL_TYPES:
            types[name].add(kind)
    type_names = sorted(types)
    exact = await reads.by_key("WBCROSSGT", ["NAME", "INCLUDE"], "NAME", type_names, "OTYPE = 'TY'")
    for row in exact:
        for kind in types[row["NAME"].strip()]:
            references[(kind, row["NAME"].strip()), row["INCLUDE"].strip()].add("WBCROSSGT")
    async for row in reads.type_members(type_names):
        owner = row["NAME"].strip().partition("\\")[0]
        for kind in types.get(owner, ()):
            references[(kind, owner), row["INCLUDE"].strip()].add("WBCROSSGT")

    group_pools = {_pool_name(name) for kind, name in objects if kind == "FUGR"}
    modules = await reads.by_key("TFDIR", ["FUNCNAME", "PNAME"], "PNAME", group_pools)
    functions = {row["FUNCNAME"].strip() for row in modules}
    functions.update(name for kind, name in objects if kind == "FUNC")
    programs = {name for kind, name in objects if kind == "PROG"}
    for kind, code, names in (("FUNC", "F", functions), ("PROG", "R", programs)):
        rows = await reads.by_key("CROSS", ["NAME", "INCLUDE"], "NAME", names, f"TYPE = '{code}'")
        for row in rows:
            references[(kind, row["NAME"].strip()), row["INCLUDE"].strip()].add("CROSS")

    rows = await reads.by_key("D010INC", ["INCLUDE", "MASTER"], "INCLUDE", programs)
    for row in rows:
        references[("PROG", row["INCLUDE"].strip()), row["MASTER"].strip()].add("D010INC")

    tables = (name for name, kinds in types.items() if kinds & {"TABL", "VIEW"})
    rows = await reads.by_key("D010TAB", ["TABNAME", "MASTER"], "TABNAME", tables)
    for row in rows:
        name = row["TABNAME"].strip()
        for kind in types[name] & {"TABL", "VIEW"}:
            references[(kind, name), row["MASTER"].strip()].add("D010TAB")
    return references


async def _caller_candidates(
    reads: IndexReads, sources: set[str],
) -> tuple[dict[str, set[Candidate]], dict[str, set[Candidate]]]:
    """Map index programs to caller identities and their TADIR ownership keys."""
    masters = defaultdict(set)
    rows = await reads.by_key("D010INC", ["INCLUDE", "MASTER"], "INCLUDE", sources)
    for row in rows:
        masters[row["INCLUDE"].strip()].add(row["MASTER"].strip())

    pools_by_source = {}
    for source in sources:
        module = FUNCTION_INCLUDE.fullmatch(source)
        pools_by_source[source] = {name for name in masters[source] | {source} if POOL.fullmatch(name)}
        if module:
            pools_by_source[source].add(_pool_name((module[1] or "") + module[2]))

    directory = await reads.by_key(
        "TFDIR", FUNCTION_FIELDS, "PNAME", {pool for pools in pools_by_source.values() for pool in pools},
    )
    modules_by_include = defaultdict(set)
    modules_by_pool = defaultdict(set)
    for row in directory:
        pool, name, number = (row[field].strip() for field in ("PNAME", "FUNCNAME", "INCLUDE"))
        match = POOL.fullmatch(pool)
        if match:
            namespace, group = match[1] or "", match[2]
            candidate = (("FUNC", name), ("FUGR", namespace + group))
            modules_by_pool[pool].add(candidate)
            if number:
                modules_by_include[pool, f"{namespace}L{group}U{number}"].add(candidate)

    callers, unattributed = defaultdict(set), defaultdict(set)
    for source in sources:
        for pool in pools_by_source[source]:
            modules = modules_by_include[pool, source]
            if modules:
                callers[source].update(modules)
            else:
                unattributed[source].update(modules_by_pool[pool])
        for program in masters[source] or {source}:
            if POOL.fullmatch(program):
                continue
            if CLASS_SUFFIX.fullmatch(program[30:]):
                caller = ("CLAS", program[:30].rstrip("="))
            else:
                caller = ("PROG", program)
            callers[source].add((caller, caller))
    return callers, unattributed


async def _check_component(reads: IndexReads, component: Component) -> Impact:
    objects = set(component.objects)
    references = await _references(reads, objects)
    callers, unattributed = await _caller_candidates(reads, {source for _, source in references})
    candidates = {
        (caller, owner) for group in (callers, unattributed) for values in group.values()
        for caller, owner in values if is_custom(*caller, "") and caller not in objects
    }
    rows = await reads.by_key(
        "TADIR", ["OBJECT", "OBJ_NAME", "DEVCLASS", "SRCSYSTEM"], "OBJ_NAME",
        (name for _, (_, name) in candidates),
        "PGMID = 'R3TR' AND ( OBJECT = 'PROG' OR OBJECT = 'CLAS' OR OBJECT = 'FUGR' )",
    )
    catalog = {(row["OBJECT"].strip(), row["OBJ_NAME"].strip()): row for row in rows}

    external, package_candidates = set(), defaultdict(set)
    known_packages = set(component.packages)
    ownership_unknown = False
    for caller, owner in candidates:
        entry = catalog.get(owner)
        if entry is None:
            ownership_unknown = True
            continue
        package, original = entry["DEVCLASS"].strip(), entry["SRCSYSTEM"].strip()
        if package in known_packages or not is_custom(*caller, original):
            continue
        if not package or not original:
            ownership_unknown = True
        elif component.objects_complete:
            external.add((caller, owner))
        else:
            package_candidates[package].add((caller, owner))

    # When the inventory is cut, the known package list can itself be incomplete.
    package_rows = await reads.by_key("TDEVC", ["DEVCLASS", "DLVUNIT"], "DEVCLASS", package_candidates)
    package_owners = {row["DEVCLASS"].strip(): row["DLVUNIT"].strip().upper() for row in package_rows}
    for package, values in package_candidates.items():
        if package not in package_owners:
            ownership_unknown = True
        elif package_owners[package] != component.name.upper():
            external.update(values)

    links = defaultdict(set)
    for (target, source), indexes in references.items():
        for caller, _ in callers[source] & external:
            links[caller, target].update(indexes)

    gaps = []
    if not component.objects_complete:
        gaps.append("The add-on object inventory is incomplete.")
    if reads.capped:
        gaps.append(f"RFC row limit reached in {', '.join(sorted(reads.capped))}.")
    unsupported = {kind for kind, _ in objects} - SUPPORTED_TYPES - UNREFERENCEABLE
    if unsupported:
        gaps.append(f"No reference lookup for repository types {', '.join(sorted(unsupported))}.")
    if ownership_unknown:
        gaps.append("Package ownership or original system could not be established for some Z/Y callers.")
    if any(values & external for values in unattributed.values()):
        gaps.append("Some function pool references could not be attributed to a specific module.")
    if not objects:
        gaps.append("No add-on repository objects were available to search.")

    truncated = bool(reads.capped) or not component.objects_complete
    if links:
        total = len(links)
        summary = f"{total} indexed caller–object pair(s) from external custom code."
        if gaps:
            gaps.append("The reference count is a minimum.")
        return Impact(status="found", summary=summary, total=total, truncated=truncated, reason=" ".join(gaps),
                      rows=[[*caller, *target, ", ".join(sorted(links[caller, target]))]
                            for caller, target in sorted(links)[:MAX_ROWS]])
    if gaps:
        return Impact(status="not_checked", truncated=truncated, reason=" ".join(gaps))
    return Impact(status="none", summary="No external custom references in the searched ABAP indexes.")


async def run(ctx, components: tuple[Component, ...]) -> dict[str, Impact]:
    """Check each component independently using only audited RFC_READ_TABLE tasks."""
    results = {}
    for component in components:
        try:
            results[component.name] = await _check_component(IndexReads(ctx), component)
        except RfcError as exc:
            results[component.name] = Impact(status="not_checked", reason=f"SAP read failed ({exc.code}): {exc.message}")
    return results
