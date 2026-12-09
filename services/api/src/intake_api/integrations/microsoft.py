"""Microsoft Entra client-credentials tokens, shared by the Graph and Dynamics 365 adapters.

One app registration serves every adapter. Tokens are cached per scope until shortly before they
expire. Secrets never appear in logs or errors.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx
from pydantic import SecretStr

from intake_api.infrastructure.config import Settings

GRAPH_SCOPE = "https://graph.microsoft.com/.default"
EXPIRY_MARGIN_SECONDS = 120


class MicrosoftAuthError(RuntimeError):
    """Token acquisition failed; the message carries the HTTP status only."""


@dataclass(frozen=True, slots=True)
class ClientCredentials:
    tenant_id: str
    client_id: str
    client_secret: SecretStr
    login_base_url: str = "https://login.microsoftonline.com"

    @classmethod
    def from_settings(cls, settings: Settings) -> ClientCredentials | None:
        if not settings.microsoft_configured or settings.microsoft_client_secret is None:
            return None
        return cls(
            tenant_id=str(settings.microsoft_tenant_id),
            client_id=str(settings.microsoft_client_id),
            client_secret=settings.microsoft_client_secret,
            login_base_url=settings.microsoft_login_base_url.rstrip("/"),
        )

    @property
    def token_url(self) -> str:
        return f"{self.login_base_url}/{self.tenant_id}/oauth2/v2.0/token"

    def form(self, scope: str) -> dict[str, str]:
        return {
            "client_id": self.client_id,
            "client_secret": self.client_secret.get_secret_value(),
            "scope": scope,
            "grant_type": "client_credentials",
        }


@dataclass(slots=True)
class TokenCache:
    credentials: ClientCredentials
    clock: Callable[[], float] = time.monotonic
    _tokens: dict[str, tuple[str, float]] = field(
        default_factory=lambda: dict[str, tuple[str, float]]()
    )

    def _cached(self, scope: str) -> str | None:
        cached = self._tokens.get(scope)
        if cached is not None and cached[1] > self.clock():
            return cached[0]
        return None

    def _store(self, scope: str, response: httpx.Response) -> str:
        if response.status_code != 200:
            raise MicrosoftAuthError(f"Token request failed with HTTP {response.status_code}")
        body = response.json()
        token = str(body["access_token"])
        lifetime = float(body.get("expires_in", 3600))
        self._tokens[scope] = (token, self.clock() + max(0.0, lifetime - EXPIRY_MARGIN_SECONDS))
        return token

    def get(self, client: httpx.Client, scope: str = GRAPH_SCOPE) -> str:
        cached = self._cached(scope)
        if cached is not None:
            return cached
        response = client.post(self.credentials.token_url, data=self.credentials.form(scope))
        return self._store(scope, response)

    async def aget(self, client: httpx.AsyncClient, scope: str = GRAPH_SCOPE) -> str:
        cached = self._cached(scope)
        if cached is not None:
            return cached
        response = await client.post(self.credentials.token_url, data=self.credentials.form(scope))
        return self._store(scope, response)
