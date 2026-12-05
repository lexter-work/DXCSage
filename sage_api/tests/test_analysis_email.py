import pytest

from tests.test_analysis import FINDINGS, REPLY, USE, CountWf, Recorder, assign
from tests.test_agent import Clock, run_to_end, setup_world
from tests.test_email import SENT, configure, sender
from sage.providers.base import Done, TextDelta


@pytest.fixture(autouse=True)
def clear():
    SENT.clear()


@pytest.fixture
def script():
    return Recorder()


@pytest.fixture
def app_kwargs(script):
    return {"workflows": {"count_wf": CountWf}, "providers": {"anthropic": script}, "clock": Clock(), "mail_sender": sender}


async def two_groups(client, mode="instant"):
    ids = []
    for name, members in (("In", ["in@x.org", "both@x.org"]), ("Out", ["out@x.org", "both@x.org"])):
        ids.append((await client.post("/api/email/groups", json={"name": name, "members": [{"email": m} for m in members]})).json()["id"])
    r = await client.put("/api/workflows/count_wf/notifications", json={"rules": [
        {"group_id": ids[0], "events": ["started", "completed"], "mode": mode, "include_analysis": True},
        {"group_id": ids[1], "events": ["completed"]}]})
    assert r.status_code == 200, r.text
    return r.json()["rules"]


async def test_only_opted_in_recipients_get_findings(client, app, script, fake_rfc):
    cid = await setup_world(client, app, fake_rfc, workflows=("count_wf",))
    await configure(app)
    await assign(client)
    await two_groups(client)
    script.turns = [USE, [TextDelta("F" * 5000), Done(1, 1)], REPLY]
    await run_to_end(client, app, cid)
    await app.state.services.email.idle()
    started = [(m, to) for m, to in SENT if m["Subject"].endswith("Started")]
    assert len(started) == 1 and "FFF" not in started[0][0].get_content()
    done = {tuple(to): m.get_content() for m, to in SENT if m["Subject"].endswith("Completed")}
    assert set(done) == {("both@x.org", "in@x.org"), ("out@x.org",)}
    full = done[("both@x.org", "in@x.org")]
    assert "AI-generated" in full and "F" * 100 in full and full.count("F") < 4100 and "Open DXC Sage for the full analysis." in full
    assert "states the state only" not in full
    assert "FFF" not in done[("out@x.org",)] and "states the state only" in done[("out@x.org",)]
    log = (await client.get("/api/email/log")).json()
    assert [r["recipients"] for r in log if r["event"] == "completed"] == [3]


async def test_digest_rules_cannot_opt_in_and_failed_analysis_sends_state_only(client, app, script, fake_rfc):
    cid = await setup_world(client, app, fake_rfc, workflows=("count_wf",))
    await configure(app)
    await assign(client)
    rules = await two_groups(client, mode="daily")
    assert rules[0]["include_analysis"] is False
    await client.put("/api/workflows/count_wf/notifications", json={"rules": [{"group_id": rules[0]["group_id"], "events": ["completed"], "include_analysis": True}]})
    script.turns = [USE, RuntimeError("boom-detail"), REPLY]
    await run_to_end(client, app, cid)
    await app.state.services.email.idle()
    assert len(SENT) == 1 and "boom-detail" not in SENT[0][0].get_content() and "states the state only" in SENT[0][0].get_content()
