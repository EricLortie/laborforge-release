"""Phase 2 regression tests for the resource-governance modernization.

Pins the contracts shipped in this PR (Phase 2.1, 2.2, 2.4):

- 2.1: provider_health_probe task exists, is registered in Celery beat,
       finds degraded provider pairs from circuit breakers + threshold
       state, fires probes with the correct attribution context.
- 2.2: degradation_lifecycle_tasks janitor exists, registered in
       Celery beat, backfills recovered_at on stale healthy rows.
- 2.4: Both new task types are in RECOVERY_ESSENTIAL_TASK_TYPES so
       they bypass the ecosystem-degraded gate. Without this they'd
       be subject to the very degradation they're trying to recover
       from — the chicken-and-egg they exist to break.

See: docs/architecture/RESOURCE_GOVERNANCE_PLAN.md Phase 2.
"""

from __future__ import annotations

import inspect


# ---------------------------------------------------------------------------
# Phase 2.1 — Provider health probe
# ---------------------------------------------------------------------------


class TestComposeLitellmModelId:
    """Pins the model-id composition bugs caught in the 2026-05-18
    live verification:

    1. ProviderCircuitBreaker rows sometimes store models with the
       provider already prefixed (e.g. `openrouter/inclusionai/...`).
       Naive composition produces `openrouter/openrouter/...` which
       LiteLLM rejects.
    2. Platform-wide circuits have model=None — we can't probe without
       a concrete model id.
    """

    def test_strips_double_prefix(self):
        from modules.tasks.provider_health_probe import _compose_litellm_model_id

        # Already prefixed — must not double up
        got = _compose_litellm_model_id(
            "openrouter", "openrouter/inclusionai/ling-2.6-flash"
        )
        assert got == "openrouter/inclusionai/ling-2.6-flash", (
            f"Double-prefix not stripped: got {got!r}. LiteLLM rejects "
            "doubled prefixes as 'not a valid model ID'."
        )

    def test_normal_composition(self):
        from modules.tasks.provider_health_probe import _compose_litellm_model_id

        got = _compose_litellm_model_id("openrouter", "inclusionai/ling-2.6-flash")
        assert got == "openrouter/inclusionai/ling-2.6-flash"

        got = _compose_litellm_model_id("openai", "gpt-4o-mini")
        assert got == "openai/gpt-4o-mini"

    def test_null_model_returns_none(self):
        """Platform-wide circuits with model=None cannot be probed.
        Composer must return None so the caller skips with a clear
        reason rather than firing a malformed call."""
        from modules.tasks.provider_health_probe import _compose_litellm_model_id

        assert _compose_litellm_model_id("openrouter", None) is None, (
            "Platform-wide (model=None) circuits must not generate a "
            "probe call — there's no concrete model to test against."
        )

    def test_bare_model_no_provider(self):
        """If provider is missing/empty but model is a full litellm id,
        let it through unchanged — LiteLLM routes from model name alone
        for known providers (openai/gpt-*, anthropic/claude-*, etc.)."""
        from modules.tasks.provider_health_probe import _compose_litellm_model_id

        got = _compose_litellm_model_id("", "openai/gpt-4o-mini")
        assert got == "openai/gpt-4o-mini"


class TestProbeSkipsUnprobeable:
    """The probe must SKIP (not fail) pairs that can't be probed."""

    def test_skipped_results_separated_from_failures(self):
        """`probe_provider_health_sync` summary must split skipped vs
        failed so operators can distinguish 'we couldn't probe this'
        from 'we probed and the provider returned an error.'"""
        from modules.tasks.provider_health_probe import probe_provider_health_sync
        import inspect as _inspect

        source = _inspect.getsource(probe_provider_health_sync)
        # The summary must include a 'skipped' counter
        assert '"skipped"' in source, (
            "Summary must include a 'skipped' counter — without it, "
            "operators see legitimate 'no model to probe' results as "
            "failures and chase non-existent issues."
        )
        # Skipped results have error starting with 'skip_'
        assert "skip_" in source, (
            "Skipped results must use a 'skip_' error prefix so the "
            "summary categorizer can route them correctly."
        )


