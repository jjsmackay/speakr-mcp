"""oauth mode over HTTP: the OIDC proxy, routes under the prefix, token binding and restarts."""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
import respx
from fastmcp.server.auth.jwt_issuer import JWTIssuer
from fastmcp.server.auth.oauth_proxy.models import ClientCode
from fastmcp.server.auth.oidc_proxy import OIDCConfiguration, OIDCProxy
from fastmcp.server.auth.providers.jwt import JWTVerifier, RSAKeyPair
from mcp.shared.auth import OAuthClientInformationFull
from pydantic import AnyUrl
from starlette.applications import Starlette
from starlette.routing import Mount, Route
from starlette.testclient import TestClient

from speakr_mcp.client import SpeakrClient
from speakr_mcp.config import ConfigError, Settings
from speakr_mcp.http import (
    JWT_KEY_INFO,
    STATE_KEY_INFO,
    build_oauth_app,
    build_oauth_provider,
    derive_key,
    open_state_store,
)
from speakr_mcp.server import build_server

from .conftest import CLIENT_ID, CLIENT_SECRET, DISCOVERY, OAUTH_KEY, UPSTREAM_ISSUER, make_oauth_settings

PUBLIC = "https://mcp.example.com"
PREFIX = "/speakr/acme"
MCP_URL = f"{PUBLIC}{PREFIX}/mcp"
METADATA_URL = f"{PUBLIC}/.well-known/oauth-protected-resource{PREFIX}/mcp"
ACCEPT = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
REDIRECT = "http://localhost:3000/callback"


# Every path the app answers, so a FastMCP upgrade that moves a route fails here.
EXPECTED_PATHS = {
    f"/.well-known/oauth-protected-resource{PREFIX}/mcp",
    f"/.well-known/oauth-authorization-server{PREFIX}",
    f"{PREFIX}/.well-known/openid-configuration",
    "/health",
    f"{PREFIX}/health",
    f"{PREFIX}/mcp",
    f"{PREFIX}/authorize",
    f"{PREFIX}/token",
    f"{PREFIX}/register",
    f"{PREFIX}/revoke",
    f"{PREFIX}/auth/callback",
    f"{PREFIX}/consent",
}


@pytest.fixture(scope="module")
def upstream_keys() -> RSAKeyPair:
    return RSAKeyPair.generate()


@pytest.fixture(autouse=True)
def stub_provider(monkeypatch: pytest.MonkeyPatch, upstream_keys: RSAKeyPair) -> None:
    """No network: discovery comes from a stub and upstream JWTs verify against a local key."""

    def discovery(*_: Any, **__: Any) -> OIDCConfiguration:
        return OIDCConfiguration.model_validate(DISCOVERY)

    async def verification_key(self: JWTVerifier, token: str) -> str:
        return upstream_keys.public_key

    monkeypatch.setattr(OIDCConfiguration, "get_oidc_configuration", discovery)
    monkeypatch.setattr(JWTVerifier, "_get_verification_key", verification_key)


def upstream_token(keys: RSAKeyPair, sub: str = "person-a") -> str:
    return keys.create_token(subject=sub, issuer=UPSTREAM_ISSUER, additional_claims={"azp": CLIENT_ID})


def oauth_app(state_dir: Path, key: str = OAUTH_KEY, **overrides: Any) -> tuple[Starlette, Settings]:
    settings = make_oauth_settings(state_dir=str(state_dir), key=key, **overrides)
    return build_oauth_app(build_server(settings, SpeakrClient(settings)), settings), settings


def provider_of(app: Starlette) -> OIDCProxy:
    for route in app.router.routes:
        if isinstance(route, Mount):
            auth = route.app.state.fastmcp_auth  # type: ignore[attr-defined]
            assert isinstance(auth, OIDCProxy)
            return auth
    raise AssertionError("no mounted FastMCP app")


