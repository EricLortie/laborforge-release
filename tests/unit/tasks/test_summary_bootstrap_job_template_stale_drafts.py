"""Stuck-draft recovery for ``bootstrap_pending_job_template_summaries``.

Parity pin for the job-template bootstrap. The document and conversation
bootstraps already recover drafts whose Summarizer workflow died without
releasing the reservation; the job-template bootstrap used to miss them:

  * its outer-join treated any non-archived row (drafts included) as
    "already has a summary", so a template behind a stuck draft was
    excluded from the scan on every cycle, and
  * even surfaced, ``reserve_summarization_work(force_refresh=False)``
    returns ``already_queued`` for a draft, so it could never re-queue.

Job-template summaries are public-discovery cards, so a stuck draft = a
template permanently without a card. This test pins the fix: surface the
draft, distinguish "running right now" from "died", and recover the dead
one via ``force_refresh=True``.

``trigger_summarization`` (the Task-based collaborator) is unchanged and
exercised elsewhere; we stub it here and assert the bootstrap's decision
(surface → detect staleness → release → force_refresh) directly.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from modules.models import Ecosystem, JobTemplate, Summary
from modules.services.summary_dedupe_service import (
    begin_summarization_work,
    reserve_summarization_work,
)
import modules.tasks.summary_bootstrap_tasks as bootstrap_mod
import modules.services.summary_trigger_service as sts_mod
from modules.tasks.summary_bootstrap_tasks import (
    bootstrap_pending_job_template_summaries,
)


@pytest.fixture
def db(db_session):
    """SAVEPOINT-isolated session. The bootstrap creates its own
    ``SessionLocal()`` internally; the shared fixture monkeypatches
    SessionLocal so those rows roll back with the test."""
    return db_session


@pytest.fixture
def ecosystem(db):
    eco = Ecosystem(
        name=f"JT-BootstrapDoctor-{uuid4().hex[:6]}",
        slug=f"jt-bootstrap-doctor-{uuid4().hex[:6]}",
        description="job-template stale-draft recovery test eco",
        is_active=True,
        settings={},
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    return eco


def _make_template(db, ecosystem, name="Job"):
    tpl = JobTemplate(
        owner_ecosystem_id=ecosystem.id,
        slug=f"job-{uuid4().hex[:6]}",
        display_name=name,
        description="a job",
    )
    db.add(tpl)
    db.commit()
    db.refresh(tpl)
    return tpl


@pytest.fixture(autouse=True)
def _healthy_provider(monkeypatch):
    """Keep the provider-health gate green so the test exercises the
    draft-recovery logic, not the credit-out skip path."""
    monkeypatch.setattr(
        bootstrap_mod, "_summarization_provider_healthy", lambda *a, **k: True
    )


def _capture_triggers(monkeypatch):
    """Stub the unchanged Task-based collaborator; record each call."""
    calls = []

    def _fake_trigger(self, **kwargs):
        calls.append(dict(kwargs))
        return {"status": "queued", "task_id": "fake"}

    monkeypatch.setattr(
        sts_mod.SummaryTriggerService, "trigger_summarization", _fake_trigger
    )
    return calls


def _make_stale_draft(db, ecosystem, tpl):
    """Reserve + claim a job-template summary, then back-date the
    reservation past the running TTL so it reads as a dead workflow."""
    begin_summarization_work(
        db,
        subject_type="job_template",
        subject_id=tpl.id,
        ecosystem_id=ecosystem.id,
        trigger_source="test_stale_running_setup",
    )
    db.commit()
    summary = (
        db.query(Summary)
        .filter(Summary.subject_type == "job_template", Summary.subject_id == tpl.id)
        .first()
    )
    assert summary is not None and summary.status == "draft"
    data = dict(summary.extended_data or {})
    reservation = dict(data.get("summarization_reservation") or {})
    long_dead = (datetime.now(timezone.utc) - timedelta(seconds=600)).isoformat()
    reservation["started_at"] = long_dead
    reservation["reserved_at"] = long_dead
    data["summarization_reservation"] = reservation
    summary.extended_data = data
    db.commit()
    return summary


def test_recovers_stale_running_draft(db, ecosystem, monkeypatch):
    """Stale draft → release + re-trigger with ``force_refresh=True``."""
    monkeypatch.setenv("SUMMARY_RUNNING_TTL_SECONDS", "60")
    tpl = _make_template(db, ecosystem, "Stale Job")
    _make_stale_draft(db, ecosystem, tpl)
    calls = _capture_triggers(monkeypatch)

    result = bootstrap_pending_job_template_summaries.apply(
        args=(ecosystem.id,), kwargs={"limit": 5}
    ).get()

    assert result["stale_drafts_recovered"] == 1, result
    assert result["queued"] == 1, result
    assert len(calls) == 1, calls
    assert calls[0]["subject_id"] == tpl.id
    assert calls[0]["force_refresh"] is True, "dead draft must be force-refreshed"


def test_skips_fresh_running_draft_as_inflight(db, ecosystem, monkeypatch):
    """A draft within the running TTL is genuinely in-flight — do not
    double-queue, do not call trigger."""
    monkeypatch.setenv("SUMMARY_RUNNING_TTL_SECONDS", "600")
    tpl = _make_template(db, ecosystem, "Fresh Job")
    begin_summarization_work(
        db,
        subject_type="job_template",
        subject_id=tpl.id,
        ecosystem_id=ecosystem.id,
        trigger_source="test_fresh_running_setup",
    )
    db.commit()
    calls = _capture_triggers(monkeypatch)

    result = bootstrap_pending_job_template_summaries.apply(
        args=(ecosystem.id,), kwargs={"limit": 5}
    ).get()

    assert result["stale_drafts_recovered"] == 0, result
    assert result["queued"] == 0, result
    assert not calls, "fresh in-flight reservation must not be re-triggered"


def test_skips_completed_summary(db, ecosystem, monkeypatch):
    """A real completed summary stays skipped — opening the outer join to
    surface drafts must not regress the happy path."""
    monkeypatch.setenv("SUMMARY_RUNNING_TTL_SECONDS", "60")
    tpl = _make_template(db, ecosystem, "Done Job")
    reservation = reserve_summarization_work(
        db,
        subject_type="job_template",
        subject_id=tpl.id,
        ecosystem_id=ecosystem.id,
        trigger_source="test_completed_setup",
    )
    db.commit()
    summary = db.query(Summary).get(reservation.summary_id)
    summary.status = "completed"
    summary.summary = "Real completed job summary."
    db.commit()
    calls = _capture_triggers(monkeypatch)

    result = bootstrap_pending_job_template_summaries.apply(
        args=(ecosystem.id,), kwargs={"limit": 5}
    ).get()

    # Completed rows are filtered by the outer join — template never scanned.
    assert result["stale_drafts_recovered"] == 0, result
    assert result["queued"] == 0, result
    assert not calls


def test_queues_fresh_template_without_summary(db, ecosystem, monkeypatch):
    """A template with no Summary at all is queued normally (force_refresh
    False) — the new draft path must not break the baseline backfill."""
    monkeypatch.setenv("SUMMARY_RUNNING_TTL_SECONDS", "60")
    tpl = _make_template(db, ecosystem, "Fresh New Job")
    calls = _capture_triggers(monkeypatch)

    result = bootstrap_pending_job_template_summaries.apply(
        args=(ecosystem.id,), kwargs={"limit": 5}
    ).get()

    assert result["stale_drafts_recovered"] == 0, result
    assert result["queued"] == 1, result
    assert len(calls) == 1, calls
    assert calls[0]["subject_id"] == tpl.id
    assert calls[0]["force_refresh"] is False
