from __future__ import annotations

import pytest

from speakr_mcp.output import utc


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2026-12-08T22:00:00", "2026-12-08T22:00:00Z"),  # naive is UTC
        ("2026-12-08T22:00:00.250000", "2026-12-08T22:00:00.250000Z"),
        ("2026-12-09T08:00:00+10:00", "2026-12-08T22:00:00Z"),  # offset converted
        ("2026-12-08T22:00:00Z", "2026-12-08T22:00:00Z"),
        ("2026-12-08T22:00:00+00:00", "2026-12-08T22:00:00Z"),
        (None, None),
        ("", None),
        ("not a date", "not a date"),
    ],
)
def test_utc(raw: str | None, expected: str | None) -> None:
    assert utc(raw) == expected
