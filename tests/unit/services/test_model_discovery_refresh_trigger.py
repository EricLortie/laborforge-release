"""Tests for the observe-on-use → async catalog refresh trigger.

When an agent successfully calls a provider, ``observe_model_use`` is
the highest-signal moment to refresh stale catalog data — the model is
demonstrably live and we have a fresh handle on the right ecosystem
credentials. Before this change, the observe path only consulted the
frozen LiteLLM static cost map; if LiteLLM didn't know the model, the
catalog stayed wrong indefinitely. After this change, an unknown or
stale catalog row triggers an async Celery refresh (via
``sync_single_provider.delay``) for that provider.

These tests pin the gating logic:

- Catalog missing or older than ``CATALOG_STALENESS_THRESHOLD`` → enqueue
- Catalog fresh (verified within threshold) → skip
- Snapshot's ``last_discovered_at`` within ``OBSERVE_REFRESH_THROTTLE`` → skip
  (prevents a thundering-herd from a hot model)
- Throttle is recorded by stamping the snapshot's ``last_discovered_at``
  to NOW when we enqueue, so concurrent calls inside the throttle window
  see the trigger as already-fired.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

import pytest

from modules.services import model_discovery_service as mds_module
from modules.services.model_discovery_service import (
    CATALOG_STALENESS_THRESHOLD,
    OBSERVE_REFRESH_THROTTLE,
    ModelDiscoveryService,
)


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

class _FakeQuery:
    """Minimal db.query().filter().first() shim returning a fixed row."""

    def __init__(self, result):
        self._result = result

    def filter(self, *_args, **_kwargs):
        return self

    def first(self):
        return self._result


class _FakeDB:
    """Returns a different fake row per model class."""

    def __init__(self, mapping):
        self._mapping = mapping

    def query(self, model):
        return _FakeQuery(self._mapping.get(model))

    def commit(self):
        pass


# ---------------------------------------------------------------------------
# Test harness
# ---------------------------------------------------------------------------

def _make_snapshot(*, last_discovered_at=None):
    return SimpleNamespace(last_discovered_at=last_discovered_at)


def _make_service(*, catalog_row):
    from modules.models import ProviderModel

    db = _FakeDB({ProviderModel: catalog_row})
    return ModelDiscoveryService(db)


def _fresh(now=None):
    now = now or datetime.now(timezone.utc)
    return now


# ---------------------------------------------------------------------------
# Catalog-staleness branch
# ---------------------------------------------------------------------------

def test_trigger_enqueues_when_catalog_row_missing():
    """No ProviderModel for (provider, model_name) → enqueue refresh."""
    service = _make_service(catalog_row=None)
    snap = _make_snapshot(last_discovered_at=None)

    with patch("modules.tasks.model_sync_tasks.sync_single_provider") as task:
        task.delay.return_value = MagicMock(id="task-deadbeef")
        task_id = service._maybe_trigger_async_refresh(
            ecosystem_id=1,
            provider="deepseek",
            model_name="deepseek-v4-pro",
            snapshot=snap,
        )

    task.delay.assert_called_once_with(provider="deepseek", ecosystem_id=1)
    assert task_id == "task-deadbeef"
    # We must stamp the snapshot's last_discovered_at to NOW so concurrent
    # callers within the throttle window see the trigger as fired.
    assert snap.last_discovered_at is not None


def test_trigger_enqueues_when_catalog_row_is_stale():
    """ProviderModel.last_verified older than threshold → enqueue."""
    eight_days_ago = datetime.now(timezone.utc) - timedelta(days=8)
    catalog = SimpleNamespace(last_verified=eight_days_ago)
    service = _make_service(catalog_row=catalog)
    snap = _make_snapshot(last_discovered_at=None)

    with patch("modules.tasks.model_sync_tasks.sync_single_provider") as task:
        task.delay.return_value = MagicMock(id="task-1")
        service._maybe_trigger_async_refresh(
            ecosystem_id=1,
            provider="openai",
            model_name="gpt-5",
            snapshot=snap,
        )

    task.delay.assert_called_once()


def test_trigger_enqueues_when_catalog_has_never_been_verified():
    """ProviderModel.last_verified is None → treat as stale, enqueue."""
    catalog = SimpleNamespace(last_verified=None)
    service = _make_service(catalog_row=catalog)
    snap = _make_snapshot(last_discovered_at=None)

    with patch("modules.tasks.model_sync_tasks.sync_single_provider") as task:
        task.delay.return_value = MagicMock(id="task-1")
        service._maybe_trigger_async_refresh(
            ecosystem_id=1,
            provider="anthropic",
            model_name="claude-opus-5",
            snapshot=snap,
        )

    task.delay.assert_called_once()


def test_trigger_skips_when_catalog_is_fresh():
    """ProviderModel.last_verified within threshold → no enqueue."""
    yesterday = datetime.now(timezone.utc) - timedelta(days=1)
    catalog = SimpleNamespace(last_verified=yesterday)
    service = _make_service(catalog_row=catalog)
    snap = _make_snapshot(last_discovered_at=None)

    with patch("modules.tasks.model_sync_tasks.sync_single_provider") as task:
        result = service._maybe_trigger_async_refresh(
            ecosystem_id=1,
            provider="deepseek",
            model_name="deepseek-chat",
            snapshot=snap,
        )

    task.delay.assert_not_called()
    assert result is None


# ---------------------------------------------------------------------------
# Throttle branch
# ---------------------------------------------------------------------------

def test_trigger_skips_inside_throttle_window():
    """Even when catalog is stale, don't re-enqueue inside throttle window."""
    two_weeks_ago = datetime.now(timezone.utc) - timedelta(days=14)
    catalog = SimpleNamespace(last_verified=two_weeks_ago)
    service = _make_service(catalog_row=catalog)

    # Snapshot was rediscovered 5 minutes ago — well inside the 15-min throttle.
    snap = _make_snapshot(
        last_discovered_at=datetime.now(timezone.utc) - timedelta(minutes=5)
    )

    with patch("modules.tasks.model_sync_tasks.sync_single_provider") as task:
        result = service._maybe_trigger_async_refresh(
            ecosystem_id=1,
            provider="deepseek",
            model_name="deepseek-v4-pro",
            snapshot=snap,
        )

    task.delay.assert_not_called()
    assert result is None


