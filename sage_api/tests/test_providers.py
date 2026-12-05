from types import SimpleNamespace as NS

import pytest

from sage.providers import openai_provider
from sage.providers.base import Done, TextDelta, ToolSpec, ToolUse
from sage.providers.openai_provider import OpenAIProvider, to_openai_input

NEUTRAL = [
    {"role": "user", "content": [{"type": "text", "text": "check TS3"}]},
    {"role": "assistant", "content": [{"type": "text", "text": "ok"},
                                      {"type": "tool_use", "id": "c1", "name": "wf", "input": {"system_name": "TS3"}}]},
    {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1", "content": "{\"a\":1}", "is_error": False}]},
]


def test_neutral_to_openai():
    assert to_openai_input(NEUTRAL) == [
        {"role": "user", "content": "check TS3"},
        {"role": "assistant", "content": "ok"},
        {"type": "function_call", "call_id": "c1", "name": "wf", "arguments": "{\"system_name\": \"TS3\"}"},
        {"type": "function_call_output", "call_id": "c1", "output": "{\"a\":1}"},
    ]


def fake_client(monkeypatch, events):
    sent = {}

    async def create(**kwargs):
        sent.update(kwargs)

        async def gen():
            for e in events:
                yield e
        return gen()

    monkeypatch.setattr(openai_provider, "AsyncOpenAI", lambda api_key: NS(responses=NS(create=create)))
    return sent


async def collect():
    return [e async for e in OpenAIProvider().stream(model="m", system="sys", messages=NEUTRAL[:1], api_key="k", max_tokens=10,
                                                     tools=[ToolSpec("wf", "d", {"type": "object"})])]


async def test_stream_uses_responses_with_tools(monkeypatch):
    sent = fake_client(monkeypatch, [
        NS(type="response.output_text.delta", delta="hi"),
        NS(type="response.output_item.done", item=NS(type="reasoning")),
        NS(type="response.output_item.done", item=NS(type="function_call", call_id="c2", name="wf", arguments="{\"a\":1}")),
        NS(type="response.completed", response=NS(usage=NS(input_tokens=3, output_tokens=4))),
    ])
    assert await collect() == [TextDelta("hi"), ToolUse("c2", "wf", {"a": 1}), Done(3, 4)]
    assert sent["instructions"] == "sys" and sent["store"] is False and sent["stream"] is True
    assert sent["tools"] == [{"type": "function", "name": "wf", "description": "d", "parameters": {"type": "object"}, "strict": False}]


@pytest.mark.parametrize("events,why", [
    ([NS(type="response.failed", response=NS(error=NS(message="boom")))], "boom"),
    ([NS(type="response.incomplete", response=NS(incomplete_details=NS(reason="content_filter")))], "content_filter"),
    ([NS(type="error", message="bad key")], "bad key"),
    ([], "ended early"),
])
async def test_stream_that_does_not_complete_fails(monkeypatch, events, why):
    fake_client(monkeypatch, events)
    with pytest.raises(RuntimeError, match=why):
        await collect()
