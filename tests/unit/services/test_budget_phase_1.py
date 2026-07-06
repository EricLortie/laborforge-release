"""Phase 1 regression tests for the resource-governance modernization.

Pins the three Phase 1 contracts shipped together:

- 1.1: EcosystemBudget defaults to enabled with sane caps (was opt-in).
- 1.2: BudgetEnforcementService exposes reserve()/settle() API with
       process-local in-memory tracking.
- 1.3: graph_executor._check_budget_enforcement uses both the existing
       cumulative check AND the new projection-based reservation.

See: docs/architecture/RESOURCE_GOVERNANCE_PLAN.md
"""

from __future__ import annotations

import inspect
from decimal import Decimal


# ---------------------------------------------------------------------------
# Phase 1.1 — Default-enable EcosystemBudget
# ---------------------------------------------------------------------------


class TestBudgetDefaultEnabled:
    def test_get_or_create_budget_defaults_to_enabled(self):
        """A freshly-created EcosystemBudget row must be enabled with
        sane non-null caps, not the legacy `enabled=False, no caps`
        opt-in shape."""
        from modules.services.budget_enforcement_service import BudgetEnforcementService

        source = inspect.getsource(BudgetEnforcementService.get_or_create_budget)
        # The legacy hard-coded enabled=False must be gone.
        assert "enabled=False" not in source, (
            "get_or_create_budget must not default to enabled=False. "
            "Real-$ enforcement is the strongest signal in the stack "
            "and should be on by default with sane caps."
        )
        # New path reads from a defaults loader so caps come from
        # honor_system_config.yaml (with hard-coded fallback).
        assert "_load_budget_defaults" in source, (
            "get_or_create_budget must read defaults via "
            "_load_budget_defaults() — that's how honor_system_config "
            "overrides flow in."
        )
        # The row must be constructed with explicit caps, not unlimited.
        assert "daily_limit_usd=" in source, (
            "Construction must pass daily_limit_usd from defaults; "
            "leaving it null = unlimited spend."
        )
        assert "monthly_limit_usd=" in source, (
            "Construction must pass monthly_limit_usd from defaults."
        )

    def test_fallback_defaults_are_conservative(self):
        """If honor_system_config can't load, the hard-coded fallback
        must be CONSERVATIVE (small caps) so a config failure doesn't
        accidentally open the spend floodgates."""
        from modules.services.budget_enforcement_service import BudgetEnforcementService

        fb = BudgetEnforcementService._BUDGET_DEFAULT_FALLBACK
        assert fb["enabled"] is True, "Fallback must default to enabled"
        assert Decimal("0") < fb["daily_limit_usd"] <= Decimal("50"), (
            f"Fallback daily_limit_usd={fb['daily_limit_usd']} must be in "
            "(0, $50]. Larger = config-load failure exposes wide spend."
        )
        assert Decimal("0") < fb["monthly_limit_usd"] <= Decimal("500"), (
            f"Fallback monthly_limit_usd={fb['monthly_limit_usd']} must be "
            "in (0, $500]."
        )
        assert fb["auto_halt_on_exceed"] is True, (
            "Fallback must auto-halt; alert-only on config failure would "
            "let runaway spend continue past the cap."
        )

    def test_honor_system_config_yaml_sets_cost_budgets_enabled_true(self):
        """The YAML must reflect default-on, not the legacy opt-in."""
        from pathlib import Path
        import yaml

        path = Path(
            "imports/packages/platform/system/resource_management/"
            "honor_system_config.yaml"
        )
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        cb = (data.get("global_defaults") or {}).get("cost_budgets") or {}
        assert cb.get("enabled") is True, (
            "honor_system_config.yaml cost_budgets.enabled must be true. "
            "Real-$ budgets are the strongest signal and should not be opt-in."
        )
        assert cb.get("default_daily_budget_usd") is not None, (
            "default_daily_budget_usd must be set (no longer null=unlimited)"
        )
        assert cb.get("default_monthly_budget_usd") is not None, (
            "default_monthly_budget_usd must be set"
        )


# ---------------------------------------------------------------------------
# Phase 1.2 — Reservation/Settle API
# ---------------------------------------------------------------------------


