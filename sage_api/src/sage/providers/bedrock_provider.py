"""Claude on Amazon Bedrock (the Messages API endpoint). Same message format as direct Claude; only the client differs.
Network path not run in this repo's tests (needs AWS keys)."""
import anthropic

from sage.providers.anthropic_provider import AnthropicProvider


class BedrockProvider(AnthropicProvider):
    name = "bedrock"

    def client(self, keys):
        return anthropic.AsyncAnthropicBedrockMantle(aws_region=keys.region, aws_access_key=keys.access_key_id,
                                                     aws_secret_key=keys.secret_access_key)

    async def list_models(self, api_key) -> list[str]:
        raise NotImplementedError("Bedrock has no model list here. The admin edits Available models.")
