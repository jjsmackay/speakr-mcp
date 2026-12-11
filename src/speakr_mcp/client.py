"""Async client for the Speakr /api/v1 routes this server uses."""

from __future__ import annotations

import difflib
import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_access_token

from speakr_mcp import __version__
from speakr_mcp.config import ConfigError, Settings
from speakr_mcp.errors import redirected, speakr_error, unreachable

RECORDING_NOT_FOUND = (
    "Recording {id} was not found, or this token's user cannot see it. "
    "Use speakr_recordings_search to find the right recording_id."
)
NAME_CACHE_SECONDS = 60.0
INQUIRE_TIMEOUT_SECONDS = 120.0

JSON = dict[str, Any]
SHARING_FIELDS = frozenset({"group_id", "auto_share_on_apply", "share_with_group_lead"})
SHARED_PERSON = "-"


@dataclass(frozen=True)
class Caller:
    """Who a Speakr call acts as: the bearer to send and the key for their name cache."""

    token: str = field(repr=False)
    person: str


CallerSource = Callable[[], Caller]


def configured_caller(token: str) -> CallerSource:
    """stdio and `bearer` mode: every call acts as the one configured Speakr token."""
    caller = Caller(token=token, person=SHARED_PERSON)
    return lambda: caller


def signed_in_caller() -> Caller:
    """`oauth` mode: the upstream access token of the person on this request."""
    access = get_access_token()
    if access is None or not access.token:
        raise ToolError("This request carries no sign-in. Reconnect the MCP client and sign in again.")
    sub = access.subject or (access.claims or {}).get("sub")
    # Without a subject, key the cache by the token itself: never shared, at worst a cache miss after refresh.
    person = f"sub:{sub}" if sub else "token:" + hashlib.sha256(access.token.encode()).hexdigest()
    return Caller(token=access.token, person=person)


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


