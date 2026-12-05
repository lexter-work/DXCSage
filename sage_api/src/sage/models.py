"""Which models Sage may use: the newest of six families, taken from the synced model list. Chats and agents both follow this."""
import re

SLOTS = {"sonnet": ("anthropic", "Claude Sonnet"), "opus": ("anthropic", "Claude Opus"), "haiku": ("anthropic", "Claude Haiku"),
         "terra": ("openai", "GPT Terra"), "sol": ("openai", "GPT Sol"), "luna": ("openai", "GPT Luna")}
_SHAPES = (re.compile(r"claude-(?P<family>sonnet|opus|haiku)-(?P<major>\d+)(?:-(?P<minor>\d{1,2}))?(?:-(?P<date>\d{8}))?"),
           re.compile(r"gpt-(?P<major>\d+)(?:\.(?P<minor>\d+))?-(?P<family>terra|sol|luna)(?:-(?P<date>\d{4}-\d{2}-\d{2}))?"))


def latest(listed: dict) -> dict[str, str]:
    """slot -> newest model id. An undated id beats a dated snapshot of the same version. A slot with no model is absent."""
    best: dict[str, tuple] = {}
    for provider, ids in listed.items():
        for model in ids:
            m = next((m for shape in _SHAPES if (m := shape.fullmatch(model))), None)
            if not m or SLOTS[m["family"]][0] != provider:
                continue
            rank = (int(m["major"]), int(m["minor"] or 0), m["date"] is None, m["date"] or "")
            if m["family"] not in best or rank > best[m["family"]][0]:
                best[m["family"]] = (rank, model)
    return {slot: model for slot, (_, model) in best.items()}


def resolve(listed: dict, model: str) -> str | None:
    """The allowed model that takes the place of a saved one: the newest of its family."""
    family = next((f for f in SLOTS if re.search(rf"(?<![a-z]){f}(?![a-z])", model)), None)
    return latest(listed).get(family)


async def chat_model(settings) -> dict:
    """The model every chat uses, as the admin set it. model is None when the synced list has none for the slot."""
    slot = await settings.get("chat.model")
    provider = SLOTS[slot][0]
    model = latest(await settings.get("providers.models")).get(slot)
    return {"slot": slot, "provider": provider, "model": model,
            "ready": bool(model) and bool(await settings.get(f"providers.{provider}_api_key"))}
