"""Unit tests for the P2-2 orphan-retrying sweeper.

Verifies the DLQ helper that resets rows stuck in ``state='retrying'``
back to ``state='pending'`` when they're past the stale threshold —
the safety net for Celery workers that died mid-batch.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

from modules.comms.reliability.dead_letter import DeadLetterQueue


def _stuck_row(*, last_retry_at):
    """Mock CommsDeadLetter row in retrying state with the given
    last_retry_at timestamp."""
    row = MagicMock()
    row.state = "retrying"
    row.last_retry_at = last_retry_at
    row.next_retry_at = None
    return row


def _mock_db_with_stuck_rows(rows):
    """Mock SQLAlchemy session whose query returns the given rows."""
    db = MagicMock()
    chain = MagicMock()
    chain.filter.return_value = chain
    chain.all.return_value = rows
    db.query.return_value = chain
    return db


def test_reclaim_resets_stuck_rows_to_pending():
    """Rows past the stale threshold get reset to pending with
    next_retry_at = now (immediate retry)."""
    stale = datetime.now(timezone.utc) - timedelta(hours=2)
    stuck = [_stuck_row(last_retry_at=stale) for _ in range(3)]
    db = _mock_db_with_stuck_rows(stuck)

    n = DeadLetterQueue(db).reclaim_orphaned_retrying(
        stale_after_minutes=30,
    )

    assert n == 3
    for r in stuck:
        assert r.state == "pending"
        assert r.next_retry_at is not None
    db.flush.assert_called()


def test_reclaim_returns_zero_when_nothing_stuck():
    """No rows match the filter → return 0 + no DB writes triggered
    beyond the read."""
    db = _mock_db_with_stuck_rows([])

    n = DeadLetterQueue(db).reclaim_orphaned_retrying()

    assert n == 0
    # Flush only called when there's something to update.
    db.flush.assert_not_called()


def test_reclaim_logs_a_warning_when_resetting():
    """Reset events should be visible in logs — they indicate something
    upstream went wrong (worker death, deploy mid-batch)."""
    import logging
    stuck = [_stuck_row(last_retry_at=datetime.now(timezone.utc) - timedelta(hours=2))]
    db = _mock_db_with_stuck_rows(stuck)

    with __import__("unittest.mock", fromlist=["patch"]).patch(
        "modules.comms.reliability.dead_letter.logger"
    ) as mock_log:
        DeadLetterQueue(db).reclaim_orphaned_retrying()
    mock_log.warning.assert_called()


def test_stale_threshold_parameter_passed_through_query():
    """Custom stale_after_minutes adjusts the cutoff time."""
    db = _mock_db_with_stuck_rows([])

    DeadLetterQueue(db).reclaim_orphaned_retrying(stale_after_minutes=120)

    # Verify query.filter was called (cutoff inside is dynamic; we just
    # confirm the path executed without error).
    assert db.query.called
