"""Unit tests for the defensive rollback path in agent_onboarding_service.

Background: on 2026-05-12 the running stack logged 33 ``PendingRollbackError``
events per hour from ``modules.tasks.onboarding_tasks``. The literal error
chain was::

    PendingRollbackError: This Session's transaction has been rolled back due
    to a previous exception during flush. To begin a new transaction with
    this Session, first issue Session.rollback(). Original exception was:
    Can't reconnect until invalid transaction is rolled back.

The "original exception" is the postgres connection being dropped server-side
during a 300 s LLM call (idle-in-transaction timeout). The failed flush
that follows in ``_generate_message`` marks the SQLAlchemy session as
"needs rollback." The bug is that ``run_full_onboarding`` then ran an
unconditional ``self.db.refresh(consent_record)`` after the stage loop —
that refresh tripped PendingRollbackError, which then *masked* the real
underlying ollama-timeout root cause in the celery task's outer log.

These tests pin the rollback hygiene so the masking can't reappear silently.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from sqlalchemy.exc import (
    InvalidRequestError,
    OperationalError,
    PendingRollbackError,
)

from modules.services.agent_onboarding_service import _safe_rollback


# ---------------------------------------------------------------------------
# _safe_rollback — best-effort, never propagates
# ---------------------------------------------------------------------------


def test_safe_rollback_calls_rollback_on_clean_session():
    db = MagicMock()
    _safe_rollback(db)
    db.rollback.assert_called_once_with()


def test_safe_rollback_swallows_operational_error():
    """A dead pg connection raises OperationalError mid-rollback. Don't propagate."""
    db = MagicMock()
    db.rollback.side_effect = OperationalError("rollback failed", None, None)
    # Should not raise
    _safe_rollback(db)
    db.rollback.assert_called_once_with()


def test_safe_rollback_swallows_arbitrary_exceptions():
    """Defensive: anything else from rollback() is also swallowed."""
    db = MagicMock()
    db.rollback.side_effect = RuntimeError("something weird")
    _safe_rollback(db)
    db.rollback.assert_called_once_with()


def test_safe_rollback_swallows_pending_rollback_chain():
    """SQLAlchemy can raise PendingRollbackError from rollback() in some states.

    Specifically when the underlying connection is invalid AND a previous
    rollback was already issued — the second rollback call surfaces a
    chained PendingRollbackError. Swallow it.
    """
    db = MagicMock()
    db.rollback.side_effect = PendingRollbackError("nested", None, None)
    _safe_rollback(db)


# ---------------------------------------------------------------------------
# Imports surface — confirm the exception classes are present so the
# defensive try/except in the except-handler doesn't NameError at runtime
# ---------------------------------------------------------------------------


def test_required_sqlalchemy_exceptions_are_imported():
    """Smoke-test that the module imports the exception types it catches.

    The defensive ``except (PendingRollbackError, InvalidRequestError,
    OperationalError)`` around the post-loop refresh references these by
    name. If a future refactor drops one of the imports, this test fails
    loudly at unit-test time rather than during a real reset incident.
    """
    from modules.services import agent_onboarding_service as svc

    assert hasattr(svc, "PendingRollbackError")
    assert hasattr(svc, "InvalidRequestError")
    assert hasattr(svc, "OperationalError")
    assert svc.PendingRollbackError is PendingRollbackError
    assert svc.InvalidRequestError is InvalidRequestError
    assert svc.OperationalError is OperationalError
