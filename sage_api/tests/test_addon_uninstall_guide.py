import pytest

from sage.runtime.errors import WorkflowFailed
from sage.sap.addon import current_patch, normalize, risk
from sage.workflows.sap_addon_uninstall_guide import AddonInput, AddonOutput, Classification, SapAddonUninstallGuide, _patches
from tests.test_readiness import Clock, make_ctx


def test_helpers():
    assert normalize(" gbx01hr5 ") == "GBX01HR5"
    with pytest.raises(ValueError):
        normalize("X' OR 1=1")
    rows = [{"COMP_REL": "100", "PATCH": "A", "TO_REL": "100"}, {"COMP_REL": "100", "PATCH": "B", "TO_REL": "100"},
            {"COMP_REL": "200", "PATCH": "Z", "TO_REL": "200"}]
    assert current_patch(rows, "100") == "B" and current_patch(rows, "300") == ""
    assert [risk(n)[0] for n in (0, 11, 51)] == ["LOW", "MEDIUM", "HIGH"]


def tadir(otype, name, package, source="TS1"):
    return {"OBJECT": otype, "OBJ_NAME": name, "DEVCLASS": package, "SRCSYSTEM": source}


def world(fake):
    L = {"CVERS": {"COMPONENT": 30, "RELEASE": 10}, "PAT03": {"COMPONENT": 30, "COMP_REL": 10, "PATCH": 20, "TO_REL": 10, "STATUS": 1, "PATCH_TYPE": 3},
         "PAT08": {"PATCH": 20, "X_ATTRIB": 30, "FLAG": 1}, "SEOCLASS": {"CLSNAME": 30}, "TADIR": {"OBJECT": 4, "OBJ_NAME": 40, "DEVCLASS": 30, "SRCSYSTEM": 10},
         "TDEVC": {"DEVCLASS": 30, "DLVUNIT": 30}}
    fake.lengths.update(L)
    fake.tables["CVERS"] = [{"COMPONENT": c, "RELEASE": r} for c, r in (("SAP_BASIS", "758"), ("GBX01HR5", "100"), ("PERSONAS", "300"), ("HOME", "DEV"))]
    fake.tables["PAT03"] = [{"COMPONENT": "GBX01HR5", "COMP_REL": "100", "PATCH": "P1", "TO_REL": "100", "STATUS": "I", "PATCH_TYPE": "AOI"},
                            {"COMPONENT": "PERSONAS", "COMP_REL": "300", "PATCH": "P2", "TO_REL": "300", "STATUS": "I", "PATCH_TYPE": "AOI"},
                            {"COMPONENT": "PERSONAS", "COMP_REL": "300", "PATCH": "OLD", "TO_REL": "300", "STATUS": "N", "PATCH_TYPE": "AOI"}]
    fake.tables["PAT08"] = [{"PATCH": "P1", "X_ATTRIB": "DEINSTALL_ALLOWED", "FLAG": ""}]
    fake.tables["SEOCLASS"] = [{"CLSNAME": "CL_GBX01HR5_DEINSTALL_PLUGIN"}]
    fake.tables["TDEVC"] = [{"DEVCLASS": p, "DLVUNIT": "GBX01HR5"} for p in ("GBX01HR5", "GBX01HR5_X")]
    fake.tables["TADIR"] = ([tadir("DEVC", "GBX01HR5", "GBX01HR5")]
                            + [tadir("TABL", f"ZT{i}", "GBX01HR5") for i in range(12)]
                            + [tadir("PROG", "STD", "GBX01HR5_X")])


async def run(db, audit, rfc, settings_store, tmp_path, comps):
    ctx = await make_ctx(db, audit, rfc, settings_store, tmp_path, Clock())
    return await SapAddonUninstallGuide().run(ctx, AddonInput(system_name="TS3", components=comps))


