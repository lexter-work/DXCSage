from sage.analysis_agents import DEFAULT_AGENTS, RISK_REVIEWER_PREVIOUS
from sage.workflows.registry import discover
from tests.conftest import login_admin


def test_every_installed_workflow_declares_a_default_agent():
    for name, cls in discover().items():
        assert cls.default_agent in DEFAULT_AGENTS, name


async def test_a_new_install_has_the_default_agents_assigned_and_switched_on(client, app):
    await login_admin(client)
    agents = {a["name"]: a for a in (await client.get("/api/agents")).json()}
    assert set(agents) == set(DEFAULT_AGENTS)
    assert sorted(w for a in agents.values() for w in a["workflows"]) == sorted(discover())
    assert agents["Risk Reviewer"]["model"] == "claude-opus-5-5" and agents["Operations Monitor"]["model"] == "claude-haiku-5-5"
    assert all(a["instructions"] and a["model_listed"] for a in agents.values())
    info = (await client.get("/api/workflows/sap_sum_status/agent")).json()
    assert (info["agent_id"], info["on_runs"], info["on_schedules"]) == (agents["Operations Monitor"]["id"], True, True)
    for name, cls in discover().items():                                          # only a workflow that can be scheduled gets that switch
        assert (await app.state.services.profiles.assignment(name))["on_schedules"] is cls.schedulable, name


async def test_a_seeded_assignment_gets_scheduled_analysis_unless_an_admin_saved_it(client, app):
    await login_admin(client)
    svc = app.state.services
    await svc.db.execute("UPDATE workflow_agents SET on_schedules=0")             # seeded while schedules were off by default
    own = await svc.profiles.assignment("sap_user_sod_check")
    await svc.profiles.assign("sap_user_sod_check", own["agent_id"], True, False, "admin")
    await svc.profiles.seed_defaults()
    assert (await svc.profiles.assignment("sap_sum_status"))["on_schedules"] is True
    assert (await svc.profiles.assignment("sap_user_sod_check"))["on_schedules"] is False
    assert (await svc.profiles.assignment("sap_user_role_change"))["on_schedules"] is False       # cannot be scheduled


async def test_seeding_again_never_overrides_what_the_admin_chose(client, app):
    await login_admin(client)
    profiles = app.state.services.profiles
    reviewer = next(a for a in await profiles.items() if a["name"] == "Risk Reviewer")
    await profiles.save(reviewer["id"], {**reviewer, "name": "Our reviewer", "instructions": "Ours."}, "admin")
    await profiles.assign("sap_sum_status", None, False, False, "admin")
    await profiles.assign("sap_user_sod_check", reviewer["id"], False, True, "admin")
    await profiles.seed_defaults()
    assert (await profiles.assignment("sap_sum_status"))["agent_id"] is None
    assert await profiles.assignment("sap_user_sod_check") == {"agent_id": reviewer["id"], "on_runs": False, "on_schedules": True}
    assert len(await profiles.items()) == len(DEFAULT_AGENTS)


async def test_seeding_updates_the_old_risk_prompt_and_preserves_a_custom_one(app):
    svc = app.state.services
    await svc.db.execute("UPDATE agents SET instructions=? WHERE name='Risk Reviewer'", (RISK_REVIEWER_PREVIOUS,))
    await svc.profiles.seed_defaults()
    reviewer = next(a for a in await svc.profiles.items() if a["name"] == "Risk Reviewer")
    assert "eligibility and impact only" in reviewer["instructions"]
    await svc.profiles.save(reviewer["id"], {**reviewer, "instructions": "Our review criteria."}, "admin")
    await svc.profiles.seed_defaults()
    assert (await svc.profiles.get(reviewer["id"]))["instructions"] == "Our review criteria."


async def test_a_new_workflow_gets_its_default_and_a_synced_model_list_is_respected(client, app):
    await login_admin(client)
    svc = app.state.services
    await svc.db.execute("DELETE FROM workflow_agents")
    await svc.db.execute("DELETE FROM agent_seeds")
    await svc.db.execute("DELETE FROM agents")
    await svc.settings.set("providers.models", {"anthropic": ["claude-sonnet-6", "claude-haiku-6"]}, "t")
    await svc.profiles.seed_defaults()
    models = {a["name"]: a["model"] for a in await svc.profiles.items()}
    assert models["Operations Monitor"] == "claude-haiku-6" and models["Change Verifier"] == "claude-sonnet-6"
    assert models["Risk Reviewer"] == "claude-sonnet-6"                       # no opus listed: another allowed Claude model
    await svc.db.execute("DELETE FROM agent_seeds WHERE workflow='sap_sum_status'")      # as if the workflow were new
    await svc.db.execute("DELETE FROM workflow_agents WHERE workflow='sap_sum_status'")
    await svc.profiles.seed_defaults()
    assert (await svc.profiles.assignment("sap_sum_status"))["on_runs"] is True


async def test_an_untouched_operations_monitor_seeded_as_sonnet_moves_to_haiku(client, app):
    await login_admin(client)
    svc = app.state.services

    async def monitor():
        return next(a for a in await svc.profiles.items() if a["name"] == "Operations Monitor")

    await svc.db.execute("UPDATE agents SET model='claude-sonnet-5-5' WHERE name='Operations Monitor'")    # seeded before Haiku was allowed
    await svc.profiles.seed_defaults()
    assert (await monitor())["model"] == "claude-haiku-5-5"
    a = await monitor()
    await svc.profiles.save(a["id"], {**a, "model": "claude-sonnet-5-5"}, "admin")                        # the admin's own choice stays
    await svc.profiles.seed_defaults()
    assert (await monitor())["model"] == "claude-sonnet-5-5"
