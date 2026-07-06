"""Phase 6.5 regression tests: probe spend cap + admin halt observability.

Two related belt-and-suspenders additions on top of Phases 2.1, 6.2, 6.3:

1. **Probe spend cap** — the provider_health_probe is intentionally
   exempt from internal budget gates (it's the only thing that breaks
   the chicken-and-egg recovery lock when admin is halted), but it
   still spends real $ upstream. After Phase 6.3 made probes actually
   close breakers, steady-state spend drops to near-zero — but a
   runaway-degraded provider with many tripped models could
   pathologically rack up cost. Cap: skip the tick once cumulative
   probe-attributed spend for the UTC day exceeds an essential floor.

2. **Admin halt observability** — admin can be halted for hours or
   days with no signal except "things feel broken." New integrity
   check ``governance.admin_halt_observability`` flags admin halts
   that have persisted >24h with ``recoverability=manual`` so they
   land in the operator action queue.

Source-pin pattern per `tests/unit/lifecycle/test_lifecycle_phase_6.py`
and `tests/unit/tasks/test_governance_phase_6_3_probe_breaker_link.py` —
reads files, extracts methods/functions with regex, asserts substring
presence. Lets the suite run without a live Postgres (the worktree
can't reach the docker stack).

See: docs/architecture/RESOURCE_GOVERNANCE_PLAN.md Phase 6.5.
"""

from __future__ import annotations

import re
from pathlib import Path


# ---------------------------------------------------------------------------
# Source-level helpers (same shape as the Phase 6.3 test file)
# ---------------------------------------------------------------------------


def _read(path: str) -> str:
    p = Path(__file__).resolve().parents[3] / path
    return p.read_text(encoding="utf-8")


def _extract_method(source: str, method_name: str) -> str:
    """Extract a class-method body (indented under `class …:`)."""
    pattern = re.compile(
        rf"    def {re.escape(method_name)}\(.*?(?=\n    def |\nclass |\Z)",
        re.DOTALL,
    )
    m = pattern.search(source)
    return m.group(0) if m else ""


def _extract_free_function(source: str, fn_name: str) -> str:
    """Extract a top-level (non-indented) function body."""
    pattern = re.compile(
        rf"\n(?:async )?def {re.escape(fn_name)}\(.*?(?=\n(?:async )?def |\nclass |\Z)",
        re.DOTALL,
    )
    m = pattern.search(source)
    return m.group(0) if m else ""


PROBE_PATH = "modules/tasks/provider_health_probe.py"
INTEGRITY_PATH = "modules/services/platform_integrity_service.py"


# ---------------------------------------------------------------------------
# Probe spend cap (Phase 6.5)
# ---------------------------------------------------------------------------


