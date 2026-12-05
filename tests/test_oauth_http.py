"""oauth mode over HTTP: the OIDC proxy, routes under the prefix, token binding and restarts."""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
import respx
from fastmcp.server.auth.jwt_issuer import JWTIssuer
from fastmcp.server.auth.oauth_proxy.models import ClientCode
from fastmcp.server.auth.oidc_proxy import OIDCConfiguration, OIDCProxy
from fastmcp.server.auth.providers.jwt import JWTVerifier, RSAKeyPair
from httpx import Response
from mcp.shared.auth import OAuthClientInformationFull
from pydantic import AnyUrl
from starlette.applications import Starlette
from starlette.routing import Mount, Route
from starlette.testclient import TestClient

from speakr_mcp.client import SpeakrClient
from speakr_mcp.config import ConfigError, OAuthSettings, Settings
from speakr_mcp.http import (
    JWT_KEY_INFO,
    STATE_KEY_INFO,
    _cause,
    build_oauth_app,
    build_oauth_provider,
    derive_key,
    open_state_store,
)
from speakr_mcp.server import build_server

from .conftest import (
    CLIENT_ID,
    CLIENT_SECRET,
    DISCOVERY,
    DISCOVERY_URL,
    OAUTH_KEY,
    PREFIX,
    UPSTREAM_ISSUER,
    make_oauth_settings,
)

PUBLIC = "https://mcp.example.com"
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


async def sign_in(provider: OIDCProxy, upstream: str, expires_in: int = 300) -> str:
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
                "expires_in": expires_in,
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


def on_portal[T](client: TestClient, fn: Callable[..., Awaitable[T]], *args: Any) -> T:
    """Run a coroutine on the test client's event loop, where the app's stores live."""
    assert client.portal is not None
    return client.portal.call(fn, *args)


def sign_in_on(client: TestClient, app: Starlette, upstream: str, expires_in: int = 300) -> str:
    return on_portal(client, sign_in, provider_of(app), upstream, expires_in)


def start_authorize(http: TestClient, client_name: str | None = None, resource: str | None = None) -> Response:
    """Register a public client and start an authorization-code flow with PKCE; returns the /authorize answer."""
    registration: dict[str, Any] = {"redirect_uris": [REDIRECT], "token_endpoint_auth_method": "none"}
    if client_name:
        registration["client_name"] = client_name
    reg = http.post(f"{PREFIX}/register", json=registration)
    assert reg.status_code == 201, reg.text
    verifier = secrets.token_urlsafe(48)
    params = {
        "response_type": "code",
        "client_id": reg.json()["client_id"],
        "redirect_uri": REDIRECT,
        "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("="),
        "code_challenge_method": "S256",
        "state": "s1",
    }
    if resource:
        params["resource"] = resource
    return http.get(f"{PREFIX}/authorize", params=params, follow_redirects=False)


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


def test_derived_keys_pinned() -> None:
    """Changing the derivation would sign everyone out and orphan the state store, so the bytes are fixed."""
    assert derive_key(OAUTH_KEY, JWT_KEY_INFO).hex() == (
        "a4d88261bd2be9934f94bc092e10e85fbb5305adf170edf9826faf0acb88b1aa"
    )
    assert derive_key(OAUTH_KEY, STATE_KEY_INFO).hex() == (
        "fc70b3c06678688b8637b0ad7839e146acffc064e9c51a0ac6a04420bc3219bb"
    )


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


def test_discovery_network_error_says_unreachable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: Any, **__: Any) -> OIDCConfiguration:
        raise httpx2.ConnectTimeout("timed out")

    monkeypatch.setattr(OIDCConfiguration, "get_oidc_configuration", fail)
    with pytest.raises(ConfigError, match="reachable") as info:
        oauth_app(tmp_path)
    assert "ConnectTimeout" in str(info.value)


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (404, "answered HTTP 404. Check it is the provider's discovery document"),
        (301, "answered HTTP 301. It redirects"),
    ],
)
def test_discovery_http_status_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: int, expected: str
) -> None:
    def answer(*_: Any, **__: Any) -> OIDCConfiguration:
        request = httpx2.Request("GET", DISCOVERY_URL)
        response = httpx2.Response(status, headers={"Location": "https://sso.example.com/elsewhere"}, request=request)
        raise httpx2.HTTPStatusError("bad status", request=request, response=response)

    monkeypatch.setattr(OIDCConfiguration, "get_oidc_configuration", answer)
    with pytest.raises(ConfigError, match="SPEAKR_MCP_OIDC_DISCOVERY_URL") as info:
        oauth_app(tmp_path)
    assert expected in str(info.value)
    assert "reachable" not in str(info.value)


def _oauth(**changes: Any) -> OAuthSettings:
    settings = make_oauth_settings()
    assert settings.oauth is not None
    return replace(settings.oauth, **changes)


