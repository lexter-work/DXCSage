import pytest

from sage.abap_docs import CATALOG, _load, object_doc
from sage.workflows.sap_obsolete_tcodes import SapObsoleteTcodes
from sage.workflows.sap_role_auth_change import SapRoleAuthChange
from sage.workflows.sap_user_role_change import SapUserRoleChange
from sage.workflows.sap_readiness_check import SapReadinessCheck
from tests.test_health_setup import mk_system


@pytest.fixture
def app_kwargs():
    return {"workflows": {"sap_readiness_check": SapReadinessCheck}}


def test_every_object_of_the_workflow_is_documented_and_every_part_file_exists():
    assert {o for wf in (SapReadinessCheck, SapObsoleteTcodes, SapRoleAuthChange, SapUserRoleChange) for o, _ in wf.abap_objects()} <= set(CATALOG)
    for doc in CATALOG.values():
        assert doc["flow"] and doc["create"]
        for part in doc["parts"]:
            assert _load(part["file"]).strip()


async def test_docs_show_the_system_name_and_need_admin(client):
    await mk_system(client)
    r = await client.put("/api/systems/1/abap-names", json={"object_id": "ZFM_RC_START_ANALYSIS", "name": "YFM_START"})
    assert r.status_code == 200
    lst = (await client.get("/api/abap-objects?system_id=1")).json()
    row = next(o for o in lst if o["object_id"] == "ZFM_RC_START_ANALYSIS")
    assert row["name"] == "YFM_START" and row["used_by"] == ["sap_readiness_check"] and lst[0]["kind"] == "function_group"
    d = (await client.get("/api/abap-objects/ZFM_RC_START_ANALYSIS?system_id=1")).json()
    assert "YFM_START" in d["create"][1]["text"] and d["parts"][0]["code"].strip()
    assert (await client.get("/api/abap-objects/NOPE")).status_code == 404
    client.cookies.clear()
    assert (await client.get("/api/abap-objects")).status_code in (401, 403)


def test_se37_properties_follow_the_tabs_of_se37():
    for oid, entry in CATALOG.items():
        se37 = object_doc(oid, {})["se37"]
        attributes = {a["label"]: a["value"] for a in se37["attributes"]}
        assert attributes["Function group"] == "ZFG_DXCSAGE"
        if entry["kind"] == "function_group":
            assert "import" not in se37
            continue
        assert attributes["Processing type"] == "Remote-Enabled Module"
        rows = [r for tab in ("import", "export", "changing", "tables", "exceptions") for r in se37[tab]]
        assert all(0 < len(r["short_text"]) <= 60 for r in rows)
        assert all(r["pass_value"] for tab in ("import", "export", "changing") for r in se37[tab])
        assert all(r["optional"] for r in se37["import"] if r["default"])


def test_se37_puts_each_parameter_on_its_tab():
    change = object_doc("ZFM_RR_ROLE_AUTH_CHANGE", {})["se37"]
    assert [r["name"] for r in change["import"]] == ["ACTIVITY_GROUP"] and change["export"] == []
    assert [(r["name"], r["typing"]) for r in change["tables"]][0] == ("AUTHORIZATION_VALUES", "LIKE")
    fetch = object_doc("ZFM_RR_TC_OBS_FETCH", {})["se37"]
    assert [r["name"] for r in fetch["export"]] == ["SPOOLNUM"]
    assert [(r["name"], r["typing"], r["type"]) for r in fetch["tables"]] == [("LISTLINES", "TYPE", "SOLI_TAB")]
    archive = object_doc("ZFM_RC_FETCH_ANALYSIS", {})["se37"]
    assert "ARCHIVE_BUILD_NOT_IMPLEMENTED" in [r["name"] for r in archive["exceptions"]]
    renamed = object_doc("ZFM_RR_TC_OBS_START", {}, {"ZFG_DXCSAGE": "YFG_SAGE"})["se37"]
    assert renamed["attributes"][1]["value"] == "YFG_SAGE"


def test_every_object_has_sap_gui_short_texts():
    for oid in CATALOG:
        rows = object_doc(oid, {})["sap_gui"]
        assert rows[-1]["name"] == oid or oid == rows[0]["name"]
        assert all(0 < len(r["short_text"]) <= 60 for r in rows)
        assert len(rows[0]["short_text"]) <= 40  # function group
    renamed = object_doc("ZFM_RR_TCODE_REMOVE", {}, {"ZFG_DXCSAGE": "YFG_SAGE"})["sap_gui"]
    assert [r["name"] for r in renamed] == ["YFG_SAGE", "LYFG_SAGERRC", "ZFM_RR_TCODE_REMOVE"]
