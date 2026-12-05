"""A whole chat as one Markdown file: requests, answers and every workflow call with its report tables and analysis."""
import json
import re

from sage.reports import view

RULE = "-" * 70            # a work order: its facts, this line, then steps that only differ by the component name


def replaced_calls(calls: list[dict]) -> set[int]:
    """Calls that asked for a classification and were run again with it, for the same components: only the later one is worth reading."""
    seen: set = set()
    out = set()
    for c in sorted(calls, key=lambda c: c["id"], reverse=True):
        data = json.loads(c["input"] or "{}")
        names = frozenset(str(x).strip().upper() for x in data.get("components") or [])
        if not names:
            continue
        key = (c["workflow"], c["system_id"], names)
        if data.get("classifications"):
            if c["status"] == "ok":
                seen.add(key)
        elif key in seen:
            out.add(c["id"])
    return out


def work_orders(latest: dict[str, str]) -> list[str]:
    """One block of facts per component, and each distinct set of steps once."""
    if not latest:
        return []
    facts, steps = [], []
    for component, text in latest.items():
        head, rule, tail = text.partition(RULE)
        facts.append(head.rstrip())
        shared = re.sub(rf"(?<![\w/-]){re.escape(component)}(?![\w/-])", "<component>", rule + tail).rstrip()
        if shared and shared not in steps:
            steps.append(shared)
    block = lambda t: f"````text\n{t}\n````"
    return ["## Work orders", *[block(f) for f in facts], *(["### Steps for every work order"] if steps else []), *[block(s) for s in steps]]


def _row(cells) -> str:
    return "| " + " | ".join(str(c).replace("\\", "\\\\").replace("|", "\\|").replace("\r", "").replace("\n", "<br>") for c in cells) + " |"


def _call(block: dict, call: dict | None, system: str, orders: dict[str, str]) -> list[str]:
    out = [f"### Workflow `{block['name']}`", f"System: {system or 'none'}. Status: {call['status'] if call else 'not run'}."]
    if not call:
        return out
    v = view(call["workflow"], {"workflow": call["workflow"], "call_id": call["id"], "run_id": call["run_id"], "status": call["status"]},
             json.loads(call["input"] or "{}"), call["output"])
    if v["facts"]:
        out.append("\n".join(f"- {f['label']}: {f['value']}" for f in v["facts"]))
    for n in v["notes"]:
        out.append(f"**{n['title']}**\n\n" + "\n".join(f"- {x}" for x in n["items"]))
    for t in v["tables"]:
        out.append(f"#### {t['name']}\n\n" + "\n".join([_row(t["headers"]), _row(["---"] * len(t["headers"]))] + [_row(r) for r in t["rows"]]))
    for x in v["texts"]:
        if x["name"].startswith("Work order "):                       # collected at the end, the latest of each component
            orders[x["name"].removeprefix("Work order ")] = x["text"]
        else:
            out.append(f"#### {x['title']}\n\n````text\n{x['text']}\n````")
    if not v["tables"] and call["output"]:
        out.append(f"````text\n{call['output']}\n````")
    analysis = json.loads(call["analysis"]) if call["analysis"] else None
    if analysis and analysis.get("text"):
        out.append(f"#### Agent analysis ({analysis.get('agent', '')}, AI-generated)\n\n{analysis['text']}")
    return out


async def markdown(db, systems, chat: dict) -> str:
    messages = await db.fetchall("SELECT id,run_id,role,content FROM messages WHERE chat_id=? ORDER BY id", (chat["id"],))
    runs = {r["id"]: r for r in await db.fetchall("SELECT id,status,error FROM runs WHERE chat_id=?", (chat["id"],))}
    calls = {(c["run_id"], c["provider_call_id"]): c for c in await db.fetchall(
        "SELECT t.* FROM tool_calls t JOIN runs r ON r.id=t.run_id WHERE r.chat_id=?", (chat["id"],))}
    out = [f"# {chat['title']}"]
    replaced, orders = replaced_calls(list(calls.values())), {}
    for i, m in enumerate(messages):
        for b in json.loads(m["content"]):
            if b["type"] == "text":
                out.append(f"## {'You' if m['role'] == 'user' else 'Sage'}\n\n{b['text']}")
            elif b["type"] in ("tool_use", "command"):
                call = calls.get((m["run_id"], b["id"]))
                if call and call["id"] in replaced:
                    out.append(f"_Workflow `{b['name']}`: replaced by a later run of the same components, shown below._")
                    continue
                system = await systems.get(call["system_id"]) if call and call["system_id"] else None
                out += _call(b, call, f"{system['label']} ({system['sid']}, client {system['client']})" if system else "", orders)
            elif b["type"] == "context":
                out.append(f"_Chat context {'cleared' if b['command'] == 'clear' else 'compacted'}._")
        run = runs.get(m["run_id"])
        last = i + 1 == len(messages) or messages[i + 1]["run_id"] != m["run_id"]
        if run and last and run["status"] in ("failed", "cancelled"):
            out.append(f"_This request {'failed: ' + (run['error'] or 'no reason recorded') if run['status'] == 'failed' else 'was stopped'}._")
    return "\n\n".join(out + work_orders(orders)) + "\n"
