"""Async client for the Speakr /api/v1 routes this server uses."""

from __future__ import annotations

import difflib
import time
from typing import Any

import httpx
from fastmcp.exceptions import ToolError

from speakr_mcp import __version__
from speakr_mcp.config import Settings
from speakr_mcp.errors import redirected, speakr_error, unreachable

RECORDING_NOT_FOUND = (
    "Recording {id} was not found, or this token's user cannot see it. "
    "Use speakr_recordings_search to find the right recording_id."
)
NAME_CACHE_SECONDS = 60.0
INQUIRE_TIMEOUT_SECONDS = 120.0

JSON = dict[str, Any]


def _clean_params(params: dict[str, Any] | None) -> dict[str, str] | None:
    if not params:
        return None
    out: dict[str, str] = {}
    for key, value in params.items():
        if value is None or value == "":
            continue
        if isinstance(value, bool):
            out[key] = "true" if value else "false"
        elif isinstance(value, (list, tuple)):
            if value:
                out[key] = ",".join(str(v) for v in value)
        else:
            out[key] = str(value)
    return out


class SpeakrClient:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.base_url = settings.speakr_url
        self._http = httpx.AsyncClient(
            base_url=f"{settings.speakr_url}/api/v1",
            headers={
                "Authorization": f"Bearer {settings.api_token}",
                "Accept": "application/json",
                "User-Agent": f"speakr-mcp/{__version__}",
            },
            timeout=settings.timeout_seconds,
            transport=transport,
            follow_redirects=False,
        )
        self._names: dict[str, tuple[float, list[JSON]]] = {}

    async def aclose(self) -> None:
        await self._http.aclose()

    async def request(
        self,
        method: str,
        path: str,
        *,
        scope: str,
        not_found: str = "Speakr has no such item. Check the id or name and try again.",
        params: dict[str, Any] | None = None,
        json: JSON | None = None,
        request_timeout: float | None = None,
    ) -> Any:
        try:
            response = await self._http.request(
                method,
                path,
                params=_clean_params(params),
                json=json,
                timeout=request_timeout if request_timeout is not None else httpx.USE_CLIENT_DEFAULT,
            )
        except httpx.HTTPError as exc:
            raise unreachable(self.base_url, exc) from None
        if response.is_redirect:
            raise redirected(self.base_url, response.headers.get("Location", ""))
        if response.is_success:
            if response.status_code == 204 or not response.content:
                return {}
            try:
                return response.json()
            except ValueError:
                raise ToolError(
                    f"Speakr returned a response that is not JSON (HTTP {response.status_code}). "
                    "Check SPEAKR_URL points at Speakr itself, not a login page or proxy."
                ) from None
        try:
            body = response.json()
        except ValueError:
            body = None
        raise speakr_error(
            response.status_code,
            body if isinstance(body, dict) else None,
            scope=scope,
            not_found=not_found,
            retry_after=response.headers.get("Retry-After"),
        )

    # -- Reads ---------------------------------------------------------------

    async def token_current(self) -> JSON:
        result: JSON = await self.request("GET", "/tokens/current", scope="read")
        return result

    async def capabilities(self) -> JSON:
        result: JSON = await self.request("GET", "/capabilities", scope="read")
        return result

    async def list_recordings(self, params: dict[str, Any]) -> JSON:
        result: JSON = await self.request("GET", "/recordings", scope="read", params=params)
        return result

    async def search(self, params: dict[str, Any]) -> JSON:
        result: JSON = await self.request("GET", "/search", scope="read", params=params)
        return result

    async def get_recording(self, recording_id: int, include: str | None = None) -> JSON:
        """`include` names the large text fields to return; None returns none of them."""
        params = {"include": include} if include else {"format": "minimal"}
        result: JSON = await self.request(
            "GET",
            f"/recordings/{recording_id}",
            scope="read",
            params=params,
            not_found=RECORDING_NOT_FOUND.format(id=recording_id),
        )
        return result

    async def recording_status(self, recording_id: int) -> JSON:
        result: JSON = await self.request(
            "GET",
            f"/recordings/{recording_id}/status",
            scope="read",
            not_found=RECORDING_NOT_FOUND.format(id=recording_id),
        )
        return result

    async def recording_speakers(self, recording_id: int) -> JSON:
        result: JSON = await self.request(
            "GET",
            f"/recordings/{recording_id}/speakers",
            scope="read",
            not_found=RECORDING_NOT_FOUND.format(id=recording_id),
        )
        return result

    async def transcript(self, recording_id: int, params: dict[str, Any]) -> JSON:
        result: JSON = await self.request(
            "GET",
            f"/recordings/{recording_id}/transcript",
            scope="read",
            params=params,
            not_found=RECORDING_NOT_FOUND.format(id=recording_id),
        )
        return result

    async def speakers(self) -> list[JSON]:
        result = await self.request("GET", "/speakers", scope="read")
        speakers: list[JSON] = result.get("speakers", []) if isinstance(result, dict) else []
        return speakers

    async def tags(self, *, fresh: bool = False) -> list[JSON]:
        return await self._cached("tags", "/tags", fresh=fresh)

    async def folders(self, *, fresh: bool = False) -> list[JSON]:
        return await self._cached("folders", "/folders", fresh=fresh)

    async def _cached(self, key: str, path: str, *, fresh: bool) -> list[JSON]:
        now = time.monotonic()
        hit = self._names.get(key)
        if hit and not fresh and now - hit[0] < NAME_CACHE_SECONDS:
            return hit[1]
        result = await self.request("GET", path, scope="read")
        items: list[JSON]
        if isinstance(result, list):
            items = result
        elif isinstance(result, dict):
            items = result.get(key, [])
        else:
            items = []
        self._names[key] = (now, items)
        return items

    async def inquire(self, body: JSON) -> JSON:
        result: JSON = await self.request(
            "POST", "/inquire", scope="process", json=body, request_timeout=INQUIRE_TIMEOUT_SECONDS
        )
        return result

    # -- Writes --------------------------------------------------------------

    async def update_recording(self, recording_id: int, body: JSON) -> JSON:
        result: JSON = await self.request(
            "PATCH",
            f"/recordings/{recording_id}",
            scope="write",
            json=body,
            not_found=RECORDING_NOT_FOUND.format(id=recording_id),
        )
        return result

    async def add_tags(self, recording_id: int, tag_ids: list[int]) -> JSON:
        result: JSON = await self.request(
            "POST",
            f"/recordings/{recording_id}/tags",
            scope="write",
            json={"tag_ids": tag_ids},
            not_found=RECORDING_NOT_FOUND.format(id=recording_id),
        )
        return result

    async def remove_tag(self, recording_id: int, tag_id: int) -> None:
        await self.request(
            "DELETE",
            f"/recordings/{recording_id}/tags/{tag_id}",
            scope="write",
            not_found=RECORDING_NOT_FOUND.format(id=recording_id),
        )

    async def process(self, recording_id: int, action: str, body: JSON) -> JSON:
        result: JSON = await self.request(
            "POST",
            f"/recordings/{recording_id}/{action}",
            scope="process",
            json=body,
            not_found=RECORDING_NOT_FOUND.format(id=recording_id),
        )
        return result

    # -- Names in, ids inside ------------------------------------------------

    async def resolve_tags(self, names: list[str]) -> list[int]:
        return await self._resolve("tag", names, await self.tags())

    async def resolve_folders(self, names: list[str]) -> list[int]:
        folders = await self.folders()
        if names and not folders:
            raise ToolError(
                "Speakr has no folders (or folders are turned off on this instance). Drop the folder filter."
            )
        return await self._resolve("folder", names, folders)

    async def _resolve(self, kind: str, names: list[str], items: list[JSON]) -> list[int]:
        by_name: dict[str, list[int]] = {}
        for item in items:
            by_name.setdefault(str(item.get("name", "")).casefold(), []).append(int(item["id"]))
        ids: list[int] = []
        for name in names:
            matches = by_name.get(name.strip().casefold())
            if not matches:
                known = [str(i.get("name")) for i in items]
                close = difflib.get_close_matches(name, known, n=5, cutoff=0.4)
                hint = f" Closest: {', '.join(close)}." if close else ""
                raise ToolError(f"No {kind} named {name!r}.{hint} Use speakr_{kind}s_list to see every {kind}.")
            if len(matches) > 1:
                raise ToolError(
                    f"More than one {kind} is named {name!r} (ids {', '.join(map(str, matches))}), "
                    "for example a personal and a group one. Rename one in Speakr to tell them apart."
                )
            ids.append(matches[0])
        return ids
