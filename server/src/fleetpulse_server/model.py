"""Levels and the freshness rule (docs/design.md sections 2 and 6).

The one rule everything rests on: a level is believed only until
`received_at + fresh_for`. After that the check is `stale`, whatever it said.
"""

from __future__ import annotations

from datetime import UTC, datetime

LEVELS = ("ok", "warning", "failing", "stale")
# What a reporter or probe may say. `stale` is only ever concluded.
REPORTABLE = ("ok", "warning", "failing")
# Worst first: silence is a failure, so stale outranks warning (D8).
SEVERITY = {"failing": 3, "stale": 2, "warning": 1, "ok": 0}


def worst(levels) -> str:
    """The worst of some levels; `ok` for none (callers never pass none for a fleet)."""
    return max(levels, key=SEVERITY.__getitem__, default="ok")


def age_text(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 90:
        return f"{seconds} s"
    if seconds < 5400:
        return f"{round(seconds / 60)} min"
    if seconds < 172800:
        return f"{round(seconds / 3600)} h"
    return f"{round(seconds / 86400)} d"


def effective(level_reported: str | None, received_at: float | None, fresh_for: float, now: float):
    """(level, stale_reason) a check has at `now`.

    Never reported, or older than `fresh_for`, is stale. Exactly at the boundary
    it is still fresh. A clock that moved back (`now` before `received_at`) counts
    as just received: it never makes a report look newer than it is.
    """
    if level_reported is None or received_at is None:
        return "stale", "never reported"
    age = max(0.0, now - received_at)
    if age > fresh_for:
        return "stale", f"silent for {age_text(age)}"
    return level_reported, None


def iso(t: float | None) -> str | None:
    if t is None:
        return None
    return datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
