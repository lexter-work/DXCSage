"""Facts and a Basis work order for removing add-ons from a SAP system. Read-only: nothing on SAP changes.
Reads CVERS, PAT03, PAT08, SEOCLASS, TDEVC and TADIR through RFC_READ_TABLE."""
from collections import Counter
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, model_serializer

from sage.runtime.errors import WorkflowFailed
from sage.sap.addon import CATEGORIES, COMPONENT_RE, HASH_NAMED, PACKAGE_RE, PATCH_TYPES, current_patch, is_custom, normalize, risk, work_order
from sage.sap.requirements import TableReadable
from sage.tasks.addon_categories import KEY as CATEGORIES_KEY, SaveAddonCategories, SaveIn
from sage.tasks.sap_read_table import ReadTable, ReadTableIn
from sage.workflows.base import SystemInput, Workflow

MAX_COMPONENTS = 10
READ_BATCH = 100       # components in one WHERE clause
PACKAGE_BATCH = 50     # packages in one WHERE clause


class Classification(BaseModel):
    component: str
    category: Literal["sap_core", "industry_solution", "sap_optional", "partner_or_customer", "unknown"]
    confidence: Literal["high", "medium", "low"] = "medium"
    reason: str = Field("", max_length=300)


class AddonInput(SystemInput):
    components: list[str] = []                     # empty = list the installed add-ons and whether SAINT allows the uninstall
    classifications: list[Classification] = []      # the model's own judgment, given on a second call (see next_step)


class ComponentReport(BaseModel):
    component: str
    category: str                    # not_installed | protected | uninstallable | not_uninstallable | no_patch
    release: str = ""
    current_patch: str = ""
    deinstall_plugin: str = ""
    packages: int | None = None      # packages TDEVC assigns to the component
    objects_total: int | None = None  # None = not read (list mode)
    objects_by_type: dict[str, int] = {}
    custom_objects: int | None = None
    custom_sample: list[str] = []
    classification: Classification | None = None
    objects_truncated: bool = False
    risk: str = ""
    risk_factors: list[str] = []
    reason: str
    work_order: str = ""

    @model_serializer(mode="wrap")
    def _slim(self, handler):
        data = handler(self)
        # nothing was read for this row (list mode, protected, not installed): empty fields would only cost model tokens
        return data if self.objects_total is not None else {k: v for k, v in data.items() if v not in (None, "", [], {}, False)}


class AddonOutput(BaseModel):
    system: str
    components: list[ComponentReport]
    note: str
    next_step: str = ""
    listed_only: bool = False


def _any(field, values):
    return " OR ".join(f"{field} = '{v}'" for v in values)


def _category(patch: str, ok: bool) -> str:
    return "uninstallable" if ok else "not_uninstallable" if patch else "no_patch"      # without a patch SAINT's answer is unknown


def _verdict(patch: str, ok: bool) -> str:
    return ("SAINT allows the uninstall of the current patch (PAT08 DEINSTALL_ALLOWED)." if ok else
            "The current patch is not marked deinstall-allowed in PAT08." if patch else
            "No current patch found in PAT03, so the uninstall check could not be made.")


