"""Inventory remote-enabled function modules and locally activated ICF nodes."""

from itertools import chain, islice

from sage.sap.impact.base import MAX_ROWS, Component, Impact, read_all
from sage.tasks.sap_read_table import ReadTable

NAME = "interfaces"
TITLE = "Interfaces"
HEADERS = ("Interface type", "Name", "Function group or parent node GUID")
TABLES = ("ENLFDIR", "TFDIR", "ICFSERVICE", "ICFSERVLOC")
TASKS = (ReadTable,)

_BATCH_SIZE = 20
_ICF_KEY_FIELDS = ["ICF_NAME", "ICFPARGUID"]
_SCOPE = "ICF activation reflects the local node flag. External callers cannot be seen."


async def _remote_modules(ctx, groups):
    members, group_cut = await read_all(ctx, "ENLFDIR", ["AREA", "FUNCNAME"], "AREA", groups, _BATCH_SIZE)
    names = sorted({row["FUNCNAME"] for row in members})
    remote, module_cut = await read_all(ctx, "TFDIR", ["FUNCNAME"], "FUNCNAME", names, _BATCH_SIZE, "FMODE = 'R'")
    remote_names = {row["FUNCNAME"] for row in remote}
    rows = {("RFC function module", row["FUNCNAME"], row["AREA"])
            for row in members if row["FUNCNAME"] in remote_names}
    reasons = [f"SAP reached the {table} row cap." for table, cut in
               (("ENLFDIR", group_cut), ("TFDIR", module_cut)) if cut]
    return rows, reasons


def _sicf_key(object_name: str) -> tuple[str, str] | None:
    # SAP's R3TR SICF key is ICF_NAME (CHAR15, space-padded) plus ICFPARGUID (CHAR25).
    name, parent = object_name[:15].rstrip(), object_name[15:]
    if len(object_name) == 40 and name and not any(char.isspace() for char in name + parent):
        return name, parent
    return None


async def _active_services(ctx, objects):
    keys = {_sicf_key(obj) for obj in objects}
    malformed = None in keys
    keys.discard(None)
    names = sorted({name for name, _ in keys})
    services, service_cut = await read_all(ctx, "ICFSERVICE", _ICF_KEY_FIELDS, "ICF_NAME", names, _BATCH_SIZE)
    mapped = keys & {(row["ICF_NAME"], row["ICFPARGUID"]) for row in services}
    active, local_cut = await read_all(ctx, "ICFSERVLOC", _ICF_KEY_FIELDS, "ICF_NAME",
                                       sorted({name for name, _ in mapped}), _BATCH_SIZE, "ICFACTIVE = 'X'")
    active_keys = mapped & {(row["ICF_NAME"], row["ICFPARGUID"]) for row in active}
    reasons = []
    if malformed or keys - mapped:
        reasons.append("ICF services are not_checked for SICF objects without a verified ICFSERVICE key.")
    for table, cut in (("ICFSERVICE", service_cut), ("ICFSERVLOC", local_cut)):
        if cut:
            reasons.append(f"SAP reached the {table} row cap.")
    return {("ICF service", name, parent) for name, parent in active_keys}, reasons


async def run(ctx, components: tuple[Component, ...]) -> dict[str, Impact]:
    impacts = {}
    for component in components:
        groups = sorted({name for kind, name in component.objects if kind == "FUGR"})
        sicf_objects = {name for kind, name in component.objects if kind == "SICF"}
        modules, rfc_gaps = await _remote_modules(ctx, groups)
        services, icf_gaps = await _active_services(ctx, sicf_objects)
        reasons = rfc_gaps + icf_gaps
        if not component.objects_complete:
            reasons.append("The add-on object inventory is incomplete.")

        total = len(modules) + len(services)
        if total:
            rows = [list(row) for row in islice(chain(sorted(modules), sorted(services)), MAX_ROWS)]
            summary = f"{total} interface(s) identified. {_SCOPE}"
            if reasons:
                reasons.append("The interface total is a minimum.")
            impacts[component.name] = Impact(status="found", summary=summary, total=total, rows=rows,
                                             truncated=bool(reasons), reason=" ".join(reasons))
        elif reasons:
            impacts[component.name] = Impact(status="not_checked", summary=_SCOPE, truncated=True,
                                             reason=" ".join(reasons))
        else:
            impacts[component.name] = Impact(status="none", summary=f"No matching interfaces found. {_SCOPE}")
    return impacts