async def sign_in(provider: OIDCProxy, upstream: str) -> str:
    """Register a client and redeem a code as if the person had just come back from the provider.

    Everything after the provider's callback is FastMCP's real code: the upstream tokens are stored
    encrypted in the state directory and the client gets a token this server issued.
    """
    client_id = "client-" + secrets.token_hex(4)
    await provider.register_client(
        OAuthClientInformationFull(
            client_id=client_id,
            redirect_uris=[AnyUrl(REDIRECT)],
            token_endpoint_auth_method="none",
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
        )
    )
    client = await provider.get_client(client_id)
    assert client is not None
    code = secrets.token_urlsafe(16)
    now = time.time()
    await provider._code_store.put(
        key=code,
        value=ClientCode(
            code=code,
            client_id=client_id,
            redirect_uri=REDIRECT,
            code_challenge=None,
            code_challenge_method="S256",
            scopes=["openid", "profile", "email"],
            idp_tokens={
                "access_token": upstream,
                "token_type": "Bearer",
                "expires_in": 300,
                "refresh_token": "upstream-refresh-token",
                "refresh_expires_in": 1800,
            },
            expires_at=now + 60,
            created_at=now,
        ),
        ttl=60,
    )
    auth_code = await provider.load_authorization_code(client, code)
    assert auth_code is not None
    tokens = await provider.exchange_authorization_code(client, auth_code)
    return tokens.access_token


def rpc(method: str, params: dict[str, Any] | None = None, id_: int = 1) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}


def call_tool(http: TestClient, token: str, name: str, args: dict[str, Any]) -> Any:
    headers = {**ACCEPT, "Authorization": f"Bearer {token}"}
    init = rpc(
        "initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}
    )
    res = http.post(f"{PREFIX}/mcp", json=init, headers=headers)
    if res.status_code != 200:
        return res
    headers["MCP-Protocol-Version"] = "2025-11-25"
    return http.post(f"{PREFIX}/mcp", json=rpc("tools/call", {"name": name, "arguments": args}, 2), headers=headers)


@pytest.fixture
def app_and_settings(tmp_path: Path) -> tuple[Starlette, Settings]:
    return oauth_app(tmp_path / "state")


@pytest.fixture
def http(app_and_settings: tuple[Starlette, Settings]) -> Iterator[TestClient]:
    with TestClient(app_and_settings[0], base_url=PUBLIC) as client:
        yield client


def answering_paths(app: Starlette) -> set[str]:
    paths: set[str] = set()
    for route in app.router.routes:
        if isinstance(route, Mount):
            paths |= {f"{route.path}{inner.path}" for inner in route.routes if isinstance(inner, Route)}
        elif isinstance(route, Route):
            paths.add(route.path)
    return paths


# -- 3.1 the provider ------------------------------------------------------------------


def test_keys_derived_apart() -> None:
    jwt_key = derive_key(OAUTH_KEY, JWT_KEY_INFO)
    state_key = derive_key(OAUTH_KEY, STATE_KEY_INFO)
    assert len(jwt_key) == len(state_key) == 32
    assert jwt_key != state_key
    assert derive_key(OAUTH_KEY, JWT_KEY_INFO) == jwt_key
    assert derive_key("x" * 40, JWT_KEY_INFO) != jwt_key
    assert OAUTH_KEY.encode() not in (jwt_key, state_key)


def test_provider_from_settings(tmp_path: Path) -> None:
    settings = make_oauth_settings(state_dir=str(tmp_path))
    assert settings.oauth is not None
    provider = build_oauth_provider(settings.oauth, open_state_store(settings.oauth))
    assert str(provider.base_url).rstrip("/") == f"{PUBLIC}{PREFIX}"
    assert str(provider.issuer_url).rstrip("/") == f"{PUBLIC}{PREFIX}"
    assert provider.scopes_supported == ["openid", "profile", "email"]
    assert provider._require_authorization_consent is True
    assert provider._upstream_client_id == CLIENT_ID
    assert provider._jwt_signing_key == derive_key(OAUTH_KEY, JWT_KEY_INFO)


def test_scopes_override_reach_metadata(tmp_path: Path) -> None:
    from dataclasses import replace

    settings = make_oauth_settings(state_dir=str(tmp_path))
    assert settings.oauth is not None
    settings = replace(settings, oauth=replace(settings.oauth, scopes=("openid", "email")))
    app = build_oauth_app(build_server(settings, SpeakrClient(settings)), settings)
    with TestClient(app, base_url=PUBLIC) as client:
        doc = client.get(f"/.well-known/oauth-authorization-server{PREFIX}").json()
    assert doc["scopes_supported"] == ["openid", "email"]


def test_unreachable_discovery_is_a_config_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: Any, **__: Any) -> OIDCConfiguration:
        raise OSError("connection refused")

    monkeypatch.setattr(OIDCConfiguration, "get_oidc_configuration", fail)
    with pytest.raises(ConfigError, match="SPEAKR_MCP_OIDC_DISCOVERY_URL") as info:
        oauth_app(tmp_path)
    assert CLIENT_SECRET not in str(info.value)
    assert OAUTH_KEY not in str(info.value)


