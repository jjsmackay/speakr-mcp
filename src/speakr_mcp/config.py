"""Settings from the environment. Secrets never appear in repr or errors."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlparse

TRUE_VALUES = {"1", "true", "yes", "on"}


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


@dataclass(frozen=True)
class Settings:
    speakr_url: str
    api_token: str = field(repr=False)
    write_tools_enabled: bool = False
    http_token: str | None = field(default=None, repr=False)
    allowed_hosts: tuple[str, ...] = ()
    timeout_seconds: float = 30.0

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env
        missing = [name for name in ("SPEAKR_URL", "SPEAKR_API_TOKEN") if not env.get(name, "").strip()]
        if missing:
            raise ConfigError(f"Missing required environment variable(s): {', '.join(missing)}")
        hosts = tuple(h.strip() for h in env.get("SPEAKR_MCP_ALLOWED_HOSTS", "").split(",") if h.strip())
        timeout_raw = env.get("SPEAKR_TIMEOUT_SECONDS", "30")
        try:
            timeout = float(timeout_raw)
        except ValueError as exc:
            raise ConfigError(f"SPEAKR_TIMEOUT_SECONDS must be a number, got {timeout_raw!r}") from exc
        return cls(
            speakr_url=_normalise_url(env["SPEAKR_URL"]),
            api_token=env["SPEAKR_API_TOKEN"].strip(),
            write_tools_enabled=_flag(env.get("SPEAKR_WRITE_TOOLS_ENABLED")),
            http_token=(env.get("SPEAKR_MCP_HTTP_TOKEN") or "").strip() or None,
            allowed_hosts=hosts,
            timeout_seconds=timeout,
        )

    def require_http(self) -> None:
        """HTTP mode fails closed: no bearer token or Host allowlist, no server."""
        if not self.http_token:
            raise ConfigError(
                "HTTP mode needs SPEAKR_MCP_HTTP_TOKEN (a long random string clients send as a bearer token)"
            )
        if len(self.http_token) < 32:
            raise ConfigError("SPEAKR_MCP_HTTP_TOKEN must be at least 32 characters")
        if not self.allowed_hosts:
            raise ConfigError(
                "HTTP mode needs SPEAKR_MCP_ALLOWED_HOSTS, the Host header values clients use "
                "(for example speakr-mcp.lan:8000,10.0.0.5:8000)"
            )
