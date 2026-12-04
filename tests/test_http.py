"""HTTP transport: bearer token, health, Host allowlist and both protocol revisions."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
import respx
from starlette.testclient import TestClient

from speakr_mcp.client import SpeakrClient
from speakr_mcp.config import ConfigError
from speakr_mcp.http import build_http_app
from speakr_mcp.server import build_server

from .conftest import HTTP_TOKEN, make_settings

ACCEPT = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


@pytest.fixture
def http(api: respx.MockRouter) -> Iterator[TestClient]:
    settings = make_settings(http_token=HTTP_TOKEN, allowed_hosts=("testserver",))
    app = build_http_app(build_server(settings, SpeakrClient(settings)), settings)
    with TestClient(app) as client:
        yield client


def rpc(method: str, params: dict[str, Any] | None = None, id_: int = 1) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}


def auth(**extra: str) -> dict[str, str]:
    return {**ACCEPT, "Authorization": f"Bearer {HTTP_TOKEN}", **extra}


def test_refuses_without_token_config() -> None:
    settings = make_settings()
    with pytest.raises(ConfigError):
        build_http_app(build_server(settings, SpeakrClient(settings)), settings)


def test_health_is_open(http: TestClient) -> None:
    res = http.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


@pytest.mark.parametrize(
    "headers",
    [ACCEPT, {**ACCEPT, "Authorization": "Bearer wrong"}, {**ACCEPT, "Authorization": f"Basic {HTTP_TOKEN}"}],
)
def test_mcp_needs_bearer(http: TestClient, headers: dict[str, str]) -> None:
    res = http.post("/mcp", json=rpc("tools/list"), headers=headers)
    assert res.status_code == 401
    assert res.headers["www-authenticate"].startswith("Bearer")


def test_token_in_query_not_accepted(http: TestClient) -> None:
    res = http.post(f"/mcp?token={HTTP_TOKEN}", json=rpc("tools/list"), headers=ACCEPT)
    assert res.status_code == 401


def test_health_post_needs_token(http: TestClient) -> None:
    assert http.post("/health").status_code == 401


def test_unknown_host_refused(http: TestClient) -> None:
    res = http.post("/mcp", json=rpc("tools/list"), headers=auth(Host="evil.example"))
    assert res.status_code in {400, 403, 421}


@pytest.mark.parametrize("version", ["2025-11-25", "2025-06-18"])
def test_legacy_handshake(http: TestClient, version: str) -> None:
    init = rpc(
        "initialize",
        {"protocolVersion": version, "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}},
    )
    res = http.post("/mcp", json=init, headers=auth())
    assert res.status_code == 200, res.text
    assert res.json()["result"]["protocolVersion"] == version
    res = http.post("/mcp", json=rpc("tools/list", id_=2), headers=auth(**{"MCP-Protocol-Version": version}))
    assert res.status_code == 200, res.text
    names = {t["name"] for t in res.json()["result"]["tools"]}
    assert "speakr_recordings_search" in names


ENVELOPE_2026 = {
    "_meta": {
        "io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientCapabilities": {},
        "io.modelcontextprotocol/clientInfo": {"name": "t", "version": "0"},
    }
}


def test_stateless_2026_revision(http: TestClient) -> None:
    def headers(method: str) -> dict[str, str]:
        return auth(**{"MCP-Protocol-Version": "2026-07-28", "Mcp-Method": method})

    res = http.post("/mcp", json=rpc("server/discover", ENVELOPE_2026), headers=headers("server/discover"))
    assert res.status_code == 200, res.text
    assert "result" in res.json(), res.json()
    res = http.post("/mcp", json=rpc("tools/list", ENVELOPE_2026, id_=2), headers=headers("tools/list"))
    assert res.status_code == 200, res.text
    assert "speakr_inquire" in {t["name"] for t in res.json()["result"]["tools"]}