def test_unwritable_state_dir(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("not a directory")
    with pytest.raises(ConfigError, match="SPEAKR_MCP_STATE_DIR"):
        oauth_app(blocker / "state")


def test_upstream_tokens_encrypted_at_rest(
    tmp_path: Path, app_and_settings: tuple[Starlette, Settings], http: TestClient, upstream_keys: RSAKeyPair
) -> None:
    upstream = upstream_token(upstream_keys)
    http.portal.call(sign_in, provider_of(app_and_settings[0]), upstream)  # type: ignore[union-attr]
    files = [p for p in (tmp_path / "state").rglob("*") if p.is_file()]
    assert files
    for path in files:
        text = path.read_text(errors="replace")
        assert upstream not in text
        assert "upstream-refresh-token" not in text


def test_consent_page_names_the_client(http: TestClient) -> None:
    reg = http.post(
        f"{PREFIX}/register",
        json={"client_name": "Kestrel Notes", "redirect_uris": [REDIRECT], "token_endpoint_auth_method": "none"},
    )
    assert reg.status_code == 201, reg.text
    client_id = reg.json()["client_id"]
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    res = http.get(
        f"{PREFIX}/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": REDIRECT,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "s1",
            "resource": MCP_URL,
        },
        follow_redirects=False,
    )
    assert res.status_code in {302, 303, 307}, res.text
    location = res.headers["location"]
    assert location.startswith(f"{PUBLIC}{PREFIX}/consent?"), location
    assert "sso.example.com" not in location
    page = http.get(location.removeprefix(PUBLIC))
    assert page.status_code == 200
    assert "Kestrel Notes" in page.text


# -- 3.2 routes under the prefix --------------------------------------------------------


def test_exact_paths(app_and_settings: tuple[Starlette, Settings]) -> None:
    assert answering_paths(app_and_settings[0]) == EXPECTED_PATHS


def test_mcp_under_prefix_only(http: TestClient) -> None:
    assert http.post("/mcp", json=rpc("tools/list"), headers=ACCEPT).status_code == 404
    assert http.post(f"{PREFIX}/mcp", json=rpc("tools/list"), headers=ACCEPT).status_code == 401


def test_challenge_names_resource_metadata(http: TestClient, api: respx.MockRouter) -> None:
    res = http.post(f"{PREFIX}/mcp", json=rpc("tools/list"), headers=ACCEPT)
    assert res.status_code == 401
    challenge = res.headers["www-authenticate"]
    assert challenge.startswith("Bearer")
    assert f'resource_metadata="{METADATA_URL}"' in challenge
    assert not api.calls


def test_metadata_documents(http: TestClient) -> None:
    resource = http.get(f"/.well-known/oauth-protected-resource{PREFIX}/mcp")
    assert resource.status_code == 200
    assert resource.json()["resource"] == MCP_URL
    assert [s.rstrip("/") for s in resource.json()["authorization_servers"]] == [f"{PUBLIC}{PREFIX}"]
    for path in (f"/.well-known/oauth-authorization-server{PREFIX}", f"{PREFIX}/.well-known/openid-configuration"):
        doc = http.get(path)
        assert doc.status_code == 200, path
        body = doc.json()
        assert body["issuer"] == f"{PUBLIC}{PREFIX}"
        for field in ("authorization_endpoint", "token_endpoint", "registration_endpoint"):
            assert body[field].startswith(f"{PUBLIC}{PREFIX}/"), (field, body[field])


@pytest.mark.parametrize(
    "path",
    [
        "/.well-known/oauth-authorization-server",
        "/.well-known/oauth-protected-resource",
        "/.well-known/oauth-protected-resource/mcp",
        "/.well-known/openid-configuration",
        f"/.well-known/openid-configuration{PREFIX}",
        f"{PREFIX}/.well-known/oauth-authorization-server",
        f"{PREFIX}/.well-known/oauth-protected-resource{PREFIX}/mcp",
    ],
)
def test_nothing_at_other_well_known_paths(http: TestClient, path: str) -> None:
    assert http.get(path).status_code == 404


def test_health_at_root_and_prefix(http: TestClient, api: respx.MockRouter) -> None:
    for path in ("/health", f"{PREFIX}/health"):
        res = http.get(path)
        assert res.status_code == 200
        assert res.json()["status"] == "ok"
    # The container health check calls the loopback address.
    assert http.get("/health", headers={"Host": "127.0.0.1:8000"}).status_code == 200
    assert not api.calls


