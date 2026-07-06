"""OPS-8: the degradation recovery probe must be idempotent.

Recovery funnels through ``DegradationActionService._recover_entity`` from BOTH
the stale-degradation sweep and the threshold monitor's ``recover`` action. When
two race (or a sweep is redelivered under acks_late), the second arrives after
the row is already HEALTHY. It must be a clean no-op — no re-stamp of
``recovered_at``, no ``healthy->healthy`` recovery event, no incident-review
signal, no notification — otherwise the audit sees duplicate "attempt #1" probes
and phantom healthy->healthy recovery events (the OPS-8 findings).

The sweep's compare-and-swap claim (``_claim_degradation_probe``) is the second
layer: it stops two concurrent probes from both reaching ``_recover_entity`` in
the first place.

Hermetic: no DB, no LLM — pure control-flow assertions.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, Mock

from modules.services.degradation_action_service import (
    DegradationAction,
    DegradationScope,
    DegradationStatus,
)
from modules.services.degradation_action_service import DegradationActionService
from modules.tasks.scheduled_tasks import _claim_degradation_probe


def _recover_action(scope=DegradationScope.PLATFORM, entity_id=None):
    return DegradationAction(
        scope=scope,
        entity_id=entity_id,
        entity_name=None,
        action="recover",
        threshold=None,
        actual_value=None,
        sample_size=0,
        reason="Scheduled probe after cooldown (attempt #1)",
    )


# ---------------------------------------------------------------------------
# _recover_entity no-op guard
# ---------------------------------------------------------------------------

def test_recover_entity_noop_when_already_healthy():
    """An already-healthy row recovers to nothing: skipped, no event, no re-stamp."""
    mock_db = MagicMock()
    state = Mock(
        status=DegradationStatus.HEALTHY.value,
        recovered_at=None,
        recovered_by=None,
        recovery_attempts=3,
        trigger_metrics={},
    )
    service = DegradationActionService(mock_db)
    service._get_degradation_state = Mock(return_value=state)
    service._record_event = Mock()
    service._send_notification = AsyncMock(return_value=False)

    result = asyncio.run(service._recover_entity(_recover_action()))

    assert result.success is True
    assert result.skipped is True
    # No healthy->healthy recovery event...
    service._record_event.assert_not_called()
    # ...no recovery notification...
    service._send_notification.assert_not_awaited()
    # ...no re-stamp of recovered_at, no attempt-counter bump...
    assert state.recovered_at is None
    assert state.recovery_attempts == 3
    # ...and no commit, so the no-op is safe inside any caller's open transaction.
    assert not mock_db.commit.called


def test_recover_entity_recovers_a_genuinely_degraded_state():
    """The guard must NOT block a real degraded->healthy recovery."""
    mock_db = MagicMock()
    state = Mock(
        status=DegradationStatus.DEGRADED.value,
        threshold_key="platform.memory_hit_rate",
        recovered_at=None,
        recovered_by=None,
        recovery_attempts=0,
        trigger_metrics={},
    )
    service = DegradationActionService(mock_db)
    service._get_degradation_state = Mock(return_value=state)
    service._record_event = Mock()
    service._send_notification = AsyncMock(return_value=False)

    result = asyncio.run(service._recover_entity(_recover_action()))

    assert result.success is True
    assert result.skipped is False
    assert state.status == DegradationStatus.HEALTHY.value
    assert state.recovered_at is not None
    # A real transition was recorded exactly once: degraded -> healthy.
    service._record_event.assert_called_once()
    kwargs = service._record_event.call_args.kwargs
    assert kwargs["previous_status"] == DegradationStatus.DEGRADED.value
    assert kwargs["new_status"] == DegradationStatus.HEALTHY.value
    assert kwargs["event_type"] == "recovery"


def test_recover_entity_returns_error_when_no_state():
    """Missing state is a failure, not a skip."""
    mock_db = MagicMock()
    service = DegradationActionService(mock_db)
    service._get_degradation_state = Mock(return_value=None)

    result = asyncio.run(service._recover_entity(_recover_action()))

    assert result.success is False
    assert result.skipped is False
    assert "No degradation state" in (result.error or "")


# ---------------------------------------------------------------------------
# _claim_degradation_probe compare-and-swap
# ---------------------------------------------------------------------------

def test_claim_probe_wins_when_row_unclaimed():
    """First claimant flips last_recovery_attempt_at and wins (rowcount 1)."""
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.filter.return_value.update.return_value = 1

    won = _claim_degradation_probe(
        mock_db, state_id=7, prior_attempt_at=None, now=datetime.now(timezone.utc)
    )

    assert won is True
    assert mock_db.commit.called


def test_claim_probe_loses_when_already_claimed():
    """A concurrent probe already advanced the timestamp -> 0 rows -> skip."""
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.filter.return_value.update.return_value = 0
    prior = datetime(2026, 6, 20, 12, 0, tzinfo=timezone.utc)

    won = _claim_degradation_probe(
        mock_db, state_id=7, prior_attempt_at=prior, now=datetime.now(timezone.utc)
    )

    assert won is False
    assert mock_db.commit.called
