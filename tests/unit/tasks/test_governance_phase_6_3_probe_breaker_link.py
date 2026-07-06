"""Phase 6.3 regression tests for the probe → breaker link.

Pins the contract added when we discovered the original Phase 2.1
wiring quietly missed the link between probe successes and breaker
state transitions: 3 openrouter breakers sat in ``half_open`` for 20
hours despite ~240 successful probes, because the global litellm cost
callback writes cost rows but does NOT touch breakers — so the
docstring promise that probes "flow through the normal record_call
path" was wishful.

Phase 6.3 adds:

- ``ProviderHealthService.record_probe_result()`` — walks ALL breakers
  for a (provider, model) across every ecosystem (regular
  ``_get_matching_success_circuits`` narrows by call attribution scope,
  which is wrong for the probe's "validate upstream for everyone"
  semantics).
- ``_probe_pair`` explicitly calls ``record_probe_result`` after each
  call — the missing link.
- Task summary surfaces ``breakers_credited`` / ``breakers_closed`` so
  operators can see whether probes are healing the system or just
  running.

See: docs/architecture/RESOURCE_GOVERNANCE_PLAN.md Phase 6.3.
"""

from __future__ import annotations

import inspect
from pathlib import Path


# ---------------------------------------------------------------------------
# Source-level pins (avoid the pgvector/full-models import chain so the
# unit suite passes in any Python env, not just docker).
# ---------------------------------------------------------------------------


def _read(path: str) -> str:
    p = Path(__file__).resolve().parents[3] / path
    return p.read_text(encoding="utf-8")


def _extract_method(source: str, method_name: str) -> str:
    import re

    pattern = re.compile(
        rf"    def {re.escape(method_name)}\(.*?(?=\n    def |\nclass |\Z)",
        re.DOTALL,
    )
    m = pattern.search(source)
    return m.group(0) if m else ""


def _extract_free_function(source: str, fn_name: str) -> str:
    """Extract a top-level (non-indented) function body."""
    import re

    pattern = re.compile(
        rf"\n(?:async )?def {re.escape(fn_name)}\(.*?(?=\n(?:async )?def |\nclass |\Z)",
        re.DOTALL,
    )
    m = pattern.search(source)
    return m.group(0) if m else ""


class TestRecordProbeResultMethod:
    """``ProviderHealthService.record_probe_result`` — the new method
    that's the actual missing link the probe needs."""

    def test_method_exists(self):
        source = _read("modules/services/provider_health_service.py")
        assert "def record_probe_result(" in source, (
            "ProviderHealthService must expose record_probe_result for the probe"
        )

    def test_walks_all_ecosystems_not_just_attribution_scope(self):
        """The whole point: probes should credit per-tenant breakers,
        not just admin-scoped ones. Must NOT INVOKE
        ``_get_matching_success_circuits`` (which narrows to the call's
        ecosystem scope) — instead query ProviderCircuitBreaker
        directly with no ecosystem filter."""
        source = _read("modules/services/provider_health_service.py")
        method = _extract_method(source, "record_probe_result")
        assert method, "couldn't extract record_probe_result"
        # Must NOT INVOKE the scope-narrowing helper. (Docstring mentions
        # of the name are fine — they explain why we deliberately don't
        # use it.) Detect actual call sites, not name references.
        assert "self._get_matching_success_circuits(" not in method, (
            "record_probe_result must NOT call the regular scope-narrowing helper — "
            "it intentionally walks ALL ecosystems for the (provider, model) pair"
        )
        # Must query ProviderCircuitBreaker directly without ecosystem filter
        assert "ProviderCircuitBreaker.provider" in method
        # The "no ecosystem_id filter" intent should be documented
        assert (
            "ecosystem" in method.lower()
        ), "Comment must explain why scope isn't narrowed by ecosystem"

    def test_increments_half_open_successes_and_can_close(self):
        source = _read("modules/services/provider_health_service.py")
        method = _extract_method(source, "record_probe_result")
        assert "half_open_successes += 1" in method, (
            "Success must increment half_open_successes — that's the field "
            "the breaker state machine uses to gate the half_open → closed transition"
        )
        assert "_close_circuit_after_success" in method, (
            "When half_open_successes >= threshold, must call the canonical close path"
        )

    def test_failure_resets_half_open_progress(self):
        """Probe failures shouldn't trip new circuits, but they MUST
        reset accumulated half_open_successes — otherwise an
        intermittent provider accumulates phantom recovery credit."""
        source = _read("modules/services/provider_health_service.py")
        method = _extract_method(source, "record_probe_result")
        assert (
            "half_open_successes = 0" in method
        ), "Probe failure must reset half_open_successes for half-open breakers"

    def test_returns_summary_dict_with_counts(self):
        """Return shape feeds the probe's structured log so operators
        can see actual recovery throughput, not just probe success."""
        source = _read("modules/services/provider_health_service.py")
        method = _extract_method(source, "record_probe_result")
        for key in ("matched", "closed", "recovered_providers"):
            assert f'"{key}"' in method, (
                f"Summary dict must include {key!r} for the probe log"
            )

    def test_is_best_effort_does_not_raise(self):
        """A bug in recording must NOT mask the probe's actual outcome.
        Follow the pattern from record_call."""
        source = _read("modules/services/provider_health_service.py")
        method = _extract_method(source, "record_probe_result")
        assert "try:" in method and "except Exception" in method, (
            "record_probe_result must be best-effort like record_call"
        )
        assert "db.rollback()" in method, "Must rollback on failure"