class TestProbeBudgetCapConstant:
    """The cap is a clearly named module-level constant — NOT an env knob
    (per project memory: no operator-facing env knobs for safety
    properties)."""

    def test_constant_exists_and_is_named_clearly(self):
        source = _read(PROBE_PATH)
        assert "_DAILY_PROBE_ESSENTIAL_FLOOR_USD" in source, (
            "The probe spend cap must live as a clearly named module-level "
            "constant, not buried as a magic number"
        )

    def test_constant_is_decimal_for_money_arithmetic(self):
        """Use Decimal, not float — every other $ amount in the budget
        stack is Decimal (EcosystemBudget columns, BudgetEnforcementService
        defaults). Mixing float here would invite drift."""
        source = _read(PROBE_PATH)
        assert "from decimal import Decimal" in source
        # The literal must be a Decimal, not 0.10 raw.
        assert re.search(
            r"_DAILY_PROBE_ESSENTIAL_FLOOR_USD\s*=\s*Decimal\(", source
        ), "Floor must be a Decimal literal, not a bare float"

    def test_no_new_env_knob_for_probe_cap(self):
        """Project memory rule: no operator-facing env knobs for safety
        properties. The cap value must NOT be sourced from os.environ /
        getenv at the module's top level."""
        source = _read(PROBE_PATH)
        # We allow the existing OPENROUTER_API_KEY lookup inside the
        # probe call (line ~200 in the source). The check is specifically
        # that the cap constant itself isn't env-sourced.
        cap_lines = [
            line for line in source.splitlines()
            if "_DAILY_PROBE_ESSENTIAL_FLOOR_USD" in line and "=" in line
            and "Decimal" in line
        ]
        assert cap_lines, "Couldn't find the cap definition line"
        # The assignment line itself must contain Decimal(...) — not
        # os.environ.get / os.getenv / getenv.
        for line in cap_lines:
            assert "environ" not in line and "getenv" not in line, (
                "Cap must not be configurable via env var"
            )

    def test_constant_docstring_explains_rationale(self):
        """Per project memory: no invented numerical defaults — anything
        numeric should come from cascading config or be clearly
        documented. A bare ``= Decimal("0.10")`` with no explanation is
        the exact anti-pattern."""
        source = _read(PROBE_PATH)
        # Find the comment block immediately preceding the constant.
        # The constant block should explain WHY 0.10 (e.g. "well above
        # any legitimate use case") not just WHAT.
        cap_idx = source.index("_DAILY_PROBE_ESSENTIAL_FLOOR_USD")
        # Look at the ~40 lines before the constant for a comment
        # explaining the value.
        preamble = source[max(0, cap_idx - 2500):cap_idx]
        assert (
            "Phase 6.5" in preamble or "phase 6.5" in preamble.lower()
        ), "Cap must reference the governance phase it's part of"
        # Either the comment explains the value, or it points the reader
        # at where the rationale lives. Substring "floor" is the
        # vocabulary we use elsewhere; "essential" is the qualifier.
        assert (
            "essential" in preamble.lower() or "floor" in preamble.lower()
        ), (
            "Preamble must use the established 'essential floor' vocabulary "
            "so the cap is discoverable from grep"
        )


class TestProbeSpendQueryHelper:
    """``_cumulative_probe_spend_today_usd`` reads cost rows tagged with
    ``operation='provider_health_probe'`` since UTC midnight. Per the
    task: must filter UnifiedCostRecord on operation tag AND date."""

    def test_helper_function_exists(self):
        source = _read(PROBE_PATH)
        assert "def _cumulative_probe_spend_today_usd(" in source

    def test_filters_on_unified_cost_record_with_probe_operation_tag(self):
        source = _read(PROBE_PATH)
        fn = _extract_free_function(source, "_cumulative_probe_spend_today_usd")
        assert fn, "couldn't extract _cumulative_probe_spend_today_usd"
        # Queries UnifiedCostRecord (the canonical cost table for the
        # litellm callback path).
        assert "UnifiedCostRecord" in fn
        # Filters on the operation tag — the value the
        # litellm_cost_callback writes into request_metadata.
        assert "provider_health_probe" in fn, (
            "Must filter on the 'provider_health_probe' operation tag"
        )

    def test_filters_on_utc_midnight_today_start(self):
        source = _read(PROBE_PATH)
        fn = _extract_free_function(source, "_cumulative_probe_spend_today_usd")
        # The date filter resets at UTC midnight — match the
        # EcosystemBudget daily reset boundary so the cap windows align.
        # We pin the specific zeroing of hour/minute/second on the
        # timestamp, which is the load-bearing detail.
        assert "hour=0" in fn and "minute=0" in fn, (
            "Today-start must zero the time-of-day fields, not "
            "naively use 'now - 24h' (which would slide the window)"
        )

    def test_fails_open_on_query_error(self):
        """An opaque cost-query failure must NOT block the probe — that
        would re-introduce the chicken-and-egg recovery lock. Returns
        Decimal('0') on exception so the cap check passes through."""
        source = _read(PROBE_PATH)
        fn = _extract_free_function(source, "_cumulative_probe_spend_today_usd")
        assert "try:" in fn and "except Exception" in fn, (
            "Cost-query failures must NOT raise — they must fail open"
        )
        # Must return a Decimal(0) on the exception path so the
        # comparison in the caller still works.
        assert 'Decimal("0")' in fn, (
            "Fail-open path must return Decimal('0'), not None or 0.0"
        )


