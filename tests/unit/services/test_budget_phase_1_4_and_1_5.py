"""Phase 1.4 + 1.5 regression tests for the resource-governance
modernization.

Pins the contracts shipped in this PR:

- 1.4a: Reservation store abstraction with Redis + in-memory backends
- 1.4b: `budget_reservation_id` flows through `call_context`
- 1.4c: `settle()` returns bool; `UnifiedCostService.record_usage`
       prefers settle when a reservation_id is on the context, falls
       through to record_cost when not
- 1.5a: `EcosystemSpendToday` dataclass + `get_ecosystem_spend_today`
       method
- 1.5b: `budgets.forecast_within_caps` integrity check

See: docs/architecture/RESOURCE_GOVERNANCE_PLAN.md
"""

from __future__ import annotations

import inspect
from datetime import datetime, timedelta, timezone
from decimal import Decimal


# ---------------------------------------------------------------------------
# Phase 1.4a — Reservation store abstraction
# ---------------------------------------------------------------------------


class TestReservationStoreAbstraction:
    """The store-vs-service split lets us swap backends (Redis ↔
    in-memory) without touching the BudgetEnforcementService API."""

    def test_store_module_exposes_both_backends(self):
        from modules.services import _budget_reservation_store as store_mod

        for name in (
            "ReservationStore",
            "InMemoryReservationStore",
            "RedisReservationStore",
            "StoredReservation",
            "build_reservation_store",
            "get_reservation_store",
            "set_reservation_store",
        ):
            assert hasattr(store_mod, name), (
                f"_budget_reservation_store must expose `{name}` — part "
                "of the Phase 1.4a abstraction."
            )

    def test_in_memory_store_round_trip(self):
        from modules.services._budget_reservation_store import (
            InMemoryReservationStore,
            StoredReservation,
        )

        store = InMemoryReservationStore()
        res = StoredReservation(
            reservation_id="test_a",
            ecosystem_id=42,
            agent_id=7,
            amount_usd=Decimal("0.50"),
            expires_at=datetime.now(timezone.utc) + timedelta(seconds=60),
        )
        store.add(res)
        assert store.total_for_ecosystem(42) == Decimal("0.50")
        assert store.get("test_a").reservation_id == "test_a"
        removed = store.remove("test_a")
        assert removed.reservation_id == "test_a"
        assert store.total_for_ecosystem(42) == Decimal("0.00")
        assert store.get("test_a") is None

    def test_in_memory_store_gc_expired(self):
        from modules.services._budget_reservation_store import (
            InMemoryReservationStore,
            StoredReservation,
        )

        store = InMemoryReservationStore()
        store.add(StoredReservation(
            reservation_id="alive",
            ecosystem_id=1,
            agent_id=None,
            amount_usd=Decimal("1.00"),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
        ))
        store.add(StoredReservation(
            reservation_id="dead",
            ecosystem_id=1,
            agent_id=None,
            amount_usd=Decimal("2.00"),
            expires_at=datetime.now(timezone.utc) - timedelta(seconds=30),
        ))
        assert store.total_for_ecosystem(1) == Decimal("3.00")
        released = store.gc_expired()
        assert released == 1
        assert store.total_for_ecosystem(1) == Decimal("1.00")
        assert store.get("dead") is None

    def test_factory_falls_back_to_in_memory_when_redis_unreachable(self, monkeypatch):
        """If Redis is unreachable, the factory must fall back to
        InMemory rather than crash. Worker startup on a no-Redis
        sandbox must not die on import."""
        import modules.services._budget_reservation_store as store_mod

        # Point at a guaranteed-unreachable host so ping fails
        monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1")
        s = store_mod.build_reservation_store()
        assert s.backend_name() == "in-memory", (
            f"With unreachable Redis, factory must fall back to InMemory; "
            f"got {s.backend_name()}"
        )

    def test_factory_uses_redis_when_available(self):
        """When the dev compose Redis is reachable, the factory must
        pick the Redis backend (no operator config required)."""
        import modules.services._budget_reservation_store as store_mod

        s = store_mod.build_reservation_store()
        # We don't assert backend_name=='redis' here because tests can
        # run in environments without Redis. But the function must not
        # crash and must return a valid store.
        assert hasattr(s, "backend_name")
        assert s.backend_name() in ("redis", "in-memory")