class TestReservationApiShape:
    """Pin the API surface so callers can rely on a stable contract."""

    def test_reservation_dataclasses_exist(self):
        from modules.services.budget_enforcement_service import (
            BudgetReservation,
            ReservationResult,
        )
        # BudgetReservation: what's held
        bc_fields = {f for f in BudgetReservation.__dataclass_fields__}
        assert {"reservation_id", "ecosystem_id", "agent_id", "amount_usd", "expires_at"} <= bc_fields, (
            f"BudgetReservation must have full holding shape; got {bc_fields}"
        )
        # ReservationResult: what reserve() returns
        rr_fields = {f for f in ReservationResult.__dataclass_fields__}
        assert {"granted", "reservation_id", "amount_usd", "reason"} <= rr_fields, (
            f"ReservationResult must expose the outcome; got {rr_fields}"
        )

    def test_reserve_and_settle_methods_present(self):
        from modules.services.budget_enforcement_service import BudgetEnforcementService

        for name in ("reserve", "settle", "_gc_expired_reservations", "get_reserved_total"):
            assert hasattr(BudgetEnforcementService, name), (
                f"BudgetEnforcementService must define `{name}` — part of "
                "the Phase 1.2 reservation API."
            )

    def test_in_memory_store_lock_is_reentrant(self):
        """Phase 1.4 moved reservation state from class-level into a
        dedicated InMemoryReservationStore. The original re-entrancy
        contract (RLock, not Lock) still holds — pin it on the store."""
        import threading
        from modules.services._budget_reservation_store import (
            InMemoryReservationStore,
        )

        store = InMemoryReservationStore()
        assert isinstance(store._lock, type(threading.RLock())), (
            "InMemoryReservationStore must use threading.RLock for "
            "re-entrancy — gc_expired calls remove() which re-acquires."
        )
        assert isinstance(store._reservations, dict), (
            "Store backs reservations in a dict keyed by reservation_id"
        )
        assert isinstance(store._totals_by_ecosystem, dict), (
            "Per-ecosystem total cache required to avoid O(N) scans"
        )

    def test_zero_estimate_is_sentinel_path(self):
        """Reserving $0 or negative must return a granted sentinel
        result with reservation_id='ZERO'. We don't want to track
        no-cost calls in the reservation table."""
        from modules.services.budget_enforcement_service import (
            BudgetEnforcementService,
        )

        source = inspect.getsource(BudgetEnforcementService.reserve)
        assert '"ZERO"' in source, (
            "reserve() must return reservation_id='ZERO' for "
            "zero-or-negative estimates."
        )

    def test_settle_handles_sentinel_ids_as_noop(self):
        """Settling sentinel ids (DISABLED, ZERO, FAIL_OPEN) and
        unknown ids must be no-ops — calls must always be safe inside
        try/finally even when no real reservation was held."""
        from modules.services.budget_enforcement_service import BudgetEnforcementService

        source = inspect.getsource(BudgetEnforcementService.settle)
        for sentinel in ("DISABLED", "ZERO", "FAIL_OPEN", "None"):
            assert sentinel in source, (
                f"settle() must explicitly handle the {sentinel} sentinel — "
                "callers depend on safe no-op semantics for these."
            )

    def test_gc_releases_expired_reservations(self):
        """The TTL janitor must release reservations whose expires_at
        has passed. Without it, a crashed caller pins reserved capacity
        indefinitely. Phase 1.4 moved this to the store; the contract
        still holds via BudgetEnforcementService._gc_expired_reservations."""
        from datetime import datetime, timedelta, timezone
        from modules.services.budget_enforcement_service import BudgetEnforcementService
        from modules.services._budget_reservation_store import (
            InMemoryReservationStore,
            StoredReservation,
            set_reservation_store,
        )

        store = InMemoryReservationStore()
        set_reservation_store(store)
        try:
            past = datetime.now(timezone.utc) - timedelta(seconds=60)
            store.add(StoredReservation(
                reservation_id="test_expired",
                ecosystem_id=999,
                agent_id=None,
                amount_usd=Decimal("5.00"),
                expires_at=past,
            ))
            svc = BudgetEnforcementService(db=None)  # type: ignore[arg-type]
            released = svc._gc_expired_reservations()
            assert released == 1, f"Should release 1 expired; got {released}"
            assert store.get("test_expired") is None
            assert store.total_for_ecosystem(999) == Decimal("0.00")
        finally:
            # Reset singleton for test isolation
            set_reservation_store(InMemoryReservationStore())

    def test_reserve_fail_open_on_system_error(self):
        """If the reservation system itself blows up (e.g., DB
        unavailable), reserve() must FAIL OPEN with reservation_id=
        'FAIL_OPEN'. The reservation layer is a guardrail; a guardrail
        bug must never block chat — the existing post-hoc
        check_budget_allowed still provides a backstop."""
        from modules.services.budget_enforcement_service import BudgetEnforcementService

        source = inspect.getsource(BudgetEnforcementService.reserve)
        assert '"FAIL_OPEN"' in source, (
            "reserve() must fail open with reservation_id='FAIL_OPEN' on "
            "exception. Blocking chat on a reservation-system bug is worse "
            "than the guardrail being temporarily down."
        )


