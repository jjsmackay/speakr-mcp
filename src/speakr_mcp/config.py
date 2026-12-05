"""Settings from the environment. Secrets never appear in repr or errors."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlparse

TRUE_VALUES = {"1", "true", "yes", "on"}

AuthMode = Literal["bearer", "oauth"]
DEFAULT_OIDC_SCOPES = ("openid", "profile", "email")
MIN_SECRET_LENGTH = 32

OAUTH_REQUIRED = (
    "SPEAKR_URL",
    "SPEAKR_MCP_PUBLIC_URL",
    "SPEAKR_MCP_OIDC_DISCOVERY_URL",
    "SPEAKR_MCP_OIDC_CLIENT_ID",
    "SPEAKR_MCP_OIDC_CLIENT_SECRET",
    "SPEAKR_MCP_OAUTH_KEY",
    "SPEAKR_MCP_STATE_DIR",
)


class ConfigError(Exception):
    """Configuration is missing or invalid. The server must not start."""


def _flag(value: str | None) -> bool:
    return (value or "").strip().lower() in TRUE_VALUES


def _normalise_url(raw: str) -> str:
    url = raw.strip().rstrip("/")
    if url.endswith("/api/v1"):
        url = url[: -len("/api/v1")]
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ConfigError(f"SPEAKR_URL must be an http(s) URL such as https://speakr.example.com, got {raw!r}")
    if parsed.query or parsed.fragment or parsed.username or parsed.password:
        raise ConfigError("SPEAKR_URL must not carry credentials, a query string or a fragment")
    return url


def _public_url(raw: str) -> str:
    """An absolute https URL that may carry a path. The value is never echoed: it could hold credentials."""
    url = raw.strip().rstrip("/")
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ConfigError(
            "SPEAKR_MCP_PUBLIC_URL must be an https URL, such as https://mcp.example.com/speakr. "
            "Put a TLS proxy in front of the server; plain http is refused"
        )
    if parsed.query or parsed.fragment or parsed.username or parsed.password or parsed.params:
        raise ConfigError("SPEAKR_MCP_PUBLIC_URL must not carry credentials, a query string or a fragment")
    return url


def _discovery_url(raw: str) -> str:
    url = raw.strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ConfigError(
            "SPEAKR_MCP_OIDC_DISCOVERY_URL must be the provider's discovery URL, such as "
            "https://sso.example.com/realms/acme/.well-known/openid-configuration"
        )
    if parsed.username or parsed.password or parsed.fragment:
        raise ConfigError("SPEAKR_MCP_OIDC_DISCOVERY_URL must not carry credentials or a fragment")
    return url


@dataclass(frozen=True)
class OAuthSettings:
    """Settings for `oauth` mode. The client secret and the OAuth key stay out of repr."""

    public_url: str
    discovery_url: str
    client_id: str
    client_secret: str = field(repr=False)
    oauth_key: str = field(repr=False)
    state_dir: str
    scopes: tuple[str, ...] = DEFAULT_OIDC_SCOPES

    @property
    def path_prefix(self) -> str:
        """The public URL's path without a trailing slash: "/speakr/acme", or "" at the root."""
        return urlparse(self.public_url).path.rstrip("/")

    @property
    def host(self) -> str:
        return urlparse(self.public_url).hostname or ""

    @property
    def origin(self) -> str:
        parsed = urlparse(self.public_url)
        return f"{parsed.scheme}://{parsed.netloc}"


