from sage.providers.base import Done, TextDelta, ToolUse
from tests.test_agent import COUNT, run_to_end, setup_world, status
from tests.test_agent import app_kwargs, clock, script  # noqa: F401 - fixtures


async def queue(client, cid):
    return (await client.get(f"/api/chats/{cid}/queue")).json()


async def waiting_run(client, app, script, fake_rfc):
    """A chat whose run waits for a slow workflow."""
    COUNT["polls"] = 0
    cid = await setup_world(client, app, fake_rfc, workflows=("slow_wf",))
    script.turns = [[ToolUse("c1", "slow_wf", {"system_name": "TS3"}), Done(1, 1)]]
    return cid, await run_to_end(client, app, cid)


async def add(client, cid, text):
    r = await client.post(f"/api/chats/{cid}/queue", json={"text": text})
    assert r.status_code == 200, r.text
    return r.json()["run_id"]


async def latest(app, cid):
    return await app.state.services.db.fetchone("SELECT * FROM runs WHERE chat_id=? ORDER BY id DESC LIMIT 1", (cid,))


async def test_the_next_request_starts_when_a_run_ends_well_oldest_first(client, app, script, fake_rfc):
    cid = await setup_world(client, app, fake_rfc)
    first = (await client.post(f"/api/chats/{cid}/runs", json={"text": "one"})).json()["run_id"]
    assert await add(client, cid, "two") is None and await add(client, cid, "three") is None
    assert [i["text"] for i in (await queue(client, cid))["items"]] == ["two", "three"]
    script.turns = [[TextDelta("ok"), Done(1, 1)]]
    await app.state.services.agent.drive(first)
    second = await latest(app, cid)
    assert second["id"] != first and second["status"] == "running"
    assert [i["text"] for i in (await queue(client, cid))["items"]] == ["three"]


async def test_a_stopped_run_pauses_the_queue_until_resumed_and_history_stays_valid(client, app, script, fake_rfc):
    cid, run_id = await waiting_run(client, app, script, fake_rfc)
    await add(client, cid, "next")
    await client.post(f"/api/runs/{run_id}/cancel")
    state = await queue(client, cid)
    assert state["paused"] == "The last run was stopped." and len(state["items"]) == 1
    assert (await latest(app, cid))["id"] == run_id
    history = await app.state.services.agent._history(cid)
    assert history[-1]["content"][0]["type"] == "tool_result" and history[-1]["content"][0]["tool_use_id"] == "c1"
    resumed = (await client.post(f"/api/chats/{cid}/queue/resume")).json()["run_id"]
    assert resumed and await queue(client, cid) == {"paused": "", "items": []}


async def test_run_now_stops_the_active_run_and_starts_that_request(client, app, script, fake_rfc):
    cid, run_id = await waiting_run(client, app, script, fake_rfc)
    await add(client, cid, "first")
    await add(client, cid, "urgent")
    item = (await queue(client, cid))["items"][1]["id"]
    r = await client.post(f"/api/chats/{cid}/queue/{item}/now", json={})
    assert r.json()["needs_confirm"] is False
    assert (await status(app, run_id))["status"] == "cancelled"
    new = await latest(app, cid)
    message = await app.state.services.db.fetchone("SELECT content FROM messages WHERE run_id=?", (new["id"],))
    assert "urgent" in message["content"]
    state = await queue(client, cid)
    assert state["paused"] == "" and [i["text"] for i in state["items"]] == ["first"]


async def test_run_now_asks_first_when_the_active_run_changes_sap(client, app, script, fake_rfc, monkeypatch):
    cid, run_id = await waiting_run(client, app, script, fake_rfc)
    monkeypatch.setattr(app.state.services.workflows["slow_wf"], "slash_review", "quick_wf")
    await add(client, cid, "urgent")
    item = (await queue(client, cid))["items"][0]["id"]
    assert (await client.post(f"/api/chats/{cid}/queue/{item}/now", json={})).json()["needs_confirm"] is True
    assert (await status(app, run_id))["status"] == "waiting"
    await client.post(f"/api/chats/{cid}/queue/{item}/now", json={"confirmed": True})
    assert (await status(app, run_id))["status"] == "cancelled"


async def test_a_queued_command_that_cannot_start_stays_and_says_why(client, app, script, fake_rfc):
    cid, run_id = await waiting_run(client, app, script, fake_rfc)
    r = await client.post(f"/api/chats/{cid}/queue", json={"workflow": "nope", "params": {}})
    assert r.status_code == 200
    item = (await queue(client, cid))["items"][0]["id"]
    await client.post(f"/api/chats/{cid}/queue/{item}/now", json={})
    state = await queue(client, cid)
    assert len(state["items"]) == 1 and "Unknown or unavailable slash command" in state["paused"]
    assert (await client.delete(f"/api/chats/{cid}/queue/{item}")).status_code == 200
    assert await queue(client, cid) == {"paused": "", "items": []}


async def test_stop_ends_a_streaming_answer_and_keeps_what_was_said(client, app, script, fake_rfc):
    cid = await setup_world(client, app, fake_rfc)
    db = app.state.services.db
    run_id = (await client.post(f"/api/chats/{cid}/runs", json={"text": "go"})).json()["run_id"]

    async def stream(**kw):
        yield TextDelta("half ")
        await db.execute("UPDATE runs SET cancel_requested=1 WHERE id=?", (run_id,))
        import asyncio
        await asyncio.sleep(0.6)
        yield TextDelta("never kept")
        raise AssertionError("the stream was read after Stop")

    script.stream = stream
    await app.state.services.agent.drive(run_id)
    assert (await status(app, run_id))["status"] == "cancelled"
    last = await db.fetchone("SELECT content FROM messages WHERE run_id=? ORDER BY id DESC LIMIT 1", (run_id,))
    assert "half" in last["content"] and "never kept" not in last["content"]