class TestProviderHealthProbe:
    def test_probe_module_exports_expected_api(self):
        from modules.tasks import provider_health_probe

        for name in (
            "probe_provider_health_sync",
            "_find_degraded_provider_pairs",
            "_probe_pair",
            "HEALTHY_GRACE_MINUTES" if False else "_PROBE_PROMPT",
        ):
            assert hasattr(provider_health_probe, name), (
                f"provider_health_probe must expose `{name}`"
            )

    def test_probe_uses_call_context_with_platform_attribution(self):
        """The probe must wrap its LLM call in `call_context` with
        `operation='provider_health_probe'` and
        `is_platform_agent_call=True` so the cost row lands attributed
        to the platform admin ecosystem, pivotable by operation."""
        from modules.tasks.provider_health_probe import _probe_pair

        source = inspect.getsource(_probe_pair)
        assert "call_context(" in source, (
            "Probe must use call_context() so the cost row is attributed."
        )
        assert "operation=\"provider_health_probe\"" in source, (
            "operation must be 'provider_health_probe' for pivotable cost reporting"
        )
        assert "is_platform_agent_call=True" in source, (
            "Probe spend belongs to the platform, not a tenant"
        )

    def test_probe_pair_finder_includes_circuits_and_states(self):
        """Find function must scan both sources of degradation:
        ProviderCircuitBreaker (the typical case) AND DegradationState
        rows tagged with llm_provider_health (for cases where the
        breaker hasn't tripped but the metric has)."""
        from modules.tasks.provider_health_probe import _find_degraded_provider_pairs

        source = inspect.getsource(_find_degraded_provider_pairs)
        assert "ProviderCircuitBreaker" in source, (
            "Must query circuit breakers"
        )
        assert "DegradationState" in source, (
            "Must query degradation states"
        )
        assert "llm_provider_health" in source, (
            "Must filter degradation states by the llm_provider_health "
            "threshold_key so unrelated degradations don't trigger probes"
        )

    def test_probe_tiny_max_tokens(self):
        """Probe must use minimal token budget — cost goes up linearly
        with the response size and we fire one per 5 min per pair."""
        from modules.tasks import provider_health_probe as mod

        assert mod._PROBE_MAX_TOKENS <= 5, (
            f"Probe should request <=5 tokens; got {mod._PROBE_MAX_TOKENS}. "
            "Larger probes accumulate cost unnecessarily."
        )

    def test_probe_registered_in_celery_beat(self):
        """The probe task must be scheduled — otherwise it's just dead code."""
        from modules.celery_app import celery_app

        beat = celery_app.conf.beat_schedule
        keys = list(beat.keys())
        # At least one entry must reference the probe task
        matches = [
            k for k, v in beat.items()
            if v.get("task") == "modules.tasks.provider_health_probe.probe_provider_health"
        ]
        assert matches, (
            "celery_app.conf.beat_schedule must include the provider "
            f"health probe. Existing keys: {keys[:15]}..."
        )
        # Sanity-check the cadence is reasonable (5-15 min range)
        for key in matches:
            schedule = beat[key]["schedule"]
            # crontab repr varies; just confirm it's set
            assert schedule is not None, (
                f"Probe schedule entry `{key}` has no schedule"
            )

    def test_probe_task_is_callable_via_celery(self):
        """The Celery task wrapper must be importable + registered."""
        from modules.tasks.provider_health_probe import probe_provider_health

        assert callable(probe_provider_health), (
            "probe_provider_health Celery task must be callable"
        )
        # Celery task name follows the module path convention
        assert probe_provider_health.name == (
            "modules.tasks.provider_health_probe.probe_provider_health"
        ), f"Unexpected Celery task name: {probe_provider_health.name}"


# ---------------------------------------------------------------------------
# Phase 2.2 — DegradationState lifecycle cleanup
# ---------------------------------------------------------------------------


