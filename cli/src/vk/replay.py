"""Turn a failed real call into a test (`vk calls --to-tests`).

A call in the engine's history already holds what the caller said and how the
agent's call checks graded it. This module turns that into the same
`tests/*.yaml` document `vk test` runs: a model-played caller built from the
caller's lines, and the agent's call checks as `criteria` (the checks the
engine's model grades after the conversation).

Real calls can hold real details, and these files end up in git. The document
is scanned with `vk.phi` before it is written; `--allow-personal-data` is the
person's decision to keep it anyway.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from vk import phi

MAX_CRITERIA = 12          # the same limit scenario.py enforces per test file


def started(call: dict) -> datetime | None:
    """When the call started, in UTC. The engine sends a Unix timestamp; an ISO string is read too."""
    value = call.get("started")
    try:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return datetime.fromtimestamp(value, tz=timezone.utc)
        if isinstance(value, str) and value.strip():
            when = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            return when if when.tzinfo else when.replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError, OSError):
        pass
    return None


def started_text(call: dict) -> str:
    """`2026-12-10 09:12 UTC`, or "" when the call has no start time."""
    when = started(call)
    return when.strftime("%Y-%m-%d %H:%M UTC") if when else ""


def failed_checks(call: dict) -> list[dict]:
    """The call's own checks that did not pass, each `{criterion, passed, reason}`."""
    results = call.get("grade_results") or {}
    return [c for c in results.get("criteria") or [] if not c.get("passed")]


def test_name(call: dict) -> str:
    """What the written test is called in a `vk test` report."""
    when = started(call)
    day = when.strftime("%Y-%m-%d") if when else ""
    return f"replay of call {call.get('id')}" + (f" from {day}" if day else "")


def test_doc(call: dict, draft: dict) -> dict:
    """The `tests/*.yaml` document for one call: only keys `vk test` validates."""
    caller = draft.get("persona") or ""
    goal = str(draft.get("goal") or "").strip() or "Get the same help the original caller wanted"
    doc: dict = {"name": test_name(call), "caller": {"persona": str(caller).strip(), "goal": goal}}
    criteria = [str(c).strip() for c in draft.get("criteria") or [] if str(c).strip()][:MAX_CRITERIA]
    if criteria:
        doc["criteria"] = criteria
    return doc


def file_stem(call: dict) -> str:
    """`replay-<date>-<id>`, safe as a file name on every platform."""
    when = started(call)
    day = when.strftime("%Y-%m-%d") if when else "undated"
    stem = f"replay-{day}-{call.get('id') or 'call'}".lower()
    return re.sub(r"[^a-z0-9]+", "-", stem).strip("-") or "replay-call"


def personal_data(doc: dict) -> list[phi.Hit]:
    """What `vk.phi` finds in the parts of the document that go to git."""
    caller = doc.get("caller") or {}
    text = "\n".join([str(caller.get("persona") or ""), str(caller.get("goal") or ""),
                      *[str(c) for c in doc.get("criteria") or []]])
    return phi.scan(text)
