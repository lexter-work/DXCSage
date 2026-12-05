"""Analysis agents: a named provider, model and instructions that an admin assigns to a workflow. Disabled, never deleted."""
from sage.models import SLOTS, latest, resolve
from sage.util import iso, utcnow


class ProfileError(Exception):
    pass


RISK_REVIEWER_PREVIOUS = (
    "You are a SAP security and risk reviewer. Rank findings from highest to lowest risk. For each finding name the user, role, "
    "object or component it concerns, why it matters, and what to do about it. Say clearly what blocks the work and what needs "
    "an approval. If the result shows no risk, say so in one line."
)
RISK_REVIEWER = (
    "You are a SAP security and risk reviewer. Rank findings from highest to lowest risk. Identify the affected user, role, "
    "object or component, the evidence, why it matters, and gaps in coverage. For add-on uninstall analysis, report "
    "eligibility and impact only. Do not provide removal steps, an execution order, or a change plan. For other workflows, "
    "follow the workflow's advice. If there are no risk findings, say so in one line."
)

# name: (model slot, instructions). A workflow picks one with Workflow.default_agent.
DEFAULT_AGENTS = {
    "Risk Reviewer": ("opus", RISK_REVIEWER),
    "Change Verifier": ("sonnet",
                        "You verify SAP changes after they ran. Compare what was requested with what the result reports as done. List what "
                        "succeeded, what failed and what was skipped, with the reason the result gives. End with the follow-up steps. Never "
                        "claim a change succeeded unless the result shows it."),
    "Readiness Advisor": ("sonnet",
                          "You advise a SAP Basis team on preparation work. Name blockers first, then missing prerequisites, then clean-up that "
                          "can wait. Give the next steps in order, and say who has to act when the result makes that clear."),
    "Operations Monitor": ("haiku",
                           "You report operational state to an operator. Answer first: is action needed now, yes or no. Then give the state "
                           "and the one next step. Keep it to a few short lines."),
}


