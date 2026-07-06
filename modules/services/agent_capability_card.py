"""Synthesize a public, plain-language "what this agent can actually do" card.

A reviewer reading the public API could see that an agent *has* jobs, tools, and
policies, but never a synthesized answer to "what can this agent do?". This is
the single synthesizer for that answer. It is a pure function over an
already-assembled public agent payload (no DB access, no extra queries), so the
same card can feed both the HTML/JSON public surface and the A2A skill
descriptor — agents and humans see one consistent description.

It deliberately surfaces only public-safe signal (jobs, scheduled work, chat
policy, authored content) and states the privacy boundary explicitly, so a
consumer does not mistake a deliberate omission (persona, instructions, private
memory) for missing data.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

_BOUNDARY = (
    "Persona, full instructions, and private memory are not exposed on public "
    "surfaces by design — their absence is a privacy boundary, not missing data."
)


def _job_names(payload: Dict[str, Any]) -> List[str]:
    names: List[str] = []
    for source_key in ("job_stack", "jobs"):
        rows = payload.get(source_key)
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            name = (
                row.get("display_name")
                or row.get("name")
                or row.get("title")
                or row.get("job_name")
            )
            if name and name not in names:
                names.append(str(name))
        if names:  # prefer job_stack; fall back to jobs only if stack was empty
            break
    return names


def _chat_phrase(chat_policy: Optional[str], can_chat: Any) -> str:
    if can_chat is False or chat_policy == "disabled":
        return "It does not take public chats."
    if chat_policy == "rate_limited":
        return "It is open to public chat (rate-limited)."
    if chat_policy == "open":
        return "It is open to public chat."
    return ""


def build_capability_card(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Build a capability card from a public agent payload dict.

    Returns a dict with: ``summary`` (one paragraph), ``jobs`` (names),
    ``capabilities`` (declared, when public), ``scheduled_tasks`` (count),
    ``content_authored`` (count), and ``boundary`` (the privacy note).
    """
    name = payload.get("display_name") or payload.get("name") or "This agent"
    jobs = _job_names(payload)
    scheduled = int(payload.get("scheduled_tasks_enabled_count") or 0)
    authored = int(payload.get("content_authored_count") or 0)
    capabilities = payload.get("capabilities")
    capabilities = [str(c) for c in capabilities] if isinstance(capabilities, list) else []

    clauses: List[str] = []
    if jobs:
        shown = ", ".join(jobs[:6])
        more = f" and {len(jobs) - 6} more" if len(jobs) > 6 else ""
        clauses.append(f"holds {len(jobs)} job{'s' if len(jobs) != 1 else ''} ({shown}{more})")
    if scheduled:
        clauses.append(f"runs {scheduled} scheduled task{'s' if scheduled != 1 else ''} autonomously")
    if authored:
        clauses.append(f"has published {authored} content item{'s' if authored != 1 else ''}")

    if clauses:
        summary = f"{name} " + ", ".join(clauses) + "."
    else:
        summary = f"{name} has no public jobs or published work yet."

    chat_phrase = _chat_phrase(payload.get("chat_policy"), payload.get("can_chat"))
    if chat_phrase:
        summary = f"{summary} {chat_phrase}"

    return {
        "summary": summary,
        "jobs": jobs,
        "capabilities": capabilities,
        "scheduled_tasks": scheduled,
        "content_authored": authored,
        "boundary": _BOUNDARY,
    }
