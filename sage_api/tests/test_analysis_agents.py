import pytest

from sage.workflows.registry import discover
from tests.conftest import login_admin
from tests.test_agent import QuickWf, Script
from tests.test_email import StatusWf

AGENT = {"name": "Reviewer", "provider": "anthropic", "model": "claude-opus-5-5", "instructions": "List risks.", "max_tokens": 2000}


@pytest.fixture
def app_kwargs():
    return {"workflows": {"quick_wf": QuickWf, "status_wf": StatusWf}, "providers": {"anthropic": Script([])}}


async def make(client, **kw):
    r = await client.post("/api/agents", json={**AGENT, **kw})
    assert r.status_code == 200, r.text
    return r.json()


async def test_agents_are_validated_listed_and_disabled_not_deleted(client, app):
    await login_admin(client)
    a = await make(client)
    assert a["disabled"] is False and a["model_listed"] is True and a["workflows"] == []
    for bad in ({"name": ""}, {"name": "reviewer"}, {"provider": "nope"}, {"model": "nope", "name": "b"}, {"max_tokens": 10, "name": "c"},
                {"instructions": "x" * 8001, "name": "d"}):
        assert (await client.post("/api/agents", json={**AGENT, **bad})).status_code in (400, 422), bad
    edited = (await client.put(f"/api/agents/{a['id']}", json={**AGENT, "instructions": "Be short."})).json()
    assert edited["instructions"] == "Be short."
    assert (await client.post(f"/api/agents/{a['id']}/state", json={"disabled": True})).json()["disabled"] is True
    assert (await client.delete(f"/api/agents/{a['id']}")).status_code in (404, 405)
    events = [r["event"] for r in await app.state.services.db.fetchall("SELECT event FROM audit_log")]
    assert events.count("agent.save") == 2 and "agent.state" in events


async def test_assignment_per_workflow_and_profile_selection(client, app):
    await login_admin(client)
    a = await make(client)
    info = (await client.get("/api/workflows/quick_wf/agent")).json()
    assert info["agent_id"] is None and info["schedulable"] is False and info["tier"] == "standard"
    r = await client.put("/api/workflows/quick_wf/agent", json={"agent_id": a["id"], "on_runs": True, "on_schedules": True})
    assert r.status_code == 200 and r.json()["on_schedules"] is False            # quick_wf cannot be scheduled
    profiles = app.state.services.profiles
    assert (await profiles.profile_for("quick_wf", False))["name"] == "Reviewer"
    assert await profiles.profile_for("quick_wf", True) is None
    assert (await client.get("/api/agents")).json()[0]["workflows"] == ["quick_wf"]
    await client.post(f"/api/agents/{a['id']}/state", json={"disabled": True})
    assert await profiles.profile_for("quick_wf", False) is None
    assert (await client.put("/api/workflows/quick_wf/agent", json={"agent_id": 99, "on_runs": True})).status_code == 400
    assert (await client.put("/api/workflows/nope/agent", json={"agent_id": None})).status_code == 404
    cleared = (await client.put("/api/workflows/quick_wf/agent", json={"agent_id": None, "on_runs": True})).json()
    assert cleared == {**cleared, "agent_id": None, "on_runs": False}


async def test_agent_routes_are_for_admins_only(client):
    await login_admin(client)
    await client.post("/api/users", json={"username": "bob", "password": "bob-pass-12345", "role": "user"})
    await client.post("/api/auth/logout")
    assert (await client.post("/api/auth/login", json={"username": "bob", "password": "bob-pass-12345"})).status_code == 200
    assert (await client.post("/api/auth/change-password", json={"old": "bob-pass-12345", "new": "bob-pass-54321"})).status_code == 200
    for method, url in (("GET", "/api/agents"), ("GET", "/api/agents/models"), ("POST", "/api/agents"), ("GET", "/api/workflows/quick_wf/agent")):
        assert (await client.request(method, url, json=AGENT if method == "POST" else None)).status_code == 403, url


def test_every_installed_workflow_says_what_its_analysis_needs():
    for name, cls in discover().items():
        assert cls.analysis_advice.strip(), name
        assert cls.analysis_tier in ("light", "standard", "deep"), name
