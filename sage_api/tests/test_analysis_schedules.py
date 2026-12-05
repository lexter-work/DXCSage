import json

import pytest

from sage.providers.base import Done, TextDelta
from tests.test_analysis import Recorder
from tests.test_schedules import QuickRead, body, clock, sender, tick, world  # noqa: F401 - clock is a fixture


@pytest.fixture
def script():
    return Recorder()


@pytest.fixture
def app_kwargs(clock, script):
    return {"workflows": {"quick_read": QuickRead}, "providers": {"anthropic": script}, "clock": clock, "mail_sender": sender}


async def records(app):
    return [json.loads(r["analysis"]) for r in await app.state.services.db.fetchall("SELECT analysis FROM tool_calls ORDER BY id") if r["analysis"]]


async def test_unchanged_result_is_analyzed_once_and_a_change_again(client, app, clock, script, monkeypatch):
    await world(client, app)
    await app.state.services.settings.set("providers.anthropic_api_key", "k", "t")
    agent = {"name": "Watch", "provider": "anthropic", "model": "claude-sonnet-5-5", "instructions": "State."}
    a = (await client.post("/api/agents", json=agent)).json()
    await client.put("/api/workflows/quick_read/agent", json={"agent_id": a["id"], "on_schedules": True})
    await client.post("/api/schedules", json=body())
    script.turns = [[TextDelta("first"), Done(9, 1)]]
    await tick(app, clock, 11)
    await tick(app, clock, 11)
    r = await records(app)
    assert [x["status"] for x in r] == ["done", "unchanged"] and r[1]["text"] == "first" and r[1]["since"] == r[0]["at"]
    assert len(script.requests) == 1
    usage = await app.state.services.db.fetchall("SELECT requests,tokens_in FROM usage_counters")
    assert usage == [{"requests": 1, "tokens_in": 9}]

    await client.put(f"/api/agents/{a['id']}", json={**agent, "instructions": "Other."})       # changed agent: analyze again
    script.turns = [[TextDelta("second"), Done(5, 1)]]
    await tick(app, clock, 11)
    assert (await records(app))[-1]["text"] == "second"

    async def changed(self, ctx, data):
        return QuickRead.Output(answer="changed")

    monkeypatch.setattr(QuickRead, "run", changed)
    script.turns = [[TextDelta("third"), Done(5, 1)]]
    await tick(app, clock, 11)
    assert (await records(app))[-1]["text"] == "third"
