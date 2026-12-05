"""Value suggestions for slash command parameters: what Sage already knows, and read-only SAP lookups where a value lives in SAP.

The lookups are not part of a run (like the setting options of a workflow): fixed tables and fields, a checked prefix, few rows."""
import json

from sage.sap.sod import SAFE
from sage.workflows.sap_readiness_check import PROGRAM

# which parameter, or which key inside a JSON list parameter, has which SAP lookup
PARAMS = {"username": "username", "variant_name": "variant", "components": "component"}
KEYS = {"username": "username", "role": "role", "object": "object", "field": "field", "component": "component"}
# kind -> (table, column, fixed condition, characters needed before a search)
TABLES = {"username": ("USR02", "BNAME", "", 2), "role": ("AGR_DEFINE", "AGR_NAME", "", 2), "object": ("TOBJ", "OBJCT", "", 2),
          "variant": ("VARID", "VARIANT", f"REPORT = '{PROGRAM}'", 0), "component": ("CVERS", "COMPONENT", "RELEASE <> 'DEV'", 0)}
FIELD_COLUMNS = [f"FIEL{n}" for n in (1, 2, 3, 4, 5, 6, 7, 8, 9, 0)]      # the fields of an authorization object, in TOBJ
ROWS, RECENT, LONGEST = 20, 5, 300


def _items(schema: dict, prop: dict) -> dict:
    items = next((a["items"] for a in [prop, *prop.get("anyOf", [])] if "items" in a), {})
    return schema.get("$defs", {}).get(items["$ref"].rsplit("/", 1)[-1], {}) if "$ref" in items else items


def _template(item: dict) -> str:
    props = item.get("properties")
    entry = {k: (p.get("enum") or [""])[0] for k, p in props.items()} if props else ""
    return json.dumps([entry], separators=(",", ":"))


def lookup_kinds(cls) -> set[str]:
    """The SAP lookups a command may ask for. A command without a system has none."""
    schema = cls.Input.model_json_schema()
    props = schema.get("properties", {})
    if "system_name" not in props:
        return set()
    kinds = {PARAMS[n] for n in props if n in PARAMS}
    for prop in props.values():
        kinds |= {KEYS[k] for k in _items(schema, prop).get("properties", {}) if k in KEYS}
    return kinds


def describe(cls, name: str, fields: list[dict], policy_names: list[str], workflow_names: list[str], recent: dict) -> list[dict]:
    """Adds to each command field its suggested values and what can be looked up in SAP."""
    schema = cls.Input.model_json_schema()
    props, system = schema.get("properties", {}), "system_name" in schema.get("properties", {})
    out = []
    for field in fields:
        key, prop = field["name"], props.get(field["name"], {})
        item = _items(schema, prop)
        known = {"policy_name": policy_names, "workflow": workflow_names, "confirmed": ["true"]}.get(key) \
            or next((a["enum"] for a in [prop, *prop.get("anyOf", [])] if "enum" in a), [])
        options = [{"value": v} for v in known]
        if field["list"]:
            options.append({"value": _template(item), "detail": "Fill-in template"})
        if not known and key not in ("file_id", "confirmed"):
            options += [{"value": v, "detail": "Used before", "recent": True} for v in recent.get((name, key), [])]
        inner = {k: KEYS[k] for k in item.get("properties", {}) if k in KEYS} if system else {}
        out.append({**field, "options": options, "lookup": PARAMS.get(key) if system else None, "inner": inner})
    return out


async def recent_values(db, user_id: int) -> dict:
    """(workflow, parameter) -> the last values in the calls of this user's own runs."""
    rows = await db.fetchall("SELECT c.workflow,c.input FROM tool_calls c JOIN runs r ON r.id=c.run_id WHERE r.user_id=? "
                             "ORDER BY c.id DESC LIMIT 200", (user_id,))
    out: dict = {}
    for row in rows:
        for key, value in json.loads(row["input"]).items():
            if value in (None, "", []):
                continue
            text = value if isinstance(value, str) else json.dumps(value, separators=(",", ":"))
            seen = out.setdefault((row["workflow"], key), [])
            if text not in seen and len(seen) < RECENT and len(text) <= LONGEST:
                seen.append(text)
    return out


async def sap_lookup(rfc, system_id: int, kind: str, prefix: str, auth_object: str = "") -> list[str]:
    prefix, auth_object = prefix.upper(), auth_object.upper()
    if prefix and not SAFE.match(prefix):
        return []
    if kind == "field":
        if not SAFE.match(auth_object):
            return []
        r = await rfc.read_table(system_id, "TOBJ", FIELD_COLUMNS, f"OBJCT = '{auth_object}'", rows=1)
        return [row[c] for row in r.rows for c in FIELD_COLUMNS if row[c] and row[c].startswith(prefix)]
    table, column, fixed, needed = TABLES[kind]
    if len(prefix) < needed:
        return []
    where = " AND ".join(w for w in (fixed, f"{column} LIKE '{prefix}%'" if prefix else "") if w)
    r = await rfc.read_table(system_id, table, [column], where, rows=ROWS)
    return sorted({row[column] for row in r.rows if row[column]})
