"""Streamable HTTP apps: a static bearer token (`bearer`), or per-person sign-in (`oauth`)."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hmac
import json
import logging
import os
from collections.abc import AsyncIterator, Collection, Sequence
from pathlib import Path

import httpx2
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastmcp import FastMCP
from fastmcp.server.auth.oidc_proxy import OIDCProxy
from fastmcp.server.http import HostOriginGuardMiddleware
from key_value.aio.stores.filetree import (
    FileTreeStore,
    FileTreeV1CollectionSanitizationStrategy,
    FileTreeV1KeySanitizationStrategy,
)
from key_value.aio.wrappers.encryption import FernetEncryptionWrapper
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.datastructures import Headers
from starlette.middleware import Middleware
from starlette.responses import Response
from starlette.routing import Mount, Route
from starlette.types import ASGIApp, Receive, Scope, Send

from speakr_mcp.config import ConfigError, OAuthSettings, Settings
from speakr_mcp.server import health

log = logging.getLogger("speakr_mcp")

OPEN_PATHS = frozenset({"/health"})


class BearerAuth:
    """Every request except GET /health needs `Authorization: Bearer <token>`."""

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app = app
        self._token = token.encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or (scope["path"] in OPEN_PATHS and scope["method"] == "GET"):
            await self.app(scope, receive, send)
            return
        header = b""
        for name, value in scope.get("headers", []):
            if name == b"authorization":
                header = value
                break
        scheme, _, presented = header.partition(b" ")
        if scheme.lower() == b"bearer" and presented and hmac.compare_digest(presented.strip(), self._token):
            await self.app(scope, receive, send)
            return
        body = json.dumps({"error": "unauthorized", "message": "Send Authorization: Bearer <token>."}).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 401,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"www-authenticate", b'Bearer realm="speakr-mcp"'),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


def build_http_app(mcp: FastMCP, settings: Settings) -> Starlette:
    settings.require_http()
    token = settings.http_token or ""  # require_http() guarantees a value
    return mcp.http_app(
        path="/mcp",
        transport="http",
        stateless_http=True,
        json_response=True,
        host_origin_protection=True,
        allowed_hosts=list(settings.allowed_hosts),
        middleware=[Middleware(BearerAuth, token=token)],
    )


# -- oauth mode ------------------------------------------------------------------------

KEY_SALT = b"speakr-mcp oauth"
JWT_KEY_INFO = b"speakr-mcp jwt signing key v1"
STATE_KEY_INFO = b"speakr-mcp state encryption key v1"
STATE_CULL_SECONDS = 3600.0
TOKEN_REFRESH_MARGIN_SECONDS = 60
MAX_CAUSE = 200
MIN_REDACTABLE = 8
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
AS_METADATA = "/.well-known/oauth-authorization-server"
OIDC_DISCOVERY = "/.well-known/openid-configuration"


def derive_key(secret: str, info: bytes) -> bytes:
    """HKDF-SHA256 (RFC 5869), 32 bytes. One secret, a different `info` per use, so the keys never coincide."""
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=KEY_SALT, info=info).derive(secret.encode())


def open_state_store(oauth: OAuthSettings) -> FileTreeStore:
    """The on-disk store under SPEAKR_MCP_STATE_DIR. It holds only what the encryption wrapper wrote."""
    directory = Path(oauth.state_dir)
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ConfigError(f"SPEAKR_MCP_STATE_DIR {directory} can't be created ({type(exc).__name__})") from None
    if not os.access(directory, os.W_OK | os.X_OK):
        raise ConfigError(f"SPEAKR_MCP_STATE_DIR {directory} is not writable by this user")
    return FileTreeStore(
        data_directory=directory,
        key_sanitization_strategy=FileTreeV1KeySanitizationStrategy(directory),
        collection_sanitization_strategy=FileTreeV1CollectionSanitizationStrategy(directory),
    )


def build_oauth_provider(oauth: OAuthSettings, store: FileTreeStore) -> OIDCProxy:
    """The MCP authorization server in front of the OIDC provider. Fetches the discovery document."""
    fernet = Fernet(base64.urlsafe_b64encode(derive_key(oauth.oauth_key, STATE_KEY_INFO)))
    # A value written under another key fails to decrypt and reads as missing: a new key signs everyone out.
    storage = FernetEncryptionWrapper(key_value=store, fernet=fernet, raise_on_decryption_error=False)
    try:
        return OIDCProxy(
            config_url=oauth.discovery_url,
            client_id=oauth.client_id,
            client_secret=oauth.client_secret,
            base_url=oauth.public_url,
            client_storage=storage,
            jwt_signing_key=derive_key(oauth.oauth_key, JWT_KEY_INFO),
            valid_scopes=list(oauth.scopes),
            # The provider always gets the configured scopes, even when an MCP client asks for none.
            extra_authorize_params={"scope": " ".join(oauth.scopes)},
            require_authorization_consent=True,
            # Refresh the upstream token when it has under a minute left, so a tool call never carries a stale one.
            token_expiry_threshold_seconds=TOKEN_REFRESH_MARGIN_SECONDS,
        )
    except httpx2.HTTPStatusError as exc:
        status = exc.response.status_code
        fix = (
            "It redirects; set it to the address it redirects to"
            if 300 <= status < 400
            else "Check it is the provider's discovery document"
        )
        raise ConfigError(f"SPEAKR_MCP_OIDC_DISCOVERY_URL answered HTTP {status}. {fix}.") from None
    except (httpx2.RequestError, OSError) as exc:
        raise ConfigError(
            f"Could not load the OIDC discovery document from SPEAKR_MCP_OIDC_DISCOVERY_URL ({type(exc).__name__}). "
            "Check the URL and that the provider is reachable from this server."
        ) from None
    except Exception as exc:
        raise ConfigError(
            "The OIDC discovery document from SPEAKR_MCP_OIDC_DISCOVERY_URL could not be used "
            f"({_cause(exc, oauth)}). Check the URL names the provider's discovery document."
        ) from None


def _cause(exc: Exception, oauth: OAuthSettings) -> str:
    """`Type: short description` of `exc`, never carrying the client secret or the OAuth key.

    Longer secrets are redacted first, so one that contains the other leaves nothing behind. A secret
    too short to redact safely (it would match ordinary text) leaves out the description: type only.
    """
    name = type(exc).__name__
    secrets = sorted((s for s in (oauth.client_secret, oauth.oauth_key) if s), key=len, reverse=True)
    if any(len(secret) < MIN_REDACTABLE for secret in secrets):
        return name
    if isinstance(exc, ValidationError):
        text = "; ".join(f"{'.'.join(str(p) for p in e['loc']) or 'document'}: {e['msg']}" for e in exc.errors())
    else:
        text = str(exc)
    for secret in secrets:
        text = text.replace(secret, "***")
    text = text if len(text) <= MAX_CAUSE else text[: MAX_CAUSE - 1] + "…"
    return f"{name}: {text}"


async def _cull_state(store: FileTreeStore) -> None:
    """FastMCP only reaps the store it creates itself, so expired sign-in state is culled here."""
    while True:
        try:
            await store.cull()
        except Exception as exc:
            log.warning("Could not cull expired sign-in state (%s)", type(exc).__name__)
        await asyncio.sleep(STATE_CULL_SECONDS)


def _split_host(value: str) -> tuple[str, str | None]:
    """A Host header value as (lower-case host, port or None). IPv6 literals lose their brackets."""
    value = value.strip().lower()
    if value.startswith("["):
        host, _, rest = value[1:].partition("]")
        return host, rest[1:] if rest.startswith(":") else None
    if value.count(":") == 1:
        host, _, port = value.partition(":")
        return host, port
    return value, None


class StrictHostGuard:
    """`oauth` mode: the Host header must name the public host or one of SPEAKR_MCP_ALLOWED_HOSTS.

    An entry with a port matches only that port; one without matches any port. Loopback names
    are not allowed by default, except on GET or HEAD of the health paths for the container health check.
    """

    def __init__(self, app: ASGIApp, allowed_hosts: Sequence[str], health_paths: Collection[str]) -> None:
        self.app = app
        self._allowed = [_split_host(h) for h in allowed_hosts]
        self._health_paths = frozenset(health_paths)

    def _host_allowed(self, scope: Scope) -> bool:
        host, port = _split_host(Headers(scope=scope).get("host", ""))
        if any(host == name and expected in (None, port) for name, expected in self._allowed):
            return True
        return scope["method"] in {"GET", "HEAD"} and scope["path"] in self._health_paths and host in LOOPBACK_HOSTS

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or self._host_allowed(scope):
            await self.app(scope, receive, send)
            return
        await Response("Misdirected Request", status_code=421)(scope, receive, send)


def build_oauth_app(mcp: FastMCP, settings: Settings) -> Starlette:
    """Attach the OIDC proxy to `mcp` and serve it under the public URL's path.

    FastMCP's app is mounted at the prefix. Its discovery documents move out of the mount:
    protected-resource metadata and RFC 8414 authorization-server metadata at the root with
    the prefix inserted, and OIDC discovery under the prefix. Nothing answers at the bare root
    `/.well-known/` paths when there is a prefix. Every URL comes from SPEAKR_MCP_PUBLIC_URL.
    """
    oauth = settings.oauth
    if oauth is None:
        raise ConfigError("build_oauth_app needs SPEAKR_MCP_AUTH=oauth and its settings")
    store = open_state_store(oauth)
    provider = build_oauth_provider(oauth, store)
    mcp.auth = provider
    inner = mcp.http_app(
        path="/mcp",
        transport="http",
        stateless_http=True,
        json_response=True,
        host_origin_protection=False,  # the outer app guards every path, metadata included
    )
    # The mounted copies of the discovery documents would answer at <prefix>/.well-known/...
    inner.router.routes = [
        r for r in inner.router.routes if not (isinstance(r, Route) and r.path.startswith("/.well-known/"))
    ]
    prefix = oauth.path_prefix
    # FastMCP's root-level discovery routes, less its OIDC aliases: those go under the prefix instead.
    well_known = [r for r in provider.get_well_known_routes(mcp_path="/mcp") if not r.path.startswith(OIDC_DISCOVERY)]
    as_metadata = next((r for r in well_known if r.path == f"{AS_METADATA}{prefix}"), None)
    if as_metadata is None:
        raise RuntimeError(f"FastMCP no longer serves {AS_METADATA}{prefix}; check the routes after upgrading it")

    @contextlib.asynccontextmanager
    async def lifespan(_: Starlette) -> AsyncIterator[None]:
        culler = asyncio.create_task(_cull_state(store))
        try:
            async with inner.lifespan(inner):
                yield
        finally:
            culler.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await culler

    return Starlette(
        routes=[
            *well_known,
            Route(f"{prefix}{OIDC_DISCOVERY}", endpoint=as_metadata.endpoint, methods=list(as_metadata.methods or [])),
            Route("/health", endpoint=health, methods=["GET"]),
            Mount(prefix, app=inner),
        ],
        middleware=[
            Middleware(
                StrictHostGuard,
                # The public host on any port: the TLS proxy may or may not pass the port on.
                allowed_hosts=[oauth.host, *settings.allowed_hosts],
                health_paths={"/health", f"{prefix}/health"},
            ),
            # FastMCP's guard for Origin only: its Host allowlist always admits loopback names, so StrictHostGuard
            # checks Host and this one is told every host is fine.
            Middleware(
                HostOriginGuardMiddleware,
                allowed_hosts=["*"],
                # Behind the TLS proxy the request looks like http; the browser's origin is the public https one.
                allowed_origins=[oauth.origin],
                mode="strict",
            ),
        ],
        lifespan=lifespan,
    )
