from __future__ import annotations

import pytest

from speakr_mcp.config import ConfigError, Settings

from .conftest import CLIENT_SECRET, OAUTH_ENV, OAUTH_KEY, TOKEN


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


@pytest.mark.parametrize("raw", ["https://u:s3cret@speakr.example.com:99999", "ftp://u:s3cret@host", "u:s3cret@host"])
def test_bad_url_never_echoes_credentials(raw: str) -> None:
    with pytest.raises(ConfigError, match="SPEAKR_URL") as info:
        Settings.from_env({"SPEAKR_URL": raw, "SPEAKR_API_TOKEN": "t"})
    assert "s3cret" not in str(info.value)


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


def test_config_flag_needs_write_flag() -> None:
    base = {"SPEAKR_URL": "https://s.test", "SPEAKR_API_TOKEN": "t"}
    assert Settings.from_env(base).config_tools_enabled is False
    both = {**base, "SPEAKR_WRITE_TOOLS_ENABLED": "true", "SPEAKR_CONFIG_TOOLS_ENABLED": "true"}
    assert Settings.from_env(both).config_tools_enabled is True
    with pytest.raises(ConfigError, match="turn off config tools"):
        Settings.from_env({**base, "SPEAKR_CONFIG_TOOLS_ENABLED": "true"})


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


# -- oauth mode -----------------------------------------------------------------------


def oauth_env(**changes: str | None) -> dict[str, str]:
    env = dict(OAUTH_ENV)
    for name, value in changes.items():
        if value is None:
            env.pop(name, None)
        else:
            env[name] = value
    return env


def assert_no_secret(text: str) -> None:
    assert CLIENT_SECRET not in text
    assert OAUTH_KEY not in text
    assert TOKEN not in text


def test_oauth_ok_without_speakr_token() -> None:
    s = Settings.from_env(OAUTH_ENV)
    assert s.auth_mode == "oauth"
    assert s.api_token is None
    assert s.oauth is not None
    assert s.oauth.public_url == "https://mcp.example.com/speakr/acme"
    assert s.oauth.path_prefix == "/speakr/acme"
    assert s.oauth.host == "mcp.example.com"
    assert s.oauth.scopes == ("openid", "profile", "email")
    s.require_transport("http")


def test_default_mode_is_bearer() -> None:
    s = Settings.from_env({"SPEAKR_URL": "https://s.test", "SPEAKR_API_TOKEN": "t"})
    assert s.auth_mode == "bearer"
    assert s.oauth is None
    s.require_transport("stdio")


@pytest.mark.parametrize("name", [n for n in OAUTH_ENV if n != "SPEAKR_MCP_AUTH"])
def test_oauth_missing_setting_named(name: str) -> None:
    with pytest.raises(ConfigError, match=name) as info:
        Settings.from_env(oauth_env(**{name: None}))
    assert_no_secret(str(info.value))


def test_oauth_names_every_missing_setting() -> None:
    with pytest.raises(ConfigError) as info:
        Settings.from_env({"SPEAKR_MCP_AUTH": "oauth"})
    for name in OAUTH_ENV:
        if name != "SPEAKR_MCP_AUTH":
            assert name in str(info.value)


def test_oauth_short_key() -> None:
    short = "s" * 31
    with pytest.raises(ConfigError, match="at least 32 characters") as info:
        Settings.from_env(oauth_env(SPEAKR_MCP_OAUTH_KEY=short))
    assert short not in str(info.value)
    assert_no_secret(str(info.value))


@pytest.mark.parametrize("value", ["sso", "Bearer-ish", "none"])
def test_unknown_mode_lists_accepted_values(value: str) -> None:
    with pytest.raises(ConfigError, match="'bearer' or 'oauth'"):
        Settings.from_env({**OAUTH_ENV, "SPEAKR_MCP_AUTH": value})


@pytest.mark.parametrize("name", ["SPEAKR_API_TOKEN", "SPEAKR_MCP_HTTP_TOKEN"])
def test_oauth_refuses_shared_token(name: str) -> None:
    with pytest.raises(ConfigError, match=f"acts as each person.*{name}") as info:
        Settings.from_env(oauth_env(**{name: TOKEN}))
    assert_no_secret(str(info.value))


def test_oauth_refuses_stdio() -> None:
    s = Settings.from_env(OAUTH_ENV)
    with pytest.raises(ConfigError, match="--transport http"):
        s.require_transport("stdio")


def test_public_url_with_path_kept() -> None:
    s = Settings.from_env(oauth_env(SPEAKR_MCP_PUBLIC_URL="https://mcp.example.com/speakr/acme/"))
    assert s.oauth is not None
    assert s.oauth.public_url == "https://mcp.example.com/speakr/acme"


def test_public_url_without_path() -> None:
    s = Settings.from_env(oauth_env(SPEAKR_MCP_PUBLIC_URL="https://mcp.example.com"))
    assert s.oauth is not None
    assert s.oauth.path_prefix == ""


def test_public_url_plain_http_refused() -> None:
    with pytest.raises(ConfigError, match="SPEAKR_MCP_PUBLIC_URL must be an https URL"):
        Settings.from_env(oauth_env(SPEAKR_MCP_PUBLIC_URL="http://mcp.example.com/speakr/acme"))


@pytest.mark.parametrize(
    "raw",
    [
        "https://user:pw@mcp.example.com/speakr",
        "https://mcp.example.com/speakr?tenant=acme",
        "https://mcp.example.com/speakr#acme",
        "mcp.example.com/speakr",
        "/speakr/acme",
    ],
)
def test_public_url_invalid(raw: str) -> None:
    with pytest.raises(ConfigError, match="SPEAKR_MCP_PUBLIC_URL") as info:
        Settings.from_env(oauth_env(SPEAKR_MCP_PUBLIC_URL=raw))
    assert "pw" not in str(info.value)


@pytest.mark.parametrize("raw", ["https://[mcp.example.com/x", "https://mcp.example.com:99999/x"])
def test_public_url_malformed(raw: str) -> None:
    with pytest.raises(ConfigError, match="SPEAKR_MCP_PUBLIC_URL must be an https URL"):
        Settings.from_env(oauth_env(SPEAKR_MCP_PUBLIC_URL=raw))


def test_discovery_url_invalid() -> None:
    with pytest.raises(ConfigError, match="SPEAKR_MCP_OIDC_DISCOVERY_URL"):
        Settings.from_env(oauth_env(SPEAKR_MCP_OIDC_DISCOVERY_URL="sso.example.com"))


def test_oauth_scopes_override() -> None:
    s = Settings.from_env(oauth_env(SPEAKR_MCP_OIDC_SCOPES="openid email, offline_access"))
    assert s.oauth is not None
    assert s.oauth.scopes == ("openid", "email", "offline_access")


def test_oauth_secrets_not_in_repr() -> None:
    s = Settings.from_env(OAUTH_ENV)
    assert_no_secret(repr(s))
    assert_no_secret(repr(s.oauth))


def test_oauth_errors_never_carry_secrets() -> None:
    env = oauth_env(SPEAKR_MCP_PUBLIC_URL="http://x", SPEAKR_MCP_OIDC_CLIENT_ID=None, SPEAKR_API_TOKEN=TOKEN)
    with pytest.raises(ConfigError) as info:
        Settings.from_env(env)
    message = str(info.value)
    assert "SPEAKR_MCP_PUBLIC_URL" in message
    assert "SPEAKR_MCP_OIDC_CLIENT_ID" in message
    assert "SPEAKR_API_TOKEN" in message
    assert_no_secret(message)