class TestProbeSkipDecisionAndCallSite:
    """``_should_skip_for_probe_budget_cap`` AND its integration into
    ``probe_provider_health_sync`` — the actual circuit-breaker."""

    def test_skip_decision_function_exists(self):
        source = _read(PROBE_PATH)
        assert "def _should_skip_for_probe_budget_cap(" in source

    def test_skip_decision_does_not_call_check_budget_allowed(self):
        """CRITICAL: the cap must NOT consult
        BudgetEnforcementService.check_budget_allowed(ADMIN_ECOSYSTEM_ID)
        as the gate. That would re-introduce the chicken-and-egg lock
        Phase 2.1 explicitly fixed (admin halts → probe blocked →
        breakers can't close → admin stays halted). The cap is on
        cumulative probe spend, NOT on the regular admin budget.

        See the docstring on _should_skip_for_probe_budget_cap, point 1.
        """
        source = _read(PROBE_PATH)
        fn = _extract_free_function(source, "_should_skip_for_probe_budget_cap")
        assert fn, "couldn't extract _should_skip_for_probe_budget_cap"
        # The whole point is that this helper does NOT depend on
        # check_budget_allowed. If a future refactor accidentally wires
        # it in, the chicken-and-egg lock returns.
        #
        # Detect actual call sites, not docstring references (which
        # legitimately explain WHY we don't use it). Follow the
        # convention from Phase 6.3's test_walks_all_ecosystems...:
        # check for the open-paren invocation form.
        assert "check_budget_allowed(" not in fn, (
            "Cap helper must NOT call BudgetEnforcementService.check_budget_allowed — "
            "that would re-introduce the Phase 2.1 chicken-and-egg lock. "
            "The cap is on probe-attributed spend, not on admin's overall halt status."
        )

    def test_skip_decision_compares_against_essential_floor(self):
        source = _read(PROBE_PATH)
        fn = _extract_free_function(source, "_should_skip_for_probe_budget_cap")
        assert "_DAILY_PROBE_ESSENTIAL_FLOOR_USD" in fn, (
            "Cap helper must compare cumulative spend against the named constant"
        )
        assert "_cumulative_probe_spend_today_usd" in fn

    def test_skip_decision_returns_tuple_with_human_reason(self):
        """The reason string is what lands in the operator log. Must
        include enough context to debug (amount spent, the floor, the
        Phase tag)."""
        source = _read(PROBE_PATH)
        fn = _extract_free_function(source, "_should_skip_for_probe_budget_cap")
        # Return shape must be a tuple (bool, Optional[str]).
        assert "return False, None" in fn, (
            "Negative path must return (False, None) — not just False"
        )
        # Positive path must include the constant name so log readers
        # can grep for it.
        assert "Phase 6.5" in fn, "Skip reason must reference Phase 6.5 for traceability"

    def test_sync_entrypoint_consults_cap_before_iterating_pairs(self):
        """The cap must run BEFORE pair iteration — otherwise the per-
        pair calls fire and the cap is too late. Source-pin: the call
        to _should_skip_for_probe_budget_cap must appear before
        _find_degraded_provider_pairs in the function body."""
        source = _read(PROBE_PATH)
        fn = _extract_free_function(source, "probe_provider_health_sync")
        assert fn, "couldn't extract probe_provider_health_sync"
        skip_idx = fn.find("_should_skip_for_probe_budget_cap")
        pairs_idx = fn.find("_find_degraded_provider_pairs")
        assert skip_idx > 0 and pairs_idx > 0, (
            "Both calls must be present in probe_provider_health_sync"
        )
        assert skip_idx < pairs_idx, (
            "The cap must be consulted BEFORE pair iteration so a tripped "
            "cap actually skips the network calls — order matters"
        )

    def test_sync_entrypoint_returns_short_circuit_summary_on_skip(self):
        """When the cap trips, the returned summary must look like a
        normal (empty) probe summary so downstream consumers (the
        celery task log line, future dashboards) don't need a special
        case. Specifically: include ``skipped_reason`` so operators
        can see WHY the probe was a no-op."""
        source = _read(PROBE_PATH)
        fn = _extract_free_function(source, "probe_provider_health_sync")
        # The short-circuit return must populate breakers_credited /
        # breakers_closed (zeros), and must include skipped_reason.
        assert '"skipped_reason"' in fn, (
            "Short-circuit return must include 'skipped_reason' so the "
            "operator log line can surface why the probe was a no-op"
        )
        assert '"breakers_credited": 0' in fn, (
            "Short-circuit return must populate the Phase 6.3 counters as "
            "zeros (consistent shape with the iterating path)"
        )

    def test_celery_task_log_line_surfaces_skipped_reason(self):
        """The celery task wrapper logs a one-line summary. After 6.5
        it must surface ``skipped_reason`` so a probe that no-op'd
        for cap reasons doesn't look like a normal idle tick."""
        source = _read(PROBE_PATH)
        # The log line lives inside the celery wrapper.
        assert "skipped_reason=" in source, (
            "Celery task log line must include skipped_reason so a capped "
            "tick is visible in operator logs"
        )


