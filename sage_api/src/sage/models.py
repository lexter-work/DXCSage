"""Which models Sage may use: the newest of each allowed family per provider, taken from the model list. Chats and agents both follow this."""
import re

from sage.providers.credentials import credential

SLOTS = {"sonnet": ("anthropic", "Claude Sonnet"), "opus": ("anthropic", "Claude Opus"), "haiku": ("anthropic", "Claude Haiku"),
         "terra": ("openai", "GPT Terra"), "sol": ("openai", "GPT Sol"), "luna": ("openai", "GPT Luna"),
         **{f"bedrock-{f}": ("bedrock", f"Claude {f.title()} (Bedrock)") for f in ("sonnet", "opus", "haiku")}}
BEDROCK = "anthropic."      # the prefix of a Claude model id on Bedrock
_SHAPES = (re.compile(r"claude-(?P<family>sonnet|opus|haiku)-(?P<major>\d+)(?:-(?P<minor>\d{1,2}))?(?:-(?P<date>\d{8}))?"),
           re.compile(r"gpt-(?P<major>\d+)(?:\.(?P<minor>\d+))?-(?P<family>terra|sol|luna)(?:-(?P<date>\d{4}-\d{2}-\d{2}))?"))


def latest(listed: dict) -> dict[str, str]:
    """slot -> newest model id. An undated id beats a dated snapshot of the same version. A slot with no model is absent."""
    best: dict[str, tuple] = {}
    for provider, ids in listed.items():
        for model in ids:
            bare = model.removeprefix(BEDROCK)
            if (bare != model) != (provider == "bedrock"):
                continue
            m = next((m for shape in _SHAPES if (m := shape.fullmatch(bare))), None)
            if not m:
                continue
            slot = f"bedrock-{m['family']}" if provider == "bedrock" else m["family"]
            if SLOTS.get(slot, ("",))[0] != provider:
                continue
            rank = (int(m["major"]), int(m["minor"] or 0), m["date"] is None, m["date"] or "")
            if slot not in best or rank > best[slot][0]:
                best[slot] = (rank, model)
    return {slot: model for slot, (_, model) in best.items()}


def resolve(listed: dict, model: str) -> str | None:
    """The allowed model that takes the place of a saved one: the newest of its family."""
    family = next((f for f in SLOTS if re.search(rf"(?<![a-z]){f}(?![a-z])", model)), None)
    if family and model.startswith(BEDROCK):
        family = f"bedrock-{family}"
    return latest(listed).get(family)


async def chat_model(settings) -> dict:
    """The model every chat uses, as the admin set it. model is None when the synced list has none for the slot."""
    slot = await settings.get("chat.model")
    provider = SLOTS[slot][0]
    model = latest(await settings.get("providers.models")).get(slot)
    return {"slot": slot, "provider": provider, "model": model,
            "ready": bool(model) and bool(await credential(settings, provider))}
