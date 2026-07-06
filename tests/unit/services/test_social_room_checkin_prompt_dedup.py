"""Regression test: scheduled.checkin events get explicit dedup guidance.

The May 2026 substance audit caught a near-duplicate-post pattern:
Gosling-Trubshaw posted "The reading room is convened, Professor..."
on two scheduled.checkin events 2.5 hours apart. Both messages had
identical opening templates with only minor lexical variation.

Root cause: ``_build_social_response_prompt`` had branches for
trigger types ``question``, ``ambient``, ``mention_type``, and
``matched_keywords`` — but NO branch for ``scheduled_checkin``.
Agents received an empty ``trigger_info`` field for check-ins and
defaulted to a persona-driven "convene the room" opener every
time, with no awareness of recent activity or their own prior posts.

The fix adds a ``scheduled_checkin`` branch (and a companion
``stale_conversation`` branch) that tells the agent: this is a
periodic check-in, look at recent activity, ONLY post if there's
something genuinely new, otherwise stay silent.
"""

from __future__ import annotations

from pathlib import Path


_TARGET = (
    Path(__file__).resolve().parents[3]
    / "modules"
    / "services"
    / "social_room_service.py"
)


def _build_method_source() -> str:
    full = _TARGET.read_text(encoding="utf-8")
    start = full.find("def _build_social_response_prompt(")
    assert start >= 0, "_build_social_response_prompt must still exist"
    end = full.find("\n    def ", start + 1)
    return full[start:end] if end > start else full[start:]


def test_scheduled_checkin_branch_exists():
    """The scheduled_checkin trigger must produce non-empty
    trigger_info. Otherwise the agent gets called with no context
    on the periodic nature of the ping and defaults to greetings."""
    body = _build_method_source()
    assert 'decision.context.get("trigger") == "scheduled_checkin"' in body, (
        "scheduled_checkin must have a branch in _build_social_response_prompt "
        "or the agent receives empty trigger_info and produces template "
        "greetings every check-in. This is the bug the May 2026 substance "
        "audit caught."
    )


def test_scheduled_checkin_prompt_permits_silence():
    """The check-in prompt must explicitly allow the agent to stay
    silent. Without that permission, the LLM defaults to producing
    SOMETHING, which is what drives the duplicate-greeting pattern."""
    body = _build_method_source()
    # Find the scheduled_checkin branch and check it tells the agent
    # silence is acceptable.
    checkin_idx = body.find('"scheduled_checkin"')
    assert checkin_idx >= 0
    # Look at the trigger_info string assigned in this branch.
    window = body[checkin_idx : checkin_idx + 2000]
    assert "silent" in window.lower() or "empty response" in window.lower(), (
        "The check-in prompt must give the agent explicit permission to "
        "stay silent or return empty. Without it, the LLM treats the "
        "check-in as a mandatory turn and produces a default greeting."
    )


def test_scheduled_checkin_prompt_discourages_restating_room_purpose():
    """The most common repeat pattern was 'convene the room' templates.
    The prompt must specifically discourage restating room purpose
    when nothing new has happened."""
    body = _build_method_source()
    checkin_idx = body.find('"scheduled_checkin"')
    assert checkin_idx >= 0
    window = body[checkin_idx : checkin_idx + 2000]
    # Either explicit "don't restate" guidance or "something new" framing.
    assert (
        "restating" in window.lower()
        or "genuinely new" in window.lower()
        or "have something new" in window.lower()
    ), (
        "The check-in prompt should steer the agent away from generic "
        "convening greetings and toward genuinely new contributions."
    )


def test_stale_conversation_branch_exists():
    """The companion stale_conversation trigger (facilitator wake-up)
    should also have its own branch with similar guidance — not lumped
    into the silent fallthrough that produced the original bug."""
    body = _build_method_source()
    assert 'decision.context.get("trigger") == "stale_conversation"' in body, (
        "stale_conversation should also have explicit prompt guidance — "
        "facilitator wake-ups are a similar shape to scheduled check-ins "
        "and benefit from the same silence-is-OK framing."
    )
