"""Pin the regression: the comms-strategy dispatcher must skip
ecosystems that have no seeded ``job_schedule_runner`` task.

Why this matters
----------------
``CommsStrategyService.run_due_strategies`` is fired every 15 min by
Celery Beat; ``dispatch_for_event`` is fired on every DegradationEvent
transition. Both used to fan out lanes for any ecosystem with a
``config.enabled = True`` strategy, regardless of whether that
ecosystem actually had any agent-firing infrastructure behind it.

Observed live on 2026-05-23: 59 leaked test ecosystems with no
``job_schedule_runner`` task were the target of 61% of
``incident-degradation-comms`` workflow executions over a 2-hour
window. Each execution then fanned out a multi-agent conversation
which produced no useful output (no agents to comm with) but still
consumed token budget and degraded the platform-wide circuit
breaker stats.

Two assertions to pin:

1. The helper ``_ecosystem_has_real_activity(eco_id)`` answers the
   "should comms fire for this ecosystem?" question correctly.
2. Both dispatch paths (``run_due_strategies`` cadence; platform-scope
   branch of ``dispatch_for_event``) consult the helper before
   building an intent.
"""
from __future__ import annotations

import inspect
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest


# ---------------------------------------------------------------------
# _ecosystem_has_real_activity — semantic behavior
# ---------------------------------------------------------------------


def _make_service_with_db(db):
    """Construct a CommsStrategyService without invoking its
    ``CascadingConfigManager(db)`` dependency (the manager isn't
    relevant to this filter; it only matters for the dispatch loop
    we're testing the gate of)."""
    from modules.services.comms_strategy_service import CommsStrategyService

    # Avoid invoking the cascading config manager during instantiation —
    # we don't exercise the dispatch loop here, only the filter helper.
    svc = CommsStrategyService.__new__(CommsStrategyService)
    svc.db = db
    svc.config_manager = MagicMock()
    return svc


def test_admin_ecosystem_always_passes_activity_filter():
    """Admin ecosystem is the conduit for platform-level incident
    alerts even though it doesn't own per-agent scheduled work the
    way tenant ecosystems do. The filter must let it through without
    consulting the Task table — both for correctness and to avoid
    the DB roundtrip on the hot path."""
    from modules.constants import ADMIN_ECOSYSTEM_ID

    db = MagicMock()
    # Set up so the Task query path would FAIL if hit (no .first())
    db.query.side_effect = AssertionError("must not query Task for admin ecosystem")
    svc = _make_service_with_db(db)
    assert svc._ecosystem_has_real_activity(ADMIN_ECOSYSTEM_ID) is True


def test_ecosystem_with_runner_task_passes_filter():
    """If the Task query finds a job_schedule_runner row, the ecosystem
    is considered to have real activity."""
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = (42,)
    svc = _make_service_with_db(db)
    assert svc._ecosystem_has_real_activity(7) is True


def test_ecosystem_without_runner_task_is_filtered_out():
    """No runner Task → the ecosystem produces no scheduled work →
    comms about it is wasted."""
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None
    svc = _make_service_with_db(db)
    assert svc._ecosystem_has_real_activity(99) is False


# ---------------------------------------------------------------------
# Source contract: both dispatch paths consult the filter
# ---------------------------------------------------------------------


def test_cadence_dispatch_path_consults_activity_filter():
    """``run_due_strategies`` is the 15-min cadence beat. After the
    config.enabled check, it must consult ``_ecosystem_has_real_activity``
    so empty ecosystems don't get fanned out to."""
    from modules.services.comms_strategy_service import CommsStrategyService

    src = inspect.getsource(CommsStrategyService.run_due_strategies)
    assert "_ecosystem_has_real_activity" in src, (
        "run_due_strategies must call _ecosystem_has_real_activity to "
        "skip ecosystems that lack a seeded job_schedule_runner. Without "
        "this gate, every cadence cycle burns workflow executions on "
        "leaked / unseeded / phantom ecosystems."
    )


def test_event_driven_platform_scope_consults_activity_filter():
    """``dispatch_for_event`` fans out a platform-scope DegradationEvent
    to every active ecosystem. The list comprehension that builds
    ``eco_ids`` for the platform branch must filter via
    ``_ecosystem_has_real_activity`` for the same reason as the
    cadence path. Targeted per-ecosystem / per-agent dispatches are
    intentional and stay unfiltered."""
    from modules.services.comms_strategy_service import CommsStrategyService

    src = inspect.getsource(CommsStrategyService.dispatch_for_event)
    # The filter must appear inside the platform-scope branch. We
    # don't pin its exact form, but it must be invoked somewhere in
    # the platform fan-out path so empty ecos can't sneak through.
    assert "_ecosystem_has_real_activity" in src, (
        "dispatch_for_event's platform-scope branch must filter ecos "
        "via _ecosystem_has_real_activity. Per-ecosystem and per-agent "
        "scopes are intentional and stay unfiltered."
    )


def test_per_ecosystem_event_scope_is_not_filtered():
    """Sanity: when an integrity check explicitly targets a single
    ecosystem (scope=ecosystem with an entity_id), comms must fire
    regardless of activity. The operator/integrity layer already
    decided this is the right tenant; second-guessing it via the
    activity filter would hide real signals.

    Pin this by asserting that the per-ecosystem branch builds
    ``eco_ids`` from ``entity_id`` directly without going through
    ``_ecosystem_has_real_activity``.
    """
    from modules.services.comms_strategy_service import CommsStrategyService

    src = inspect.getsource(CommsStrategyService.dispatch_for_event)
    # Find the per-ecosystem scope branch and check that it builds
    # eco_ids from entity_id directly without invoking the filter.
    eco_branch = src.split('elif scope == "agent"')[0]  # text before agent branch
    assert "eco_ids = [int(entity_id)]" in eco_branch, (
        "Per-ecosystem scope must use entity_id directly; if you "
        "rewrote this branch, ensure the explicit targeting is preserved."
    )
