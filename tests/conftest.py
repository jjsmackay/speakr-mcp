from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import Any

import pytest
import respx
from fastmcp import Client, FastMCP
from fastmcp.server.auth import AccessToken

from speakr_mcp import client as client_module
from speakr_mcp.client import SpeakrClient
from speakr_mcp.config import OAuthSettings, Settings
from speakr_mcp.server import build_server

BASE = "https://speakr.test"
API = f"{BASE}/api/v1"
TOKEN = "spk-test-token-value-do-not-leak"
HTTP_TOKEN = "h" * 40

CLIENT_SECRET = "oidc-client-secret-do-not-leak"
OAUTH_KEY = "k" * 48

PREFIX = "/speakr/acme"
PUBLIC_URL = f"https://mcp.example.com{PREFIX}"
UPSTREAM_ISSUER = "https://sso.example.com/realms/acme"
DISCOVERY_URL = f"{UPSTREAM_ISSUER}/.well-known/openid-configuration"
CLIENT_ID = "speakr-mcp"

OAUTH_ENV = {
    "SPEAKR_MCP_AUTH": "oauth",
    "SPEAKR_URL": BASE,
    "SPEAKR_MCP_PUBLIC_URL": PUBLIC_URL,
    "SPEAKR_MCP_OIDC_DISCOVERY_URL": DISCOVERY_URL,
    "SPEAKR_MCP_OIDC_CLIENT_ID": CLIENT_ID,
    "SPEAKR_MCP_OIDC_CLIENT_SECRET": CLIENT_SECRET,
    "SPEAKR_MCP_OAUTH_KEY": OAUTH_KEY,
    "SPEAKR_MCP_STATE_DIR": "/data",
}

TAGS = [
    {"id": 1, "name": "Client", "is_group_tag": False, "can_edit": True},
    {"id": 2, "name": "Kestrel", "is_group_tag": True, "can_edit": True},
    {"id": 3, "name": "Internal", "is_group_tag": False, "can_edit": True},
]
FOLDERS = [
    {"id": 5, "name": "Client Calls", "parent_id": None, "is_group_folder": False, "recording_count": 12},
    {
        "id": 6,
        "name": "Site Visits",
        "parent_id": 5,
        "is_group_folder": True,
        "group_name": "Ops",
        "recording_count": 3,
    },
]


def make_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {"speakr_url": BASE, "api_token": TOKEN}
    values.update(overrides)
    return Settings(**values)


DISCOVERY = {
    "issuer": UPSTREAM_ISSUER,
    "authorization_endpoint": f"{UPSTREAM_ISSUER}/protocol/openid-connect/auth",
    "token_endpoint": f"{UPSTREAM_ISSUER}/protocol/openid-connect/token",
    "revocation_endpoint": f"{UPSTREAM_ISSUER}/protocol/openid-connect/revoke",
    "jwks_uri": f"{UPSTREAM_ISSUER}/protocol/openid-connect/certs",
    "response_types_supported": ["code"],
    "subject_types_supported": ["public"],
    "id_token_signing_alg_values_supported": ["RS256"],
}


def make_oauth_settings(state_dir: str = "/nonexistent", key: str = OAUTH_KEY, **overrides: Any) -> Settings:
    oauth = OAuthSettings(
        public_url=PUBLIC_URL,
        discovery_url=DISCOVERY_URL,
        client_id=CLIENT_ID,
        client_secret=CLIENT_SECRET,
        oauth_key=key,
        state_dir=state_dir,
    )
    values: dict[str, Any] = {"speakr_url": BASE, "oauth": oauth}
    values.update(overrides)
    return Settings(**values)


class SignedIn:
    """Stands in for the validated upstream token FastMCP's auth middleware puts on the request."""

    def __init__(self) -> None:
        self.current: AccessToken | None = None

    def as_person(self, sub: str, token: str) -> None:
        self.current = AccessToken(
            token=token, client_id="mcp-client", scopes=["openid"], subject=sub, claims={"sub": sub}
        )


@pytest.fixture
def signed_in(monkeypatch: pytest.MonkeyPatch) -> SignedIn:
    holder = SignedIn()
    monkeypatch.setattr(client_module, "get_access_token", lambda: holder.current)
    return holder


@pytest.fixture
def api() -> respx.MockRouter:
    with respx.mock(base_url=API, assert_all_called=False) as router:
        router.get("/tags").respond(json={"tags": TAGS})
        router.get("/folders").respond(json=FOLDERS)
        yield router


ServerFactory = Callable[..., FastMCP]


@pytest.fixture
def make_server() -> ServerFactory:
    def factory(**overrides: Any) -> FastMCP:
        settings = make_settings(**overrides)
        return build_server(settings, SpeakrClient(settings))

    return factory


@pytest.fixture
async def mcp_client(api: respx.MockRouter, make_server: ServerFactory) -> AsyncIterator[Client[Any]]:
    async with Client(make_server()) as client:
        yield client


@pytest.fixture
async def write_client(api: respx.MockRouter, make_server: ServerFactory) -> AsyncIterator[Client[Any]]:
    async with Client(make_server(write_tools_enabled=True, config_tools_enabled=True)) as client:
        yield client
