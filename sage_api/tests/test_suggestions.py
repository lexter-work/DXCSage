from sage.suggestions import describe, lookup_kinds, recent_values, sap_lookup
from sage.routes.workflow_routes import _fields
from sage.workflows.registry import discover
from tests.conftest import login_admin


def fields(name, recent=None):
    cls = discover()[name]
    return {f["name"]: f for f in describe(cls, name, _fields(cls), ["Strict"], ["sap_sum_status"], recent or {})}


def test_each_parameter_says_what_it_suggests_and_whether_sap_can_be_asked():
    sod = fields("sap_user_sod_check", {("sap_user_sod_check", "username"): ["JSMITH"]})
    assert sod["username"]["lookup"] == "username"
    assert sod["username"]["options"] == [{"value": "JSMITH", "detail": "Used before", "recent": True}]
    change = fields("sap_user_role_review")
    assert change["changes"]["inner"] == {"username": "username", "role": "role"} and change["changes"]["lookup"] is None
    assert change["changes"]["options"][0]["value"] == '[{"username":"","role":"","action":"assign"}]'
    assert change["policy_name"]["options"] == [{"value": "Strict"}] and change["file_id"]["options"] == []
    assert fields("sap_addon_uninstall_guide")["components"]["lookup"] == "component"
    assert fields("sap_addon_uninstall_guide")["components"]["options"][0]["value"] == '[""]'
    assert fields("sap_auth_requirements")["workflow"]["options"] == [{"value": "sap_sum_status"}]
    record = fields("sap_record_policy_review")                                  # no system: nothing can be looked up
    assert [o["value"] for o in record["kind"]["options"]] == ["user_role", "role_auth"]
    assert not any(f["lookup"] or f["inner"] for f in record.values())
    assert lookup_kinds(discover()["sap_role_auth_review"]) == {"role", "object", "field"}
    assert lookup_kinds(discover()["sap_record_policy_review"]) == set()


async def test_sap_lookups_read_few_rows_by_prefix(app, fake_rfc):
    fake_rfc.tables = {"USR02": [{"BNAME": "JSMITH"}, {"BNAME": "JDOE"}, {"BNAME": "ADMIN"}],
                       "TOBJ": [{"OBJCT": "S_TCODE", "FIEL1": "TCD", "FIEL2": ""}]}
    fake_rfc.lengths = {"USR02": {"BNAME": 12}, "TOBJ": {"OBJCT": 10, **{f"FIEL{n}": 10 for n in range(10)}}}
    rfc = app.state.services.rfc
    await app.state.services.db.execute(
        "INSERT INTO systems(label,sid,ashost,sysnr,client,rfc_user,rfc_password_enc,status,created_at,updated_at) "
        "VALUES('TS3','TS3','h','00','100','U',?, 'active','t','t')", (app.state.services.box.encrypt("pw"),))
    assert await sap_lookup(rfc, 1, "username", "js") == ["JSMITH"]
    assert await sap_lookup(rfc, 1, "field", "", "s_tcode") == ["TCD"]
    reads = len(fake_rfc.calls)
    assert await sap_lookup(rfc, 1, "username", "J") == []                       # too short
    assert await sap_lookup(rfc, 1, "username", "J' OR BNAME <> '") == []        # never reaches a WHERE clause
    assert await sap_lookup(rfc, 1, "field", "", "x' y") == []
    assert len(fake_rfc.calls) == reads


async def test_the_lookup_route_needs_an_enabled_system_and_a_parameter_that_has_one(client, app):
    await login_admin(client)
    body = {"kind": "username", "system_name": "TS3", "prefix": "JS"}
    r = await client.post("/api/commands/sap_user_sod_check/lookup", json=body)
    assert r.status_code == 200 and r.json()["options"] == [] and "not enabled" in r.json()["error"]
    assert (await client.post("/api/commands/sap_sum_status/lookup", json=body)).status_code == 404
    assert (await client.post("/api/commands/nope/lookup", json=body)).status_code == 404
    commands = {c["name"]: c for c in (await client.get("/api/commands")).json()}
    assert commands["sap_user_sod_check"]["systems"] == []


async def test_recent_values_are_only_the_users_own(client, app):
    await login_admin(client)
    db = app.state.services.db
    for user, name in ((1, "MINE"), (2, "THEIRS")):
        if user == 2:
            await db.execute("INSERT INTO users(id,username,password_hash,role,created_at) VALUES(2,'o','x','user','t')")
        chat = await db.execute("INSERT INTO chats(user_id,title,provider,model,created_at) VALUES(?,'t','p','m','t')", (user,))
        run = await db.execute("INSERT INTO runs(chat_id,user_id,provider,model,status,started_at) VALUES(?,?,'command','-','done','t')", (chat, user))
        await db.execute("INSERT INTO tool_calls(run_id,provider_call_id,workflow,input,status,started_at) VALUES(?,'c','w',?,'ok','t')",
                         (run, '{"username": "%s", "file_id": null}' % name))
    assert await recent_values(db, 1) == {("w", "username"): ["MINE"]}