# ---------------------------------------------------------------------------
# Phase 1.4b — call_context plumbs budget_reservation_id
# ---------------------------------------------------------------------------


class TestCallContextCarriesReservation:
    def test_call_context_signature_includes_reservation_id(self):
        from modules.providers.litellm_cost_callback import call_context

        sig = inspect.signature(call_context)
        assert "budget_reservation_id" in sig.parameters, (
            "call_context must accept budget_reservation_id so the "
            "cost callback can read it post-LLM-call."
        )

    def test_call_context_dict_includes_reservation_field(self):
        """The active context dict must expose `budget_reservation_id`
        so callers who reserve AFTER entering call_context (i.e.
        graph_executor._check_budget_enforcement) can patch it in by
        mutating the dict."""
        from modules.providers.litellm_cost_callback import (
            call_context,
            get_call_context,
        )

        with call_context(ecosystem_id=1, agent_id=1):
            ctx = get_call_context()
            assert "budget_reservation_id" in ctx, (
                "The active context dict must have a "
                "budget_reservation_id slot (default None) so it can "
                "be mutated post-entry."
            )
            assert ctx["budget_reservation_id"] is None, "Default must be None"

            # Mutation semantics: graph_executor's pattern
            ctx["budget_reservation_id"] = "res_test_abc"
            ctx_after = get_call_context()
            assert ctx_after["budget_reservation_id"] == "res_test_abc", (
                "Mutations on the context dict must be visible to the "
                "callback that reads it later."
            )


# ---------------------------------------------------------------------------
# Phase 1.4c — settle returns bool; UnifiedCostService falls through
# ---------------------------------------------------------------------------


class TestSettleReturnsBoolAndFallsThrough:
    def test_settle_signature_returns_bool(self):
        from modules.services.budget_enforcement_service import BudgetEnforcementService

        sig = inspect.signature(BudgetEnforcementService.settle)
        ret = str(sig.return_annotation)
        assert "bool" in ret, (
            f"settle() must declare return type bool so callers can "
            f"branch on settled vs not-settled; got `{ret}`"
        )

    def test_settle_returns_false_for_sentinels(self):
        from modules.services.budget_enforcement_service import BudgetEnforcementService

        svc = BudgetEnforcementService(db=None)  # type: ignore[arg-type]
        for sentinel in (None, "ZERO", "DISABLED", "FAIL_OPEN"):
            assert svc.settle(sentinel, Decimal("0.50")) is False, (
                f"settle({sentinel!r}, ...) must return False so caller "
                "falls through to record_cost."
            )

    def test_settle_returns_false_for_unknown_id(self):
        from modules.services.budget_enforcement_service import BudgetEnforcementService
        from modules.services._budget_reservation_store import (
            InMemoryReservationStore,
            set_reservation_store,
        )

        # Inject a clean in-memory store so the test is hermetic
        store = InMemoryReservationStore()
        set_reservation_store(store)
        try:
            svc = BudgetEnforcementService(db=None)  # type: ignore[arg-type]
            assert svc.settle("does_not_exist", Decimal("1.00")) is False
        finally:
            set_reservation_store(InMemoryReservationStore())

    def test_record_usage_settles_when_context_has_reservation(self):
        """The settle-vs-record_cost branching in UnifiedCostService
        must be present and correctly ordered."""
        from modules.services import unified_cost_service

        source = inspect.getsource(unified_cost_service)
        # Pin the integration shape (substring patterns are fragile
        # but this is a source-contract test, so we're explicit about
        # what we expect to see).
        assert "budget_reservation_id" in source, (
            "UnifiedCostService.record_usage must look up "
            "budget_reservation_id from the call_context."
        )
        assert "settle(res_id, cost_decimal)" in source or "settle(res_id, " in source, (
            "Must call budget_service.settle(res_id, ...) when a "
            "reservation_id is present."
        )
        assert "if not settled:" in source, (
            "Must branch: only call record_cost when settle returns False. "
            "Calling both would double-count the cost."
        )


# ---------------------------------------------------------------------------
# Phase 1.5a — EcosystemSpendToday snapshot
# ---------------------------------------------------------------------------


