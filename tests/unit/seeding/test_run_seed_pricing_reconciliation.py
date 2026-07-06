"""Regression test: run_seed.py runs pricing reconciliation synchronously.

The May 2026 reset audit caught `cost.attribution_quality` FAIL on 113
unknown-pricing records — a boot-time race where the vector pipeline fired
embedding calls before `provider_models` had the embedding model row.

There is already a hourly Celery beat task (`reconcile_unified_costs`) that
clears these eventually, but the integrity check runs first. The fix runs
the same `UnifiedCostService.reconcile_unknown_costs` synchronously at end
of seed so the integrity report doesn't see leftover unknowns from the
seed-time race.
"""

from __future__ import annotations

from pathlib import Path


_TARGET = (
    Path(__file__).resolve().parents[3]
    / "scripts"
    / "seed"
    / "run_seed.py"
)


def _read_source() -> str:
    return _TARGET.read_text(encoding="utf-8")


def test_run_seed_invokes_pricing_reconciliation():
    """run_seed.py must run reconcile_unknown_costs synchronously after
    seeding completes; otherwise the seed-time race window stays open
    until the next hourly Celery tick."""
    source = _read_source()

    # Must import the shared service the celery task uses.
    assert "from modules.services.unified_cost_service import UnifiedCostService" in source, (
        "Run reconcile via the existing service so behavior stays "
        "consistent with the periodic celery task."
    )

    # Must call reconcile_unknown_costs.
    assert "reconcile_unknown_costs" in source, (
        "Pricing reconciliation must call reconcile_unknown_costs at end "
        "of seed so the cost.attribution_quality integrity check doesn't "
        "see the seed-time race window."
    )

    # The reconciliation must happen BEFORE the integrity check / status
    # warm-up so the integrity report doesn't see leftover unknowns.
    recon_idx = source.find("reconcile_unknown_costs")
    snapshot_idx = source.find("Warm dashboard snapshots")
    assert recon_idx >= 0 and snapshot_idx >= 0
    assert recon_idx < snapshot_idx, (
        "Pricing reconciliation must run before dashboard-snapshot warmup "
        "so the snapshot reflects reconciled state."
    )