async def test_categories_objects_risk_and_work_order(db, audit, rfc, settings_store, fake_rfc, tmp_path):
    world(fake_rfc)
    out = await run(db, audit, rfc, settings_store, tmp_path, ["gbx01hr5", "PERSONAS", "SAP_BASIS", "HOME", "NOPE"])
    by = {c.component: c for c in out.components}
    assert {k: v.category for k, v in by.items()} == {"GBX01HR5": "uninstallable", "PERSONAS": "not_uninstallable", "SAP_BASIS": "protected",
                                                      "HOME": "not_installed", "NOPE": "not_installed"}
    g = by["GBX01HR5"]
    assert (g.current_patch, g.deinstall_plugin, g.objects_total, g.custom_objects, g.risk) == ("P1", "CL_GBX01HR5_DEINSTALL_PLUGIN", 13, 12, "MEDIUM")
    assert g.objects_by_type == {"TABL": 12, "PROG": 1} and "/SAINT" in g.work_order and "GBX01HR5" in g.work_order
    assert by["PERSONAS"].work_order and "not marked deinstall-allowed" in by["PERSONAS"].reason      # old patch row (STATUS N) ignored
    assert by["SAP_BASIS"].work_order == "" and by["HOME"].work_order == ""


async def test_bad_input_refused(db, audit, rfc, settings_store, fake_rfc, tmp_path):
    world(fake_rfc)
    for bad in (["A'B"], [f"C{i}" for i in range(11)]):
        with pytest.raises(WorkflowFailed):
            await run(db, audit, rfc, settings_store, tmp_path, bad)


async def test_objects_come_from_the_packages_of_the_component(db, audit, rfc, settings_store, fake_rfc, tmp_path):
    world(fake_rfc)
    fake_rfc.tables["TDEVC"] = [{"DEVCLASS": f"/NS/P{i:02}", "DLVUNIT": "GBX01HR5"} for i in range(60)]       # names unlike the component, more than one batch
    fake_rfc.tables["TADIR"] = [tadir("TABL", f"/NS/T{i}", f"/NS/P{i:02}") for i in (0, 59)]
    g = (await run(db, audit, rfc, settings_store, tmp_path, ["GBX01HR5"])).components[0]
    assert (g.packages, g.objects_total, g.custom_objects, g.risk) == (60, 2, 0, "LOW")


async def test_nothing_found_is_unknown_risk_not_low(db, audit, rfc, settings_store, fake_rfc, tmp_path):
    world(fake_rfc)
    out = await run(db, audit, rfc, settings_store, tmp_path, ["PERSONAS"])           # no package in TDEVC
    g = out.components[0]
    assert (g.packages, g.objects_total, g.risk) == (0, 0, "UNKNOWN") and "TDEVC" in g.risk_factors[0]
    assert "NOT checked by Sage" in g.work_order and "Dependencies are not checked" in out.note
    assert "CVERS_REF" not in [c[1].get("QUERY_TABLE") for c in fake_rfc.calls]


def test_analysis_waits_for_the_classification():
    out = lambda step: AddonOutput(system="TS3", components=[], note="", next_step=step)
    assert not SapAddonUninstallGuide.analysis_due(out("CLASSIFICATION NEEDED for: A."))
    assert SapAddonUninstallGuide.analysis_due(out("")) and SapAddonUninstallGuide.analysis_due(out("Tell the user"))


async def test_the_model_is_asked_to_classify(db, audit, rfc, settings_store, fake_rfc, tmp_path):
    world(fake_rfc)
    out = await run(db, audit, rfc, settings_store, tmp_path, ["GBX01HR5", "SAP_BASIS"])
    assert "CLASSIFICATION NEEDED for: GBX01HR5." in out.next_step and "your judgment, not a fact" in out.next_step      # the protected SAP_BASIS is not asked


async def test_a_classification_is_shown_and_only_raises_the_risk(db, audit, rfc, settings_store, fake_rfc, tmp_path):
    world(fake_rfc)
    ctx = await make_ctx(db, audit, rfc, settings_store, tmp_path, Clock())
    cl = [Classification(component="gbx01hr5", category="sap_core", reason="Looks like a base component.")]
    out = await SapAddonUninstallGuide().run(ctx, AddonInput(system_name="TS3", components=["GBX01HR5"], classifications=cl))
    g = out.components[0]
    assert out.next_step == "" and g.risk == "HIGH" and g.classification.category == "sap_core" and any("AI judgment" in f for f in g.risk_factors)
    assert "Classification (AI judgment, not a fact)" in g.work_order and "Looks like a base component." in g.work_order and g.category == "uninstallable"


