"""What a provider signs its calls with: an API key, or for Bedrock an AWS region and key pair."""
from typing import NamedTuple


class AwsKeys(NamedTuple):
    region: str
    access_key_id: str
    secret_access_key: str

    def __repr__(self):                     # never let the keys reach a log
        return f"AwsKeys({self.region})"


async def credential(settings, provider: str) -> str | AwsKeys | None:
    """None until the admin has set everything the provider needs."""
    if provider == "bedrock":
        values = [await settings.get(f"providers.bedrock_{k}") for k in AwsKeys._fields]
        return AwsKeys(*values) if all(values) else None
    return await settings.get(f"providers.{provider}_api_key") or None


def secrets_in(cred: str | AwsKeys) -> list[str]:
    return [cred.access_key_id, cred.secret_access_key] if isinstance(cred, AwsKeys) else [cred]
