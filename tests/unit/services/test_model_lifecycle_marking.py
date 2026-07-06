"""Tests for ``ModelDiscoveryService.mark_model_lifecycle``.

Provider /models endpoints don't carry sunset metadata. When DeepSeek
announces that ``deepseek-chat`` retires on 2026-07-24, that model is
still in the live listing today — the auto-sync path can't know.
``mark_model_lifecycle`` is the operator/agent-driven entrypoint for
recording lifecycle events ahead of time so the UI can show "retiring
in N days" warnings and cost reports can flag workloads needing
migration.

Behavior pinned here:

- Marking sunset_date in the future leaves is_available untrue (the
  model still works until then).
- Marking sunset_date in the past flips is_available=False AND
  is_deprecated=True — providers sometimes keep doc pages live past
  the actual cutover.
- All three fields (deprecation_date, sunset_date, is_deprecated) are
  independently optional; not passing them leaves them untouched.
- ``reason`` lands in extended_metadata["lifecycle_notes"] for audit.
- Returning ``model_not_in_catalog`` for a missing row.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.services.model_discovery_service import ModelDiscoveryService


class _FakeRowQuery:
    def __init__(self, row):
        self._row = row

    def filter(self, *_a, **_kw):
        return self

    def first(self):
        return self._row


class _FakeDB:
    def __init__(self, row):
        self.row = row
        self.committed = False

    def query(self, _model):
        return _FakeRowQuery(self.row)

    def commit(self):
        self.committed = True

    def add(self, _obj):
        pass


def _make_catalog_row(**overrides):
    """A ProviderModel-shaped SimpleNamespace covering the fields the
    lifecycle marker reads/writes."""
    defaults = {
        "provider": "deepseek",
        "model_name": "deepseek-chat",
        "is_available": True,
        "is_deprecated": False,
        "deprecation_date": None,
        "sunset_date": None,
        "extended_metadata": None,
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def test_marks_future_sunset_without_flipping_availability():
    """Sunset 60 days out → still available today, but the date is recorded."""
    row = _make_catalog_row()
    db = _FakeDB(row=row)
    service = ModelDiscoveryService(db)

    future = datetime.now(timezone.utc) + timedelta(days=63)
    result = service.mark_model_lifecycle(
        provider="deepseek",
        model_name="deepseek-chat",
        sunset_date=future,
        reason="Vendor announced retirement on 2026-04-24",
    )

    assert result["success"] is True
    assert row.sunset_date == future
    # Still available — not past sunset yet.
    assert row.is_available is True
    # Lifecycle notes captured for audit.
    assert row.extended_metadata is not None
    notes = row.extended_metadata.get("lifecycle_notes")
    assert isinstance(notes, list) and len(notes) == 1
    assert "Vendor announced retirement" in notes[0]["reason"]


def test_past_sunset_flips_available_and_deprecated():
    """If sunset_date is in the past, the model is effectively retired
    even if the provider's docs page is still live."""
    row = _make_catalog_row()
    db = _FakeDB(row=row)
    service = ModelDiscoveryService(db)

    past = datetime.now(timezone.utc) - timedelta(days=1)
    result = service.mark_model_lifecycle(
        provider="deepseek",
        model_name="deepseek-chat",
        sunset_date=past,
    )

    assert result["success"] is True
    assert row.sunset_date == past
    assert row.is_available is False
    assert row.is_deprecated is True


def test_optional_fields_dont_overwrite_when_not_provided():
    """Passing only is_deprecated must leave dates untouched."""
    existing_sunset = datetime.now(timezone.utc) + timedelta(days=30)
    row = _make_catalog_row(sunset_date=existing_sunset)
    db = _FakeDB(row=row)
    service = ModelDiscoveryService(db)

    service.mark_model_lifecycle(
        provider="deepseek",
        model_name="deepseek-chat",
        is_deprecated=True,
    )

    assert row.is_deprecated is True
    assert row.sunset_date == existing_sunset  # untouched


def test_returns_failure_when_model_not_in_catalog():
    db = _FakeDB(row=None)
    service = ModelDiscoveryService(db)

    result = service.mark_model_lifecycle(
        provider="deepseek",
        model_name="deepseek-imaginary",
        is_deprecated=True,
    )

    assert result["success"] is False
    assert result["reason"] == "model_not_in_catalog"


def test_lifecycle_notes_are_capped_at_20_entries():
    """Audit trail shouldn't grow without bound."""
    row = _make_catalog_row(extended_metadata={
        "lifecycle_notes": [
            {"at": "2026-01-01T00:00:00+00:00", "reason": f"prior #{i}", "before": {}, "after": {}}
            for i in range(20)
        ]
    })
    db = _FakeDB(row=row)
    service = ModelDiscoveryService(db)

    service.mark_model_lifecycle(
        provider="deepseek",
        model_name="deepseek-chat",
        is_deprecated=True,
        reason="newest",
    )

    notes = row.extended_metadata["lifecycle_notes"]
    assert len(notes) == 20
    # Oldest is dropped, newest is appended.
    assert notes[-1]["reason"] == "newest"
    assert notes[0]["reason"] == "prior #1"