# ---------------------------------------------------------------------------
# Admin halt observability (Phase 6.5)
# ---------------------------------------------------------------------------


class TestAdminHaltObservabilityCheck:
    """``_check_admin_halt_observability`` flags admin halts that have
    persisted >24h. Pattern mirrors
    ``_check_circuit_breakers_reference_valid_models`` (Phase 6.2)."""

    def test_method_exists(self):
        source = _read(INTEGRITY_PATH)
        assert "def _check_admin_halt_observability(" in source, (
            "platform_integrity_service must expose _check_admin_halt_observability"
        )

    def test_method_uses_admin_ecosystem_id_constant(self):
        """Hard-coding integer 1 is fragile; the constant is the
        canonical source of truth (see modules/constants.py)."""
        source = _read(INTEGRITY_PATH)
        method = _extract_method(source, "_check_admin_halt_observability")
        assert method, "couldn't extract _check_admin_halt_observability"
        assert "ADMIN_ECOSYSTEM_ID" in method, (
            "Must use ADMIN_ECOSYSTEM_ID constant, not hard-coded 1"
        )

    def test_method_safe_when_admin_budget_row_missing(self):
        """Per the task spec: 'The check should be safe when admin's
        EcosystemBudget row doesn't exist (just pass with note).' "
        Without this, a freshly-seeded platform would error out the
        check before the default-create kicks in."""
        source = _read(INTEGRITY_PATH)
        method = _extract_method(source, "_check_admin_halt_observability")
        # The .first() result is None when no row exists; the method
        # must check for it.
        assert "is None" in method or "if budget is None" in method, (
            "Must explicitly handle the no-EcosystemBudget-row case "
            "(pass with note, NOT raise)"
        )
        # And the no-row branch must return status='pass' (not warn/fail).
        no_row_segment = method.split("budget is None")[-1].split("if not budget.is_halted")[0]
        assert 'status="pass"' in no_row_segment, (
            "Missing-row case must be a pass, not a warn/fail — "
            "the row will be created on first budget check"
        )

    def test_method_platform_scope_only(self):
        """Admin halt observability is platform-scope only — ecosystem
        scope wouldn't make sense (an ecosystem can't be admin)."""
        source = _read(INTEGRITY_PATH)
        method = _extract_method(source, "_check_admin_halt_observability")
        # Must early-return [] when scope != "platform"
        assert 'scope != "platform"' in method, (
            "Must early-return when scope is not 'platform'"
        )

    def test_method_uses_24h_window(self):
        """Per the task spec: flag halts that have persisted >24h.
        Short halts auto-recover at the next daily reset."""
        source = _read(INTEGRITY_PATH)
        method = _extract_method(source, "_check_admin_halt_observability")
        # The threshold should appear as a clearly named comparison.
        # We allow either `24` or `24.0` in the comparison.
        assert re.search(r"24(?:\.0)?", method), (
            "Must compare halt duration against a 24h threshold"
        )

    def test_long_halt_returns_fail_with_recoverability_manual(self):
        """>24h halt is operator action territory — must surface as
        fail with recoverability=manual so it lands in the operator
        queue alongside the other manual-recovery items."""
        source = _read(INTEGRITY_PATH)
        method = _extract_method(source, "_check_admin_halt_observability")
        # Find the >24h branch — it's the long-halt CheckResult.
        # The branch returns a fail with recoverability=manual.
        assert 'recoverability": "manual"' in method, (
            "Long-halt branch must carry recoverability=manual so it "
            "lands in the operator action queue, not the auto-recover bucket"
        )
        # The fail branch must include the check_key and a status='fail'.
        assert 'status="fail"' in method, (
            "Long-halt branch must be status='fail'"
        )

    def test_check_key_uses_governance_namespace(self):
        """Other Phase 6 checks live under 'providers.*' or
        'budgets.*'; this one is governance-meta — use the
        'governance.*' namespace per the task spec."""
        source = _read(INTEGRITY_PATH)
        method = _extract_method(source, "_check_admin_halt_observability")
        assert '"governance.admin_halt_observability"' in method, (
            "check_key must be 'governance.admin_halt_observability' per the "
            "task spec — keeps governance-meta checks distinguishable from "
            "provider/budget checks in dashboards"
        )

    def test_method_is_registered_in_safe_check_list(self):
        """A check method that isn't registered is a check that doesn't
        run. Source-pin: must appear in the same _safe_check block as
        the other governance checks."""
        source = _read(INTEGRITY_PATH)
        # Look for the registration line — anywhere in the file is
        # sufficient.
        assert "admin_halt_observability" in source, (
            "Check must be registered via _safe_check"
        )
        # And it must be wired through _safe_check, not constructed
        # ad-hoc.
        assert (
            '_safe_check("admin_halt_observability"' in source
        ), (
            "Check must use the _safe_check wrapper so failures inside "
            "the check don't crash the whole integrity run"
        )

    def test_registration_is_adjacent_to_other_governance_checks(self):
        """Per the task spec: 'Register it in the _safe_check list near
        other governance checks.' Adjacent to
        circuit_breakers_reference_valid_models (Phase 6.2) is the
        right spot."""
        source = _read(INTEGRITY_PATH)
        # Both registration lines should appear within 5 lines of each
        # other.
        breaker_idx = source.find('_safe_check("circuit_breakers_reference_valid_models"')
        admin_idx = source.find('_safe_check("admin_halt_observability"')
        assert breaker_idx > 0 and admin_idx > 0
        # Approximate proximity check: distance in characters. ~500
        # chars allows for a multi-line comment between them.
        assert abs(admin_idx - breaker_idx) < 1000, (
            "Registration should be near circuit_breakers_reference_valid_models "
            "for discoverability"
        )

    def test_recommendations_explain_remediation(self):
        """Operator-facing recommendations must be actionable — what
        button to click. Vague advice ('check the system') wastes the
        operator's time."""
        source = _read(INTEGRITY_PATH)
        method = _extract_method(source, "_check_admin_halt_observability")
        # Pin the existence of a recommendations= block in the fail
        # branch with at least one concrete action (raise cap / top
        # up).
        assert "recommendations=[" in method
        assert "EcosystemBudget" in method, (
            "Recommendation must point at EcosystemBudget — the actual "
            "knob the operator turns to raise the cap"
        )


