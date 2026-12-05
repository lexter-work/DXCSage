"""The analysis step of a tool call. It runs after the workflow succeeded and never changes the call's status or output.
Scheduled runs are included here: an unchanged result reuses the previous findings without a model call."""
import hashlib
import json
import logging

from sage.runtime.errors import RunCancelled, WorkflowFailed
from sage.tasks.agent_analyze import AgentAnalyze, AnalyzeIn

log = logging.getLogger("sage.analysis")


MODEL_ROWS = 5        # impact rows per check and component that a model reads; the stored result and the file keep all


def for_model(output: str) -> str:
    """The result as a model reads it: the long evidence lists of impact checks are cut to a sample."""
    if '"impact_checks"' not in output:
        return output
    try:
        data = json.loads(output)
        for check in data["impact_checks"]:
            for impact in check["components"].values():
                rows = impact.get("rows") or []
                if len(rows) > MODEL_ROWS:
                    impact["rows"], impact["rows_not_shown_here"] = rows[:MODEL_ROWS], len(rows) - MODEL_ROWS
                for key in [k for k, v in impact.items() if v in ("", [], False)]:
                    del impact[key]
    except (ValueError, KeyError, TypeError, AttributeError):
        return output
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def tool_content(output: str, analysis) -> str:
    """What the chat model gets as the tool result: the workflow result, then the findings if there are any."""
    a = json.loads(analysis) if isinstance(analysis, str) else analysis
    output = for_model(output)
    if not a or a.get("status") not in ("done", "unchanged"):
        return output
    return f"{output}\n\nAgent analysis by {a['agent']} (AI-generated):\n{a['text']}"


async def _previous(db, cls, call_id, data, out, record):
    """Compare against the latest usable analysis for the same workflow, system and input."""
    call = await db.fetchone("SELECT workflow,system_id FROM tool_calls WHERE id=?", (call_id,))
    cursor = call_id
    while rows := await db.fetchall(
        "SELECT id,input,output,analysis FROM tool_calls "
        "WHERE workflow=? AND system_id IS ? AND id<? AND status='ok' "
        "AND json_extract(analysis, '$.status') IN ('done','unchanged') ORDER BY id DESC LIMIT 64",
        (call["workflow"], call["system_id"], cursor),
    ):
        for row in rows:
            try:
                if cls.Input.model_validate_json(row["input"]) != data:
                    continue
            except ValueError:
                continue
            old = json.loads(row["analysis"])
            if any(old.get(key) != record[key] for key in ("agent_id", "provider", "model", "instructions_hash")):
                return None
            try:
                prior = cls.Output.model_validate_json(row["output"])
            except ValueError:
                return None
            if cls.analysis_fingerprint(prior) != cls.analysis_fingerprint(out):
                return None
            return {**record, "status": "unchanged", "text": old["text"], "since": old.get("since") or old["at"]}
        cursor = rows[-1]["id"]
    return None

async def analyze(*, db, profiles, ctx, cls, name, call_id, scheduled, data, out, output, at) -> dict | None:
    """Returns the stored record, or None when no agent applies. ctx is the WorkflowContext of the call."""
    agent = await profiles.profile_for(name, scheduled) if profiles else None
    if not agent:
        return None
    record = {"status": "running", "text": "", "error": "", "agent_id": agent["id"], "agent": agent["name"], "provider": agent["provider"],
              "model": agent["model"], "instructions_hash": hashlib.sha256(agent["instructions"].encode()).hexdigest(),
              "tokens_in": 0, "tokens_out": 0, "at": at, "since": None}
    await db.execute("UPDATE tool_calls SET output=?, analysis=? WHERE id=?", (output, json.dumps(record), call_id))
    try:
        done = await _previous(db, cls, call_id, data, out, record) if scheduled else None
        if done is not None:
            # Profile validity can change independently of the agent's saved settings.
            await AgentAnalyze.configuration(ctx.task_ctx, agent["provider"], agent["model"])
        if done is None:
            res = await ctx.task(AgentAnalyze, AnalyzeIn(
                agent_id=agent["id"], provider=agent["provider"], model=agent["model"], instructions=agent["instructions"], max_tokens=agent["max_tokens"],
                workflow=name, description=cls.description, advice=cls.analysis_advice, input=data.model_dump_json(), result=for_model(output)))
            done = {**record, "status": "done", "text": res.text, "tokens_in": res.tokens_in, "tokens_out": res.tokens_out}
    except RunCancelled:
        done = {**record, "status": "interrupted", "error": "Cancelled."}
    except WorkflowFailed as e:
        done = {**record, "status": "failed", "error": str(e)[:300]}
    except Exception:  # noqa: BLE001 - the finished workflow must not fail because of its analysis
        log.exception("analysis of call %s failed", call_id)
        done = {**record, "status": "failed", "error": "Internal error during the analysis."}
    return done
