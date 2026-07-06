"""Tests for the pre-flight catalog seed in ``run_seed.py``.

Pins the fix for the seed-time pricing-warning storm: the model
catalog must be populated BEFORE ``YAMLSeeder.seed_all`` (which
triggers vectorization on agent/memory creation) so that embedding
calls find pricing data live in ``ProviderModel``, not blank.

Before the fix:
  Step 1 (seeder.seed_all)  -- 21:07:27 — first embedding call
  Step 3a (seed_provider_models)  -- 21:13:49 — pricing finally lands
  ~6 minutes of "No pricing data available" warnings; 218 cost
  records had to be reconciled after-the-fact.

After the fix:
  Step 0 (NEW: seed_provider_models_catalog)  -- pricing live
  Step 1 (seeder.seed_all)  -- embeddings price correctly at write time
  Step 3a (seed_provider_models)  -- still runs, now idempotent +
    handles the per-ecosystem snapshot bootstrap (needs ecosystems)
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest


_RUN_SEED = Path("scripts/seed/run_seed.py")


def _read_run_seed_source() -> str:
    return _RUN_SEED.read_text(encoding="utf-8")


class TestPreflightCatalogCallSequence:
    """The new pre-flight catalog seed runs BEFORE ``seeder.seed_all``."""

    def test_catalog_helper_called_in_run_seed(self):
        source = _read_run_seed_source()
        assert "seed_provider_models_catalog" in source, (
            "run_seed.py must invoke seed_provider_models_catalog "
            "to pre-flight the catalog before YAML seeding"
        )

    def test_preflight_runs_before_seeder_seed_all(self):
        source = _read_run_seed_source()
        preflight_pos = source.find("seed_provider_models_catalog(")
        seed_all_pos = source.find("seeder.seed_all(")
        assert preflight_pos > 0, "Pre-flight catalog call not found"
        assert seed_all_pos > 0, "seeder.seed_all call not found"
        assert preflight_pos < seed_all_pos, (
            "Pre-flight catalog seed MUST run before seeder.seed_all so "
            "agent/memory vectorization during YAML seeding finds the "
            "pricing catalog populated"
        )

    def test_preflight_runs_before_step_3a_bundled_seed(self):
        """The existing step 3a seed_provider_models call should still
        come after pre-flight — they're idempotent friends, but the
        ordering matters for the comment narrative."""
        source = _read_run_seed_source()
        preflight_pos = source.find("seed_provider_models_catalog(")
        step_3a_pos = source.find("bundled_result = seed_provider_models(db)")
        assert preflight_pos > 0
        assert step_3a_pos > 0
        assert preflight_pos < step_3a_pos

    def test_preflight_step_has_try_except(self):
        """Pre-flight failure must not abort the rest of the seed —
        step 3a will retry the same write."""
        source = _read_run_seed_source()
        idx = source.find("seed_provider_models_catalog(")
        assert idx > 0
        # Walk back ~300 chars and forward ~600 to verify the
        # surrounding try/except + warning log exist.
        ctx = source[max(0, idx - 400) : idx + 600]
        assert "try:" in ctx, "Pre-flight catalog seed must be wrapped in try:"
        assert "except Exception" in ctx, "Pre-flight must catch Exception"
        # Must explicitly note that step 3a will retry, so the
        # operator reading the log understands a single failure
        # isn't fatal.
        assert "retry" in ctx.lower() or "will retry" in ctx.lower()


class TestCatalogHelperIsCatalogOnly:
    """``seed_provider_models_catalog`` must NOT depend on ecosystems
    existing — that's the whole point of splitting it from
    ``seed_provider_models``."""

    def test_helper_exists(self):
        from modules.seed_provider_models import seed_provider_models_catalog
        assert callable(seed_provider_models_catalog)

    def test_helper_does_not_call_snapshot_bootstrap(self):
        """The snapshot bootstrap (step 4) reads ``Ecosystem`` rows
        and would fail if called before ``seeder.seed_all``. The
        catalog helper must NOT call it."""
        import inspect
        from modules.seed_provider_models import seed_provider_models_catalog
        source = inspect.getsource(seed_provider_models_catalog)
        assert "_seed_model_snapshots_from_catalog" not in source, (
            "seed_provider_models_catalog must not invoke the snapshot "
            "bootstrap (that needs ecosystems to exist; would fail at "
            "pre-flight time)"
        )

    def test_combined_function_still_calls_snapshot(self):
        """``seed_provider_models`` (the combined entrypoint) must STILL
        run the snapshot bootstrap so existing callers (admin MCP tool,
        standalone CLI) keep getting the full pipeline."""
        import inspect
        from modules.seed_provider_models import seed_provider_models
        source = inspect.getsource(seed_provider_models)
        assert "_seed_model_snapshots_from_catalog" in source, (
            "seed_provider_models must still call the snapshot bootstrap "
            "after catalog seed (backwards-compat for existing callers)"
        )

    def test_combined_function_delegates_to_catalog_helper(self):
        """``seed_provider_models`` should delegate to the new helper
        for the catalog work — not duplicate it. DRY check."""
        import inspect
        from modules.seed_provider_models import seed_provider_models
        source = inspect.getsource(seed_provider_models)
        assert "seed_provider_models_catalog(" in source, (
            "seed_provider_models should call seed_provider_models_catalog "
            "instead of inlining the same logic"
        )
