from __future__ import annotations

import pytest

from speakr_mcp.config import ConfigError, Settings

from .conftest import TOKEN


def test_missing_token_names_variable() -> None:
    with pytest.raises(ConfigError, match="SPEAKR_API_TOKEN"):
        Settings.from_env({"SPEAKR_URL": "https://s.test"})


def test_missing_both() -> None:
    with pytest.raises(ConfigError, match="SPEAKR_URL, SPEAKR_API_TOKEN"):
        Settings.from_env({})


@pytest.mark.parametrize(
    "raw",
    ["https://s.test/", "https://s.test/api/v1", "https://s.test/api/v1/", " https://s.test "],
)
def test_url_normalised(raw: str) -> None:
    assert Settings.from_env({"SPEAKR_URL": raw, "SPEAKR_API_TOKEN": "t"}).speakr_url == "https://s.test"


@pytest.mark.parametrize("raw", ["s.test", "ftp://s.test", "https://user:pw@s.test", "https://s.test/?token=x"])
def test_bad_url_refused(raw: str) -> None:
    with pytest.raises(ConfigError):
        Settings.from_env({"SPEAKR_URL": raw, "SPEAKR_API_TOKEN": "t"})


def test_secrets_not_in_repr() -> None:
    s = Settings.from_env(
        {"SPEAKR_URL": "https://s.test", "SPEAKR_API_TOKEN": TOKEN, "SPEAKR_MCP_HTTP_TOKEN": "z" * 40}
    )
    assert TOKEN not in repr(s)
    assert "z" * 40 not in repr(s)


def test_write_flag_default_off() -> None:
    s = Settings.from_env({"SPEAKR_URL": "https://s.test", "SPEAKR_API_TOKEN": "t"})
    assert s.write_tools_enabled is False
    s = Settings.from_env(
        {"SPEAKR_URL": "https://s.test", "SPEAKR_API_TOKEN": "t", "SPEAKR_WRITE_TOOLS_ENABLED": "true"}
    )
    assert s.write_tools_enabled is True


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({}, "SPEAKR_MCP_HTTP_TOKEN"),
        ({"SPEAKR_MCP_HTTP_TOKEN": "short"}, "at least 32"),
        ({"SPEAKR_MCP_HTTP_TOKEN": "x" * 40}, "SPEAKR_MCP_ALLOWED_HOSTS"),
    ],
)
def test_http_fails_closed(env: dict[str, str], message: str) -> None:
    s = Settings.from_env({"SPEAKR_URL": "https://s.test", "SPEAKR_API_TOKEN": "t", **env})
    with pytest.raises(ConfigError, match=message):
        s.require_http()


def test_http_ok() -> None:
    s = Settings.from_env(
        {
            "SPEAKR_URL": "https://s.test",
            "SPEAKR_API_TOKEN": "t",
            "SPEAKR_MCP_HTTP_TOKEN": "x" * 40,
            "SPEAKR_MCP_ALLOWED_HOSTS": "mcp.lan:8000, 10.0.0.5:8000",
        }
    )
    s.require_http()
    assert s.allowed_hosts == ("mcp.lan:8000", "10.0.0.5:8000")