def test_forged_forwarded_headers_ignored(http: TestClient) -> None:
    forged = {"X-Forwarded-Host": "evil.example", "X-Forwarded-Proto": "http", "Forwarded": "host=evil.example"}
    docs = [
        http.get(f"/.well-known/oauth-protected-resource{PREFIX}/mcp", headers=forged).text,
        http.get(f"/.well-known/oauth-authorization-server{PREFIX}", headers=forged).text,
        http.post(f"{PREFIX}/mcp", json=rpc("tools/list"), headers={**ACCEPT, **forged}).headers["www-authenticate"],
    ]
    for doc in docs:
        assert "evil.example" not in doc
        assert "mcp.example.com" in doc


@pytest.mark.parametrize("path", ["/health", f"/.well-known/oauth-authorization-server{PREFIX}", f"{PREFIX}/mcp"])
def test_unknown_host_refused(http: TestClient, path: str) -> None:
    res = http.get(path, headers={"Host": "evil.example"})
    assert res.status_code in {400, 403, 421}


def test_extra_allowed_host(tmp_path: Path) -> None:
    app, _ = oauth_app(tmp_path, allowed_hosts=("speakr-mcp.lan",))
    with TestClient(app, base_url=PUBLIC) as client:
        assert client.get("/health", headers={"Host": "speakr-mcp.lan:8000"}).status_code == 200
        assert client.get("/health", headers={"Host": "other.lan"}).status_code == 421


def test_consent_post_from_public_origin_allowed(app_and_settings: tuple[Starlette, Settings]) -> None:
    # Behind the TLS proxy the request arrives as plain http, but the browser sends the https origin.
    with TestClient(app_and_settings[0], base_url="http://mcp.example.com") as behind_proxy:
        res = behind_proxy.post(f"{PREFIX}/consent", headers={"Origin": PUBLIC}, data={})
        assert res.status_code != 403
        res = behind_proxy.post(f"{PREFIX}/consent", headers={"Origin": "https://evil.example"}, data={})
        assert res.status_code == 403


# -- 3.3 token binding and restarts -----------------------------------------------------


def test_upstream_token_rejected(http: TestClient, api: respx.MockRouter, upstream_keys: RSAKeyPair) -> None:
    res = call_tool(http, upstream_token(upstream_keys), "speakr_tags_list", {})
    assert res.status_code == 401
    assert "resource_metadata" in res.headers["www-authenticate"]
    assert not api.calls


def test_signed_in_call_reaches_speakr_as_the_person(
    app_and_settings: tuple[Starlette, Settings], http: TestClient, api: respx.MockRouter, upstream_keys: RSAKeyPair
) -> None:
    upstream = upstream_token(upstream_keys)
    token = http.portal.call(sign_in, provider_of(app_and_settings[0]), upstream)  # type: ignore[union-attr]
    assert token != upstream
    res = call_tool(http, token, "speakr_tags_list", {})
    assert res.status_code == 200, res.text
    assert not res.json()["result"].get("isError"), res.json()
    assert api.calls.last.request.headers["Authorization"] == f"Bearer {upstream}"
    assert token not in api.calls.last.request.headers["Authorization"]


def test_token_for_another_resource_rejected(
    app_and_settings: tuple[Starlette, Settings], http: TestClient, api: respx.MockRouter, upstream_keys: RSAKeyPair
) -> None:
    provider = provider_of(app_and_settings[0])
    token = http.portal.call(sign_in, provider, upstream_token(upstream_keys))  # type: ignore[union-attr]
    claims = provider.jwt_issuer.verify_token(token)
    other = JWTIssuer(
        issuer=str(provider.issuer_url),
        audience="https://mcp.example.com/speakr/other/mcp",
        signing_key=derive_key(OAUTH_KEY, JWT_KEY_INFO),
    ).issue_access_token(client_id=claims["client_id"], scopes=["openid"], jti=claims["jti"])
    assert call_tool(http, other, "speakr_tags_list", {}).status_code == 401
    assert not api.calls


