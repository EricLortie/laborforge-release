"""Unit tests for modules/agents/availability.py.

Covers the full availability decision matrix:

  enabled=False                                     → DISABLED
  lifecycle_status=archived                         → ARCHIVED
  lifecycle_status=expired                          → EXPIRED
  consent_required=False                            → OK
  consent_status=consented                          → OK
  consent_status=exempt                             → OK
  consent_status=conditions_pending                 → OK
  consent_status=in_progress + onboarding_conv match → OK (carve-out)
  consent_status=in_progress + other conv           → CONSENT_IN_PROGRESS
  consent_status=pending                            → CONSENT_PENDING
  consent_status=declined                           → CONSENT_DECLINED
  consent_status=deferred                           → CONSENT_DEFERRED

Plus the grace-period helper used by the integrity check.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from modules.agents.availability import (
    AvailabilityState,
    Reason,
    get_availability_state,
    is_agent_available,
)


def _agent(
    *,
    id=1,
    slug="apex",
    enabled=True,
    lifecycle_status=None,
    consent_required=True,
    consent_status="pending",
):
    a = MagicMock()
    a.id = id
    a.slug = slug
    a.enabled = enabled
    a.lifecycle_status = lifecycle_status
    a.consent_required = consent_required
    a.consent_status = consent_status
    return a


def _conversation(*, id=100):
    c = MagicMock()
    c.id = id
    return c


def _db_with_record(*, onboarding_conversation_id=None, created_at=None):
    db = MagicMock()
    rec = MagicMock()
    rec.id = 7
    rec.onboarding_conversation_id = onboarding_conversation_id
    rec.created_at = created_at or datetime.now(timezone.utc)
    db.query.return_value.filter.return_value.order_by.return_value.first.return_value = rec
    return db


def _db_no_record():
    db = MagicMock()
    db.query.return_value.filter.return_value.order_by.return_value.first.return_value = None
    return db


# ---------------------------------------------------------------------------
# Outright unavailability — covered first because they bypass consent checks
# ---------------------------------------------------------------------------


def test_disabled_agent_unavailable():
    state = get_availability_state(_agent(enabled=False, consent_status="consented"))
    assert state.is_available is False
    assert state.reason == Reason.DISABLED


def test_archived_lifecycle_unavailable():
    state = get_availability_state(
        _agent(lifecycle_status="archived", consent_status="consented")
    )
    assert state.is_available is False
    assert state.reason == Reason.ARCHIVED


def test_expired_lifecycle_unavailable():
    state = get_availability_state(
        _agent(lifecycle_status="expired", consent_status="consented")
    )
    assert state.is_available is False
    assert state.reason == Reason.EXPIRED


# ---------------------------------------------------------------------------
# Available cases
# ---------------------------------------------------------------------------


def test_consent_required_false_overrides_status():
    state = get_availability_state(
        _agent(consent_required=False, consent_status="declined")
    )
    assert state.is_available is True
    assert state.reason == Reason.OK


@pytest.mark.parametrize("status", ["consented", "exempt", "conditions_pending"])
def test_consent_ok_statuses_available(status):
    state = get_availability_state(_agent(consent_status=status))
    assert state.is_available is True
    assert state.reason == Reason.OK


def test_in_progress_in_own_onboarding_conversation_available():
    agent = _agent(consent_status="in_progress")
    conv = _conversation(id=42)
    db = _db_with_record(onboarding_conversation_id=42)
    state = get_availability_state(agent, conversation=conv, db=db)
    assert state.is_available is True
    assert state.reason == Reason.OK


# ---------------------------------------------------------------------------
# Consent-blocked cases
# ---------------------------------------------------------------------------


def test_pending_unavailable():
    state = get_availability_state(
        _agent(consent_status="pending"), db=_db_no_record()
    )
    assert state.is_available is False
    assert state.reason == Reason.CONSENT_PENDING


def test_in_progress_outside_onboarding_conversation_unavailable():
    agent = _agent(consent_status="in_progress")
    conv = _conversation(id=99)  # not the onboarding conv
    db = _db_with_record(onboarding_conversation_id=42)
    state = get_availability_state(agent, conversation=conv, db=db)
    assert state.is_available is False
    assert state.reason == Reason.CONSENT_IN_PROGRESS


def test_declined_unavailable():
    state = get_availability_state(
        _agent(consent_status="declined"), db=_db_no_record()
    )
    assert state.is_available is False
    assert state.reason == Reason.CONSENT_DECLINED


def test_deferred_unavailable():
    state = get_availability_state(
        _agent(consent_status="deferred"), db=_db_no_record()
    )
    assert state.is_available is False
    assert state.reason == Reason.CONSENT_DEFERRED


# ---------------------------------------------------------------------------
# Grace-period helper (used by integrity check)
# ---------------------------------------------------------------------------


def test_is_recent_pending_within_grace_returns_true():
    """A pending consent younger than the grace period is NOT a failure —
    it's mid-flight onboarding. The integrity check uses this to avoid
    flagging the post-reset window as broken."""
    now = datetime.now(timezone.utc)
    agent = _agent(consent_status="pending")
    db = _db_with_record(created_at=now - timedelta(minutes=30))
    state = get_availability_state(agent, db=db)
    assert state.is_recent_pending(grace_minutes=240) is True


def test_is_recent_pending_past_grace_returns_false():
    """Past the grace period, pending IS a failure signal."""
    now = datetime.now(timezone.utc)
    agent = _agent(consent_status="pending")
    db = _db_with_record(created_at=now - timedelta(hours=8))
    state = get_availability_state(agent, db=db)
    assert state.is_recent_pending(grace_minutes=240) is False


def test_is_recent_pending_false_for_ok_states():
    """Available agents never count as 'recent pending'."""
    state = get_availability_state(_agent(consent_status="consented"))
    assert state.is_recent_pending() is False


def test_is_recent_pending_false_for_declined():
    """Declined consent is permanent — grace period doesn't apply."""
    state = get_availability_state(
        _agent(consent_status="declined"), db=_db_no_record()
    )
    assert state.is_recent_pending() is False


# ---------------------------------------------------------------------------
# Compact boolean helper
# ---------------------------------------------------------------------------


def test_is_agent_available_returns_tuple():
    ok, reason = is_agent_available(_agent(consent_status="consented"))
    assert ok is True
    assert reason is None

    ok, reason = is_agent_available(
        _agent(consent_status="declined"), db=_db_no_record()
    )
    assert ok is False
    assert reason == Reason.CONSENT_DECLINED