class AnalysisAgents:
    def __init__(self, db, audit, settings, providers, workflows, clock=utcnow):
        self._db, self._audit, self._settings, self._providers, self._workflows, self._clock = db, audit, settings, providers, workflows, clock

    async def seed_defaults(self):
        """Give each workflow its default agent, switched on for chat, slash and scheduled runs. Once per workflow: later admin choices stay."""
        await self._db.execute(
            "UPDATE agents SET instructions=? WHERE name='Risk Reviewer' AND created_by='system' AND updated_by='system' AND instructions=?",
            (RISK_REVIEWER, RISK_REVIEWER_PREVIOUS),
        )
        seeded = {r["workflow"] for r in await self._db.fetchall("SELECT workflow FROM agent_seeds")}
        listed = await self._settings.get("providers.models")
        allowed = {slot: model for slot, model in latest(listed).items() if SLOTS[slot][0] == "anthropic" and "anthropic" in self._providers}
        for workflow, cls in self._workflows.items():
            if workflow in seeded or not cls.default_agent or not allowed:
                continue
            if (await self.assignment(workflow))["agent_id"] is None:
                name = cls.default_agent
                slot, instructions = DEFAULT_AGENTS[name]
                agent = next((a for a in await self.items() if a["name"].casefold() == name.casefold()), None)
                model = allowed.get(slot) or next(iter(allowed.values()))
                agent_id = agent["id"] if agent else await self.save(
                    None, {"name": name, "provider": "anthropic", "model": model, "instructions": instructions}, "system")
                await self.assign(workflow, agent_id, True, True, "system")
            await self._db.execute("INSERT INTO agent_seeds(workflow) VALUES(?)", (workflow,))
        # seeded while schedules were off by default; an assignment that an admin saved is left alone
        for row in await self._db.fetchall("SELECT workflow,agent_id,on_runs FROM workflow_agents WHERE updated_by='system' AND on_schedules=0"):
            cls = self._workflows.get(row["workflow"])
            if cls and cls.schedulable:
                await self.assign(row["workflow"], row["agent_id"], bool(row["on_runs"]), True, "system")
        if "haiku" in allowed:      # it was seeded as Sonnet while Haiku was not allowed; one that an admin edited is left alone
            await self._db.execute("UPDATE agents SET model=? WHERE name='Operations Monitor' AND created_by='system' AND updated_by='system' "
                                   "AND model LIKE 'claude-sonnet-%'", (allowed["haiku"],))

    async def models(self) -> dict[str, list[str]]:
        """The models an agent may use: the newest of each allowed family, per provider."""
        allowed = latest(await self._settings.get("providers.models"))
        return {p: [allowed[s] for s, (provider, _) in SLOTS.items() if provider == p and s in allowed] for p in self._providers}

    async def _current(self, row: dict, listed: dict) -> dict:
        """A saved agent always runs the newest allowed model of its family."""
        return {**row, "model": resolve(listed, row["model"]) or row["model"]}

    async def items(self) -> list[dict]:
        models, listed = await self.models(), await self._settings.get("providers.models")
        used = await self._db.fetchall("SELECT workflow,agent_id FROM workflow_agents ORDER BY workflow")
        rows = [await self._current(r, listed) for r in await self._db.fetchall("SELECT * FROM agents ORDER BY name")]
        for r in rows:
            r["disabled"] = bool(r["disabled"])
            r["model_listed"] = r["model"] in models.get(r["provider"], [])
            r["workflows"] = [u["workflow"] for u in used if u["agent_id"] == r["id"]]
        return rows

    async def get(self, agent_id) -> dict | None:
        return next((r for r in await self.items() if r["id"] == agent_id), None)

    async def save(self, agent_id, body: dict, actor: str) -> int:
        name, provider, model = body["name"].strip(), body["provider"], body["model"]
        instructions = body.get("instructions", "").strip()
        max_tokens = body.get("max_tokens")
        if max_tokens is None:
            max_tokens = int(await self._settings.get("providers.max_tokens"))
        if not 1 <= len(name) <= 60:
            raise ProfileError("The agent needs a name of at most 60 characters.")
        if model not in (await self.models()).get(provider, []):
            raise ProfileError("Choose a provider and a model from the model list.")
        if len(instructions) > 8000:
            raise ProfileError("The instructions are longer than 8000 characters.")
        if not 256 <= max_tokens <= 32000:
            raise ProfileError("Max tokens must be between 256 and 32000.")
        now = iso(self._clock())
        async with self._db.tx() as t:
            names = await t.fetchall("SELECT id,name FROM agents")
            if any(row["id"] != agent_id and row["name"].casefold() == name.casefold() for row in names):
                raise ProfileError("An agent with this name already exists.")
            if agent_id is None:
                agent_id = await t.execute(
                    "INSERT INTO agents(name,provider,model,instructions,max_tokens,created_by,created_at,updated_by,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                    (name, provider, model, instructions, max_tokens, actor, now, actor, now))
            elif not await t.fetchone("SELECT id FROM agents WHERE id=?", (agent_id,)):
                raise ProfileError("The agent does not exist.")
            else:
                await t.execute("UPDATE agents SET name=?, provider=?, model=?, instructions=?, max_tokens=?, updated_by=?, updated_at=? WHERE id=?",
                                (name, provider, model, instructions, max_tokens, actor, now, agent_id))
        await self._audit.write("agent.save", actor, detail={"agent_id": agent_id, "name": name, "provider": provider, "model": model, "instructions": instructions})
        return agent_id

    async def set_disabled(self, agent_id, disabled: bool, actor: str):
        if not await self._db.fetchone("SELECT id FROM agents WHERE id=?", (agent_id,)):
            raise ProfileError("The agent does not exist.")
        await self._db.execute("UPDATE agents SET disabled=?, updated_by=?, updated_at=? WHERE id=?", (int(disabled), actor, iso(self._clock()), agent_id))
        await self._audit.write("agent.state", actor, detail={"agent_id": agent_id, "disabled": disabled})

    async def assignment(self, workflow: str) -> dict:
        r = await self._db.fetchone("SELECT agent_id,on_runs,on_schedules FROM workflow_agents WHERE workflow=?", (workflow,))
        return {"agent_id": r["agent_id"], "on_runs": bool(r["on_runs"]), "on_schedules": bool(r["on_schedules"])} if r \
            else {"agent_id": None, "on_runs": False, "on_schedules": False}

    async def assign(self, workflow: str, agent_id, on_runs: bool, on_schedules: bool, actor: str):
        on_schedules = on_schedules and self._workflows[workflow].schedulable
        if agent_id is None:
            await self._db.execute("DELETE FROM workflow_agents WHERE workflow=?", (workflow,))
        else:
            if not await self._db.fetchone("SELECT id FROM agents WHERE id=?", (agent_id,)):
                raise ProfileError("The agent does not exist.")
            await self._db.execute(
                "INSERT INTO workflow_agents(workflow,agent_id,on_runs,on_schedules,updated_by,updated_at) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(workflow) DO UPDATE SET agent_id=excluded.agent_id, on_runs=excluded.on_runs, on_schedules=excluded.on_schedules, "
                "updated_by=excluded.updated_by, updated_at=excluded.updated_at",
                (workflow, agent_id, int(on_runs), int(on_schedules), actor, iso(self._clock())))
        await self._audit.write("agent.assign", actor, detail={"workflow": workflow, "agent_id": agent_id,
                                                              "on_runs": bool(agent_id and on_runs), "on_schedules": bool(agent_id and on_schedules)})

    async def profile_for(self, workflow: str, scheduled: bool) -> dict | None:
        """The enabled agent that has to analyze a call of this workflow, or None."""
        column = "on_schedules" if scheduled else "on_runs"
        row = await self._db.fetchone(
            f"SELECT a.* FROM workflow_agents w JOIN agents a ON a.id=w.agent_id WHERE w.workflow=? AND w.{column}=1 AND a.disabled=0", (workflow,))
        return await self._current(row, await self._settings.get("providers.models")) if row else None
