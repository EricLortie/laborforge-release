"""Tests for `summary_dedupe_service.is_summary_reservation_stale` and the
shorter running-state TTL inside `_has_active_reservation`.

Why this exists
---------------
The post-seed content audit treats ``status in {draft, archived}`` as
``missing_summary``. The document/conversation bootstrap previously
treated *any* non-archived row as "already done." That mismatch left
8 of 9 documents stuck in ``status='draft'`` after the 2026-05-23
reset — the workflow that holds an active reservation crashed mid-
flight, never reached ``mark_summary_generation_completed``, and the
default ``SUMMARY_RESERVATION_TTL_SECONDS=7200`` (2h) kept the
reservation looking "active" while the bootstrap silently skipped
those docs every retry.

These tests pin three rules:

  1. Running reservations expire after ``SUMMARY_RUNNING_TTL_SECONDS``
     (default 900s, separate from the queued TTL).
  2. ``is_summary_reservation_stale`` returns True only when the
     reservation is in an active state but past its TTL — never when
     there's no reservation at all, never when the reservation is in
     a terminal state.
  3. The queued TTL still applies for ``state='queued'``: a backlog
     should not falsely look stale just because the worker hasn't
     claimed it yet.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from modules.services.summary_dedupe_service import (
    _has_active_reservation,
    is_summary_reservation_stale,
)


def _summary_with_reservation(**reservation_fields) -> SimpleNamespace:
    """Build a minimal Summary-like stub that the predicates inspect.

    The real predicates only touch ``summary.extended_data``, so we don't
    need a full ORM object — just something with that attribute.
    """
    return SimpleNamespace(
        extended_data={"summarization_reservation": reservation_fields}
    )


def _iso(dt: datetime) -> str:
    return dt.isoformat()


# ---------------------------------------------------------------------------
# _has_active_reservation: running-state TTL behaviour
# ---------------------------------------------------------------------------


def test_running_reservation_within_running_ttl_is_active(monkeypatch):
    """A workflow that just started (within the running TTL) blocks
    re-queue — that's the legitimately-inflight case."""
    monkeypatch.setenv("SUMMARY_RUNNING_TTL_SECONDS", "900")
    just_started = datetime.now(timezone.utc) - timedelta(seconds=60)
    summary = _summary_with_reservation(
        state="running",
        started_at=_iso(just_started),
        reserved_at=_iso(just_started - timedelta(seconds=5)),
    )
    assert _has_active_reservation(summary) is True


def test_running_reservation_past_running_ttl_is_stale(monkeypatch):
    """A workflow whose ``started_at`` is older than the running TTL is
    treated as dead. Without this, the long queued TTL (default 2h)
    governed running reservations too — the 2026-05-23 reset bug."""
    monkeypatch.setenv("SUMMARY_RUNNING_TTL_SECONDS", "900")
    long_dead = datetime.now(timezone.utc) - timedelta(seconds=1800)
    summary = _summary_with_reservation(
        state="running",
        started_at=_iso(long_dead),
        reserved_at=_iso(long_dead - timedelta(seconds=5)),
    )
    assert _has_active_reservation(summary) is False


def test_running_reservation_with_no_started_at_falls_back_to_reserved_at(monkeypatch):
    """Defensive: if a code path forgot to record ``started_at``, fall
    back to ``reserved_at`` rather than declaring it stale on a
    missing field."""
    monkeypatch.setenv("SUMMARY_RUNNING_TTL_SECONDS", "900")
    just_reserved = datetime.now(timezone.utc) - timedelta(seconds=30)
    summary = _summary_with_reservation(
        state="running",
        reserved_at=_iso(just_reserved),
    )
    assert _has_active_reservation(summary) is True


def test_queued_reservation_uses_long_ttl(monkeypatch):
    """Queued (worker hasn't claimed yet) keeps the long TTL — a slow
    worker pickup shouldn't be misread as a dead workflow."""
    monkeypatch.setenv("SUMMARY_RUNNING_TTL_SECONDS", "900")
    monkeypatch.setenv("SUMMARY_RESERVATION_TTL_SECONDS", "7200")
    reserved_25min_ago = datetime.now(timezone.utc) - timedelta(seconds=1500)
    summary = _summary_with_reservation(
        state="queued",
        reserved_at=_iso(reserved_25min_ago),
    )
    # Past running TTL (15 min) but well under queued TTL (2 h).
    assert _has_active_reservation(summary) is True


def test_terminal_reservation_is_never_active():
    summary = _summary_with_reservation(state="completed", reserved_at=_iso(datetime.now(timezone.utc)))
    assert _has_active_reservation(summary) is False

    failed = _summary_with_reservation(state="failed", reserved_at=_iso(datetime.now(timezone.utc)))
    assert _has_active_reservation(failed) is False


# ---------------------------------------------------------------------------
# is_summary_reservation_stale: the doctor predicate
# ---------------------------------------------------------------------------


def test_stale_predicate_true_only_when_active_state_past_ttl(monkeypatch):
    monkeypatch.setenv("SUMMARY_RUNNING_TTL_SECONDS", "900")
    long_dead = datetime.now(timezone.utc) - timedelta(seconds=1800)
    stuck = _summary_with_reservation(
        state="running",
        started_at=_iso(long_dead),
        reserved_at=_iso(long_dead - timedelta(seconds=5)),
    )
    assert is_summary_reservation_stale(stuck) is True


def test_stale_predicate_false_for_fresh_running(monkeypatch):
    monkeypatch.setenv("SUMMARY_RUNNING_TTL_SECONDS", "900")
    just_started = datetime.now(timezone.utc) - timedelta(seconds=60)
    summary = _summary_with_reservation(
        state="running",
        started_at=_iso(just_started),
        reserved_at=_iso(just_started - timedelta(seconds=5)),
    )
    assert is_summary_reservation_stale(summary) is False


def test_stale_predicate_false_for_terminal_state():
    """``state=completed`` (or ``failed``) is not stale — it's done.
    Important: ``stale`` is for "stuck mid-flight," not "any non-active
    reservation." Treating ``completed`` as stale would cause infinite
    re-queue loops."""
    completed = _summary_with_reservation(
        state="completed",
        completed_at=_iso(datetime.now(timezone.utc)),
        reserved_at=_iso(datetime.now(timezone.utc) - timedelta(days=2)),
    )
    assert is_summary_reservation_stale(completed) is False

    failed = _summary_with_reservation(
        state="failed",
        failed_at=_iso(datetime.now(timezone.utc)),
        reserved_at=_iso(datetime.now(timezone.utc) - timedelta(days=2)),
    )
    assert is_summary_reservation_stale(failed) is False


def test_stale_predicate_false_when_no_reservation():
    """A Summary row without any reservation metadata is not "stale" —
    it's never been reserved. The doctor should not act on these."""
    bare = SimpleNamespace(extended_data={})
    assert is_summary_reservation_stale(bare) is False

    none_data = SimpleNamespace(extended_data=None)
    assert is_summary_reservation_stale(none_data) is False


def test_stale_predicate_true_for_queued_past_long_ttl(monkeypatch):
    """If a queued reservation somehow lived past the LONG TTL (2h
    default), it's also stale. This is the original ``_has_active_
    reservation`` behaviour preserved through the public predicate."""
    monkeypatch.setenv("SUMMARY_RESERVATION_TTL_SECONDS", "7200")
    very_old = datetime.now(timezone.utc) - timedelta(seconds=10_000)
    summary = _summary_with_reservation(
        state="queued",
        reserved_at=_iso(very_old),
    )
    assert is_summary_reservation_stale(summary) is True
