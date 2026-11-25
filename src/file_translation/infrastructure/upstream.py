"""Identity for requests to the configured image and document conversion services."""

import os

from file_translation.infrastructure.service_identity import delegated_user_id, user_headers


def delegated_headers(token_setting: str) -> dict[str, str]:
    if delegated_user_id() is None:
        return {}
    token = os.getenv(token_setting)
    if not token:
        raise RuntimeError(f"{token_setting} is required to forward the user's identity")
    return user_headers({"Authorization": f"Bearer {token}"})
