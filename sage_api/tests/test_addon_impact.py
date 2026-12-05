import json
from io import BytesIO
from types import SimpleNamespace

from openpyxl import load_workbook

from sage.chat_export import _call
from sage.reports import build, view
from sage.runtime.analysis import tool_content
from sage.sap.addon import risk
from sage.sap.impact import Impact, discover_checks, verdict, weigh
from sage.sap.impact.base import CheckResult as ImpactCheck
from sage.sap.requirements import CheckEnv, CheckResult
from sage.sap.rfc import RfcError
from sage.tasks.sap_read_table import ReadTable, ReadTableIn
from sage.workflows.sap_addon_uninstall_guide import AddonInput, SapAddonUninstallGuide
from tests.test_addon_uninstall_guide import world
from tests.test_readiness import Clock, make_ctx


async def test_dummy_checks_are_ordered_bounded_and_isolate_unreadable_tables(
    monkeypatch, tmp_path, db, audit, rfc, settings_store, fake_rfc,
):
    import sage.sap.impact as impact

    world(fake_rfc)
    for name in ("check_zeta", "check_alpha", "check_middle", "check_late", "_helper"):
        (tmp_path / f"{name}.py").touch()
    monkeypatch.setattr(impact, "__path__", [str(tmp_path)])
    modules = {}
    seen = []

    async def run(ctx, components):
        component, = components
        await ctx.task(ReadTable, ReadTableIn(table="CVERS", fields=["COMPONENT"]))
        seen.append(component)
        return {component.name: Impact(
            status="found", summary="Local references", total=55,
            rows=[[f"Z{i}"] for i in range(55)],
        )}

    for name, table in (("alpha", "DENIED"), ("middle", "CVERS"), ("zeta", "TADIR")):
        modules[f".check_{name}"] = SimpleNamespace(
            NAME=name, TITLE=name.title(), HEADERS=("Object",), TABLES=(table, "CVERS"), TASKS=(ReadTable,), run=run,
        )

    async def late(ctx, components):
        await ctx.task(ReadTable, ReadTableIn(table="CVERS", fields=["COMPONENT"], where="DENIED"))
        return {}

    modules[".check_late"] = SimpleNamespace(
        NAME="late", TITLE="Late failure", HEADERS=(), TABLES=("CVERS",), TASKS=(ReadTable,), run=late,
    )
    monkeypatch.setattr(impact, "import_module", lambda name, package: modules[name])
    probe = rfc.probe_table
    read = rfc.read_table

    async def probe_table(system_id, table):
        if table == "DENIED":
            raise RfcError("AUTH", "Read denied")
        await probe(system_id, table)

    monkeypatch.setattr(rfc, "probe_table", probe_table)

    async def read_table(system_id, table, fields, where="", rows=None):
        if where == "DENIED":
            raise RfcError("AUTH", "Access changed after the probe")
        return await read(system_id, table, fields, where, rows)

    monkeypatch.setattr(rfc, "read_table", read_table)

    class DummyWorkflow(SapAddonUninstallGuide):
        checks = discover_checks()

    wf = DummyWorkflow()
    assert [c.NAME for c in wf.checks] == ["alpha", "late", "middle", "zeta"]
    requirements = wf.requirements()
    assert next(r for r in requirements if r.key == "DENIED").level == "warn"
    coverage = next(r for r in requirements if r.kind == "auth_coverage")

    async def authorizations(*args, SEL_OBJECT, **kwargs):
        return {"VALUES": [
            {"FIELD": field, "VON": value}
            for req in coverage.static for obj, field, value in req.auth_rows()
            if obj == SEL_OBJECT and value != "DENIED"
        ]}

    core_passes = {(r.kind, r.key): CheckResult(status="pass")
                   for r in requirements if r.kind == "table_readable" and r.level == "fail"}
    env = CheckEnv(SimpleNamespace(call=authorizations), 1, "RFC", {}, settings_store,
                   done={**core_passes, ("table_readable", "DENIED"): CheckResult(status="fail")})
    assert (await coverage.check(env)).status == "warn"
    ctx = await make_ctx(db, audit, rfc, settings_store, tmp_path, Clock())
    data = AddonInput(system_name="TS3", components=["GBX01HR5"])
    out = await wf.run(ctx, data)
    assert len(seen) == 2
    component = seen[0]
    assert component.name == "GBX01HR5" and component.objects_complete
    assert tuple(component.packages) == ("GBX01HR5", "GBX01HR5_X")
    assert ("TABL", "ZT0") in component.objects
    checks = out.model_dump(mode="json")["impact_checks"]
    assert checks[0]["components"]["GBX01HR5"]["status"] == "not_checked"
    assert "DENIED" in checks[0]["components"]["GBX01HR5"]["reason"]
    assert "Access changed" in checks[1]["components"]["GBX01HR5"]["reason"]
    found = checks[2]["components"]["GBX01HR5"]
    assert found["total"] == 55 and len(found["rows"]) == 50 and found["truncated"]

    # A restarted run uses the same audited probe decisions even if access is now available.
    monkeypatch.setattr(rfc, "probe_table", probe)
    monkeypatch.setattr(rfc, "read_table", read)
    ctx._seq = 0
    assert (await wf.run(ctx, data)).model_dump() == out.model_dump()