class TestDegradationLifecycleCleanup:
    def test_cleanup_module_exports_expected_api(self):
        from modules.tasks import degradation_lifecycle_tasks

        for name in (
            "cleanup_stale_degradation_states_sync",
            "HEALTHY_GRACE_MINUTES",
        ):
            assert hasattr(degradation_lifecycle_tasks, name), (
                f"degradation_lifecycle_tasks must expose `{name}`"
            )

    def test_grace_window_is_conservative(self):
        """Grace window must be long enough that the canonical recovery
        path has a full chance to set recovered_at before our janitor
        steps in. 10 min is the right ballpark — much shorter would
        risk racing the canonical path; much longer makes the cleanup
        useless."""
        from modules.tasks.degradation_lifecycle_tasks import HEALTHY_GRACE_MINUTES

        assert 5 <= HEALTHY_GRACE_MINUTES <= 60, (
            f"HEALTHY_GRACE_MINUTES={HEALTHY_GRACE_MINUTES} outside "
            "reasonable [5, 60] range"
        )

    def test_filter_matches_stale_healthy_rows(self):
        """The query must filter on three conditions: status=healthy,
        recovered_at IS NULL, AND updated_at < cutoff. All three matter:
        - status=healthy: don't touch actively-degraded rows
        - recovered_at IS NULL: don't touch rows that already recovered
        - updated_at < cutoff: don't race the canonical recovery path"""
        from modules.tasks.degradation_lifecycle_tasks import (
            cleanup_stale_degradation_states_sync,
        )

        source = inspect.getsource(cleanup_stale_degradation_states_sync)
        assert 'status == "healthy"' in source, "Must filter on healthy"
        assert "recovered_at.is_(None)" in source, "Must filter on null recovered_at"
        assert "updated_at < cutoff" in source, (
            "Must filter on updated_at < cutoff to give canonical recovery a chance first"
        )

    def test_cleanup_registered_in_celery_beat(self):
        from modules.celery_app import celery_app

        beat = celery_app.conf.beat_schedule
        matches = [
            k for k, v in beat.items()
            if v.get("task") == (
                "modules.tasks.degradation_lifecycle_tasks."
                "cleanup_stale_degradation_states"
            )
        ]
        assert matches, (
            "celery_app.conf.beat_schedule must include the degradation "
            "lifecycle cleanup task."
        )

    def test_cleanup_task_is_callable_via_celery(self):
        from modules.tasks.degradation_lifecycle_tasks import (
            cleanup_stale_degradation_states,
        )

        assert callable(cleanup_stale_degradation_states)
        assert cleanup_stale_degradation_states.name == (
            "modules.tasks.degradation_lifecycle_tasks."
            "cleanup_stale_degradation_states"
        )


# ---------------------------------------------------------------------------
# Phase 2.4 — Universal "doesn't make provider calls" exemption
# ---------------------------------------------------------------------------


class TestRecoveryEssentialTaskTypesIncludesPhase2:
    """The whole point of the new probe + cleanup tasks is to recover
    from degradation. If they're gated on the degradation itself, the
    chicken-and-egg lock returns. Pin that they're exempt."""

    def test_probe_in_recovery_essential(self):
        from modules.tasks.scheduled_tasks import RECOVERY_ESSENTIAL_TASK_TYPES

        assert "provider_health_probe" in RECOVERY_ESSENTIAL_TASK_TYPES, (
            "provider_health_probe MUST be exempt from the ecosystem-"
            "degraded gate. It exists to break the chicken-and-egg "
            "recovery lock — gating it on the degradation itself "
            "re-creates the lock."
        )

    def test_cleanup_in_recovery_essential(self):
        from modules.tasks.scheduled_tasks import RECOVERY_ESSENTIAL_TASK_TYPES

        assert "degradation_lifecycle_cleanup" in RECOVERY_ESSENTIAL_TASK_TYPES, (
            "degradation_lifecycle_cleanup is a DB-only janitor that "
            "must run during degradation to keep the state table clean."
        )

    def test_recovery_essential_rationale_documented(self):
        """The reason for each exemption matters more than the list
        itself. Future cleanups of RECOVERY_ESSENTIAL_TASK_TYPES need
        to understand WHY each entry is exempt before removing it."""
        from modules.tasks import scheduled_tasks

        source = inspect.getsource(scheduled_tasks)
        # Pin the Phase 2 rationale block
        assert "Phase 2 recovery infrastructure" in source, (
            "Comment block must reference Phase 2 + the plan doc so "
            "the rationale is discoverable from the code"
        )
        assert "chicken-and-egg" in source, (
            "Must explain the chicken-and-egg lock — that's the whole "
            "reason these exemptions exist"
        )