def test_cause_redacts_longer_secret_first() -> None:
    key = "abcdefgh" * 6
    oauth = _oauth(client_secret="abcdefghab", oauth_key=key)
    cause = _cause(ValueError(f"saw {key} and abcdefghab"), oauth)
    assert cause == "ValueError: saw *** and ***"
    assert "abcdefgh" not in cause


def test_cause_short_secret_gives_type_only() -> None:
    oauth = _oauth(client_secret="e")
    assert _cause(ValueError("the document needs an endpoint"), oauth) == "ValueError"


def test_unusable_discovery_names_the_cause(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    incomplete = {k: v for k, v in DISCOVERY.items() if k != "jwks_uri"}

    def load(*_: Any, **__: Any) -> OIDCConfiguration:
        return OIDCConfiguration.model_validate(incomplete)

    monkeypatch.setattr(OIDCConfiguration, "get_oidc_configuration", load)
    with pytest.raises(ConfigError, match="SPEAKR_MCP_OIDC_DISCOVERY_URL") as info:
        oauth_app(tmp_path)
    message = str(info.value)
    assert "ValidationError" in message
    assert "jwks_uri" in message
    assert "reachable" not in message
    assert CLIENT_SECRET not in message
    assert OAUTH_KEY not in message


def test_unwritable_state_dir(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("not a directory")
    with pytest.raises(ConfigError, match="SPEAKR_MCP_STATE_DIR"):
        oauth_app(blocker / "state")


def test_upstream_tokens_encrypted_at_rest(
    tmp_path: Path, app_and_settings: tuple[Starlette, Settings], http: TestClient, upstream_keys: RSAKeyPair
) -> None:
    upstream = upstream_token(upstream_keys)
    sign_in_on(http, app_and_settings[0], upstream)
    files = [p for p in (tmp_path / "state").rglob("*") if p.is_file()]
    assert files
    for path in files:
        text = path.read_text(errors="replace")
        assert upstream not in text
        assert "upstream-refresh-token" not in text


def test_consent_page_names_the_client(http: TestClient) -> None:
    res = start_authorize(http, client_name="Kestrel Notes", resource=MCP_URL)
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


def test_root_public_url(tmp_path: Path) -> None:
    """No path in the public URL: everything answers at the root, and the documents agree on the issuer.

    The issuer keeps the trailing slash pydantic's URL type adds ("https://mcp.example.com/"). FastMCP puts that
    same string in the RFC 9207 `iss` of the authorization redirect and in its tokens, so it can't be dropped
    from the documents alone.
    """
    settings = make_oauth_settings(state_dir=str(tmp_path))
    assert settings.oauth is not None
    settings = replace(settings, oauth=replace(settings.oauth, public_url=PUBLIC))
    app = build_oauth_app(build_server(settings, SpeakrClient(settings)), settings)
    assert answering_paths(app) == {
        "/mcp",
        "/.well-known/oauth-protected-resource/mcp",
        "/.well-known/oauth-authorization-server",
        "/.well-known/openid-configuration",
        "/health",
        "/authorize",
        "/token",
        "/register",
        "/revoke",
        "/auth/callback",
        "/consent",
    }
    with TestClient(app, base_url=PUBLIC) as client:
        resource = client.get("/.well-known/oauth-protected-resource/mcp").json()
        assert resource["resource"] == f"{PUBLIC}/mcp"
        issuers = resource["authorization_servers"]
        assert issuers == [f"{PUBLIC}/"]  # spec: a root public URL gets one trailing slash
        for path in ("/.well-known/oauth-authorization-server", "/.well-known/openid-configuration"):
            body = client.get(path).json()
            assert body["issuer"] == issuers[0], path
            assert body["token_endpoint"] == f"{PUBLIC}/token"
        assert provider_of(app).jwt_issuer.issuer == issuers[0]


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


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "localhost:8000", "127.0.0.1:8000", "[::1]:8000"])
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", f"{PREFIX}/mcp"),
        ("GET", f"/.well-known/oauth-authorization-server{PREFIX}"),
        ("POST", f"{PREFIX}/token"),
    ],
)
def test_loopback_host_refused(http: TestClient, host: str, method: str, path: str) -> None:
    res = http.request(method, path, headers={**ACCEPT, "Host": host}, json=rpc("tools/list"))
    assert res.status_code == 421


@pytest.mark.parametrize("host", ["localhost", "localhost:8000", "127.0.0.1", "[::1]:8000"])
def test_health_answers_loopback(http: TestClient, host: str) -> None:
    for path in ("/health", f"{PREFIX}/health"):
        assert http.get(path, headers={"Host": host}).status_code == 200
        assert http.head(path, headers={"Host": host}).status_code == 200
    assert http.post("/health", headers={"Host": host}).status_code == 421


def test_allowed_hosts_entry_with_port_must_match(tmp_path: Path) -> None:
    app, _ = oauth_app(tmp_path, allowed_hosts=("speakr-mcp.lan:8000",))
    with TestClient(app, base_url=PUBLIC) as client:
        assert client.get(f"{PREFIX}/health", headers={"Host": "speakr-mcp.lan:8000"}).status_code == 200
        assert client.get(f"{PREFIX}/health", headers={"Host": "speakr-mcp.lan:9000"}).status_code == 421