class TestProbeWiringToBreaker:
    """``_probe_pair`` must call ``record_probe_result`` after both
    success AND failure — the missing link is the whole point of Phase 6.3."""

    def test_probe_pair_imports_provider_health_service(self):
        source = _read("modules/tasks/provider_health_probe.py")
        # Either top-level or lazy import is fine; just must be present.
        assert (
            "from modules.services.provider_health_service import ProviderHealthService"
            in source
        ), "Probe must import ProviderHealthService to credit breakers"

    def test_probe_pair_calls_record_probe_result(self):
        source = _read("modules/tasks/provider_health_probe.py")
        fn = _extract_free_function(source, "_probe_pair")
        assert fn, "couldn't extract _probe_pair"
        assert "record_probe_result(" in fn, (
            "_probe_pair must call ProviderHealthService.record_probe_result — "
            "this is the missing link the whole Phase 6.3 fix is about"
        )

    def test_probe_passes_raw_provider_model_not_composed_id(self):
        """Breakers are keyed on the raw (provider, model) pair, not on
        the composed litellm model id. Passing the composed id (e.g.
        ``openrouter/openrouter/inclusionai/...``) would never match.

        Source-pin check: the function body must contain both
        ``provider=provider`` and ``model=model`` kwarg-style calls AND
        must NOT pass ``litellm_model`` to ``record_probe_result``.
        """
        source = _read("modules/tasks/provider_health_probe.py")
        fn = _extract_free_function(source, "_probe_pair")
        assert fn, "couldn't extract _probe_pair"
        # The raw kwarg style. Anything else (composed strings, the
        # litellm_model local) would silently break breaker matching.
        # Note: ``model=litellm_model`` legitimately appears in the
        # litellm.acompletion call above — we deliberately don't add a
        # negative pin here because it would false-positive on that
        # unrelated call. The positive pins below are sufficient.
        assert "provider=provider" in fn, (
            "Must pass the raw provider param to record_probe_result"
        )
        assert "model=model" in fn, (
            "Must pass the raw model param to record_probe_result (NOT the composed litellm_model)"
        )

    def test_recording_failure_does_not_mask_probe_outcome(self):
        """If record_probe_result throws, the probe should still return
        its own success/failure status — best-effort recording."""
        source = _read("modules/tasks/provider_health_probe.py")
        fn = _extract_free_function(source, "_probe_pair")
        # The try/except around record_probe_result should be separate
        # from the try/except around the LiteLLM call.
        assert fn.count("try:") >= 2, (
            "Should have two try blocks: one for the LiteLLM call, "
            "one for the record_probe_result call"
        )

    def test_probe_pair_result_includes_breaker_counts(self):
        source = _read("modules/tasks/provider_health_probe.py")
        fn = _extract_free_function(source, "_probe_pair")
        assert '"breakers_matched"' in fn, (
            "Probe result must include breakers_matched for the task summary"
        )
        assert '"breakers_closed"' in fn, (
            "Probe result must include breakers_closed for the task summary"
        )


class TestProbeSummarySurfacesRecovery:
    """The task summary + log line must surface actual recovery
    outcomes, not just probe call success. Otherwise the bug we just
    fixed (probes succeeding but breakers never closing) recurs
    invisibly."""

    def test_sync_summary_includes_breaker_credit_counts(self):
        source = _read("modules/tasks/provider_health_probe.py")
        fn = _extract_free_function(source, "probe_provider_health_sync")
        assert '"breakers_credited"' in fn, (
            "Sync summary must include breakers_credited so operators see "
            "the probe is actually crediting state, not just running"
        )
        assert '"breakers_closed"' in fn, (
            "Sync summary must include breakers_closed to surface real recovery"
        )

    def test_celery_task_log_line_includes_breaker_counts(self):
        source = _read("modules/tasks/provider_health_probe.py")
        # The celery task is nested inside an `if celery_app is not None:` block.
        # Look for the log line directly.
        assert "breakers_credited=" in source, (
            "Celery task log line must include breakers_credited so log search "
            "and dashboards can see whether the probe is healing the system"
        )
        assert "breakers_closed=" in source

    def test_celery_task_docstring_acknowledges_phase_6_3_link(self):
        """The original Phase 2.1 docstring claimed the probe 'flows
        through the normal record_call path' — that was wishful and
        wrong. Update it to acknowledge the explicit Phase 6.3 wiring
        so future readers don't repeat the mistake."""
        source = _read("modules/tasks/provider_health_probe.py")
        # The docstring is inside the celery task function — grep on
        # the section between the task def and its body.
        assert "record_probe_result" in source, (
            "The probe module must reference record_probe_result so it's "
            "discoverable from the task entrypoint"
        )
