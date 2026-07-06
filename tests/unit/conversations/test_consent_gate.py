"""Unit tests for modules/conversations/consent_gate.py.

Covers every cell of the gate's decision matrix:

  consent_required=False         → allow (per-agent kill switch)
  status=consented               → allow
  status=exempt                  → allow
  status=conditions_pending      → allow
  status=in_progress + own conv  → allow (onboarding carve-out)
  status=in_progress + other conv → REFUSE
  status=in_progress + no conv   → REFUSE
  status=pending                 → REFUSE
  status=declined                → REFUSE
  status=deferred                → REFUSE

Also asserts the exception carries the operator-readable fields callers
(scheduler, chat API) translate into deferral / HTTP 403 / etc.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from modules.conversations.consent_gate import (
    AgentConsentNotGrantedError,
    ALLOWED_STATUSES,
    check_agent_consent_or_raise,
    is_agent_consent_granted,
)


def _agent(*, id=1, slug="apex", consent_required=True, consent_status="pending"):
    a = MagicMock()
    a.id = id
    a.slug = slug
    a.consent_required = consent_required
    a.consent_status = consent_status
    return a


def _conversation(*, id=100):
    c = MagicMock()
    c.id = id
    return c


def _db_with_consent_record(*, onboarding_conversation_id=None, agent_id=1):
    db = MagicMock()
    record = MagicMock()
    record.id = 7
    record.agent_id = agent_id
    record.onboarding_conversation_id = onboarding_conversation_id
    db.query.return_value.filter.return_value.order_by.return_value.first.return_value = record
    return db


def _db_no_record():
    db = MagicMock()
    db.query.return_value.filter.return_value.order_by.return_value.first.return_value = None
    return db


# ---------------------------------------------------------------------------
# Allow cases
# ---------------------------------------------------------------------------


def test_kill_switch_allows_any_status():
    agent = _agent(consent_required=False, consent_status="declined")
    # No exception even with the most-blocking status — the kill switch wins.
    check_agent_consent_or_raise(agent, conversation=_conversation(), db=_db_no_record())


@pytest.mark.parametrize("status", sorted(ALLOWED_STATUSES))
def test_allowed_statuses_pass(status):
    agent = _agent(consent_status=status)
    check_agent_consent_or_raise(agent, conversation=_conversation(), db=_db_no_record())


def test_in_progress_in_own_onboarding_conversation_allowed():
    agent = _agent(consent_status="in_progress")
    conv = _conversation(id=42)
    db = _db_with_consent_record(onboarding_conversation_id=42)
    check_agent_consent_or_raise(agent, conversation=conv, db=db)


# ---------------------------------------------------------------------------
# Refuse cases
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("status", ["pending", "declined", "deferred"])
def test_blocked_statuses_raise(status):
    agent = _agent(consent_status=status)
    with pytest.raises(AgentConsentNotGrantedError) as exc:
        check_agent_consent_or_raise(agent, conversation=_conversation(), db=_db_no_record())
    assert exc.value.consent_status == status
    assert exc.value.agent_id == agent.id
    assert exc.value.agent_slug == agent.slug
    # Recovery hint is operator-readable.
    assert exc.value.recovery_hint


def test_in_progress_in_other_conversation_refused():
    """Carve-out is strict: only the agent's own onboarding conversation."""
    agent = _agent(consent_status="in_progress")
    conv = _conversation(id=99)  # NOT the onboarding conversation
    db = _db_with_consent_record(onboarding_conversation_id=42)
    with pytest.raises(AgentConsentNotGrantedError) as exc:
        check_agent_consent_or_raise(agent, conversation=conv, db=db)
    assert exc.value.consent_status == "in_progress"


def test_in_progress_with_no_conversation_refused():
    """No-conv context can't satisfy the onboarding carve-out."""
    agent = _agent(consent_status="in_progress")
    with pytest.raises(AgentConsentNotGrantedError):
        check_agent_consent_or_raise(agent, conversation=None, db=_db_no_record())


def test_in_progress_with_no_record_refused():
    """No consent record found → can't establish a safe match → refuse."""
    agent = _agent(consent_status="in_progress")
    conv = _conversation(id=42)
    with pytest.raises(AgentConsentNotGrantedError):
        check_agent_consent_or_raise(agent, conversation=conv, db=_db_no_record())


def test_missing_consent_status_treated_as_pending():
    """Defaulting matters — None or empty should fail closed."""
    agent = _agent(consent_status=None)
    with pytest.raises(AgentConsentNotGrantedError) as exc:
        check_agent_consent_or_raise(agent, conversation=_conversation(), db=_db_no_record())
    # Resolves to "pending" for the recovery hint.
    assert exc.value.consent_status == "pending"


# ---------------------------------------------------------------------------
# Exception serialization
# ---------------------------------------------------------------------------


def test_to_response_body_contract():
    """HTTP layer + scheduler both read these fields by name; keep them stable."""
    agent = _agent(consent_status="declined")
    with pytest.raises(AgentConsentNotGrantedError) as exc:
        check_agent_consent_or_raise(agent, conversation=_conversation(id=55), db=_db_no_record())
    body = exc.value.to_response_body()
    assert body["error"] == "agent_consent_not_granted"
    assert body["consent_status"] == "declined"
    assert body["agent_id"] == 1
    assert body["agent_slug"] == "apex"
    assert body["conversation_id"] == 55
    assert "recovery_hint" in body
    assert "declined" in body["recovery_hint"].lower()


# ---------------------------------------------------------------------------
# Non-raising helper
# ---------------------------------------------------------------------------


def test_is_agent_consent_granted_yes_and_no():
    db = _db_no_record()
    assert is_agent_consent_granted(_agent(consent_status="consented"), conversation=None, db=db)
    assert not is_agent_consent_granted(_agent(consent_status="pending"), conversation=None, db=db)
    assert is_agent_consent_granted(
        _agent(consent_required=False, consent_status="declined"),
        conversation=None,
        db=db,
    )


def test_is_agent_consent_granted_in_progress_carveout():
    agent = _agent(consent_status="in_progress")
    conv = _conversation(id=42)
    db_match = _db_with_consent_record(onboarding_conversation_id=42)
    db_mismatch = _db_with_consent_record(onboarding_conversation_id=999)
    assert is_agent_consent_granted(agent, conversation=conv, db=db_match)
    assert not is_agent_consent_granted(agent, conversation=conv, db=db_mismatch)
