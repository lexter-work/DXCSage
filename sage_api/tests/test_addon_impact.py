import json
from io import BytesIO
from types import SimpleNamespace

from openpyxl import load_workbook

from sage.chat_export import _call
from sage.reports import build, view
from sage.sap.impact import Impact, discover_checks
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
