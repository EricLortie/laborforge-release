"""Tests for the consent convergence auto-recovery Celery task.

The task is a thin wrapper around
``modules.services.consent_convergence_service.converge_pending_consents``;
the service's own behaviour is covered by
``tests/unit/services/test_consent_convergence_service.py``. This file
pins the task-level contract:

  - No-op when nothing is stuck (no spurious logs, returns 0 candidates)
  - Full-success path bubbles up the report as a dict
  - Service crash is swallowed (returns error dict, does not raise)
  - Partial run is logged at WARNING so operators see it
"""

from __future__ import annotations

import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest


def _make_report(
    *, total_candidates: int, consented: int, deferred: int,
    stalled: int = 0, failed: int = 0, duration_seconds: float = 1.0,
) -> SimpleNamespace:
    """Build a stand-in ConvergenceReport with the fields the task reads."""
    return SimpleNamespace(
        total_candidates=total_candidates,
        consented=consented,
        deferred=deferred,
        stalled=stalled,
        failed=failed,
        duration_seconds=duration_seconds,
        to_dict=lambda: {
            "total_candidates": total_candidates,
            "consented": consented,
            "deferred": deferred,
            "stalled": stalled,
            "failed": failed,
            "duration_seconds": duration_seconds,
        },
    )


class TestConvergeStuckConsentsSync:

    def test_no_candidates_returns_zero_and_does_not_warn(self, caplog):
        """Empty queue = quiet no-op. No WARN-level logs."""
        from modules.tasks.consent_convergence_tasks import (
            converge_stuck_consents_sync,
        )

        empty_report = _make_report(
            total_candidates=0, consented=0, deferred=0, duration_seconds=0.05
        )

        target = "modules.services.consent_convergence_service.converge_pending_consents"
        with caplog.at_level(logging.WARNING, logger="modules.tasks.consent_convergence_tasks"):
            with patch(target, AsyncMock(return_value=empty_report)):
                result = converge_stuck_consents_sync()

        assert result["total_candidates"] == 0
        # No WARN — the no-op case must not be log spam.
        assert not any(
            r.levelno >= logging.WARNING and r.name == "modules.tasks.consent_convergence_tasks"
            for r in caplog.records
        )

    def test_full_success_returns_report_as_dict(self):
        """All candidates drove to terminal — report bubbles up."""
        from modules.tasks.consent_convergence_tasks import (
            converge_stuck_consents_sync,
        )

        report = _make_report(
            total_candidates=4, consented=3, deferred=1, duration_seconds=120.0
        )

        target = "modules.services.consent_convergence_service.converge_pending_consents"
        with patch(target, AsyncMock(return_value=report)):
            result = converge_stuck_consents_sync()

        assert result["total_candidates"] == 4
        assert result["consented"] == 3
        assert result["deferred"] == 1
        assert result["duration_seconds"] == 120.0

    def test_partial_run_logs_warning(self, caplog):
        """Some candidates left stuck after our budget — operator visible."""
        from modules.tasks.consent_convergence_tasks import (
            converge_stuck_consents_sync,
        )

        partial = _make_report(
            total_candidates=6, consented=2, deferred=0,
            stalled=3, failed=1, duration_seconds=300.0,
        )

        target = "modules.services.consent_convergence_service.converge_pending_consents"
        with caplog.at_level(logging.WARNING, logger="modules.tasks.consent_convergence_tasks"):
            with patch(target, AsyncMock(return_value=partial)):
                result = converge_stuck_consents_sync()

        # Result still bubbles up.
        assert result["stalled"] == 3
        assert result["failed"] == 1
        # WARN was emitted so operators notice.
        warn_records = [
            r for r in caplog.records
            if r.levelno >= logging.WARNING and r.name == "modules.tasks.consent_convergence_tasks"
        ]
        assert warn_records, "partial run must log at WARNING"
        assert "partial run" in warn_records[0].getMessage()

    def test_service_crash_returns_error_dict_does_not_raise(self):
        """Crash in the service must not raise out of the task — the
        beat scheduler should keep firing on the next 15-min boundary
        even if one pass blew up."""
        from modules.tasks.consent_convergence_tasks import (
            converge_stuck_consents_sync,
        )

        target = "modules.services.consent_convergence_service.converge_pending_consents"
        with patch(target, AsyncMock(side_effect=RuntimeError("LLM provider 5xx"))):
            result = converge_stuck_consents_sync()

        assert result["success"] is False
        assert "LLM provider 5xx" in result["error"]
        assert result["total_candidates"] == 0
        assert result["processed"] == 0