def _new_http(settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    # No default Authorization header: each request carries its caller's bearer,
    # so a missing per-request token can't fall back to a shared one.
    return httpx.AsyncClient(
        base_url=f"{settings.speakr_url}/api/v1",
        headers={
            "Accept": "application/json",
            "User-Agent": f"speakr-mcp/{__version__}",
        },
        timeout=settings.timeout_seconds,
        transport=transport,
        follow_redirects=False,
    )


class SpeakrClient:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.base_url = settings.speakr_url
        self._client_id = settings.oauth.client_id if settings.oauth else None
        self._caller: CallerSource
        if settings.oauth is not None:
            self._caller = signed_in_caller
        elif settings.api_token:
            self._caller = configured_caller(settings.api_token)
        else:
            raise ConfigError("SPEAKR_API_TOKEN is required unless SPEAKR_MCP_AUTH=oauth")
        self._http = _new_http(settings, transport)
        self._names: dict[tuple[str, str], tuple[float, list[JSON]]] = {}

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        """One HTTP exchange. No answer and a redirect become tool errors; any other status is returned."""
        try:
            response = await self._http.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise unreachable(self.base_url, exc) from None
        if response.is_redirect:
            raise redirected(self.base_url, response.headers.get("Location", ""))
        return response

    async def get_unauthenticated(self, path: str) -> httpx.Response:
        """A GET with no credentials at all, for public routes such as the SSO status."""
        return await self._send("GET", path)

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
        caller: Caller | None = None,
    ) -> Any:
        """`caller` defaults to whoever this request acts as; pass one already resolved to reuse it."""
        caller = caller if caller is not None else self._caller()
        response = await self._send(
            method,
            path,
            params=_clean_params(params),
            json=json,
            headers={"Authorization": f"Bearer {caller.token}"},
            timeout=request_timeout if request_timeout is not None else httpx.USE_CLIENT_DEFAULT,
        )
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
            client_id=self._client_id,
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

    async def transcription(self) -> JSON:
        """The active transcription connector, its capability flags, models and default model."""
        result: JSON = await self.request(
            "GET",
            "/transcription",
            scope="read",
            not_found="This Speakr has no /api/v1/transcription route, so it is older than this tool needs. Upgrade Speakr.",
        )
        return result

    async def me(self, *, fresh: bool = False) -> JSON:
        """The caller's profile and group memberships, cached per person like tags and folders."""
        profile = await self._cached(
            "me", "/users/me", fresh=fresh, unwrap=lambda r: [r if isinstance(r, dict) else {}]
        )
        return profile[0]

    async def count_recordings(self, tag_id: int) -> int:
        """How many recordings carry a tag, from the total of a one-item recordings page."""
        result = await self.request(
            "GET", "/recordings", scope="read", params={"tag_id": tag_id, "per_page": 1, "page": 1}
        )
        pagination = result.get("pagination") or {} if isinstance(result, dict) else {}
        total = pagination.get("total")
        return int(total) if isinstance(total, int) else 0

    async def _cached(
        self, kind: str, path: str, *, fresh: bool, unwrap: Callable[[Any], list[JSON]] | None = None
    ) -> list[JSON]:
        """Tags, folders and the profile, cached per person: one person's names never resolve another's."""
        caller = self._caller()
        cache_key = (caller.person, kind)
        now = time.monotonic()
        hit = self._names.get(cache_key)
        if hit and not fresh and now - hit[0] < NAME_CACHE_SECONDS:
            return hit[1]
        result = await self.request("GET", path, scope="read", caller=caller)
        items: list[JSON]
        if unwrap is not None:
            items = unwrap(result)
        elif isinstance(result, list):
            items = result
        elif isinstance(result, dict):
            items = result.get(kind, [])
        else:
            items = []
        # Drop expired entries on write, so people who signed in once don't stay in memory.
        self._names = {k: v for k, v in self._names.items() if now - v[0] < NAME_CACHE_SECONDS}
        self._names[cache_key] = (now, items)
        return items

    def forget(self, kind: str) -> None:
        """Drop this person's cached tags or folders, so a name just created resolves at once."""
        self._names.pop((self._caller().person, kind), None)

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

    @staticmethod
    def _config_scope(body: JSON | None) -> str:
        """`share` when the body changes who a folder or tag shares with, else `write`."""
        return "share" if SHARING_FIELDS & set(body or {}) else "write"

    async def create_tag(self, name: str, body: JSON | None = None) -> JSON:
        """A personal tag, or a group tag when `body` carries a group_id. Speakr refuses a duplicate personal name."""
        result: JSON = await self.request(
            "POST", "/tags", scope=self._config_scope(body), json={**(body or {}), "name": name}
        )
        return result

    async def update_tag(self, tag_id: int, body: JSON) -> JSON:
        result: JSON = await self.request(
            "PUT",
            f"/tags/{tag_id}",
            scope=self._config_scope(body),
            json=body,
            not_found="Speakr has no such tag, or this user cannot edit it. Use speakr_tags_list to see the tags.",
        )
        return result

    async def create_folder(self, name: str, body: JSON | None = None) -> JSON:
        result: JSON = await self.request(
            "POST", "/folders", scope=self._config_scope(body), json={**(body or {}), "name": name}
        )
        return result

    async def update_folder(self, folder_id: int, body: JSON) -> JSON:
        result: JSON = await self.request(
            "PATCH",
            f"/folders/{folder_id}",
            scope=self._config_scope(body),
            json=body,
            not_found="Speakr has no such folder, or this user cannot edit it. Use speakr_folders_list to see the folders.",
        )
        return result

    async def assign_speakers(self, recording_id: int, speaker_map: dict[str, str]) -> JSON:
        """Name speakers by their current value in the transcript. Never queues a summary."""
        result: JSON = await self.request(
            "PUT",
            f"/recordings/{recording_id}/speakers/assign",
            scope="write",
            json={"speaker_map": speaker_map, "regenerate_summary": False},
            not_found=RECORDING_NOT_FOUND.format(id=recording_id),
        )
        return result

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
            raise ToolError("Speakr has no folders (or folders are turned off on this instance). Leave the folder out.")
        return await self._resolve("folder", names, folders)

    async def resolve_admin_group(self, name: str) -> int:
        """A group's id from its name, for a group the caller administers.

        Speakr would refuse a non-admin with a vaguer 403, so refuse here, before any write,
        and list the groups the caller does administer.
        """
        memberships: list[JSON] = (await self.me()).get("group_memberships") or []
        admin = [m for m in memberships if str(m.get("role")) == "admin"]
        administered = ", ".join(sorted(str(m.get("group_name")) for m in admin)) or "none"
        matches = [m for m in memberships if str(m.get("group_name", "")).casefold() == name.strip().casefold()]
        if not matches:
            known = [str(m.get("group_name")) for m in memberships]
            close = difflib.get_close_matches(name, known, n=5, cutoff=0.4)
            hint = f" Closest: {', '.join(close)}." if close else ""
            raise ToolError(
                f"No group named {name!r}.{hint} Groups you administer: {administered}. "
                "speakr_settings_get lists every group you belong to."
            )
        admin_matches = [m for m in matches if str(m.get("role")) == "admin"]
        if not admin_matches:
            raise ToolError(
                f"You are a member of group {name!r} but not an admin, and only a group admin can put a folder "
                f"or tag in it. Groups you administer: {administered}."
            )
        return int(admin_matches[0]["group_id"])

    async def missing_tags(self, names: list[str]) -> list[str]:
        """The names no tag has, once each, in the order given."""
        known = {str(t.get("name", "")).casefold() for t in await self.tags()}
        missing: dict[str, str] = {}
        for name in names:
            key = name.strip().casefold()
            if key not in known:
                missing.setdefault(key, name.strip())
        return list(missing.values())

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
