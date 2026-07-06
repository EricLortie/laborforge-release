"""Regression test: the seed orchestrator wires both the bundled
model-catalog seed AND the per-ecosystem snapshot bootstrap.

Before this change, ``scripts/seed/run_seed.py`` called only
``sync_all_provider_models`` (HTTP, admin-scoped). Two failure modes:

1. **No API keys** → global ``ProviderModel`` catalog stays empty after
   reset; save-time validator + integrity check have nothing to
   validate against.
2. **Keys present** → catalog populates but
   ``ProviderModelSnapshot`` rows only get attributed to admin; every
   non-admin ecosystem ends up with zero snapshots and the integrity
   check fires ``providers.agent_model_catalog_missing`` for each
   (ecosystem, provider) pair with live agents.

The fix wires two purely-deterministic, no-network calls into the
seed flow:

- ``seed_provider_models(db)`` BEFORE the API sync — populates the
  global catalog from bundled data (free-tier list + LiteLLM offline
  pricing DB + curated YAML) and bootstraps initial snapshots.
- ``_seed_model_snapshots_from_catalog(db)`` AFTER the API sync — re-
  runs the per-ecosystem snapshot bootstrap to pick up any models the
  API sync discovered (idempotent; safe to re-run).

Both are safe under the seeding gate: only read ``Ecosystem`` rows +
their own bundled inputs, only write ``ProviderModel`` /
``ProviderModelSnapshot``. No network, no Celery, no LLM.

Source-pin style (no DB / no full-module import) so the unit suite
passes in any Python environment, not just docker. The actual seed
runs in CI/docker exercise the behaviour end-to-end.

See: docs/architecture/RESOURCE_GOVERNANCE_PLAN.md — Phase 7 (seed
deterministic catalog + snapshot bootstrap).
"""

from __future__ import annotations

from pathlib import Path


def _read_run_seed_source() -> str:
    p = (
        Path(__file__).resolve().parents[2]
        / "scripts"
        / "seed"
        / "run_seed.py"
    )
    return p.read_text(encoding="utf-8")


class TestRunSeedImportsBothBundledHelpers:
    """The seed orchestrator must import both helpers from
    ``modules.seed_provider_models``. Pinning the import surface in
    addition to the call sites catches accidental removal during
    refactors that only edit one or the other."""

    def test_imports_seed_provider_models(self):
        source = _read_run_seed_source()
        assert "from modules.seed_provider_models import" in source, (
            "run_seed must import from modules.seed_provider_models"
        )
        assert "seed_provider_models" in source, (
            "run_seed must reference seed_provider_models (bundled catalog seed)"
        )

    def test_imports_snapshot_bootstrap_helper(self):
        source = _read_run_seed_source()
        assert "_seed_model_snapshots_from_catalog" in source, (
            "run_seed must reference _seed_model_snapshots_from_catalog "
            "(per-ecosystem snapshot bootstrap)"
        )


class TestRunSeedCallSequence:
    """The three model-catalog steps must run in this order:

    1. ``seed_provider_models(db)`` — bundled catalog seed (no network)
    2. ``sync_all_provider_models(db)`` — API sync (network-dependent)
    3. ``_seed_model_snapshots_from_catalog(db)`` — re-bootstrap to
       propagate API-discovered models into every ecosystem's snapshots

    Ordering matters: step 3 must run AFTER step 2 so it picks up any
    API-discovered models. Step 1 must run BEFORE step 2 so a no-keys
    reset still yields a populated catalog before the API sync no-ops."""

    def test_bundled_seed_runs_before_api_sync(self):
        source = _read_run_seed_source()
        bundled_pos = source.find("bundled_result = seed_provider_models(db)")
        api_sync_pos = source.find("model_sync_result = sync_all_provider_models(db)")
        assert bundled_pos > 0, "Bundled seed call site not found"
        assert api_sync_pos > 0, "API sync call site not found"
        assert bundled_pos < api_sync_pos, (
            "Bundled seed must run BEFORE the API sync so a no-keys "
            "reset still has data in the global catalog"
        )

    def test_snapshot_bootstrap_runs_after_api_sync(self):
        source = _read_run_seed_source()
        api_sync_pos = source.find("model_sync_result = sync_all_provider_models(db)")
        snapshot_pos = source.find("_seed_model_snapshots_from_catalog(db)")
        assert api_sync_pos > 0, "API sync call site not found"
        assert snapshot_pos > 0, "Snapshot bootstrap call site not found"
        assert snapshot_pos > api_sync_pos, (
            "Snapshot bootstrap must run AFTER the API sync so it picks "
            "up models the API discovered (otherwise per-ecosystem "
            "snapshots miss provider-API-only models)"
        )


