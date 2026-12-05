"""All configuration lives here. Defaults are seeded in code; admins change them in the UI."""
import json

from sage.util import iso

SECRET_KEYS = {"providers.anthropic_api_key", "providers.openai_api_key", "providers.bedrock_access_key_id",
               "providers.bedrock_secret_access_key", "email.smtp_password"}

DEFAULTS: dict = {
    "agent.max_turns": 10,
    "providers.max_tokens": 4096,
    "providers.models": {"anthropic": ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"], "openai": [],     # GPT models arrive with a model sync
                         "bedrock": ["anthropic.claude-sonnet-5-5", "anthropic.claude-opus-5-5", "anthropic.claude-haiku-5-5"]},
    "chat.model": "sonnet",                                   # a slot of sage.models.SLOTS: every chat uses its newest model
    "providers.anthropic_api_key": "",
    "providers.openai_api_key": "",
    "providers.bedrock_region": "",
    "providers.bedrock_access_key_id": "",
    "providers.bedrock_secret_access_key": "",
    "wait.backoff": [[60, 10], [300, 60], [3600, 300], [10800, 900], [86400, 3600]],
    "wait.max_wait": 86400,
    "health.max_age": 86400,
    "sap.rowcount_cap": 5000,
    "workflows.disabled": [],
    "addon.protected_components": ["SAP_BASIS", "SAP_ABA", "SAP_GWFND", "SAP_UI", "S4CORE", "S4COREOP", "S4DEPREC", "S4FND",
                                   "EA-DFPS", "EA-PS", "FI-CAX", "SAP_BW"],
    "addon.categories": {},          # category the model judged for an add-on, kept so later runs rate it the same
    "email.enabled": False,
    "email.smtp_host": "",
    "email.smtp_port": 587,
    "email.security": "starttls",
    "email.smtp_user": "",
    "email.smtp_password": "",
    "email.from_address": "",
    "email.reminder_minutes": 60,
    "email.digest_hour_utc": 8,
    "rolechange.max_entries": 50,
    "rolechange.policy": {
        "max_changes_per_request": 50,
        "allowed_activity_levels": ["01", "02", "03", "06", "16", "70"],
        "restricted_objects": [
            {"object": "S_DEVELOP", "reason": "Development access requires Security team approval."},
            {"object": "S_ADMI_FCD", "reason": "System administration functions require CISO approval."},
            {"object": "S_USER_GRP", "reason": "User master maintenance requires Security team approval."},
        ],
    },
    "sod.matrix": {
        "matrix_version": "1.0.0",
        "conflicts": [
            {"id": "SOD-001", "object_1": "F_BKPF_BUK", "activity_1": "01,02", "object_2": "F_BKPF_BES",
             "description": "Posting (create or change, not display) and payment approval", "risk_level": "HIGH",
             "recommended_action": "Remove one of the conflicting objects or split into separate roles."},
            {"id": "SOD-002", "object_1": "M_BEST_BSA", "object_2": "M_BEST_EKO",
             "description": "Purchase order creation and approval", "risk_level": "CRITICAL",
             "recommended_action": "Separate PO creation from PO approval."},
            {"id": "SOD-006", "object_1": "S_DEVELOP", "object_2": "S_ADMI_FCD",
             "description": "Development access combined with system administration", "risk_level": "CRITICAL",
             "recommended_action": "Never combine development and system administration."},
        ],
    },
    "readiness.prerequisite_notes": {
        "require_implemented": True,
        "implementation_status": {"table": "CWBNTCUST", "field": "PRSTATUS", "implemented_values": ["E"]},
        "notes": [
            {"number": "1668882", "remark": "Latest version required."},
            {"number": "2971435", "remark": "Latest version required."},
            {"number": "2758146", "remark": "If SAP Note 2310438 was implemented previously, revert it first."},
            {"number": "2399707", "remark": "Minimum requirement for SAP Readiness Check."},
            {"number": "2903677"},
            {"number": "2502552"},
            {"number": "2827612", "conditional": True,
             "remark": "Only if ST-PI <= 2008_1_700 SP27, 2008_1_710 SP27 or 740 SP17."},
            {"number": "2781766"},
        ],
    },
}


class SettingsStore:
    def __init__(self, db, box, audit):
        self._db, self._box, self._audit = db, box, audit

    async def get(self, key):
        if key not in DEFAULTS:
            raise KeyError(key)
        row = await self._db.fetchone("SELECT value,is_secret FROM settings WHERE key=?", (key,))
        if not row:
            return DEFAULTS[key]
        value = self._box.decrypt(row["value"]) if row["is_secret"] else json.loads(row["value"])
        if key == "providers.models":       # a list saved before Bedrock existed still offers it
            value = {"bedrock": DEFAULTS[key]["bedrock"], **value}
        return value

    async def set(self, key, value, actor):
        if key not in DEFAULTS:
            raise KeyError(key)
        secret = key in SECRET_KEYS
        stored = self._box.encrypt(str(value)) if secret else json.dumps(value)
        await self._db.execute(
            "INSERT INTO settings(key,value,is_secret,updated_by,updated_at) VALUES(?,?,?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, is_secret=excluded.is_secret, "
            "updated_by=excluded.updated_by, updated_at=excluded.updated_at",
            (key, stored, int(secret), actor, iso()))
        await self._audit.write("config.change", actor, detail={"key": key} if secret else {"key": key, "value": value})

    async def public(self) -> dict:
        out = {}
        for key in DEFAULTS:
            v = await self.get(key)
            out[key] = {"set": bool(v)} if key in SECRET_KEYS else v
        return out
