"""Find active add-on append structures that add fields to external tables."""

from sage.sap.impact.base import Component, Impact, read_all
from sage.tasks.sap_read_table import ReadTable

NAME = "append_structures"
TITLE = "Append structures"
HEADERS = ("Append structure", "Base table")
TABLES = ("DD02L",)
TASKS = (ReadTable,)

_ACTIVE = "AS4LOCAL = 'A' AND AS4VERS = '0000'"
_APPEND = f"TABCLASS = 'APPEND' AND {_ACTIVE}"
_TABLE_CLASSES = {"TRANSP", "POOL", "CLUSTER"}
_BATCH_SIZE = 100


async def run(ctx, components: tuple[Component, ...]) -> dict[str, Impact]:
    """Resolve append targets and compare them with each component's table inventory."""
    # An omitted target could belong to the component if its inventory was cut.
    inventory = {
        component.name: {name for kind, name in component.objects if kind == "TABL"}
        for component in components if component.objects_complete
    }
    append_rows, cut_appends = await read_all(
        ctx, "DD02L", ["TABNAME"], "TABNAME",
        sorted(set().union(*inventory.values())), _BATCH_SIZE, where=_APPEND,
    )
    append_names = {row["TABNAME"].strip() for row in append_rows}
    mappings, cut_mappings = await read_all(
        ctx, "DD02L", ["TABNAME", "SQLTAB"], "TABNAME", sorted(append_names), _BATCH_SIZE, where=_APPEND,
    )
    targets = {row["TABNAME"].strip(): row["SQLTAB"].strip() for row in mappings}
    external_by_component = {
        name: {append: targets[append] for append in objects & targets.keys() if targets[append] not in objects}
        for name, objects in inventory.items()
    }
    target_names = sorted({
        target for appends in external_by_component.values() for target in appends.values() if target
    })
    target_rows, cut_targets = await read_all(
        ctx, "DD02L", ["TABNAME", "TABCLASS"], "TABNAME", target_names, _BATCH_SIZE, where=_ACTIVE,
    )
    categories = {row["TABNAME"].strip(): row["TABCLASS"].strip() for row in target_rows}
    capped_appends, capped_targets = set(cut_appends) | set(cut_mappings), set(cut_targets)
    unmapped_appends = append_names - targets.keys() - capped_appends

    results = {}
    for component in components:
        name = component.name
        if not component.objects_complete:
            results[name] = Impact(
                status="not_checked", truncated=True,
                reason="The add-on object inventory is incomplete, so external ownership cannot be verified.",
            )
            continue

        appends = external_by_component[name]
        base_names = set(appends.values())
        rows = [
            [append, target] for append, target in sorted(appends.items())
            if categories.get(target) in _TABLE_CLASSES
        ]
        gaps = []
        if inventory[name] & capped_appends:
            gaps.append("The DD02L append read reached the RFC row cap.")
        if base_names & capped_targets:
            gaps.append("The DD02L target read reached the RFC row cap.")
        if inventory[name] & unmapped_appends or base_names - categories.keys() - capped_targets:
            gaps.append("Some append targets have no active DD02L definition or no target name.")

        if rows:
            if gaps:
                gaps.append("The count is a minimum.")
            qualifier = "at least " if gaps else ""
            results[name] = Impact(
                status="found", summary=f"Found {qualifier}{len(rows)} append structure(s) on external tables.",
                total=len(rows), rows=rows, truncated=bool(gaps), reason=" ".join(gaps),
            )
        elif gaps:
            results[name] = Impact(status="not_checked", truncated=True, reason=" ".join(gaps))
        else:
            results[name] = Impact(status="none", summary="No active append structures on external tables.")
    return results
