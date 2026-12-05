"""Discovery and execution for independent, read-only add-on impact checks."""
from importlib import import_module
from pkgutil import iter_modules

from pydantic import BaseModel

from sage.sap.impact.base import CheckResult, Component, Impact
from sage.sap.rfc import RfcError
from sage.tasks.base import Task


def discover_checks():
    """Import public check modules in filename order, independent of filesystem order."""
    names = sorted(m.name for m in iter_modules(__path__) if not m.ispkg and m.name.startswith("check_"))
    checks = tuple(import_module(f".{name}", __name__) for name in names)
    if len({check.NAME for check in checks}) != len(checks):
        raise ValueError("Add-on impact check names must be unique")
    return checks


class ProbeIn(BaseModel):
    table: str


class ProbeOut(BaseModel):
    reason: str = ""


class ProbeImpactTable(Task):
    """Save the permission decision so replay takes the same branch."""
    name, Input, Output = "sap.impact_probe_table", ProbeIn, ProbeOut

    async def run(self, ctx, data):
        try:
            await ctx.rfc.probe_table(ctx.system_id, data.table)
        except RfcError as exc:
            return ProbeOut(reason=f"Cannot read {data.table} ({exc.code}): {exc.message}")
        return ProbeOut()


class CheckContext:
    """Expose audited task calls that replay SAP read failures as well as successful reads."""

    def __init__(self, ctx):
        self._ctx = ctx

    async def task(self, task_cls, data):
        return await self._ctx.task(task_cls, data, replay_rfc_error=True)


HIGH_CHECKS = ("table_data", "custom_code", "background_jobs", "append_structures")     # any finding: data, code or jobs would break


def weigh(results: list[CheckResult], component: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(findings that make the risk high, findings that make it at least medium), each as a risk factor."""
    high, medium = [], []
    for r in results:
        impact = r.components[component]
        if impact.status == "found":
            (high if r.name in HIGH_CHECKS or impact.high else medium).append(f"{r.title}: {impact.summary}")
    return tuple(high), tuple(medium)


def verdict(results: list[CheckResult], component: str, inventory_ok: bool) -> tuple[str, list[str], list[str]]:
    """(verdict, checks that found something, checks with a gap) from the facts alone. "no_effect_found" needs every
    check to have looked at everything, on a component whose objects are all known."""
    seen = [(r.title, r.components[component]) for r in results]
    effects = [title for title, i in seen if i.status == "found"]
    gaps = [title for title, i in seen if i.status == "not_checked" or i.truncated and (i.status != "found" or i.reason)]
    if effects:
        return "effects_found", effects, gaps
    return ("no_effect_found" if seen and inventory_ok and not gaps else "incomplete"), effects, gaps


async def run_checks(ctx, checks, components: tuple[Component, ...]) -> list[CheckResult]:
    if not components:
        return []
    probes = {}
    results = []
    check_ctx = CheckContext(ctx)
    for check in checks:
        tables = sorted(set(check.TABLES))
        for table in tables:
            if table not in probes:
                probes[table] = (await ctx.task(ProbeImpactTable, ProbeIn(table=table))).reason
        reason = " ".join(probes[table] for table in tables if probes[table])
        impacts = {}
        if not reason:
            try:
                impacts = await check.run(check_ctx, components)
            except RfcError as exc:
                reason = f"SAP read failed ({exc.code}): {exc.message}"
        results.append(CheckResult(
            name=check.NAME, title=check.TITLE, headers=check.HEADERS,
            components={c.name: impacts.get(c.name) or Impact(
                status="not_checked", reason=reason or "The check returned no result for this component.",
            ) for c in components},
        ))
    return results
