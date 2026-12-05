"""Streamable HTTP apps: a static bearer token (`bearer`), or per-person sign-in (`oauth`)."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import json
import logging
import os
from collections.abc import AsyncIterator
from pathlib import Path

from cryptography.fernet import Fernet
from fastmcp import FastMCP
from fastmcp.server.auth.oidc_proxy import OIDCProxy
from fastmcp.server.http import HostOriginGuardMiddleware
from key_value.aio.stores.filetree import (
    FileTreeStore,
    FileTreeV1CollectionSanitizationStrategy,
    FileTreeV1KeySanitizationStrategy,
)
from key_value.aio.wrappers.encryption import FernetEncryptionWrapper
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.routing import BaseRoute, Mount, Route
from starlette.types import ASGIApp, Receive, Scope, Send

from speakr_mcp.config import ConfigError, OAuthSettings, Settings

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
AS_METADATA = "/.well-known/oauth-authorization-server"
PROTECTED_RESOURCE = "/.well-known/oauth-protected-resource"


def derive_key(secret: str, info: bytes) -> bytes:
    """HKDF-SHA256 (RFC 5869), 32 bytes. One secret, a different `info` per use, so the keys never coincide."""
    prk = hmac.new(KEY_SALT, secret.encode(), hashlib.sha256).digest()
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()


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
        )
    except Exception as exc:
        raise ConfigError(
            f"Could not load the OIDC discovery document from SPEAKR_MCP_OIDC_DISCOVERY_URL ({type(exc).__name__}). "
            "Check the URL and that the provider is reachable from this server."
        ) from None


async def _cull_state(store: FileTreeStore) -> None:
    """FastMCP only reaps the store it creates itself, so expired sign-in state is culled here."""
    while True:
        try:
            await store.cull()
        except Exception as exc:
            log.warning("Could not cull expired sign-in state (%s)", type(exc).__name__)
        await asyncio.sleep(STATE_CULL_SECONDS)


def _route(routes: list[BaseRoute], path: str) -> Route:
    for route in routes:
        if isinstance(route, Route) and route.path == path:
            return route
    raise RuntimeError(f"FastMCP no longer serves {path}; check the route layout after upgrading it")


def build_oauth_app(mcp: FastMCP, settings: Settings) -> Starlette:
    """Attach the OIDC proxy to `mcp` and serve it under the public URL's path.

    FastMCP's app is mounted at the prefix. Its discovery documents move out of the mount:
    protected-resource metadata and RFC 8414 authorization-server metadata at the root with
    the prefix inserted, and OIDC discovery under the prefix. Nothing answers at the bare root
    `/.well-known/` paths when there is a prefix. Every URL comes from SPEAKR_MCP_PUBLIC_URL.
    """
    oauth = settings.oauth
    if settings.auth_mode != "oauth" or oauth is None:
        raise ConfigError("build_oauth_app needs SPEAKR_MCP_AUTH=oauth and its settings")
    store = open_state_store(oauth)
    mcp.auth = build_oauth_provider(oauth, store)
    inner = mcp.http_app(
        path="/mcp",
        transport="http",
        stateless_http=True,
        json_response=True,
        host_origin_protection=False,  # the outer app guards every path, metadata included
    )
    prefix = oauth.path_prefix
    routes = inner.router.routes
    as_metadata = _route(routes, AS_METADATA)
    resource_metadata = _route(routes, f"{PROTECTED_RESOURCE}{prefix}/mcp")
    health = _route(routes, "/health")
    inner.router.routes = [r for r in routes if not (isinstance(r, Route) and r.path.startswith("/.well-known/"))]

    def metadata_route(path: str, source: Route) -> Route:
        return Route(path, endpoint=source.endpoint, methods=list(source.methods or ["GET"]))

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
            metadata_route(resource_metadata.path, resource_metadata),
            metadata_route(f"{AS_METADATA}{prefix}", as_metadata),
            metadata_route(f"{prefix}/.well-known/openid-configuration", as_metadata),
            Route("/health", endpoint=health.endpoint, methods=["GET"]),
            Mount(prefix, app=inner),
        ],
        middleware=[
            Middleware(
                HostOriginGuardMiddleware,
                allowed_hosts=[oauth.host, *settings.allowed_hosts],
                # Behind the TLS proxy the request looks like http; the browser's origin is the public https one.
                allowed_origins=[oauth.origin],
                mode="strict",
            )
        ],
        lifespan=lifespan,
    )