def _oauth_from_env(env: Mapping[str, str]) -> OAuthSettings:
    def get(name: str) -> str:
        return env.get(name, "").strip()

    problems: list[str] = []
    missing = [name for name in OAUTH_REQUIRED if not get(name)]
    if missing:
        problems.append(f"Missing required environment variable(s) for oauth mode: {', '.join(missing)}")
    shared = [name for name in ("SPEAKR_API_TOKEN", "SPEAKR_MCP_HTTP_TOKEN") if get(name)]
    if shared:
        problems.append(
            "oauth mode acts as each person who signs in, so no shared token may stand in for them. "
            f"Remove {', '.join(shared)}"
        )
    key = get("SPEAKR_MCP_OAUTH_KEY")
    if key and len(key) < MIN_SECRET_LENGTH:
        problems.append(f"SPEAKR_MCP_OAUTH_KEY must be at least {MIN_SECRET_LENGTH} characters")
    public_url = discovery_url = ""
    try:
        public_url = _public_url(get("SPEAKR_MCP_PUBLIC_URL")) if get("SPEAKR_MCP_PUBLIC_URL") else ""
    except ConfigError as exc:
        problems.append(str(exc))
    try:
        discovery_url = (
            _discovery_url(get("SPEAKR_MCP_OIDC_DISCOVERY_URL")) if get("SPEAKR_MCP_OIDC_DISCOVERY_URL") else ""
        )
    except ConfigError as exc:
        problems.append(str(exc))
    if problems:
        raise ConfigError(". ".join(problems) + ".")

    scopes = tuple(s for s in re.split(r"[\s,]+", get("SPEAKR_MCP_OIDC_SCOPES")) if s) or DEFAULT_OIDC_SCOPES
    return OAuthSettings(
        public_url=public_url,
        discovery_url=discovery_url,
        client_id=get("SPEAKR_MCP_OIDC_CLIENT_ID"),
        client_secret=get("SPEAKR_MCP_OIDC_CLIENT_SECRET"),
        oauth_key=key,
        state_dir=get("SPEAKR_MCP_STATE_DIR"),
        scopes=scopes,
    )


@dataclass(frozen=True)
class Settings:
    speakr_url: str
    api_token: str | None = field(default=None, repr=False)
    write_tools_enabled: bool = False
    http_token: str | None = field(default=None, repr=False)
    allowed_hosts: tuple[str, ...] = ()
    timeout_seconds: float = 30.0
    auth_mode: AuthMode = "bearer"
    oauth: OAuthSettings | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env
        mode = env.get("SPEAKR_MCP_AUTH", "").strip().lower() or "bearer"
        oauth: OAuthSettings | None = None
        if mode == "oauth":
            oauth = _oauth_from_env(env)
        elif mode == "bearer":
            missing = [name for name in ("SPEAKR_URL", "SPEAKR_API_TOKEN") if not env.get(name, "").strip()]
            if missing:
                raise ConfigError(f"Missing required environment variable(s): {', '.join(missing)}")
        else:
            raise ConfigError(f"SPEAKR_MCP_AUTH must be 'bearer' or 'oauth', got {mode!r}")
        hosts = tuple(h.strip() for h in env.get("SPEAKR_MCP_ALLOWED_HOSTS", "").split(",") if h.strip())
        timeout_raw = env.get("SPEAKR_TIMEOUT_SECONDS", "30")
        try:
            timeout = float(timeout_raw)
        except ValueError as exc:
            raise ConfigError(f"SPEAKR_TIMEOUT_SECONDS must be a number, got {timeout_raw!r}") from exc
        return cls(
            speakr_url=_normalise_url(env["SPEAKR_URL"]),
            api_token=(env.get("SPEAKR_API_TOKEN") or "").strip() or None,
            write_tools_enabled=_flag(env.get("SPEAKR_WRITE_TOOLS_ENABLED")),
            http_token=(env.get("SPEAKR_MCP_HTTP_TOKEN") or "").strip() or None,
            allowed_hosts=hosts,
            timeout_seconds=timeout,
            auth_mode="oauth" if oauth else "bearer",
            oauth=oauth,
        )

    def require_transport(self, transport: str) -> None:
        """`oauth` mode signs people in through a browser, so it needs the HTTP transport."""
        if self.auth_mode == "oauth" and transport != "http":
            raise ConfigError("SPEAKR_MCP_AUTH=oauth needs --transport http; stdio has no sign-in")

    def require_http(self) -> None:
        """HTTP `bearer` mode fails closed: no bearer token or Host allowlist, no server."""
        if not self.http_token:
            raise ConfigError(
                "HTTP mode needs SPEAKR_MCP_HTTP_TOKEN (a long random string clients send as a bearer token)"
            )
        if len(self.http_token) < MIN_SECRET_LENGTH:
            raise ConfigError(f"SPEAKR_MCP_HTTP_TOKEN must be at least {MIN_SECRET_LENGTH} characters")
        if not self.allowed_hosts:
            raise ConfigError(
                "HTTP mode needs SPEAKR_MCP_ALLOWED_HOSTS, the Host header values clients use "
                "(for example speakr-mcp.lan:8000,10.0.0.5:8000)"
            )