class TestRunSeedErrorHandlingIsBestEffort:
    """Each of the three steps must be wrapped in its own try/except
    with db.rollback() — a failure in any one step must NOT abort the
    rest of the seed. The model catalog is recoverable later (next
    scheduled task tick); seed shouldn't hard-fail when admin's
    OpenRouter key is misconfigured."""

    def test_bundled_seed_step_has_try_except(self):
        source = _read_run_seed_source()
        # Find the bundled-seed call and verify there's a try/except
        # around it. Crude but adequate — the call site is unique.
        idx = source.find("bundled_result = seed_provider_models(db)")
        assert idx > 0
        # Walk back ~250 chars and forward ~400 to verify the
        # surrounding try/except + rollback exist.
        ctx = source[max(0, idx - 300) : idx + 500]
        assert "try:" in ctx, "Bundled seed must be wrapped in try:"
        assert "except Exception" in ctx, "Bundled seed must catch Exception"
        assert "db.rollback()" in ctx, (
            "Bundled seed failure must rollback its own work"
        )

    def test_snapshot_bootstrap_step_has_try_except(self):
        source = _read_run_seed_source()
        idx = source.find("_seed_model_snapshots_from_catalog(db)")
        assert idx > 0
        # Find the SECOND occurrence (the explicit re-bootstrap after
        # API sync). The first appears only inside the docstring +
        # import; the actual call site is the one after the API sync.
        # We search after the API sync line to be sure.
        api_sync_idx = source.find("model_sync_result = sync_all_provider_models(db)")
        bootstrap_call_idx = source.find(
            "_seed_model_snapshots_from_catalog(db)", api_sync_idx
        )
        assert bootstrap_call_idx > api_sync_idx
        ctx = source[
            max(0, bootstrap_call_idx - 300) : bootstrap_call_idx + 400
        ]
        assert "try:" in ctx, "Snapshot bootstrap must be wrapped in try:"
        assert "except Exception" in ctx, (
            "Snapshot bootstrap must catch Exception"
        )
        assert "db.rollback()" in ctx, (
            "Snapshot bootstrap failure must rollback its own work"
        )


class TestUnderlyingHelpersStillDeterministic:
    """Defensive pin against future refactors of the helper
    implementations themselves — they must NOT acquire network or LLM
    dependencies, otherwise running them under the seed gate becomes
    unsafe."""

    def _read_helper_source(self) -> str:
        p = (
            Path(__file__).resolve().parents[2]
            / "modules"
            / "seed_provider_models.py"
        )
        return p.read_text(encoding="utf-8")

    def test_snapshot_bootstrap_helper_has_no_network_imports(self):
        """``_seed_model_snapshots_from_catalog`` reads from the global
        ``ProviderModel`` catalog and writes to ``ProviderModelSnapshot``
        — no HTTP, no LiteLLM calls, no Celery dispatch."""
        source = self._read_helper_source()
        # Extract the function body (terminates at next top-level def).
        import re

        m = re.search(
            r"def _seed_model_snapshots_from_catalog\(.*?(?=\ndef |\Z)",
            source,
            re.DOTALL,
        )
        assert m, "Could not locate _seed_model_snapshots_from_catalog"
        body = m.group(0)

        # Forbid HTTP / network / async-call libraries
        for forbidden in (
            "import requests",
            "import httpx",
            "import litellm",
            "celery_app",
            ".delay(",
            ".apply_async(",
        ):
            assert forbidden not in body, (
                f"Snapshot bootstrap must remain network-free; found "
                f"forbidden token: {forbidden!r}"
            )

    def test_bundled_seed_has_no_network_imports_in_signature(self):
        """``seed_provider_models`` orchestrates three bundled sources
        — none of them should hit the network. (The HTTP sync lives in
        ``sync_all_provider_models``, in a different module.)"""
        source = self._read_helper_source()
        import re

        m = re.search(
            r"def seed_provider_models\(.*?(?=\ndef |\Z)",
            source,
            re.DOTALL,
        )
        assert m, "Could not locate seed_provider_models"
        body = m.group(0)
        # The function body itself must not import HTTP libraries
        for forbidden in ("import requests", "import httpx", ".apply_async("):
            assert forbidden not in body, (
                f"Bundled seed must remain network-free; found {forbidden!r}"
            )
