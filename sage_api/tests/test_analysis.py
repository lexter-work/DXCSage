import asyncio
import json

import pytest

from sage.providers.base import Done, TextDelta, ToolUse
from sage.tasks import agent_analyze
from sage.workflows.base import SystemInput, Workflow
from tests.conftest import login_admin
from tests.test_agent import Clock, Out, QuickWf, Script, run_to_end, setup_world
from tests.test_email import FailWf

RAN = {"n": 0}


class CountWf(Workflow):
    name, description, Input, Output = "count_wf", "counts", SystemInput, Out
    analysis_advice = "Say what failed."

    async def run(self, ctx, data):
        RAN["n"] += 1
        return Out(answer="quick-ok")


class Recorder(Script):
    def __init__(self):
        super().__init__([])
        self.requests = []

    async def stream(self, **kw):
        self.requests.append(kw)
        turn = self.turns.pop(0)
        if isinstance(turn, Exception):
            raise turn
        for ev in turn:
            yield ev


@pytest.fixture
def script():
    return Recorder()


@pytest.fixture
def app_kwargs(script):
    return {"workflows": {"count_wf": CountWf, "fail_wf": FailWf, "quick_wf": QuickWf}, "providers": {"anthropic": script}, "clock": Clock()}


USE = [ToolUse("c1", "count_wf", {"system_name": "TS3"}), Done(1, 1)]
FINDINGS = [TextDelta("All good."), Done(40, 7)]
REPLY = [TextDelta("Summary."), Done(2, 2)]


async def assign(client, workflow="count_wf", **kw):
    a = (await client.post("/api/agents", json={"name": "Reviewer", "provider": "anthropic", "model": "claude-opus-5-5", "instructions": "List risks."})).json()
    r = await client.put(f"/api/workflows/{workflow}/agent", json={"agent_id": a["id"], "on_runs": True, **kw})
    assert r.status_code == 200, r.text
    return a


async def call_row(app):
    row = await app.state.services.db.fetchone("SELECT * FROM tool_calls ORDER BY id DESC LIMIT 1")
    row["analysis"] = json.loads(row["analysis"]) if row["analysis"] else None
    return row


async def test_findings_are_stored_and_given_to_the_chat_model(client, app, script, fake_rfc):
    cid = await setup_world(client, app, fake_rfc, workflows=("count_wf",))
    await assign(client)
    script.turns = [USE, FINDINGS, REPLY]
    run_id = await run_to_end(client, app, cid)
    call = await call_row(app)
    assert call["status"] == "ok" and json.loads(call["output"]) == {"answer": "quick-ok"}
    a = call["analysis"]
    assert (a["status"], a["text"], a["agent"], a["model"]) == ("done", "All good.", "Reviewer", "claude-opus-5-5")
    assert script.requests[1]["tools"] == [] and script.requests[1]["model"] == "claude-opus-5-5"
    tool_result = script.requests[2]["messages"][-1]["content"][0]["content"]
    assert "quick-ok" in tool_result and "All good." in tool_result and "AI-generated" in tool_result
    run = await app.state.services.db.fetchone("SELECT * FROM runs WHERE id=?", (run_id,))
    assert (run["status"], run["tokens_in"], run["tokens_out"]) == ("done", 43, 10)
    step = await app.state.services.db.fetchone("SELECT name,status FROM tool_steps WHERE tool_call_id=?", (call["id"],))
    assert (step["name"], step["status"]) == ("agent_analyze", "ok")


@pytest.mark.parametrize("setup", ["none", "off", "disabled"])
async def test_without_an_active_assignment_no_extra_model_call(client, app, script, fake_rfc, setup):
    cid = await setup_world(client, app, fake_rfc, workflows=("count_wf",))
    if setup != "none":
        a = await assign(client, on_runs=setup != "off")
        if setup == "disabled":
            await client.post(f"/api/agents/{a['id']}/state", json={"disabled": True})
    script.turns = [USE, REPLY]
    await run_to_end(client, app, cid)
    call = await call_row(app)
    assert call["analysis"] is None and call["status"] == "ok" and len(script.requests) == 2


async def test_model_failure_keeps_the_workflow_ok(client, app, script, fake_rfc):
    cid = await setup_world(client, app, fake_rfc, workflows=("count_wf",))
    await assign(client)
    script.turns = [USE, RuntimeError("overloaded"), REPLY]
    await run_to_end(client, app, cid)
    call = await call_row(app)
    assert call["status"] == "ok" and call["analysis"]["status"] == "failed" and "overloaded" in call["analysis"]["error"]
    assert "overloaded" not in script.requests[2]["messages"][-1]["content"][0]["content"]


async def test_failed_workflow_is_not_analyzed(client, app, script, fake_rfc):
    cid = await setup_world(client, app, fake_rfc, workflows=("fail_wf",))
    await assign(client, "fail_wf")
    script.turns = [[ToolUse("c1", "fail_wf", {"system_name": "TS3"}), Done(1, 1)], REPLY]
    await run_to_end(client, app, cid)
    assert (await call_row(app))["analysis"] is None and len(script.requests) == 2