def test_token_survives_restart(tmp_path: Path, api: respx.MockRouter, upstream_keys: RSAKeyPair) -> None:
    upstream = upstream_token(upstream_keys, sub="person-b")
    first, _ = oauth_app(tmp_path / "state")
    with TestClient(first, base_url=PUBLIC) as client:
        token = client.portal.call(sign_in, provider_of(first), upstream)  # type: ignore[union-attr]

    second, _ = oauth_app(tmp_path / "state")
    with TestClient(second, base_url=PUBLIC) as client:
        res = call_tool(client, token, "speakr_tags_list", {})
    assert res.status_code == 200, res.text
    assert api.calls.last.request.headers["Authorization"] == f"Bearer {upstream}"


def test_new_key_signs_everyone_out(tmp_path: Path, api: respx.MockRouter, upstream_keys: RSAKeyPair) -> None:
    first, _ = oauth_app(tmp_path / "state")
    with TestClient(first, base_url=PUBLIC) as client:
        token = client.portal.call(sign_in, provider_of(first), upstream_token(upstream_keys))  # type: ignore[union-attr]

    second, _ = oauth_app(tmp_path / "state", key="n" * 48)
    with TestClient(second, base_url=PUBLIC) as client:
        assert client.get("/health").status_code == 200
        res = call_tool(client, token, "speakr_tags_list", {})
        assert res.status_code == 401
    assert not api.calls


def test_new_key_cannot_read_old_state(tmp_path: Path, upstream_keys: RSAKeyPair) -> None:
    """A JWT signed under the old key fails first; this checks the store itself reads old entries as missing.

    Old client registrations read as missing too, so a client registers again instead of the server crashing.
    """
    first, _ = oauth_app(tmp_path / "state")
    with TestClient(first, base_url=PUBLIC) as client:
        provider = provider_of(first)
        token = client.portal.call(sign_in, provider, upstream_token(upstream_keys))  # type: ignore[union-attr]
        claims = provider.jwt_issuer.verify_token(token)

    def stored(app: Starlette, client: TestClient) -> tuple[Any, Any]:
        state = provider_of(app)
        mapping = client.portal.call(state._jti_mapping_store.get, claims["jti"])  # type: ignore[union-attr]
        registration = client.portal.call(state.get_client, claims["client_id"])  # type: ignore[union-attr]
        return mapping, registration

    same, _ = oauth_app(tmp_path / "state")
    with TestClient(same, base_url=PUBLIC) as client:
        mapping, registration = stored(same, client)
    assert mapping is not None
    assert registration is not None

    other, _ = oauth_app(tmp_path / "state", key="n" * 48)
    with TestClient(other, base_url=PUBLIC) as client:
        mapping, registration = stored(other, client)
        assert client.get("/health").status_code == 200
    assert mapping is None
    assert registration is None


def test_restart_keeps_metadata_stable(tmp_path: Path) -> None:
    docs = []
    for _ in range(2):
        app, _ = oauth_app(tmp_path / "state")
        with TestClient(app, base_url=PUBLIC) as client:
            docs.append(client.get(f"/.well-known/oauth-authorization-server{PREFIX}").json())
    assert docs[0] == docs[1]


def test_redirect_to_provider_carries_configured_scopes(http: TestClient) -> None:
    """After consent the person goes to the provider with this server's client and the configured scopes."""
    reg = http.post(f"{PREFIX}/register", json={"redirect_uris": [REDIRECT], "token_endpoint_auth_method": "none"})
    client_id = reg.json()["client_id"]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(b"v" * 50).digest()).decode().rstrip("=")
    res = http.get(
        f"{PREFIX}/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": REDIRECT,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "s1",
        },
        follow_redirects=False,
    )
    consent_url = res.headers["location"].removeprefix(PUBLIC)
    page = http.get(consent_url)
    txn_id = parse_qs(urlsplit(consent_url).query)["txn_id"][0]
    csrf = page.text.split('name="csrf_token" value="', 1)[1].split('"', 1)[0]
    res = http.post(
        f"{PREFIX}/consent",
        data={"action": "approve", "txn_id": txn_id, "csrf_token": csrf},
        headers={"Origin": PUBLIC},
        follow_redirects=False,
    )
    assert res.status_code in {302, 303}, res.text
    upstream = urlsplit(res.headers["location"])
    query = parse_qs(upstream.query)
    assert f"{upstream.scheme}://{upstream.netloc}{upstream.path}" == DISCOVERY["authorization_endpoint"]
    assert query["client_id"] == [CLIENT_ID]
    assert query["redirect_uri"] == [f"{PUBLIC}{PREFIX}/auth/callback"]
    assert query["scope"] == ["openid profile email"]
    assert CLIENT_SECRET not in res.headers["location"]
