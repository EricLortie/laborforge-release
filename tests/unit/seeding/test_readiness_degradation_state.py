"""The seeder's failed-readiness DegradationState must use real model columns.

The prior code referenced nonexistent attributes (entity_type / details /
disabled_by) and would raise AttributeError/TypeError if an ecosystem ever failed
readiness during seeding. Hermetic — model construction only.
"""
from __future__ import annotations

from datetime import datetime, timezone


def test_readiness_degradation_state_uses_valid_columns():
    from modules.models import DegradationState

    # Constructs cleanly with the corrected columns (the old kwargs would TypeError).
    ds = DegradationState(
        scope="ecosystem",
        entity_id=5,
        status="disabled",
        reason="Failed readiness checks during seeding: ['x']",
        triggered_by="seed_readiness",
        trigger_metrics={"disabled_by": "seed", "readiness_report": {}},
        disabled_at=datetime.now(timezone.utc),
        recovery_mode="manual",
    )
    assert ds.scope == "ecosystem" and ds.entity_id == 5
    assert ds.trigger_metrics["disabled_by"] == "seed"
    # The columns the old (broken) code referenced do not exist on the model.
    assert not hasattr(DegradationState, "entity_type")
    assert not hasattr(DegradationState, "details")
