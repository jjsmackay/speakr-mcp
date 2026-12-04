from __future__ import annotations

import logging

import httpx
import pytest
import respx

from speakr_mcp.cli import main
from speakr_mcp.config import ConfigError
from speakr_mcp.server import check_token

from .conftest import API, TOKEN, make_settings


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