def test_legacy_and_impact_results_share_the_report_layout():
    workflow = SapAddonUninstallGuide.name
    meta = {"workflow": workflow, "status": "ok", "id": 1, "call_id": 1, "run_id": 1}
    result = {
        "system": "TS3", "note": "Read-only analysis.",
        "components": [{"component": "A", "category": "uninstallable", "work_order": "LEGACY ORDER"}],
        "impact_checks": [{
            "name": "dummy", "title": "Dummy references", "headers": ["Object"],
            "components": {"A": {"status": "found", "summary": "One reference", "total": 1,
                                 "rows": [["Z_DEP"]], "truncated": False, "reason": ""}},
        }],
    }
    raw = json.dumps(result)
    rendered = view(workflow, meta, {}, raw)
    tables = {t["name"]: t for t in rendered["tables"]}
    assert tables["Dummy references"]["rows"] == [["A", "Z_DEP"]]
    assert "One reference" in json.dumps(tables["Impact summary"])
    assert "LEGACY ORDER" not in json.dumps(rendered)
    export = "\n".join(_call({"name": workflow}, {**meta, "input": "{}", "output": raw, "analysis": None}, "TS3"))
    assert "Dummy references" in export and "Z_DEP" in export and "LEGACY ORDER" not in export
    book = load_workbook(BytesIO(build(workflow, meta, {}, raw)))
    assert "Dummy references" in book.sheetnames and "Work order A" not in book.sheetnames
    assert book["Summary"]["A1"].value == "Add-on uninstall analysis"


def test_the_verdict_comes_from_the_checks_alone():
    def checks(*impacts):
        return [ImpactCheck(name=f"c{n}", title=f"C{n}", headers=(), components={"A": i}) for n, i in enumerate(impacts)]
    none, found = Impact(status="none"), Impact(status="found", total=60, truncated=True)      # only a sample is cut
    unread = Impact(status="not_checked", reason="denied")
    assert verdict(checks(none, found), "A", True) == ("effects_found", ["C1"], [])
    assert verdict(checks(unread, found), "A", True) == ("effects_found", ["C1"], ["C0"])
    assert verdict(checks(none, unread), "A", True)[0] == "incomplete"
    assert verdict(checks(none), "A", False)[0] == "incomplete" and verdict([], "A", True)[0] == "incomplete"     # no objects known, or nothing looked
    assert verdict(checks(none), "A", True) == ("no_effect_found", [], [])


def test_a_model_reads_a_sample_of_the_impact_rows_and_the_file_keeps_all():
    rows = [[f"Z{i}"] for i in range(50)]
    raw = json.dumps({"system": "TS3", "note": "n", "components": [{"component": "A", "category": "uninstallable", "impact": "effects_found", "effects": ["Dummy"]}],
                      "impact_checks": [{"name": "d", "title": "Dummy", "headers": ["Object"], "components": {"A": {
                          "status": "found", "summary": "s", "total": 50, "rows": rows, "truncated": False, "reason": ""}}}]})
    seen = json.loads(tool_content(raw, None))["impact_checks"][0]["components"]["A"]
    assert len(seen["rows"]) == 5 and seen["rows_not_shown_here"] == 45 and "reason" not in seen and tool_content("plain", None) == "plain"
    meta = {"workflow": SapAddonUninstallGuide.name, "status": "ok", "call_id": 1, "run_id": 1}
    tables = {t["name"]: t for t in view(meta["workflow"], meta, {}, raw)["tables"]}
    assert len(tables["Dummy"]["rows"]) == 11 and "40 more" in tables["Dummy"]["rows"][-1][1] and "Impact" in tables["Components"]["headers"]
    assert load_workbook(BytesIO(build(meta["workflow"], meta, {}, raw)))["Dummy"].max_row == 51


def test_only_the_eligibility_tables_can_block_the_workflow():
    levels = {r.key: r.level for r in SapAddonUninstallGuide.requirements() if r.kind == "table_readable"}
    assert len(SapAddonUninstallGuide.checks) == 7
    assert all(levels[t] == "fail" for t in ("CVERS", "PAT03", "PAT08", "TADIR"))
    assert all(levels[t] == "warn" for t in ("WBCROSSGT", "AGR_USERS", "TBTCP", "DD02L", "ICFSERVICE", "E071"))


def test_the_risk_comes_from_what_the_checks_found():
    def level(name, impact, custom=0):
        results = [ImpactCheck(name=name, title=name, headers=(), components={"A": impact})]
        return risk(custom, "", 5, False, verdict(results, "A", True)[0], *weigh(results, "A"))[0]
    found = Impact(status="found", summary="s")
    for name in ("table_data", "custom_code", "background_jobs", "append_structures"):
        assert level(name, found) == "HIGH"
    assert level("roles_and_users", found) == "MEDIUM" and level("roles_and_users", Impact(status="found", high=True)) == "HIGH"
    assert level("interfaces", found) == "MEDIUM" and level("open_transports", found) == "MEDIUM"
    none, unread = Impact(status="none"), Impact(status="not_checked", reason="denied")
    assert level("table_data", none) == "LOW" and level("table_data", unread) == "UNKNOWN"
    assert level("table_data", none, 11) == "MEDIUM" and level("table_data", unread, 51) == "HIGH"
    assert risk(0, "sap_core", 5, False, "no_effect_found")[0] == "HIGH" and risk(0, "sap_optional", 5, False, "incomplete")[0] == "UNKNOWN"