def test_category_changes_risk_but_never_lowers_it():
    assert risk(0, "sap_core")[0] == "HIGH" and risk(0, "industry_solution")[0] == "MEDIUM" and risk(0, "partner_or_customer")[0] == "LOW"
    assert risk(60, "sap_optional")[0] == "HIGH" and risk(11, "unknown")[0] == "MEDIUM"
    assert risk(0, "partner_or_customer", objects=0)[0] == "UNKNOWN" and risk(0, "industry_solution", objects=0)[0] == "MEDIUM"


async def test_no_component_lists_the_installed_addons(db, audit, rfc, settings_store, fake_rfc, tmp_path):
    world(fake_rfc)
    del fake_rfc.tables["TADIR"]                                       # the list must not read objects
    fake_rfc.tables["CVERS"] += [{"COMPONENT": f"ADD{i:02}", "RELEASE": "100"} for i in range(11)]      # more than one batch
    fake_rfc.tables["PAT03"].append({"COMPONENT": "ADD10", "COMP_REL": "100", "PATCH": "P1", "TO_REL": "100", "STATUS": "I", "PATCH_TYPE": "AOI"})
    out = await run(db, audit, rfc, settings_store, tmp_path, [])
    by = {c.component: c for c in out.components}
    assert out.listed_only and "SAP_BASIS" not in by and "HOME" not in by and len(by) == 13
    assert [c.component for c in out.components if c.category == "uninstallable"] == ["ADD10", "GBX01HR5"]
    assert out.components[0].component == "ADD10"                      # the ones that can be uninstalled come first
    g = by["GBX01HR5"]
    assert (g.current_patch, g.objects_total, g.custom_objects, g.risk, g.work_order) == ("P1", None, None, "", "")
    assert "up to 10" in out.next_step and "CLASSIFICATION" not in out.next_step and "not checked" in out.note


async def test_list_mode_reads_once_and_splits_only_when_a_read_is_cut(db, audit, rfc, settings_store, fake_rfc, tmp_path):
    world(fake_rfc)
    fake_rfc.tables["CVERS"] += [{"COMPONENT": f"ADD{i:02}", "RELEASE": "100"} for i in range(40)]
    out = await run(db, audit, rfc, settings_store, tmp_path, [])
    steps = await db.fetchall("SELECT json_extract(input,'$.table') AS t FROM tool_steps WHERE kind='task' ORDER BY seq")
    assert [s["t"] for s in steps] == ["CVERS", "PAT03", "PAT08", "PAT03"] and len(out.components) == 42       # the last: why 40 have none
    slim = out.model_dump(mode="json")["components"][0]
    assert set(slim) == {"component", "category", "release", "current_patch", "reason"}          # nothing empty goes to the model


async def test_a_cut_patch_read_is_split(db, audit, rfc, settings_store, fake_rfc, tmp_path):
    world(fake_rfc)
    ctx = await make_ctx(db, audit, rfc, settings_store, tmp_path, Clock())
    seen = []

    async def task(cls, data):
        seen.append((data.table, data.where.count("COMPONENT = ")))
        cut = data.table == "PAT03" and data.where.count("COMPONENT = ") > 1
        return cls.Output(rows=[], truncated=cut)
    ctx.task = task
    patches, _ = await _patches(ctx, ["A", "B", "C"], {"A": "1", "B": "1", "C": "1"})
    assert set(patches) == {"A", "B", "C"} and [n for t, n in seen] == [3, 1, 2, 1, 1]


async def test_hash_names_and_objects_delivered_by_sap_are_not_custom(db, audit, rfc, settings_store, fake_rfc, tmp_path):
    world(fake_rfc)
    fake_rfc.tables["TADIR"] = [tadir("LRCC", "yJyx2FZCoqDxB7tQXl7B9e+l03s=", "GBX01HR5"), tadir("ADVC", "YHYGUSOCJEGY6KOW3GTHKRL7Q4", "GBX01HR5"),
                                tadir("CCAC", "YPGO5QS3PAJTJ5SDRWXODRXB2Y", "GBX01HR5"), tadir("CLAS", "ZCL_DELIVERED", "GBX01HR5", "SAP"),
                                tadir("SICF", "zmine", "GBX01HR5")]
    g = (await run(db, audit, rfc, settings_store, tmp_path, ["GBX01HR5"])).components[0]
    assert (g.objects_total, g.custom_objects, g.custom_sample) == (5, 1, ["SICF:zmine"])