@pytest.mark.parametrize("durable", [False, True])
async def test_restart_during_analysis_keeps_ok_and_repeats_nothing(client, app, script, fake_rfc, monkeypatch, durable):
    RAN["n"] = 0
    monkeypatch.setattr(CountWf, "durable", durable)
    cid = await setup_world(client, app, fake_rfc, workflows=("count_wf", "quick_wf"))
    svc = app.state.services
    notices = []
    monkeypatch.setattr(svc.email, "notify", lambda **event: notices.append(event))
    now = "2026-06-01T00:00:00+00:00"
    run_id = await svc.db.execute("INSERT INTO runs(chat_id,user_id,provider,model,status,started_at) VALUES(?,1,'anthropic','claude-sonnet-5-5','running',?)", (cid, now))
    uses = [{"type": "tool_use", "id": "c1", "name": "count_wf", "input": {"system_name": "TS3"}},
            {"type": "tool_use", "id": "c2", "name": "quick_wf", "input": {"system_name": "TS3"}}]
    await svc.db.execute("INSERT INTO messages(chat_id,run_id,role,content,created_at) VALUES(?,?,'assistant',?,?)", (cid, run_id, json.dumps(uses), now))
    await svc.db.execute("INSERT INTO tool_calls(run_id,provider_call_id,workflow,input,output,status,started_at,analysis) VALUES(?,'c1','count_wf',?,?,'running',?,?)",
                         (run_id, '{"system_name":"TS3"}', '{"answer":"quick-ok"}', now, json.dumps({"status": "running", "agent": "Reviewer"})))
    await svc.agent.recover_on_startup()
    call = await call_row(app)
    assert call["status"] == "ok" and call["analysis"]["status"] == "interrupted"
    assert (await svc.db.fetchone("SELECT status FROM runs WHERE id=?", (run_id,)))["status"] == "done"
    results = json.loads((await svc.db.fetchone("SELECT content FROM messages WHERE run_id=? ORDER BY id DESC LIMIT 1", (run_id,)))["content"])
    assert [(r["tool_use_id"], r["is_error"]) for r in results] == [("c1", False), ("c2", True)]
    assert RAN["n"] == 0 and script.requests == []
    assert [(n["event"], n["tool_call_id"]) for n in notices] == [("completed", call["id"])]


@pytest.mark.parametrize("interrupt", ["timeout", "cancel"])
async def test_idle_analysis_stream_does_not_change_the_workflow(client, app, script, fake_rfc, monkeypatch, interrupt):
    monkeypatch.setattr(CountWf, "slash_command", True)
    cid = await setup_world(client, app, fake_rfc, workflows=("count_wf",))
    await assign(client)
    entered, blocked = asyncio.Event(), asyncio.Event()

    async def stream(**kw):
        entered.set()
        await blocked.wait()
        yield TextDelta("Never reached")

    monkeypatch.setattr(script, "stream", stream)
    if interrupt == "timeout":
        monkeypatch.setattr(agent_analyze, "TIMEOUT", 0.1)
    submission = await client.post(f"/api/chats/{cid}/commands",
                                   json={"workflow": "count_wf", "params": {"system_name": "TS3"}})
    run_id = submission.json()["run_id"]
    svc = app.state.services
    async with asyncio.TaskGroup() as pending:
        pending.create_task(svc.agent.drive(run_id))
        await asyncio.wait_for(entered.wait(), 5)
        if interrupt == "cancel":
            response = await client.post(f"/api/runs/{run_id}/cancel")
            assert response.status_code == 200
    call = await call_row(app)
    assert call["status"] == "ok" and json.loads(call["output"]) == {"answer": "quick-ok"}
    assert call["analysis"]["status"] == ("failed" if interrupt == "timeout" else "interrupted")


async def test_slash_command_is_analyzed(client, app, script, fake_rfc, monkeypatch):
    monkeypatch.setattr(CountWf, "slash_command", True)
    cid = await setup_world(client, app, fake_rfc, workflows=("count_wf",))
    await assign(client)
    script.turns = [FINDINGS]
    run_id = (await client.post(f"/api/chats/{cid}/commands", json={"workflow": "count_wf", "params": {"system_name": "TS3"}})).json()["run_id"]
    await app.state.services.agent.drive(run_id)
    assert (await call_row(app))["analysis"]["status"] == "done"
    run = await app.state.services.db.fetchone("SELECT * FROM runs WHERE id=?", (run_id,))
    assert (run["status"], run["tokens_in"]) == ("done", 40)


async def test_stored_call_replays_findings_without_calling_analysis_again(client, app, script, fake_rfc):
    cid = await setup_world(client, app, fake_rfc, workflows=("count_wf",))
    await assign(client)
    script.turns = [USE, FINDINGS, REPLY]
    run_id = await run_to_end(client, app, cid)
    svc = app.state.services
    run = await svc.db.fetchone("SELECT user_id FROM runs WHERE id=?", (run_id,))
    user = await svc.db.fetchone("SELECT * FROM users WHERE id=?", (run["user_id"],))
    results = await svc.agent._run_tools(run_id, user, [
        {"id": "c1", "name": "count_wf", "input": {"system_name": "TS3"}}
    ])
    assert "All good." in results[0]["content"]
    assert len(script.requests) == 3


async def test_run_info_and_report_carry_the_analysis(client, app, script, fake_rfc):
    from tests.test_report import sheets

    cid = await setup_world(client, app, fake_rfc, workflows=("count_wf",))
    await assign(client)
    script.turns = [USE, FINDINGS, REPLY]
    run_id = await run_to_end(client, app, cid)
    call = (await client.get(f"/api/runs/{run_id}")).json()["tool_calls"][0]
    assert call["analysis"]["text"] == "All good."
    detail = (await client.get(f"/api/runs/{run_id}/detail")).json()
    assert detail["tool_calls"][0]["analysis"] == call["analysis"]
    response = await client.get(f"/api/tool-calls/{call['id']}/report.xlsx")
    assert response.status_code == 200
    _, values = sheets(response.content)
    assert "All good." in [row[1] for row in values["Analysis"]]
