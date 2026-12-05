import io
import json

from openpyxl import load_workbook

from sage.providers.base import Done, TextDelta, ToolUse
from sage.reports import build, view
from tests.test_agent import run_to_end, setup_world
from tests.test_agent import app_kwargs, clock, script  # noqa: F401 - fixtures

META = {"workflow": "sap_addon_uninstall_guide", "call_id": 1, "run_id": 1, "status": "ok"}
LIST = {"system": "TS3", "note": "n", "next_step": "Tell the user", "listed_only": True,
        "components": [{"component": "GBX", "category": "uninstallable", "release": "100", "current_patch": "P1", "reason": "ok"},
                       {"component": "S4HCMCAE", "category": "no_patch", "release": "100", "reason": "none"}]}


def test_view_has_the_report_tables_without_empty_columns_or_model_instructions():
    v = view("sap_addon_uninstall_guide", META, {}, json.dumps(LIST))
    t = v["tables"][0]
    assert t["name"] == "Components" and t["headers"] == ["Component", "Result", "Release", "Current patch", "Why"]
    assert t["rows"][0] == ["GBX", "UNINSTALLABLE", "100", "P1", "ok"] and t["rows"][1][1] == "NO CURRENT PATCH FOUND"
    assert t["tones"]["1"] == ["good", "warn"]
    assert [x["name"] for x in v["tables"]] == ["Components"]                       # empty tables are left out
    assert {f["label"]: f["value"] for f in v["facts"]}["No current patch found"] == 1
    assert "Tell the user" not in json.dumps(v)


def test_view_is_empty_without_a_layout_or_for_a_failed_call():
    assert view("nope", META, {}, "{}")["tables"] == []
    assert view("sap_addon_uninstall_guide", {**META, "status": "error"}, {}, "boom")["tables"] == []


async def test_a_chat_downloads_as_markdown_with_its_tables(client, app, script, fake_rfc):
    await setup_world(client, app, fake_rfc)
    cid = (await client.post("/api/chats", json={})).json()["id"]
    script.turns = [[ToolUse("c1", "sap_sum_status", {"system_name": "TS3"}), Done(1, 1)], [TextDelta("All | good"), Done(1, 1)]]
    await run_to_end(client, app, cid, "status of TS3?")
    r = await client.get(f"/api/chats/{cid}/export.md")
    assert r.status_code == 200 and r.headers["content-disposition"] == f'attachment; filename="sage-chat-{cid}.md"'
    text = r.text
    assert "## You\n\nstatus of TS3?" in text and "## Sage\n\nAll | good" in text and "### Workflow `sap_sum_status`" in text
    call = await app.state.services.db.fetchone("SELECT id,status FROM tool_calls")
    got = (await client.get(f"/api/tool-calls/{call['id']}/view")).json()
    assert "tables" in got and (await client.get("/api/chats/999/export.md")).status_code == 404


def test_chat_shows_one_row_of_types_per_component_and_says_how_much_of_the_custom_list_is_missing():
    full = {"system": "TS3", "note": "n", "components": [{"component": "GBX", "category": "uninstallable", "reason": "ok", "objects_total": 5,
                                                         "objects_by_type": {"CLAS": 2, "TABL": 3}, "custom_objects": 33, "custom_sample": ["TABL:ZT1"]}]}
    t = {x["name"]: x for x in view("sap_addon_uninstall_guide", META, {}, json.dumps(full))["tables"]}
    assert t["Objects by type"]["headers"] == ["Component", "Objects by type"] and t["Objects by type"]["rows"] == [["GBX", "TABL 3, CLAS 2"]]
    assert t["Custom objects"]["rows"][1] == ["GBX", "... 32 more not listed (1 of 33 shown)"]
    book = load_workbook(io.BytesIO(build("sap_addon_uninstall_guide", META, {}, json.dumps(full))))
    assert [c.value for c in book["Objects by type"][2]] == ["GBX", "CLAS", 2]                 # the file keeps one row per type