async def test_a_cut_object_read_is_split_until_one_package_alone_is_cut(db, audit, rfc, settings_store, fake_rfc, tmp_path):
    ctx = await make_ctx(db, audit, rfc, settings_store, tmp_path, Clock())
    seen = []

    async def task(cls, data):
        n = data.where.count("DEVCLASS = ")
        seen.append(n)
        return cls.Output(rows=[], truncated="LIKE" not in data.where and (n > 1 or "'C'" in data.where))
    ctx.task = task
    assert await SapAddonUninstallGuide()._objects(ctx, ["A", "B", "C"]) == ([], [], True, True) and seen == [3, 1, 2, 1, 1, 1]     # the last: custom candidates of C
    assert await SapAddonUninstallGuide()._objects(ctx, ["A", "B"]) == ([], [], False, True)


def test_a_cut_object_list_is_never_low_risk():
    level, factors = risk(0, objects=5000, partial=True)
    assert level == "UNKNOWN" and "objects that were read" in factors[0]
    assert risk(3, objects=5000, partial=True)[0] == "UNKNOWN" and risk(60, objects=5000, partial=True)[0] == "HIGH"


async def test_custom_objects_of_a_package_too_big_to_list_are_still_all_found(db, audit, rfc, settings_store, fake_rfc, tmp_path):
    world(fake_rfc)
    await settings_store.set("sap.rowcount_cap", 20, "t")
    fake_rfc.tables["TADIR"] = ([tadir("TABL", f"STD{i}", "GBX01HR5", "SAP") for i in range(30)]
                                + [tadir("CLAS", "ZCL_LAST", "GBX01HR5"), tadir("SICF", "ymine", "GBX01HR5")])
    g = (await run(db, audit, rfc, settings_store, tmp_path, ["GBX01HR5"])).components[0]
    assert (g.objects_total, g.objects_truncated, g.custom_objects, g.risk) == (20, True, 2, "LOW")
    assert any("Custom objects were read separately and are complete" in f for f in g.risk_factors)


async def test_a_category_is_saved_and_rates_the_component_the_same_next_time(db, audit, rfc, settings_store, fake_rfc, tmp_path):
    world(fake_rfc)

    async def once(*cl):
        await db.execute("DELETE FROM tool_steps")                      # a new call, not a replay
        ctx = await make_ctx(db, audit, rfc, settings_store, tmp_path, Clock())
        return await SapAddonUninstallGuide().run(ctx, AddonInput(system_name="TS3", components=["GBX01HR5", "PERSONAS"], classifications=list(cl)))
    await once(Classification(component="GBX01HR5", category="sap_core"), Classification(component="PERSONAS", category="unknown"))
    assert list(await settings_store.get("addon.categories")) == ["GBX01HR5"]          # "unknown" is not kept
    out = await once(Classification(component="GBX01HR5", category="sap_optional"))
    g = next(c for c in out.components if c.component == "GBX01HR5")
    assert (g.classification.category, g.risk) == ("sap_core", "HIGH") and "Saved categories were used for GBX01HR5" in out.note
    assert "CLASSIFICATION NEEDED for: PERSONAS." in out.next_step
    await settings_store.set("addon.categories", {"GBX01HR5": {"category": "nonsense"}, "PERSONAS": "x"}, "admin")      # a bad edit is ignored
    assert "CLASSIFICATION NEEDED for: GBX01HR5, PERSONAS." in (await once()).next_step


async def test_a_component_without_a_current_patch_says_what_pat03_holds(db, audit, rfc, settings_store, fake_rfc, tmp_path):
    world(fake_rfc)
    fake_rfc.tables["CVERS"] += [{"COMPONENT": c, "RELEASE": "101"} for c in ("NONE", "OTHER")]
    fake_rfc.tables["PAT03"].append({"COMPONENT": "OTHER", "COMP_REL": "101", "PATCH": "X", "TO_REL": "101", "STATUS": "N", "PATCH_TYPE": "COP"})
    out = await run(db, audit, rfc, settings_store, tmp_path, [])
    by = {c.component: c.reason for c in out.components}
    assert "no entry at all" in by["NONE"] and "release 101 type COP status N x1" in by["OTHER"]