def test_trigger_enqueues_when_throttle_window_elapsed():
    """Throttle window past → re-enqueue allowed."""
    two_weeks_ago = datetime.now(timezone.utc) - timedelta(days=14)
    catalog = SimpleNamespace(last_verified=two_weeks_ago)
    service = _make_service(catalog_row=catalog)

    snap = _make_snapshot(
        last_discovered_at=datetime.now(timezone.utc) - timedelta(hours=2)
    )

    with patch("modules.tasks.model_sync_tasks.sync_single_provider") as task:
        task.delay.return_value = MagicMock(id="task-1")
        service._maybe_trigger_async_refresh(
            ecosystem_id=1,
            provider="deepseek",
            model_name="deepseek-v4-pro",
            snapshot=snap,
        )

    task.delay.assert_called_once()


# ---------------------------------------------------------------------------
# Threshold sanity checks (so accidentally retuning these constants surfaces)
# ---------------------------------------------------------------------------

def test_thresholds_are_sane():
    """Lock in the operator-facing semantics of the two constants.

    If a future tuning makes the catalog-staleness threshold shorter than
    the throttle, the trigger would never fire (throttle would always
    cover the stale window). If the staleness threshold gets pushed
    longer than a month, operators are running on stale prices for too
    long.
    """
    assert OBSERVE_REFRESH_THROTTLE < CATALOG_STALENESS_THRESHOLD
    assert CATALOG_STALENESS_THRESHOLD <= timedelta(days=30)
    assert OBSERVE_REFRESH_THROTTLE >= timedelta(minutes=5)