async def _read_all(ctx, table: str, fields: list[str], key: str, values: list[str], size: int, where: str = "") -> tuple[list[dict], list[str]]:
    """Rows where `key` is one of `values`, read in batches. A read cut at the row cap is split and read again;
    The second result names the values that alone have more rows than the cap: rows of those are missing."""
    rows, cut = [], []
    todo = [values[i:i + size] for i in range(0, len(values), size)]
    while todo:
        batch = todo.pop(0)
        found = await ctx.task(ReadTable, ReadTableIn(table=table, fields=fields,
                                                      where=f"{where} AND ( {_any(key, batch)} )" if where else _any(key, batch)))
        if found.truncated and len(batch) > 1:
            todo[:0] = [batch[:len(batch) // 2], batch[len(batch) // 2:]]
            continue
        rows += found.rows
        cut += batch if found.truncated else []
    return rows, cut


async def _patches(ctx, targets: list[str], installed: dict[str, str]) -> tuple[dict[str, str], set[str]]:
    """(current patch of each target, the patches SAINT allows to uninstall). Read in batches: a WHERE clause stays short."""
    allowed = set()
    rows, _ = await _read_all(ctx, "PAT03", ["COMPONENT", "COMP_REL", "PATCH", "TO_REL"], "COMPONENT", targets, READ_BATCH,
                              f"STATUS <> 'N' AND ( {_any('PATCH_TYPE', PATCH_TYPES)} )")
    patches = {c: current_patch([r for r in rows if r["COMPONENT"].strip().upper() == c], installed[c]) for c in targets}
    ps = sorted({p for p in patches.values() if p})
    for i in range(0, len(ps), READ_BATCH):
        p8 = await ctx.task(ReadTable, ReadTableIn(table="PAT08", fields=["PATCH"],
                                                   where=f"X_ATTRIB = 'DEINSTALL_ALLOWED' AND FLAG = ' ' AND ( {_any('PATCH', ps[i:i + READ_BATCH])} )"))
        allowed |= {r["PATCH"].strip() for r in p8.rows}
    return patches, allowed


async def _no_patch_reasons(ctx, components: list[str]) -> dict[str, str]:
    """Why a component has no current patch: PAT03 has nothing at all, or only rows the current-patch rule leaves out."""
    if not components:
        return {}
    rows, _ = await _read_all(ctx, "PAT03", ["COMPONENT", "COMP_REL", "PATCH_TYPE", "STATUS"], "COMPONENT", components, READ_BATCH)
    out = {}
    for c in components:
        kinds = Counter(f"release {r['COMP_REL'].strip() or '-'} type {r['PATCH_TYPE'].strip() or '-'} status {r['STATUS'].strip() or '-'}"
                        for r in rows if r["COMPONENT"].strip().upper() == c)
        found = ("its entries are none of a current patch (" + "; ".join(f"{k} x{n}" for k, n in kinds.most_common(4)) + ")" if kinds
                 else "PAT03 has no entry at all for this component")
        out[c] = f"No current patch found: {found}, so the uninstall check could not be made."
    return out


def _saved(stored) -> dict[str, Classification]:
    """The saved categories. An admin edits them by hand, so an entry that does not fit is left out."""
    out = {}
    for name, value in (stored.items() if isinstance(stored, dict) else ()):
        try:
            out[name.strip().upper()] = Classification(**{**value, "component": name.strip().upper()})
        except (TypeError, ValidationError):
            continue
    return out


class SapAddonUninstallGuide(Workflow):
    analysis_tier = "deep"
    default_agent = "Risk Reviewer"
    analysis_advice = "Judge the uninstall risk of each component, name blockers first, and give the order of next steps."
    name = "sap_addon_uninstall_guide"
    slash_command = True
    description = ("Without components: list the installed add-ons of a registered SAP system and whether SAINT allows to uninstall each. "
                   "For up to 10 named software components (add-ons), report whether SAINT allows the "
                   "uninstall (PAT08), the deinstallation plugin class, how many repository objects and custom objects the "
                   "component's packages hold, and a risk level, and write a Basis work order. Dependencies between components are not checked "
                   "(Maintenance Planner + /SAINT). Read-only: nothing is uninstalled. With components, the first call asks you to classify each installed "
                   "component from the evidence; call it again with `classifications` to put your judgment into the risk and the work order. "
                   "A category is saved per component and reused by later runs, so only new components are asked.")
    schedulable = True
    Input, Output = AddonInput, AddonOutput
    tasks = (ReadTable, SaveAddonCategories)
    extra_requirements = tuple(TableReadable(t, guide=f"Allow reading {t} for the RFC user.") for t in ("CVERS", "PAT03", "PAT08", "SEOCLASS", "TDEVC", "TADIR"))

    @classmethod
    def analysis_due(cls, out) -> bool:
        return not out.next_step.startswith("CLASSIFICATION NEEDED")      # the classified second call gets the analysis

    async def _list(self, ctx, installed: dict[str, str], prot: set[str]) -> AddonOutput:
        names = sorted(c for c in installed if c not in prot and COMPONENT_RE.fullmatch(c))      # the names go into a WHERE clause
        patches, allowed = await _patches(ctx, names, installed)
        why = await _no_patch_reasons(ctx, [c for c in names if not patches[c]])
        out = [ComponentReport(component=c, category=_category(patches[c], patches[c] in allowed), release=installed[c],
                               current_patch=patches[c], reason=why.get(c) or _verdict(patches[c], patches[c] in allowed)) for c in names]
        out.sort(key=lambda r: ("uninstallable", "not_uninstallable", "no_patch").index(r.category))
        return AddonOutput(system=ctx.task_ctx.system_label, components=out, listed_only=True,
                           next_step=(f"Tell the user which components SAINT allows to uninstall. `no_patch` means unknown, not refused. Ask which ones (up to {MAX_COMPONENTS}) need the full report, "
                                      "then call this workflow again with those `components`."),
                           note=(f"List of installed components only; {len(installed.keys() & prot)} protected core component(s) are left out. "
                                 "Objects, dependencies, risk and work orders are not checked."))

    async def _objects(self, ctx, packages: list[str]) -> tuple[list[tuple[str, str]], list[str], bool, bool]:
        """The objects of the packages as (type, name), the custom ones as "type:name", whether the object list was cut,
        and whether the custom ones are all there anyway."""
        fields = ["OBJECT", "OBJ_NAME", "SRCSYSTEM"]
        rows, cut = await _read_all(ctx, "TADIR", fields, "DEVCLASS", packages, PACKAGE_BATCH)
        real = lambda found: [(r["OBJECT"].strip(), r["OBJ_NAME"].strip(), r["SRCSYSTEM"].strip()) for r in found
                              if r["OBJ_NAME"].strip() and r["OBJECT"].strip() != "DEVC"]
        objs = real(rows)
        custom = {f"{o}:{n}": None for o, n, source in objs if is_custom(o, n, source)}      # a dict keeps the order
        complete = True
        for package in cut:             # a package too big to list: ask SAP for the objects that can be custom only
            names = " OR ".join(f"OBJ_NAME LIKE '{letter}%'" for letter in "ZYzy")
            found = await ctx.task(ReadTable, ReadTableIn(table="TADIR", fields=fields,
                                                          where=f"DEVCLASS = '{package}' AND SRCSYSTEM <> 'SAP' AND ( {names} )"))
            custom.update({f"{o}:{n}": None for o, n, source in real(found.rows) if is_custom(o, n, source)})
            complete = complete and not found.truncated
        return [(o, n) for o, n, _ in objs], list(custom), bool(cut), complete

    async def run(self, ctx, data: AddonInput) -> AddonOutput:
        try:
            wanted = sorted({normalize(c) for c in data.components})
        except ValueError as e:
            raise WorkflowFailed(str(e)) from e
        if len(wanted) > MAX_COMPONENTS:
            raise WorkflowFailed(f"Give at most {MAX_COMPONENTS} components, or none to list the installed add-ons.")

        async def protected():
            return [c.upper() for c in await ctx.task_ctx.settings.get("addon.protected_components")]
        prot = set(await ctx.snapshot("protected", protected))

        cv = await ctx.task(ReadTable, ReadTableIn(table="CVERS", fields=["COMPONENT", "RELEASE"], where="RELEASE <> 'DEV'"))
        installed = {r["COMPONENT"].strip().upper(): r["RELEASE"].strip() for r in cv.rows if r["COMPONENT"].strip()}
        if not wanted:
            return await self._list(ctx, installed, prot)
        targets = [c for c in wanted if c in installed and c not in prot]

        patches, allowed = await _patches(ctx, targets, installed)
        why = await _no_patch_reasons(ctx, [c for c in targets if not patches[c]])
        plugins, packages, cut_packages = set(), {c: [] for c in targets}, []
        if targets:
            names = [f"CL_{c}_DEINSTALL_PLUGIN" for c in targets]
            sc = await ctx.task(ReadTable, ReadTableIn(table="SEOCLASS", fields=["CLSNAME"], where=_any("CLSNAME", names)))
            plugins = {r["CLSNAME"].strip() for r in sc.rows}
            # TDEVC says which packages belong to a software component: their names need not look like it
            rows, cut_packages = await _read_all(ctx, "TDEVC", ["DEVCLASS", "DLVUNIT"], "DLVUNIT", targets, READ_BATCH)
            for r in rows:
                owner, package = r["DLVUNIT"].strip().upper(), r["DEVCLASS"].strip()
                if owner in packages and PACKAGE_RE.fullmatch(package):      # the names go into a WHERE clause
                    packages[owner].append(package)
        async def categories():
            return await ctx.task_ctx.settings.get(CATEGORIES_KEY)
        saved = {c: v for c, v in _saved(await ctx.snapshot("categories", categories)).items() if c in targets}
        judged = {c.component.strip().upper(): c for c in data.classifications}
        given = {**judged, **saved}                    # a saved category stands, so a component is rated the same every time

        sid = ctx.task_ctx.system_label
        out = []
        for c in wanted:
            if c not in installed:
                out.append(ComponentReport(component=c, category="not_installed", reason="Not in CVERS (not installed, or only a local DEV registration)."))
                continue
            if c in prot:
                out.append(ComponentReport(component=c, category="protected", release=installed[c],
                                           reason="Protected core component (setting addon.protected_components). It cannot be uninstalled."))
                continue
            objs, custom, truncated, complete = await self._objects(ctx, sorted(packages[c]))
            unlisted = c in cut_packages                          # TDEVC itself was cut: some packages are unknown
            truncated, partial = truncated or unlisted, not complete or unlisted
            cls = given.get(c)
            level, factors = risk(len(custom), cls.category if cls else "", len(objs), partial)
            if not packages[c]:
                factors[0] = "TDEVC assigns no package to this component, so no objects could be counted"
            ok = bool(patches[c]) and patches[c] in allowed
            reason = why.get(c) or _verdict(patches[c], ok)
            if truncated:
                factors.append("The object list was cut at the row cap, so the object counts are a minimum."
                               + ("" if partial else " Custom objects were read separately and are complete."))
            out.append(ComponentReport(
                component=c, category=_category(patches[c], ok), release=installed[c], current_patch=patches[c],
                deinstall_plugin=f"CL_{c}_DEINSTALL_PLUGIN" if f"CL_{c}_DEINSTALL_PLUGIN" in plugins else "",
                packages=len(packages[c]), objects_total=len(objs), objects_by_type=dict(Counter(o for o, _ in objs)), custom_objects=len(custom),
                custom_sample=custom[:20], objects_truncated=truncated, risk=level, risk_factors=factors, reason=reason,
                classification=cls,
                work_order=work_order(c, sid, installed[c], patches[c], ok, level, factors, len(custom),
                                      cls.category if cls else "", cls.reason if cls else "")))
        keep = {c: judged[c].model_dump(exclude={"component"}) for c in targets
                if c in judged and c not in saved and judged[c].category != "unknown"}      # "unknown" is asked again
        if keep:
            await ctx.task(SaveAddonCategories, SaveIn(categories=keep))
        reused = f" Saved categories were used for {', '.join(sorted(saved))} (Settings, {CATEGORIES_KEY})." if saved else ""
        open_ = [r.component for r in out if r.category in ("uninstallable", "not_uninstallable", "no_patch") and r.classification is None]
        step = ("CLASSIFICATION NEEDED for: " + ", ".join(open_) + ". From the evidence in `components` (component name, release, object types, custom object sample, "
                "packages) judge for each one a category: " + "; ".join(f"{k} = {v}" for k, v in CATEGORIES.items()) +
                ". Give a confidence (high, medium, low) and a reason of one sentence. If the evidence is not enough, use unknown. Then call this workflow again with the "
                "same components and a `classifications` list. Say clearly to the user that the category is your judgment, not a fact from the system.") if open_ else ""
        return AddonOutput(system=sid, components=out, next_step=step, note=(
            "Dependencies are not checked by Sage: check them in Maintenance Planner. A category is the model's judgment and can only raise the risk. "
            "Open transports are not checked. Objects are counted in the packages TDEVC assigns to the component. A custom object has a Z or Y name "
            f"and was not delivered by SAP (TADIR SRCSYSTEM); types with generated names ({', '.join(HASH_NAMED)}) are not counted as custom." + reused))
