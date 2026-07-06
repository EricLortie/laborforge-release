"""Tests for ``consent_convergence_service``.

The convergence service is the post-seed reconciliation pass for
agent consent records. It MUST behave predictably across:

  - Zero candidates (no-op return without DB activity)
  - One candidate (proves end-to-end wiring)
  - N candidates (proves bounded concurrency, per-record budget,
    total time budget all interact correctly)
  - Per-record failure (one bad record doesn't poison the batch)
  - Total time budget exhausted (un-processed records reported as
    stalled, not silently dropped)

The underlying ``AgentOnboardingService.run_full_onboarding`` is
mocked because:
  - It calls real LLM providers; not appropriate for unit tests
  - It owns its own test surface; this file is about *orchestration*

DB access in ``_select_candidates`` / ``_make_record_outcome_from_db``
is patched via the SessionLocal stand-in pattern.
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import patch, AsyncMock

import pytest


# ---------------------------------------------------------------------------
# Test harness
# ---------------------------------------------------------------------------

def _make_record(
    record_id: int,
    *,
    status: str = "pending",
    stages: Optional[List[str]] = None,
    updated_minutes_ago: int = 0,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=record_id,
        consent_status=status,
        agent_id=record_id * 10,
        onboarding_stages_completed=stages or [],
        updated_at=datetime.now(timezone.utc) - timedelta(minutes=updated_minutes_ago),
    )


def _make_agent(agent_id: int, slug: str, ecosystem_id: int = 1) -> SimpleNamespace:
    return SimpleNamespace(id=agent_id, slug=slug, ecosystem_id=ecosystem_id)


def _make_eco(eco_id: int, slug: str) -> SimpleNamespace:
    return SimpleNamespace(id=eco_id, slug=slug)


class _FakeQuery:
    """A query stub that responds to .filter(...).all() / .get(id)."""

    def __init__(self, rows: List[Any]):
        self._rows = list(rows)
        self._filters: List[Any] = []

    def filter(self, *args, **kwargs):
        self._filters.extend(args)
        return self

    def all(self):
        return self._apply()

    def get(self, key: Any):
        rows = self._apply()
        for r in rows:
            if getattr(r, "id", None) == key:
                return r
        return None

    def _apply(self) -> List[Any]:
        rows = list(self._rows)
        for clause in self._filters:
            text = str(clause).lower()
            try:
                right = clause.right.value
            except AttributeError:
                right = None
            if "consent_status" in text and right is not None:
                rows = [r for r in rows if getattr(r, "consent_status", None) == right]
            elif "updated_at" in text and "<" in text and right is not None:
                rows = [r for r in rows if getattr(r, "updated_at", None) and r.updated_at < right]
        return rows


class _FakeDB:
    """Minimal SessionLocal stand-in. Holds three datasets keyed by model name."""

    def __init__(self, records=(), agents=(), ecosystems=()):
        self._by_model: Dict[str, List[Any]] = {
            "AgentConsentRecord": list(records),
            "Agent": list(agents),
            "Ecosystem": list(ecosystems),
        }
        self.closed = False

    def query(self, model):
        name = model.__name__ if hasattr(model, "__name__") else str(model)
        # Pick the dataset by model name suffix
        for key in self._by_model:
            if key in name:
                return _FakeQuery(self._by_model[key])
        return _FakeQuery([])

    def refresh(self, *_args, **_kwargs):
        pass

    def close(self):
        self.closed = True


def _install_db_patch(db: _FakeDB):
    """Patch the SessionLocal-returning factory wherever the service uses it."""
    return patch("modules.database.SessionLocal", return_value=db)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestNoCandidates:

    @pytest.mark.asyncio
    async def test_returns_empty_report_when_nothing_to_do(self):
        from modules.services.consent_convergence_service import converge_pending_consents

        db = _FakeDB(records=[])  # no pending/in_progress records
        with _install_db_patch(db):
            report = await converge_pending_consents(
                time_budget_seconds=5,
                per_record_budget_seconds=2,
            )

        assert report.total_candidates == 0
        assert report.processed == 0
        assert report.failed == 0
        assert report.stalled == 0
        assert report.success is True


class TestSelection:

    @pytest.mark.asyncio
    async def test_selects_pending_and_stalled_in_progress(self):
        from modules.services.consent_convergence_service import _select_candidates

        records = [
            _make_record(1, status="pending"),
            _make_record(2, status="consented"),
            _make_record(3, status="in_progress", updated_minutes_ago=15),
            _make_record(4, status="in_progress", updated_minutes_ago=2),
            _make_record(5, status="declined"),
            _make_record(6, status="exempt"),
        ]
        db = _FakeDB(records=records)
        with _install_db_patch(db):
            # 10 minute stall threshold; record 3 is stalled (15 min), record 4 isn't (2 min)
            ids = _select_candidates(stall_threshold_seconds=600)

        # Pending first, then stalled in_progress
        assert ids == [1, 3]


class TestHappyPath:

    @pytest.mark.asyncio
    async def test_drives_one_pending_to_consented(self):
        from modules.services.consent_convergence_service import converge_pending_consents

        record = _make_record(1, status="pending")
        agent = _make_agent(10, "test-agent", ecosystem_id=5)
        eco = _make_eco(5, "test-eco")

        # Simulate the onboarding service succeeding and bumping status to consented
        def _onboarding_side_effect(consent_record_id):
            record.consent_status = "consented"
            record.onboarding_stages_completed = ["s1", "s2", "s3", "s4", "s5", "s6", "s7"]
            return {"decision": "consented"}

        db = _FakeDB(records=[record], agents=[agent], ecosystems=[eco])
        mock_run = AsyncMock(side_effect=_onboarding_side_effect)

        with _install_db_patch(db), patch(
            "modules.services.agent_onboarding_service.AgentOnboardingService.run_full_onboarding",
            mock_run,
        ):
            report = await converge_pending_consents(
                max_concurrent=1,
                time_budget_seconds=10,
                per_record_budget_seconds=5,
            )

        assert report.total_candidates == 1
        assert report.processed == 1
        assert report.consented == 1
        assert report.failed == 0
        assert report.stalled == 0
        assert report.per_record[0].agent_slug == "test-agent"
        assert report.per_record[0].ecosystem_slug == "test-eco"
        assert report.per_record[0].outcome == "consented"


class TestFailureIsolation:

    @pytest.mark.asyncio
    async def test_one_record_failure_does_not_poison_others(self):
        from modules.services.consent_convergence_service import converge_pending_consents

        records = [
            _make_record(1, status="pending"),
            _make_record(2, status="pending"),
        ]
        agents = [
            _make_agent(10, "alpha", 5),
            _make_agent(20, "beta", 5),
        ]
        eco = _make_eco(5, "test-eco")

        def _onboarding_side_effect(consent_record_id):
            # Record 1 succeeds, record 2 raises
            if consent_record_id == 1:
                records[0].consent_status = "consented"
                return {"decision": "consented"}
            raise RuntimeError("LLM provider returned 500")

        db = _FakeDB(records=records, agents=agents, ecosystems=[eco])
        mock_run = AsyncMock(side_effect=_onboarding_side_effect)

        with _install_db_patch(db), patch(
            "modules.services.agent_onboarding_service.AgentOnboardingService.run_full_onboarding",
            mock_run,
        ):
            report = await converge_pending_consents(
                max_concurrent=1,
                time_budget_seconds=10,
                per_record_budget_seconds=5,
            )

        assert report.total_candidates == 2
        assert report.processed == 2
        assert report.consented == 1
        assert report.failed == 1
        # Error message preserved
        failures = [r for r in report.per_record if r.outcome == "failed"]
        assert "LLM provider" in (failures[0].error or "")


class TestTimeBudget:

    @pytest.mark.asyncio
    async def test_per_record_budget_marks_slow_records_as_stalled(self):
        from modules.services.consent_convergence_service import converge_pending_consents

        records = [_make_record(1, status="pending")]
        agents = [_make_agent(10, "slowpoke", 5)]
        eco = _make_eco(5, "test-eco")

        async def _slow_onboarding(consent_record_id):
            await asyncio.sleep(2.0)  # exceeds 0.5s budget
            return {"decision": "consented"}

        db = _FakeDB(records=records, agents=agents, ecosystems=[eco])
        with _install_db_patch(db), patch(
            "modules.services.agent_onboarding_service.AgentOnboardingService.run_full_onboarding",
            AsyncMock(side_effect=_slow_onboarding),
        ):
            report = await converge_pending_consents(
                max_concurrent=1,
                time_budget_seconds=5,
                per_record_budget_seconds=1,  # short enough to trip on 2s sleep
            )

        assert report.stalled == 1
        assert report.consented == 0
        stalled_entry = next(r for r in report.per_record if r.outcome == "stalled")
        assert "budget" in (stalled_entry.error or "").lower()


class TestReportShape:

    @pytest.mark.asyncio
    async def test_to_dict_is_json_safe(self):
        from modules.services.consent_convergence_service import converge_pending_consents
        import json

        record = _make_record(1, status="pending")
        agent = _make_agent(10, "json-test", 5)
        eco = _make_eco(5, "test-eco")

        def _ok(consent_record_id):
            record.consent_status = "consented"
            return {"decision": "consented"}

        db = _FakeDB(records=[record], agents=[agent], ecosystems=[eco])
        with _install_db_patch(db), patch(
            "modules.services.agent_onboarding_service.AgentOnboardingService.run_full_onboarding",
            AsyncMock(side_effect=_ok),
        ):
            report = await converge_pending_consents(
                max_concurrent=1, time_budget_seconds=5, per_record_budget_seconds=2,
            )

        # Must be json-serialisable end-to-end (matches what the Go CLI parses)
        as_dict = report.to_dict()
        encoded = json.dumps(as_dict)
        decoded = json.loads(encoded)
        assert decoded["total_candidates"] == 1
        assert decoded["consented"] == 1
        assert decoded["success"] is True
        assert isinstance(decoded["per_record"], list)
        assert decoded["per_record"][0]["agent_slug"] == "json-test"