@pytest.mark.parametrize(
    ("public_url", "host"),
    [
        ("https://mcp.example.com:443/speakr", "mcp.example.com"),
        ("https://mcp.example.com:443/speakr", "mcp.example.com:443"),
        ("https://mcp.example.com/speakr", "mcp.example.com:443"),
        ("https://mcp.example.com:8443/speakr", "mcp.example.com:8443"),
    ],
)
def test_public_host_on_any_port(tmp_path: Path, public_url: str, host: str) -> None:
    settings = make_oauth_settings(state_dir=str(tmp_path))
    assert settings.oauth is not None
    settings = replace(settings, oauth=replace(settings.oauth, public_url=public_url))
    app = build_oauth_app(build_server(settings, SpeakrClient(settings)), settings)
    with TestClient(app, base_url=public_url.removesuffix("/speakr")) as client:
        assert client.get("/speakr/health", headers={"Host": host}).status_code == 200
        res = client.get("/.well-known/oauth-authorization-server/speakr", headers={"Host": host})
        assert res.status_code == 200
        assert client.get("/speakr/health", headers={"Host": "other.example.com"}).status_code == 421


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
    token = sign_in_on(http, app_and_settings[0], upstream)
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
    token = sign_in_on(http, app_and_settings[0], upstream_token(upstream_keys))
    claims = provider.jwt_issuer.verify_token(token)
    other = JWTIssuer(
        issuer=str(provider.issuer_url),
        audience="https://mcp.example.com/speakr/other/mcp",
        signing_key=derive_key(OAUTH_KEY, JWT_KEY_INFO),
    ).issue_access_token(client_id=claims["client_id"], scopes=["openid"], jti=claims["jti"])
    assert call_tool(http, other, "speakr_tags_list", {}).status_code == 401
    assert not api.calls


def test_near_expiry_upstream_token_refreshed_before_use(
    app_and_settings: tuple[Starlette, Settings],
    http: TestClient,
    api: respx.MockRouter,
    upstream_keys: RSAKeyPair,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Under a minute left on the upstream token: the provider's token endpoint is called first."""
    fresh = upstream_token(upstream_keys)
    refreshes: list[dict[str, Any]] = []
    post = httpx2.AsyncClient.post

    async def token_endpoint(self: httpx2.AsyncClient, url: str, **kwargs: Any) -> httpx2.Response:
        if url != DISCOVERY["token_endpoint"]:
            return await post(self, url, **kwargs)
        refreshes.append(kwargs["data"])
        body = {"access_token": fresh, "token_type": "Bearer", "expires_in": 300, "refresh_token": "rotated"}
        return httpx2.Response(200, json=body, request=httpx2.Request("POST", url))

    monkeypatch.setattr(httpx2.AsyncClient, "post", token_endpoint)
    stale = upstream_token(upstream_keys)
    token = sign_in_on(http, app_and_settings[0], stale, expires_in=30)
    res = call_tool(http, token, "speakr_tags_list", {})
    assert res.status_code == 200, res.text
    assert [r["grant_type"] for r in refreshes] == ["refresh_token"]
    assert refreshes[0]["refresh_token"] == "upstream-refresh-token"
    assert api.calls.last.request.headers["Authorization"] == f"Bearer {fresh}"


def test_token_survives_restart(tmp_path: Path, api: respx.MockRouter, upstream_keys: RSAKeyPair) -> None:
    upstream = upstream_token(upstream_keys, sub="person-b")
    first, _ = oauth_app(tmp_path / "state")
    with TestClient(first, base_url=PUBLIC) as client:
        token = sign_in_on(client, first, upstream)

    second, _ = oauth_app(tmp_path / "state")
    with TestClient(second, base_url=PUBLIC) as client:
        res = call_tool(client, token, "speakr_tags_list", {})
    assert res.status_code == 200, res.text
    assert api.calls.last.request.headers["Authorization"] == f"Bearer {upstream}"


def test_new_key_signs_everyone_out(tmp_path: Path, api: respx.MockRouter, upstream_keys: RSAKeyPair) -> None:
    first, _ = oauth_app(tmp_path / "state")
    with TestClient(first, base_url=PUBLIC) as client:
        token = sign_in_on(client, first, upstream_token(upstream_keys))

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
        token = sign_in_on(client, first, upstream_token(upstream_keys))
        claims = provider_of(first).jwt_issuer.verify_token(token)

    def stored(app: Starlette, client: TestClient) -> tuple[Any, Any]:
        state = provider_of(app)
        mapping = on_portal(client, state._jti_mapping_store.get, claims["jti"])
        registration = on_portal(client, state.get_client, claims["client_id"])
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
    res = start_authorize(http)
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
