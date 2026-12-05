from sage.providers.base import Done, TextDelta
from tests.test_agent import run_to_end, setup_world
from tests.test_agent import app_kwargs, clock, script  # noqa: F401 - fixtures


async def new_chat(client):
    return (await client.post("/api/chats", json={})).json()["id"]


async def titles(client):
    return {c["id"]: c["title"] for c in (await client.get("/api/chats")).json()}


async def test_a_chat_is_listed_only_once_it_has_a_message(client, app, script, fake_rfc):
    await setup_world(client, app, fake_rfc)
    cid = await new_chat(client)
    assert cid not in await titles(client)
    await client.post(f"/api/chats/{cid}/runs", json={"text": "check   the SUM status on TS3 " + "please " * 20})
    name = (await titles(client))[cid]
    assert name.startswith("check the SUM status on TS3") and len(name) == 60 and name.endswith("…")


async def test_the_model_names_the_chat_once_and_a_failure_keeps_the_text_name(client, app, script, fake_rfc):
    await setup_world(client, app, fake_rfc)
    agent = app.state.services.agent
    cid = await new_chat(client)
    script.turns = [[TextDelta("hi"), Done(1, 1)], [TextDelta('"SUM status on TS3"\nmore'), Done(5, 4)]]
    first = await run_to_end(client, app, cid, "how is SUM on TS3?")
    await agent.name_chat(first)
    assert (await titles(client))[cid] == "SUM status on TS3"
    script.turns = [[TextDelta("hi"), Done(1, 1)]]
    second = await run_to_end(client, app, cid, "and now?")
    await agent.name_chat(second)                                   # not the first request: the model is not asked
    await agent.name_chat(first)                                    # already named
    assert (await titles(client))[cid] == "SUM status on TS3" and not script.turns

    other = await new_chat(client)
    script.turns = [[TextDelta("hi"), Done(1, 1)]]
    run = await run_to_end(client, app, other, "list roles")
    await agent.name_chat(run)                                      # the script has no turn left: the model call fails
    assert (await titles(client))[other] == "list roles"


async def test_a_command_chat_is_named_without_the_model(client, app, script, fake_rfc):
    await setup_world(client, app, fake_rfc, workflows=("slow_wf",))
    cid = await new_chat(client)
    run = (await client.post(f"/api/chats/{cid}/commands", json={"workflow": "slow_wf", "params": {"system_name": "TS3"}})).json()["run_id"]
    await app.state.services.agent.name_chat(run)
    assert (await titles(client))[cid] == "/slow_wf · TS3" and not script.calls
