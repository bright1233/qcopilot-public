from __future__ import annotations

import os
import re


class CredentialNotFound(KeyError):
    pass


class EnvironmentCredentialStore:
    """Resolve MCP secrets from an environment-backed secret store.

    The store intentionally has no method that serializes secret values into
    API responses, ORM models, audit records or TaskEvents.
    """

    _prefix = "MCP_SECRET_"

    @classmethod
    def _env_name(cls, credential_ref: str) -> str:
        safe = re.sub(r"[^A-Za-z0-9]+", "_", credential_ref).upper().strip("_")
        return f"{cls._prefix}{safe}"

    def get(self, credential_ref: str) -> str:
        value = os.environ.get(self._env_name(credential_ref), "")
        if not value:
            raise CredentialNotFound(credential_ref)
        return value
