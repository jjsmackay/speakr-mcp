from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
import uvicorn
from fastmcp.server.auth.oidc_proxy import OIDCConfiguration

from speakr_mcp.cli import main
from speakr_mcp.config import ConfigError
from speakr_mcp.server import check_sso_status, check_token

from .conftest import API, CLIENT_SECRET, DISCOVERY, OAUTH_ENV, TOKEN, make_oauth_settings, make_settings


async def test_rejected_token_stops_startup() -> None:
    with respx.mock(base_url=API) as api:
        api.get("/tokens/current").respond(401, json={"error": "expired", "code": "invalid_token"})
        with pytest.raises(ConfigError, match="rejected the API token") as info:
            await check_token(make_settings())
    assert TOKEN not in str(info.value)


async def test_unreachable_warns_and_continues(caplog: pytest.LogCaptureFixture) -> None:
    with respx.mock(base_url=API) as api:
        api.get("/tokens/current").mock(side_effect=httpx.ConnectError("down"))
        with caplog.at_level(logging.WARNING):
            await check_token(make_settings())
    assert "Starting anyway" in caplog.text


async def test_redirect_stops_startup() -> None:
    with respx.mock(base_url=API) as api:
        api.get("/tokens/current").respond(302, headers={"Location": "https://acme.cloudflareaccess.com/login"})
        with pytest.raises(ConfigError, match="Cloudflare Access"):
            await check_token(make_settings())


@pytest.mark.parametrize("scopes", [["full"], None])
async def test_full_token_starts_with_warning(scopes: list[str] | None, caplog: pytest.LogCaptureFixture) -> None:
    with respx.mock(base_url=API) as api:
        api.get("/tokens/current").respond(200, json={"name": "t", "scopes": scopes})
        with caplog.at_level(logging.WARNING):
            await check_token(make_settings())
    assert "full access" in caplog.text


async def test_token_without_read_stops() -> None:
    with respx.mock(base_url=API) as api:
        api.get("/tokens/current").respond(json={"name": "rec", "scopes": ["upload"]})
        with pytest.raises(ConfigError, match="'read'"):
            await check_token(make_settings())


async def test_read_only_token_warns_about_process(caplog: pytest.LogCaptureFixture) -> None:
    with respx.mock(base_url=API) as api:
        api.get("/tokens/current").respond(json={"name": "ro", "scopes": ["read"]})
        with caplog.at_level(logging.INFO):
            await check_token(make_settings())
    assert "speakr_inquire" in caplog.text
    assert TOKEN not in caplog.text


async def test_config_tools_warn_without_share(caplog: pytest.LogCaptureFixture) -> None:
    settings = make_settings(write_tools_enabled=True, config_tools_enabled=True)
    with respx.mock(base_url=API) as api:
        api.get("/tokens/current").respond(json={"name": "cfg", "scopes": ["read", "write", "process"]})
        with caplog.at_level(logging.WARNING):
            await check_token(settings)
    assert "share" in caplog.text
    assert TOKEN not in caplog.text


async def test_no_share_warning_without_config_tools(caplog: pytest.LogCaptureFixture) -> None:
    with respx.mock(base_url=API) as api:
        api.get("/tokens/current").respond(json={"name": "w", "scopes": ["read", "write", "process"]})
        with caplog.at_level(logging.WARNING):
            await check_token(make_settings(write_tools_enabled=True))
    assert "share" not in caplog.text


def test_cli_exits_on_missing_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SPEAKR_URL", raising=False)
    monkeypatch.delenv("SPEAKR_API_TOKEN", raising=False)
    with pytest.raises(SystemExit) as info:
        main(["--transport", "stdio"])
    assert info.value.code == 2


def test_cli_http_exits_without_bearer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SPEAKR_URL", "https://speakr.test")
    monkeypatch.setenv("SPEAKR_API_TOKEN", TOKEN)
    monkeypatch.delenv("SPEAKR_MCP_HTTP_TOKEN", raising=False)
    with pytest.raises(SystemExit) as info:
        main(["--transport", "http"])
    assert info.value.code == 2


def oauth_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in OAUTH_ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("SPEAKR_API_TOKEN", raising=False)
    monkeypatch.delenv("SPEAKR_MCP_HTTP_TOKEN", raising=False)


