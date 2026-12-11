"""Turn Speakr API failures into tool errors the model can act on."""

from __future__ import annotations

from urllib.parse import urlsplit

from fastmcp.exceptions import ToolError

MAX_DETAIL = 300

# 400 codes with a fix the agent can apply, rather than Speakr's own wording.
BAD_REQUEST_FIXES = {
    "invalid_meeting_date": (
        "Speakr rejected the meeting date. Pass a date such as 2026-12-09, a date-time with an offset "
        'such as 2026-12-09T08:00:00+10:00, or "" to clear it.'
    ),
    "transcript_not_ready_for_edit": (
        "The recording is still being transcribed, so its speakers can't be named yet. "
        "Wait until speakr_recording_get shows it finished, then try again."
    ),
}

# Speakr's codes for a group change by someone who isn't an admin of the group.
GROUP_ADMIN_CODES = frozenset(
    {
        "group_folder_create_admin_only",
        "group_folder_edit_admin_only",
        "group_tag_create_admin_only",
        "group_tag_edit_admin_only",
    }
)
# Speakr's codes for a refusal because a feature is off on the instance.
FEATURE_OFF_CODES = frozenset({"folders_disabled", "group_folders_require_internal_sharing"})

REPLACE_CREDENTIAL_HINT = (
    "Create a new token in Speakr under Account settings > API tokens and set SPEAKR_API_TOKEN, "
    "then restart the server."
)


def _detail(text: str | None) -> str:
    text = (text or "").strip()
    return text if len(text) <= MAX_DETAIL else text[: MAX_DETAIL - 1] + "…"


def speakr_error(
    status: int,
    body: dict[str, object] | None,
    *,
    scope: str,
    not_found: str,
    retry_after: str | None = None,
    client_id: str | None = None,
) -> ToolError:
    """Build the ToolError for a failed Speakr response.

    `scope` is the token scope the call needs. `not_found` is the hint for a 404,
    naming the tool that finds the right id. `client_id` is set only in `oauth` mode:
    it is this server's client at the provider. There the credential is the person's
    sign-in, so 401 and a missing scope get fixes for that instead of telling them
    to make a token.
    """
    body = body or {}
    code = str(body.get("code") or "")
    detail = _detail(str(body.get("error") or ""))

    oauth = client_id is not None
    if status == 401 and oauth:
        return ToolError(
            "Speakr did not accept your sign-in. Sign in to Speakr once in a browser with single sign-on (SSO) "
            "to link your Speakr account, then try again. If it still fails, ask the Speakr administrator to add "
            f"the client ID '{client_id}' to SSO_API_ALLOWED_CLIENTS."
        )
    if status == 401:
        return ToolError(f"Speakr rejected the API token (invalid, expired or revoked). {REPLACE_CREDENTIAL_HINT}")
    if status == 403 and code == "insufficient_scope":
        needed = body.get("required_scopes") or [scope]
        names = ", ".join(str(s) for s in needed) if isinstance(needed, list) else scope
        if oauth:
            return ToolError(
                f"Your sign-in lacks the '{names}' scope this tool needs. The Speakr administrator grants it "
                f"through SSO_API_SCOPES, or SSO_API_CLIENT_SCOPES for the client ID '{client_id}'."
            )
        return ToolError(
            f"The Speakr token lacks the '{names}' scope this tool needs. "
            f"Create a token that includes '{names}' (Account settings > API tokens > Custom) and set SPEAKR_API_TOKEN."
        )
    if status == 403 and code == "feature_disabled":
        return ToolError(f"This feature is turned off on this Speakr instance: {detail or 'feature_disabled'}.")
    if status == 403 and code in GROUP_ADMIN_CODES:
        return ToolError(
            f"Speakr says you are not an admin of that group: {detail}. Only a group admin can put a folder or "
            "tag in a group or change a group's folders and tags. speakr_settings_get lists your groups and roles."
        )
    if status == 403 and code in FEATURE_OFF_CODES:
        return ToolError(f"This feature is turned off on this Speakr instance: {detail or code}.")
    if status == 403:
        return ToolError(
            f"Speakr refused the request: {detail or 'forbidden'}. The token's user can see this item "
            "but lacks edit access or ownership."
        )
    if status == 404:
        return ToolError(not_found)
    if status == 429:
        wait = retry_after or "a few"
        return ToolError(f"Speakr rate limit reached ({code or 'rate_limited'}). Retry after {wait} seconds.")
    if status == 400 and code in BAD_REQUEST_FIXES:
        return ToolError(BAD_REQUEST_FIXES[code])
    if status == 400:
        return ToolError(f"Speakr rejected a parameter ({code or 'bad_request'}): {detail}")
    if status == 409:
        return ToolError(f"Speakr could not do this now ({code or 'conflict'}): {detail}")
    if status >= 500:
        return ToolError(
            f"Speakr had an internal error (HTTP {status}). Try again shortly; if it keeps failing, check the Speakr logs."
        )
    return ToolError(f"Speakr answered HTTP {status} ({code or 'error'}): {detail}")


class SpeakrRedirected(ToolError):
    """Speakr's address answered with a redirect instead of the API."""


class SpeakrUnreachable(ToolError):
    """No answer from Speakr's address at all."""


def redirected(base_url: str, location: str) -> SpeakrRedirected:
    """A redirect means SPEAKR_URL points at a login gate or the wrong address, never at the API."""
    host = urlsplit(location).hostname or "another page"
    if host.endswith(".cloudflareaccess.com"):
        return SpeakrRedirected(
            f"Cloudflare Access is in front of {base_url} and redirected the call to its login page. "
            "Set SPEAKR_URL to an address that reaches Speakr directly, such as the LAN address."
        )
    return SpeakrRedirected(
        f"Speakr at {base_url} redirected the call to {host}. "
        "Check SPEAKR_URL points at Speakr itself, with the right scheme, not a login page or proxy."
    )


def unreachable(base_url: str, exc: Exception) -> SpeakrUnreachable:
    return SpeakrUnreachable(
        f"Could not reach Speakr at {base_url} ({type(exc).__name__}). Check SPEAKR_URL and that Speakr is running."
    )