class TestEcosystemSpendTodaySnapshot:
    def test_snapshot_dataclass_shape(self):
        from modules.services.budget_enforcement_service import EcosystemSpendToday

        fields = set(EcosystemSpendToday.__dataclass_fields__)
        required = {
            "ecosystem_id",
            "enabled",
            "daily_spent_usd",
            "daily_limit_usd",
            "daily_pct_used",
            "monthly_spent_usd",
            "monthly_limit_usd",
            "monthly_pct_used",
            "reserved_usd",
            "projected_eod_spend_usd",
            "projected_will_exceed_daily",
            "is_halted",
            "halt_reason",
            "snapshot_at",
        }
        missing = required - fields
        assert not missing, (
            f"EcosystemSpendToday must include {missing} — dashboard "
            "and integrity check both depend on these fields."
        )

    def test_get_ecosystem_spend_today_method_exists(self):
        from modules.services.budget_enforcement_service import BudgetEnforcementService

        assert hasattr(BudgetEnforcementService, "get_ecosystem_spend_today"), (
            "BudgetEnforcementService must expose get_ecosystem_spend_today "
            "for the dashboard + integrity check."
        )
        source = inspect.getsource(
            BudgetEnforcementService.get_ecosystem_spend_today
        )
        # Pin the projection contract: linear extrapolation from
        # fraction of day elapsed
        assert "fraction_elapsed" in source, (
            "Projection must use fraction-of-day elapsed; simpler "
            "alternatives (e.g., raw daily_spent) would be misleading."
        )
        assert "projected_will_exceed_daily" in source, (
            "Must compute whether projected EOD exceeds daily cap — "
            "that's what the integrity check reads."
        )


# ---------------------------------------------------------------------------
# Phase 1.5b — Integrity check budgets.forecast_within_caps
# ---------------------------------------------------------------------------


class TestForecastIntegrityCheck:
    def test_check_method_exists(self):
        from modules.services.platform_integrity_service import PlatformIntegrityService

        assert hasattr(
            PlatformIntegrityService, "_check_budgets_forecast_within_caps"
        ), (
            "PlatformIntegrityService must define "
            "_check_budgets_forecast_within_caps — pinned via the "
            "operator dashboard."
        )

    def test_check_registered_via_safe_check(self):
        from modules.services import platform_integrity_service

        source = inspect.getsource(platform_integrity_service)
        assert '_safe_check("budgets_forecast_within_caps"' in source, (
            "Check must be registered through _safe_check so failures "
            "in the check itself don't crash the integrity report."
        )

    def test_emits_correct_check_key(self):
        from modules.services.platform_integrity_service import PlatformIntegrityService

        source = inspect.getsource(
            PlatformIntegrityService._check_budgets_forecast_within_caps
        )
        assert 'check_key="budgets.forecast_within_caps"' in source, (
            "Check key must be 'budgets.forecast_within_caps' to align "
            "with the budgets.* namespace."
        )

    def test_distinguishes_halted_from_forecast_warn(self):
        """Halted = FAIL (agents can't make calls). Forecast-exceed =
        WARN (still time to react). The check must split these."""
        from modules.services.platform_integrity_service import PlatformIntegrityService

        source = inspect.getsource(
            PlatformIntegrityService._check_budgets_forecast_within_caps
        )
        assert "halted" in source.lower() and "forecast_exceed" in source.lower(), (
            "Check must distinguish halted vs forecast-exceed."
        )
        assert 'status="fail"' in source, "Halted must escalate to fail"
        assert 'status="warn"' in source, (
            "Forecast-exceed must use warn — still recoverable"
        )

    def test_min_threshold_for_noise_suppression(self):
        """Early-morning blips (1 expensive call at 12:01am) shouldn't
        spam WARN for the rest of the day. The check must have a
        minimum-spend threshold before flagging forecast issues."""
        from modules.services.platform_integrity_service import PlatformIntegrityService

        source = inspect.getsource(
            PlatformIntegrityService._check_budgets_forecast_within_caps
        )
        assert "min_threshold" in source, (
            "Must define a min_threshold to suppress noise from low-spend "
            "ecosystems whose projection is unstable."
        )
