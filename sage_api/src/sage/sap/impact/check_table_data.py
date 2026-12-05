"""Find active transparent add-on tables that contain at least one row."""

from sage.sap.impact.base import Component, Impact, read_all
from sage.sap.rfc import RfcError
from sage.tasks.sap_read_table import ReadTable
from sage.tasks.sap_table_has_rows import TableHasRows, TableHasRowsIn

NAME = "table_data"
TITLE = "Table data"
HEADERS = ("Transparent table",)
TABLES = ("DD02L",)
TASKS = (ReadTable, TableHasRows)

MAX_PROBES = 100
CATALOG_BATCH = 100
CLIENT_SCOPE = "Client-dependent tables are checked only in the RFC logon client."


async def run(ctx, components: tuple[Component, ...]) -> dict[str, Impact]:
    inventory = {c.name: {name for kind, name in c.objects if kind == "TABL"} for c in components}
    names = sorted(set().union(*inventory.values()))
    definitions, cut = await read_all(
        ctx, "DD02L", ["TABNAME"], "TABNAME", names, CATALOG_BATCH,
        where="TABCLASS = 'TRANSP' AND AS4LOCAL = 'A' AND AS4VERS = '0000'",
    )
    transparent = {row["TABNAME"].strip() for row in definitions} & set(names)
    catalog_cut = set(cut)
    candidates = sorted(transparent)

    checked = {}
    for table in candidates[:MAX_PROBES]:
        try:
            result = await ctx.task(TableHasRows, TableHasRowsIn(table=table))
        except RfcError:
            continue
        checked[table] = result.has_rows

    over_cap = set(candidates[MAX_PROBES:])
    results = {}
    for component in components:
        objects = inventory[component.name]
        tables = objects & transparent
        found = sorted(table for table in tables if checked.get(table))
        unchecked = len(tables - checked.keys())
        capped = len(tables & over_cap)
        cut_names = len(objects & catalog_cut)
        gaps = []
        if unchecked:
            gaps.append(f"{unchecked} transparent table(s) not checked ({capped} over the probe cap, "
                        f"{unchecked - capped} unreadable or failed).")
        if cut_names:
            gaps.append(f"The DD02L read was truncated for {cut_names} repository table name(s).")
        if not component.objects_complete:
            gaps.append("The add-on object inventory is incomplete.")
        if gaps:
            gaps.append("The count is a minimum.")
        results[component.name] = Impact(
            status="found" if found else "not_checked" if gaps else "none",
            summary=f"Found {len(found)} transparent table(s) with at least one row. {CLIENT_SCOPE}",
            total=len(found), rows=[[table] for table in found], truncated=bool(gaps), reason=" ".join(gaps),
        )
    return results