# ---------------------------------------------------------------------------
# Cross-check: the doc has been updated
# ---------------------------------------------------------------------------


class TestPlanDocStatusFlipped:
    """The plan in docs/architecture/RESOURCE_GOVERNANCE_PLAN.md must
    reflect the actual state. A PR that ships code but leaves the plan
    saying ⏳ is a footgun for the next contributor — they'll re-do the
    work."""

    def test_phase_6_5_row_says_in_flight_this_pr(self):
        plan = _read("docs/architecture/RESOURCE_GOVERNANCE_PLAN.md")
        # The status table row for 6.5.
        row_match = re.search(
            r"\|\s*6\.5[^|]*\|([^|]+)\|([^|]+)\|", plan
        )
        assert row_match, "Could not find Phase 6.5 row in status table"
        status_cell = row_match.group(1)
        pr_cell = row_match.group(2)
        assert (
            "In flight" in status_cell or "Shipped" in status_cell
        ), (
            f"Phase 6.5 status must reflect this PR's state, not '⏳ deferred'. "
            f"Got: {status_cell!r}"
        )
        assert "this PR" in pr_cell or re.search(r"#\d+", pr_cell), (
            f"Phase 6.5 PR cell must reference 'this PR' or a PR number. "
            f"Got: {pr_cell!r}"
        )