# ---------------------------------------------------------------------------
# Phase 1.3 — graph_executor uses reserve() pre-flight
# ---------------------------------------------------------------------------


class TestGraphExecutorUsesReservation:
    """The pre-flight check in graph_executor must now use BOTH the
    existing cumulative check AND a projection-based reservation. The
    cumulative check catches "already exceeded"; the reservation
    catches "parallel turns would push us over."""

    def test_check_budget_enforcement_uses_reserve(self):
        from modules.conversations.graph_executor import ConversationGraphExecutor

        source = inspect.getsource(
            ConversationGraphExecutor._check_budget_enforcement
        )
        assert "estimate_chat_call_cost" in source, (
            "Must estimate cost before reserving — see Phase 1.3."
        )
        assert "budget_service.reserve(" in source, (
            "Must call reserve() with the estimate as the second "
            "budget-projection layer."
        )
        assert "BUDGET_PROJECTED_EXCEED" in source, (
            "Distinct error code for projection blocks (vs cumulative "
            "exceed) so operators can see which layer caught the runaway."
        )

    def test_blocked_response_shape_is_shared(self):
        """Both the cumulative and projection blocks must use the same
        error shape so downstream UI doesn't have to branch."""
        from modules.conversations.graph_executor import ConversationGraphExecutor

        assert hasattr(ConversationGraphExecutor, "_build_budget_blocked_error"), (
            "_build_budget_blocked_error helper must exist to ensure "
            "both block paths share the same response shape."
        )
        source = inspect.getsource(
            ConversationGraphExecutor._build_budget_blocked_error
        )
        assert "BUDGET" in source, "Helper must surface budget context"
        assert "code" in source, "Helper must include error code field"

    def test_estimator_returns_decimal(self):
        from modules.services.budget_enforcement_service import BudgetEnforcementService

        sig = inspect.signature(BudgetEnforcementService.estimate_chat_call_cost)
        params = sig.parameters
        assert "ecosystem_id" in params, "Estimator must accept ecosystem_id"
        assert "agent_id" in params, "Estimator must accept agent_id (cardinality hint)"
        # Return type annotation should be Decimal
        ret_anno = str(sig.return_annotation)
        assert "Decimal" in ret_anno, (
            f"Estimator must return Decimal for monetary precision; "
            f"got {ret_anno}"
        )

    def test_fail_open_on_reservation_error(self):
        """If the reservation path raises, _check_budget_enforcement
        must fall through (fail-open) so chat isn't broken by a
        reservation-system bug."""
        from modules.conversations.graph_executor import ConversationGraphExecutor

        source = inspect.getsource(
            ConversationGraphExecutor._check_budget_enforcement
        )
        assert "except Exception" in source, (
            "_check_budget_enforcement must wrap the budget logic in "
            "try/except to preserve the fail-open guarantee."
        )
        assert "fail open" in source.lower() or "Fail open" in source, (
            "Fail-open contract must be documented in a comment "
            "(not just implicit behavior)."
        )
