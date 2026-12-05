import pytest

from sage.models import latest, resolve
from sage.providers.base import Done, TextDelta
from tests.conftest import login_admin
from tests.test_agent import Clock, QuickWf, run_to_end, setup_world
from tests.test_analysis import Recorder

LISTED = {
    "anthropic": ["claude-3-5-sonnet-20241022", "claude-sonnet-4-20250514", "claude-sonnet-4-5-20250929", "claude-sonnet-5-20260101",
                  "claude-sonnet-5-5-20260901", "claude-sonnet-5-5", "claude-opus-5-5-20260801", "claude-opus-4-1", "claude-haiku-4-5-20251001", "claude-haiku-5-5", "claude-fable-5-2"],
    "openai": ["gpt-5", "gpt-6-sol", "gpt-6.1-sol", "gpt-6.2-sol", "gpt-6.2-sol-pro", "gpt-6.1-terra", "gpt-6-terra", "gpt-6-luna", "gpt-6.1-luna", "gpt-6.3-astra", "gpt-7-mini"],
}


def test_only_the_newest_of_each_allowed_family_is_offered():
    assert latest(LISTED) == {"sonnet": "claude-sonnet-5-5", "opus": "claude-opus-5-5-20260801", "haiku": "claude-haiku-5-5",
                              "terra": "gpt-6.1-terra", "sol": "gpt-6.2-sol", "luna": "gpt-6.1-luna"}
    assert latest({"anthropic": ["claude-fable-5-2"], "openai": ["gpt-5"]}) == {}


def test_an_older_or_excluded_model_resolves_to_the_allowed_one():
    assert resolve(LISTED, "claude-sonnet-4-5-20250929") == "claude-sonnet-5-5"
    assert resolve(LISTED, "claude-haiku-4-5-20251001") == "claude-haiku-5-5"
    assert resolve(LISTED, "claude-fable-5-2") is None
    assert resolve(LISTED, "gpt-6-sol") == "gpt-6.2-sol"
    assert resolve(LISTED, "gpt-5") is None


@pytest.fixture
def script():
    return Recorder()


@pytest.fixture
def app_kwargs(script):
    return {"workflows": {"quick_wf": QuickWf}, "providers": {"anthropic": script}, "clock": Clock()}


async def test_the_admin_setting_decides_the_chat_model(client, app, script, fake_rfc):
    cid = await setup_world(client, app, fake_rfc)
    svc = app.state.services
    assert (await client.get("/api/chat-model")).json() == {"slot": "sonnet", "provider": "anthropic", "model": "claude-sonnet-5-5", "ready": True}
    assert (await client.put("/api/settings", json={"key": "chat.model", "value": "astra"})).status_code == 400
    assert (await client.put("/api/settings", json={"key": "chat.model", "value": "opus"})).status_code == 200
    await client.patch(f"/api/chats/{cid}", json={"model": "claude-haiku-5-5"})                    # a user cannot choose
    script.turns = [[TextDelta("hi"), Done(1, 1)]]
    run_id = await run_to_end(client, app, cid)                                                  # an existing chat follows the setting
    assert script.requests[0]["model"] == "claude-opus-5-5"
    assert (await svc.db.fetchone("SELECT model FROM runs WHERE id=?", (run_id,)))["model"] == "claude-opus-5-5"
    made = (await client.post("/api/chats", json={"title": "n", "provider": "openai", "model": "gpt-5"})).json()["id"]
    assert (await svc.db.fetchone("SELECT provider,model FROM chats WHERE id=?", (made,))) == {"provider": "anthropic", "model": "claude-opus-5-5"}


async def test_a_chat_model_that_is_not_available_stops_new_chats_and_messages(client, app, script, fake_rfc):
    cid = await setup_world(client, app, fake_rfc)
    await client.put("/api/settings", json={"key": "chat.model", "value": "sol"})                  # no GPT model synced
    info = (await client.get("/api/chat-model")).json()
    assert info["model"] is None and info["ready"] is False
    assert (await client.post("/api/chats", json={"title": "n"})).status_code == 400
    r = await client.post(f"/api/chats/{cid}/runs", json={"text": "go"})
    assert r.status_code == 409 and "chat model" in r.json()["detail"]
    assert script.requests == []


async def test_agents_offer_only_allowed_models_and_old_ones_move_forward(client, app):
    await login_admin(client)
    assert (await client.get("/api/agents/models")).json() == {"anthropic": ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"]}
    body = {"name": "A", "provider": "anthropic", "model": "claude-sonnet-4-5"}
    assert (await client.post("/api/agents", json=body)).status_code == 400
    a = (await client.post("/api/agents", json={**body, "model": "claude-sonnet-5-5"})).json()
    svc = app.state.services
    await svc.db.execute("UPDATE agents SET model='claude-sonnet-4-5' WHERE id=?", (a["id"],))     # saved before the rule
    await client.put("/api/workflows/quick_wf/agent", json={"agent_id": a["id"], "on_runs": True})
    assert (await svc.profiles.profile_for("quick_wf", False))["model"] == "claude-sonnet-5-5"
    await svc.settings.set("providers.models", {"anthropic": ["claude-sonnet-5-5", "claude-sonnet-6"]}, "t")
    assert (await svc.profiles.profile_for("quick_wf", False))["model"] == "claude-sonnet-6"
    assert (await client.get("/api/agents")).json()[0]["model"] == "claude-sonnet-6"
