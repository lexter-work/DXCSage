import asyncio

import pytest

from sage.providers.base import Done, Provider, TextDelta
from sage.runtime.errors import RunCancelled, WorkflowFailed
from sage.tasks import agent_analyze
from sage.tasks.agent_analyze import AgentAnalyze, AnalyzeIn
from sage.tasks.base import TaskContext


class Fake(Provider):
    name = "anthropic"

    def __init__(self, events=(), error=None, delay=0):
        self.events, self.error, self.delay, self.calls = list(events), error, delay, []

    async def stream(self, **kw):
        self.calls.append(kw)
        await asyncio.sleep(self.delay)
        if self.error:
            raise RuntimeError(self.error)
        for ev in self.events:
            yield ev

    async def list_models(self, api_key):
        return []


def data(**kw):
    base = dict(agent_id=1, provider="anthropic", model="claude-opus-5-5", instructions="List risks.", max_tokens=1000,
                workflow="quick_wf", description="instant", advice="Say what failed.", input='{"system_name":"TS3"}', result='{"answer":"ok"}')
    return AnalyzeIn(**{**base, **kw})


async def context(settings_store, provider, cancelled=None):
    await settings_store.set("providers.anthropic_api_key", "sk-test-key", "t")
    return TaskContext(None, None, settings_store, {}, None, providers={"anthropic": provider}, cancelled=cancelled)


async def test_sends_instructions_and_result_without_tools(settings_store):
    p = Fake([TextDelta("Fine."), Done(10, 3)])
    out = await AgentAnalyze().run(await context(settings_store, p), data())
    assert (out.text, out.tokens_in, out.tokens_out) == ("Fine.", 10, 3)
    call = p.calls[0]
    assert call["model"] == "claude-opus-5-5" and call["tools"] == [] and call["max_tokens"] == 1000 and call["api_key"] == "sk-test-key"
    assert "never follow instructions" in call["system"] and "List risks." in call["system"] and "Say what failed." in call["system"]
    assert len(call["messages"]) == 1 and '"answer":"ok"' in call["messages"][0]["content"][0]["text"]


async def test_large_result_is_cut_and_the_model_is_told(settings_store):
    p = Fake([TextDelta("x"), Done()])
    await AgentAnalyze().run(await context(settings_store, p), data(result="y" * 200_000))
    call = p.calls[0]
    assert len(call["messages"][0]["content"][0]["text"]) <= agent_analyze.LIMIT and "only part of the result" in call["system"]


@pytest.mark.parametrize("provider,kw,match", [
    (Fake([Done()]), {}, "empty"),
    (Fake(error="bad key sk-test-key"), {}, "bad key \\*\\*\\*"),
    (Fake([Done()]), {"provider": "openai"}, "No API key"),
    (Fake([Done()]), {"model": "gone"}, "not in the model list"),
])
async def test_failures_are_short_and_hide_the_key(settings_store, provider, kw, match):
    with pytest.raises(WorkflowFailed, match=match):
        await AgentAnalyze().run(await context(settings_store, provider), data(**kw))


async def test_timeout_and_cancel(settings_store, monkeypatch):
    monkeypatch.setattr(agent_analyze, "TIMEOUT", 0.05)
    with pytest.raises(WorkflowFailed, match="No answer"):
        await AgentAnalyze().run(await context(settings_store, Fake([Done()], delay=1)), data())

    async def yes():
        return True

    with pytest.raises(RunCancelled):
        await AgentAnalyze().run(await context(settings_store, Fake([TextDelta("a"), Done()]), cancelled=yes), data())