def test_cli_oauth_stdio_refused(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    oauth_env(monkeypatch)
    with respx.mock(assert_all_mocked=True) as net, pytest.raises(SystemExit) as info:
        main(["--transport", "stdio"])
    assert info.value.code == 2
    assert "--transport http" in caplog.text
    assert not net.calls


# -- oauth mode -----------------------------------------------------------------------


async def test_sso_status_ok_needs_no_credentials(caplog: pytest.LogCaptureFixture) -> None:
    with respx.mock(base_url=API) as api:
        route = api.get("/sso/status").respond(json={"enabled": True})
        with caplog.at_level(logging.INFO):
            await check_sso_status(make_oauth_settings())
    assert "Authorization" not in route.calls.last.request.headers
    assert "acts as themselves" in caplog.text


async def test_sso_status_404_needs_newer_speakr() -> None:
    with respx.mock(base_url=API) as api:
        api.get("/sso/status").respond(404, json={"error": "not found"})
        with pytest.raises(ConfigError, match=r"v0\.10\.21 or later"):
            await check_sso_status(make_oauth_settings())


async def test_sso_status_redirect_stops_startup() -> None:
    with respx.mock(base_url=API) as api:
        api.get("/sso/status").respond(302, headers={"Location": "https://acme.cloudflareaccess.com/login?kid=x"})
        with pytest.raises(ConfigError, match="Cloudflare Access") as info:
            await check_sso_status(make_oauth_settings())
    assert "kid=" not in str(info.value)


async def test_sso_status_unreachable_warns_and_continues(caplog: pytest.LogCaptureFixture) -> None:
    with respx.mock(base_url=API) as api:
        api.get("/sso/status").mock(side_effect=httpx.ConnectError("down"))
        with caplog.at_level(logging.WARNING):
            await check_sso_status(make_oauth_settings())
    assert "Starting anyway" in caplog.text


async def test_sso_status_server_error_warns(caplog: pytest.LogCaptureFixture) -> None:
    with respx.mock(base_url=API) as api:
        api.get("/sso/status").respond(503)
        with caplog.at_level(logging.WARNING):
            await check_sso_status(make_oauth_settings())
    assert "HTTP 503" in caplog.text


def oauth_cli_env(monkeypatch: pytest.MonkeyPatch, state_dir: Path) -> None:
    oauth_env(monkeypatch)
    monkeypatch.setenv("SPEAKR_MCP_STATE_DIR", str(state_dir))
    monkeypatch.setattr(
        OIDCConfiguration,
        "get_oidc_configuration",
        lambda *_, **__: OIDCConfiguration.model_validate(DISCOVERY),
    )


def test_cli_oauth_checks_sso_status_not_token(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    oauth_cli_env(monkeypatch, tmp_path)
    served: dict[str, Any] = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: served.update(app=app, **kwargs))
    with respx.mock(base_url=API, assert_all_called=False) as api:
        status = api.get("/sso/status").respond(json={"enabled": True})
        token = api.get("/tokens/current").respond(json={"name": "t", "scopes": ["read"]})
        main(["--transport", "http"])
    assert status.called
    assert not token.called
    assert served["proxy_headers"] is False
    paths = {getattr(r, "path", "") for r in served["app"].router.routes}
    assert "/.well-known/oauth-authorization-server/speakr/acme" in paths


def test_cli_oauth_old_speakr_exits(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    oauth_cli_env(monkeypatch, tmp_path)
    monkeypatch.setattr(uvicorn, "run", lambda *_, **__: pytest.fail("must not serve"))
    with respx.mock(base_url=API) as api, pytest.raises(SystemExit) as info:
        api.get("/sso/status").respond(404)
        main(["--transport", "http"])
    assert info.value.code == 2


def test_cli_oauth_bad_discovery_exits(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    oauth_cli_env(monkeypatch, tmp_path)

    def unreachable(*_: Any, **__: Any) -> OIDCConfiguration:
        raise OSError("refused")

    monkeypatch.setattr(OIDCConfiguration, "get_oidc_configuration", unreachable)
    monkeypatch.setattr(uvicorn, "run", lambda *_, **__: pytest.fail("must not serve"))
    with respx.mock(base_url=API) as api, pytest.raises(SystemExit) as info:
        api.get("/sso/status").respond(json={})
        main(["--transport", "http"])
    assert info.value.code == 2
    assert "SPEAKR_MCP_OIDC_DISCOVERY_URL" in caplog.text
    assert CLIENT_SECRET not in caplog.text
