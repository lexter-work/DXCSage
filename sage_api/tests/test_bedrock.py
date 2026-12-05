from sage.models import latest, resolve
from sage.providers.bedrock_provider import BedrockProvider
from sage.providers.credentials import AwsKeys, credential
from sage.providers.base import Done, TextDelta
from sage.runtime.errors import WorkflowFailed
from sage.tasks import agent_analyze
from sage.tasks.agent_analyze import AgentAnalyze
from sage.tasks.base import TaskContext
from tests.conftest import login_admin
from tests.test_agent_analyze import Fake, data

KEYS = {"providers.bedrock_region": "us-east-1", "providers.bedrock_access_key_id": "AKIATEST",
        "providers.bedrock_secret_access_key": "aws-secret"}
ID = "anthropic.claude-sonnet-5-5"


async def set_keys(settings):
    for key, value in KEYS.items():
        await settings.set(key, value, "t")


def test_bedrock_ids_have_their_own_slots():
    listed = {"anthropic": ["claude-sonnet-5-5"],
              "bedrock": ["anthropic.claude-sonnet-4-6", ID, "anthropic.claude-opus-5-5", "claude-haiku-5-5", "anthropic.claude-fable-5-2"]}
    assert latest(listed) == {"sonnet": "claude-sonnet-5-5", "bedrock-sonnet": ID, "bedrock-opus": "anthropic.claude-opus-5-5"}
    assert resolve(listed, "anthropic.claude-sonnet-4-6") == ID                    # a Bedrock agent never moves to direct Claude
    assert resolve(listed, "claude-sonnet-4-5") == "claude-sonnet-5-5"


async def test_bedrock_needs_region_and_both_keys_and_stores_the_keys_encrypted(settings_store, db):
    for key, value in list(KEYS.items())[:2]:
        await settings_store.set(key, value, "t")
    assert await credential(settings_store, "bedrock") is None
    await set_keys(settings_store)
    assert await credential(settings_store, "bedrock") == AwsKeys("us-east-1", "AKIATEST", "aws-secret")
    rows = await db.fetchall("SELECT value FROM settings WHERE key LIKE 'providers.bedrock_%key%'")
    assert len(rows) == 2 and not any("AKIATEST" in r["value"] or "aws-secret" in r["value"] for r in rows)
    public = await settings_store.public()
    assert public["providers.bedrock_access_key_id"] == public["providers.bedrock_secret_access_key"] == {"set": True}
    assert "aws-secret" not in repr(AwsKeys("us-east-1", "AKIATEST", "aws-secret"))


async def test_a_list_saved_before_bedrock_still_offers_it(settings_store):
    await settings_store.set("providers.models", {"anthropic": ["claude-sonnet-5-5"], "openai": []}, "t")
    assert ID in (await settings_store.get("providers.models"))["bedrock"]


def test_the_client_signs_with_the_admin_keys():
    client = BedrockProvider().client(AwsKeys("eu-west-1", "AKIATEST", "aws-secret"))
    assert str(client.base_url).startswith("https://bedrock-mantle.eu-west-1.api.aws")
    assert (client.aws_access_key, client.aws_secret_key) == ("AKIATEST", "aws-secret")


async def test_an_agent_runs_on_bedrock_and_errors_hide_both_keys(settings_store):
    await set_keys(settings_store)
    fake = Fake([TextDelta("Fine."), Done(1, 1)])
    ctx = TaskContext(None, None, settings_store, {}, None, providers={"bedrock": fake})
    assert (await AgentAnalyze().run(ctx, data(provider="bedrock", model=ID))).text == "Fine."
    assert fake.calls[0]["api_key"].region == "us-east-1"
    bad = TaskContext(None, None, settings_store, {}, None, providers={"bedrock": Fake(error="denied AKIATEST aws-secret")})
    try:
        await AgentAnalyze().run(bad, data(provider="bedrock", model=ID))
    except WorkflowFailed as e:
        assert "denied *** ***" in str(e) and "aws-secret" not in str(e)
    else:
        raise AssertionError("expected a failure")


async def test_the_admin_can_choose_a_bedrock_chat_model_and_sync_leaves_it_alone(client, app):
    await login_admin(client)
    settings = app.state.services.settings
    assert (await client.put("/api/settings", json={"key": "chat.model", "value": "bedrock-opus"})).status_code == 200
    info = (await client.get("/api/chat-model")).json()
    assert info == {"slot": "bedrock-opus", "provider": "bedrock", "model": "anthropic.claude-opus-5-5", "ready": False}
    await set_keys(settings)
    assert (await client.get("/api/chat-model")).json()["ready"] is True
    r = (await client.post("/api/settings/providers/sync-models")).json()
    assert r["errors"] == {} and ID in r["models"]["bedrock"]
    assert ID in (await client.get("/api/agents/models")).json()["bedrock"]
