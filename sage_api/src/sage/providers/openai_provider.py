"""GPT via the Responses API: reasoning models refuse function tools on Chat Completions. Network path not run in this repo's tests (needs an API key)."""
import json

from openai import AsyncOpenAI

from sage.providers.base import Done, Provider, TextDelta, ToolSpec, ToolUse


def to_openai_input(messages: list[dict]) -> list[dict]:
    out = []
    for m in messages:
        blocks = m["content"]
        text = "".join(b["text"] for b in blocks if b["type"] == "text")
        if m["role"] == "user":
            out += [{"type": "function_call_output", "call_id": b["tool_use_id"], "output": b["content"]}
                    for b in blocks if b["type"] == "tool_result"]
        if text:
            out.append({"role": m["role"], "content": text})
        out += [{"type": "function_call", "call_id": b["id"], "name": b["name"], "arguments": json.dumps(b["input"])}
                for b in blocks if b["type"] == "tool_use"]
    return out


class OpenAIProvider(Provider):
    name = "openai"

    async def stream(self, *, model, system, messages, tools: list[ToolSpec], api_key, max_tokens):
        client = AsyncOpenAI(api_key=api_key)
        # store=False: OpenAI must not keep responses that hold SAP result data
        kwargs = {"model": model, "instructions": system, "input": to_openai_input(messages), "stream": True, "store": False}
        if tools:
            # strict is on by default and rejects schemas with optional parameters
            kwargs["tools"] = [{"type": "function", "name": t.name, "description": t.description, "parameters": t.schema, "strict": False}
                               for t in tools]
        uses, done = [], None
        async for event in await client.responses.create(**kwargs):
            if event.type == "response.output_text.delta":
                yield TextDelta(event.delta)
            elif event.type == "response.output_item.done" and event.item.type == "function_call":
                uses.append(ToolUse(id=event.item.call_id, name=event.item.name, input=json.loads(event.item.arguments or "{}")))
            elif event.type == "response.completed":
                usage = event.response.usage
                done = Done(usage.input_tokens if usage else 0, usage.output_tokens if usage else 0)
            elif event.type == "response.failed":
                raise RuntimeError(f"OpenAI failed: {getattr(event.response.error, 'message', 'no reason given')}")
            elif event.type == "response.incomplete":
                raise RuntimeError(f"OpenAI answer is incomplete: {getattr(event.response.incomplete_details, 'reason', 'no reason given')}")
            elif event.type == "error":
                raise RuntimeError(f"OpenAI error: {event.message}")
        if not done:
            raise RuntimeError("OpenAI stream ended early.")
        for use in uses:
            yield use
        yield done

    EXCLUDE = ("audio", "realtime", "transcribe", "tts", "image", "search-api", "codex", "live", "whisper", "healthcare")

    async def list_models(self, api_key: str) -> list[str]:
        client = AsyncOpenAI(api_key=api_key)
        page = await client.models.list()
        return sorted(m.id for m in page.data
                      if m.id.startswith("gpt") and not any(x in m.id for x in self.EXCLUDE))
