"""
Budget Enforcement Service

Enforces ecosystem-level spending limits with auto-halt capability.
Integrates with the conversation execution flow to prevent API calls
when budget is exceeded.

Usage:
    from modules.services.budget_enforcement_service import BudgetEnforcementService

    service = BudgetEnforcementService(db)

    # Before making LLM calls
    allowed, reason = await service.check_budget_allowed(ecosystem_id)
    if not allowed:
        raise BudgetExceededError(reason)

    # After recording costs (called by UnifiedCostService)
    await service.record_cost(ecosystem_id, cost_usd)
"""
from __future__ import annotations

import logging
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import ClassVar, Dict, Optional, Tuple

from sqlalchemy import and_
from sqlalchemy.orm import Session

from modules.models import Ecosystem, EcosystemBudget, EcosystemBudgetPeriod

logger = logging.getLogger(__name__)


class BudgetExceededError(Exception):
    """Raised when an ecosystem's budget is exceeded and auto-halt is enabled."""

    def __init__(self, ecosystem_id: int, reason: str, limit_type: str):
        self.ecosystem_id = ecosystem_id
        self.reason = reason
        self.limit_type = limit_type
        super().__init__(reason)


@dataclass
class BudgetStatus:
    """Current budget status for an ecosystem."""

    ecosystem_id: int
    enabled: bool = False

    # Daily tracking
    daily_limit_usd: Optional[Decimal] = None
    daily_spent_usd: Decimal = Decimal("0.00")
    daily_remaining_usd: Optional[Decimal] = None
    daily_usage_pct: float = 0.0
    daily_alert_triggered: bool = False

    # Monthly tracking
    monthly_limit_usd: Optional[Decimal] = None
    monthly_spent_usd: Decimal = Decimal("0.00")
    monthly_remaining_usd: Optional[Decimal] = None
    monthly_usage_pct: float = 0.0
    monthly_alert_triggered: bool = False

    # Halt status
    is_halted: bool = False
    halt_reason: Optional[str] = None
    auto_halt_enabled: bool = True


@dataclass
class BudgetForecast:
    """Budget forecast based on spending velocity."""

    ecosystem_id: int

    # Velocity metrics
    daily_velocity_usd_per_hour: Decimal = Decimal("0.00")
    monthly_velocity_usd_per_day: Decimal = Decimal("0.00")

    # Time to exhaustion
    daily_hours_to_exhaustion: Optional[float] = None
    monthly_days_to_exhaustion: Optional[float] = None

    # Predicted exhaustion time
    daily_exhaustion_at: Optional[datetime] = None
    monthly_exhaustion_at: Optional[datetime] = None

    # Will exceed within period?
    daily_will_exceed: bool = False
    monthly_will_exceed: bool = False

    # Confidence (based on sample size)
    confidence: str = "low"  # low, medium, high


@dataclass
class EcosystemSpendToday:
    """Live spend snapshot for an ecosystem (Phase 1.5).

    Combines persistent budget state (spent), in-flight reservations,
    and a simple end-of-day spend projection. Consumed by the operator
    dashboard and the ``budgets.forecast_within_caps`` integrity check.
    """

    ecosystem_id: int
    enabled: bool

    # Persistent budget state
    daily_spent_usd: Decimal
    daily_limit_usd: Optional[Decimal]
    daily_pct_used: float
    monthly_spent_usd: Decimal
    monthly_limit_usd: Optional[Decimal]
    monthly_pct_used: float

    # In-flight reservations (across all workers, via reservation store)
    reserved_usd: Decimal

    # Linear projection: assumes constant burn rate for rest of day
    projected_eod_spend_usd: Decimal
    projected_will_exceed_daily: bool

    # Halt state
    is_halted: bool
    halt_reason: Optional[str]

    snapshot_at: datetime


@dataclass
class BudgetReservation:
    """A held reservation against an ecosystem's budget.

    Created by `BudgetEnforcementService.reserve()`, released by
    `.settle()` or auto-expired after TTL by `_gc_expired_reservations()`.
    Phase 1.2 keeps these in-memory (process-local); Phase 1.4 migrates
    to Redis for multi-worker fairness.
    """

    reservation_id: str
    ecosystem_id: int
    agent_id: Optional[int]
    amount_usd: Decimal
    expires_at: datetime


@dataclass
class ReservationResult:
    """Outcome of a `reserve()` call.

    `granted=True` with sentinel reservation_id values means budget
    enforcement was bypassed (DISABLED, ZERO, FAIL_OPEN); caller still
    calls settle() but it's a no-op for those ids.

    `granted=False` means the reservation would exceed a limit; reason
    explains which.
    """

    granted: bool
    reservation_id: Optional[str]
    amount_usd: Decimal
    reason: str


class BudgetEnforcementService:
    """
    Service for enforcing ecosystem-level budget limits.

    Key responsibilities:
    - Check if ecosystem can make API calls (budget not exceeded)
    - Reserve estimated cost pre-flight, settle with actual after call
    - Record costs and update budget tracking
    - Handle daily/monthly resets
    - Trigger alerts when thresholds are reached
    - Halt/unhalt ecosystems based on budget status
    """

    def __init__(self, db: Session):
        self.db = db

    def get_or_create_budget(
        self, ecosystem_id: int, *, lock: bool = False
    ) -> EcosystemBudget:
        """Get existing budget or create with platform defaults.

        Args:
            ecosystem_id: Target ecosystem.
            lock: When ``True``, acquire a ``SELECT … FOR UPDATE`` row lock
                so that concurrent callers serialize on this budget row.
                Use this in write paths (``check_budget_allowed``,
                ``record_cost``) to prevent TOCTOU races.

        Defaults (read from honor_system_config.yaml cost_budgets, with
        hard-coded fallback if config is unavailable):
        - enabled=True (was False; flipped 2026-05-17 — see
          RESOURCE_GOVERNANCE_PLAN.md Phase 1.1)
        - daily_limit_usd=$10
        - monthly_limit_usd=$100
        - daily_alert_threshold_pct=60
        - monthly_alert_threshold_pct=80
        - auto_halt_on_exceed=True
        """
        query = self.db.query(EcosystemBudget).filter(
            EcosystemBudget.ecosystem_id == ecosystem_id
        )
        if lock:
            query = query.with_for_update()

        budget = query.first()

        if not budget:
            defaults = self._load_budget_defaults()
            budget = EcosystemBudget(
                ecosystem_id=ecosystem_id,
                enabled=defaults["enabled"],
                daily_limit_usd=defaults["daily_limit_usd"],
                monthly_limit_usd=defaults["monthly_limit_usd"],
                daily_alert_threshold_pct=defaults["daily_alert_threshold_pct"],
                monthly_alert_threshold_pct=defaults["monthly_alert_threshold_pct"],
                auto_halt_on_exceed=defaults["auto_halt_on_exceed"],
            )
            self.db.add(budget)
            self.db.commit()
            self.db.refresh(budget)

        return budget

    # ------------------------------------------------------------------
    # Defaults loader
    # ------------------------------------------------------------------

    # Hard-coded fallback if honor_system_config can't be read. Matches
    # the YAML defaults; intentionally conservative so a config-load
    # failure doesn't accidentally open the spend floodgates.
    _BUDGET_DEFAULT_FALLBACK = {
        "enabled": True,
        "daily_limit_usd": Decimal("10.00"),
        "monthly_limit_usd": Decimal("100.00"),
        "daily_alert_threshold_pct": 60,
        "monthly_alert_threshold_pct": 80,
        "auto_halt_on_exceed": True,
    }

    def _load_budget_defaults(self) -> dict:
        """Read cost_budgets defaults from honor_system_config.yaml via
        the cascading config manager. Falls back to a conservative
        hard-coded set on any failure.

        The cascading config exposes the YAML's `global_defaults`
        block under `resource_management_config`. The cost_budgets
        section lives inside global_defaults.
        """
        try:
            from modules.cascading_config import CascadingConfigManager

            cm = CascadingConfigManager(self.db)
            # Admin ecosystem is the source of truth for global defaults;
            # tenant ecosystems get the cascaded value via this method.
            cfg = cm.get_resource_management_config(ecosystem_id=1) or {}
            cb = (cfg.get("cost_budgets") or {}) if isinstance(cfg, dict) else {}

            def _dec(value, fallback):
                if value is None:
                    return fallback
                try:
                    return Decimal(str(value))
                except Exception:
                    return fallback

            def _int(value, fallback):
                try:
                    return int(value) if value is not None else fallback
                except Exception:
                    return fallback

            return {
                "enabled": bool(cb.get("enabled", self._BUDGET_DEFAULT_FALLBACK["enabled"])),
                "daily_limit_usd": _dec(
                    cb.get("default_daily_budget_usd"),
                    self._BUDGET_DEFAULT_FALLBACK["daily_limit_usd"],
                ),
                "monthly_limit_usd": _dec(
                    cb.get("default_monthly_budget_usd"),
                    self._BUDGET_DEFAULT_FALLBACK["monthly_limit_usd"],
                ),
                "daily_alert_threshold_pct": _int(
                    cb.get("default_daily_alert_threshold_pct"),
                    self._BUDGET_DEFAULT_FALLBACK["daily_alert_threshold_pct"],
                ),
                "monthly_alert_threshold_pct": _int(
                    cb.get("default_monthly_alert_threshold_pct"),
                    self._BUDGET_DEFAULT_FALLBACK["monthly_alert_threshold_pct"],
                ),
                "auto_halt_on_exceed": bool(
                    cb.get(
                        "default_auto_halt_on_exceed",
                        self._BUDGET_DEFAULT_FALLBACK["auto_halt_on_exceed"],
                    )
                ),
            }
        except Exception as e:
            logger.warning(
                "Failed to load budget defaults from honor_system_config; "
                "using hard-coded fallback: %s",
                e,
            )
            return dict(self._BUDGET_DEFAULT_FALLBACK)

    def _check_and_reset_periods(self, budget: EcosystemBudget) -> None:
        """Check if daily/monthly periods need to be reset."""
        now = datetime.now(timezone.utc)

        # Check daily reset. Loop over EVERY missed midnight boundary so a
        # multi-day quiet gap produces one archived period per calendar day and
        # the live period is anchored to the day boundary (not the time of the
        # first call). Without the loop a 2-day gap telescoped into one archive
        # row, the period was mis-anchored, and — critically — a budget halted on
        # day 1 could read as a stuck multi-day cap. (range cap = defensive bound
        # against a corrupt/ancient last_daily_reset; ~1yr of catch-up max.)
        if budget.last_daily_reset:
            for _ in range(370):
                last_reset = budget.last_daily_reset
                next_reset_day = last_reset.date() + timedelta(days=1)
                reset_time = datetime.combine(
                    next_reset_day,
                    datetime.min.time().replace(hour=budget.daily_reset_hour_utc),
                    tzinfo=timezone.utc,
                )
                if now < reset_time:
                    break

                # Archive the completed day [last_reset, reset_time) and roll the
                # live counter to the boundary.
                self._archive_period(budget, "daily", last_reset, reset_time)
                budget.daily_spent_usd = Decimal("0.00")
                budget.last_daily_reset = reset_time
                budget.daily_alert_sent_at = None

                # A new day clears a daily-exceeded halt — the cap is per-day.
                if budget.is_halted and budget.halt_reason == "daily_exceeded":
                    budget.is_halted = False
                    budget.halt_reason = None
                    budget.halted_at = None
                    logger.info(
                        f"Ecosystem {budget.ecosystem_id} unhalted after daily budget reset"
                    )

        else:
            # First time - set initial reset time
            budget.last_daily_reset = now

        # Check monthly reset
        if budget.last_monthly_reset:
            last_reset = budget.last_monthly_reset
            # Reset on the 1st of each month
            if now.year > last_reset.year or (
                now.year == last_reset.year and now.month > last_reset.month
            ):
                # Archive the old period
                self._archive_period(budget, "monthly", last_reset, now)

                # Reset monthly counters
                budget.monthly_spent_usd = Decimal("0.00")
                budget.last_monthly_reset = now
                budget.monthly_alert_sent_at = None

                # Check if we can unhalt
                if budget.is_halted and budget.halt_reason == "monthly_exceeded":
                    budget.is_halted = False
                    budget.halt_reason = None
                    budget.halted_at = None
                    logger.info(
                        f"Ecosystem {budget.ecosystem_id} unhalted after monthly budget reset"
                    )
        else:
            budget.last_monthly_reset = now

        self.db.commit()

    def _archive_period(
        self,
        budget: EcosystemBudget,
        period_type: str,
        period_start: datetime,
        period_end: datetime,
    ) -> None:
        """Archive a completed budget period for historical tracking."""
        spent = (
            budget.daily_spent_usd
            if period_type == "daily"
            else budget.monthly_spent_usd
        )
        limit = (
            budget.daily_limit_usd
            if period_type == "daily"
            else budget.monthly_limit_usd
        )

        period = EcosystemBudgetPeriod(
            budget_id=budget.id,
            ecosystem_id=budget.ecosystem_id,
            period_type=period_type,
            period_start=period_start,
            period_end=period_end,
            limit_usd=limit,
            spent_usd=spent,
            was_halted=budget.is_halted
            and budget.halt_reason == f"{period_type}_exceeded",
        )

        self.db.add(period)
        logger.info(
            f"Archived {period_type} budget period for ecosystem {budget.ecosystem_id}: "
            f"spent ${spent} of ${limit or 'unlimited'}"
        )

    def check_budget_allowed(self, ecosystem_id: int) -> Tuple[bool, Optional[str]]:
        """
        Check if the ecosystem can make API calls based on budget.

        Uses ``SELECT … FOR UPDATE`` to prevent TOCTOU races where
        two concurrent requests both pass the check, then both spend,
        pushing the ecosystem over its limit.

        HANG PREVENTION: wraps the FOR UPDATE in a short lock_timeout and
        rolls back on any exception so a killed worker's orphaned
        transaction can't pin the row indefinitely. Previously, when a
        worker was SIGKILL'd mid-check (e.g. Celery soft-time-limit on a
        runaway conversation-analysis workflow), its "idle in transaction"
        session would hold the row lock for hours, cascading-hang every
        subsequent budget check for the same ecosystem. We now fail fast
        on lock contention and the outer caller treats that as
        "fail open" (budget check couldn't run, don't block the chat).

        Returns:
            Tuple of (is_allowed, reason_if_blocked)
        """
        # Set a short lock_timeout scoped to this transaction. Fails fast
        # with OperationalError(LockNotAvailable) rather than hanging.
        # Redundant with the connection-level lock_timeout in database.py
        # but keeps the guarantee local to the hot path that triggered the
        # original incident.
        try:
            from sqlalchemy import text
            self.db.execute(text("SET LOCAL lock_timeout = '5s'"))
        except Exception:
            # SET LOCAL requires an active transaction; if this fails for
            # any reason, fall through — connection-level lock_timeout
            # still applies as backstop.
            pass

        try:
            budget = self.get_or_create_budget(ecosystem_id, lock=True)

            # Budget enforcement disabled
            if not budget.enabled:
                self.db.commit()  # release lock even when not enforcing
                return True, None

            # Check and handle period resets
            self._check_and_reset_periods(budget)

            # Already halted
            if budget.is_halted:
                self.db.commit()  # release lock before returning
                return False, f"Budget halted: {budget.halt_reason}"

            # Check daily limit
            if budget.daily_limit_usd is not None:
                if budget.daily_spent_usd >= budget.daily_limit_usd:
                    if budget.auto_halt_on_exceed:
                        budget.is_halted = True
                        budget.halt_reason = "daily_exceeded"
                        budget.halted_at = datetime.now(timezone.utc)
                        self.db.commit()
                        logger.warning(
                            f"Ecosystem {ecosystem_id} halted: daily budget exceeded "
                            f"(${budget.daily_spent_usd}/${budget.daily_limit_usd})"
                        )
                    else:
                        self.db.commit()
                    return False, f"Daily budget exceeded: ${budget.daily_spent_usd}/${budget.daily_limit_usd}"

            # Check monthly limit
            if budget.monthly_limit_usd is not None:
                if budget.monthly_spent_usd >= budget.monthly_limit_usd:
                    if budget.auto_halt_on_exceed:
                        budget.is_halted = True
                        budget.halt_reason = "monthly_exceeded"
                        budget.halted_at = datetime.now(timezone.utc)
                        self.db.commit()
                        logger.warning(
                            f"Ecosystem {ecosystem_id} halted: monthly budget exceeded "
                            f"(${budget.monthly_spent_usd}/${budget.monthly_limit_usd})"
                        )
                    else:
                        self.db.commit()
                    return False, f"Monthly budget exceeded: ${budget.monthly_spent_usd}/${budget.monthly_limit_usd}"

            # Release the FOR UPDATE row lock now that the check passed.
            # Without this, the lock would be held until the next commit on
            # the session (potentially after a long LLM call), serializing
            # all concurrent requests for the same ecosystem.
            self.db.commit()

            return True, None

        except Exception:
            # CRITICAL: rollback to release any FOR UPDATE lock we may be
            # holding. Without this, a partial check leaves the lock in
            # place until the session is eventually closed — re-introducing
            # the hang cascade. The caller (_check_budget_enforcement in
            # graph_executor) already treats exceptions as fail-open, so we
            # just need to surface the error without holding the lock.
            try:
                self.db.rollback()
            except Exception:
                pass
            raise

    def record_cost(self, ecosystem_id: int, cost_usd: Decimal) -> None:
        """
        Record a cost against the ecosystem's budget.

        Should be called after each LLM/API call completes.
        Uses ``SELECT … FOR UPDATE`` to serialize concurrent cost writes.

        Same hang-prevention pattern as check_budget_allowed: short lock
        timeout + guaranteed rollback on exception so a killed worker
        can't orphan a row lock.
        """
        if cost_usd <= 0:
            return

        try:
            from sqlalchemy import text
            self.db.execute(text("SET LOCAL lock_timeout = '5s'"))
        except Exception:
            pass

        try:
            budget = self.get_or_create_budget(ecosystem_id, lock=True)

            if not budget.enabled:
                self.db.commit()  # release lock
                return

            # Check period resets first
            self._check_and_reset_periods(budget)

            # Update spending
            budget.daily_spent_usd = (budget.daily_spent_usd or Decimal("0.00")) + cost_usd
            budget.monthly_spent_usd = (budget.monthly_spent_usd or Decimal("0.00")) + cost_usd

            # Check alert thresholds
            self._check_alerts(budget)

            self.db.commit()
        except Exception:
            try:
                self.db.rollback()
            except Exception:
                pass
            raise

    # ------------------------------------------------------------------
    # Reservation / settle API (Phase 1.2 + 1.4)
    # ------------------------------------------------------------------
    #
    # Why this exists: `check_budget_allowed` blocks on
    # cumulative-spend-already-exceeded. A workflow that fires 100
    # concurrent LLM calls all pass pre-flight (budget shows $0 used),
    # all execute, all settle at $1000+. Budget exceeded AFTER the
    # spend, not before.
    #
    # Reservation pattern (industry standard, see Stripe/AWS billing):
    #   1. estimate next call cost from history
    #   2. reserve estimated cost against budget (block if over)
    #   3. make the call (reservation held)
    #   4. settle (reservation released, actual cost recorded)
    #
    # Phase 1.2 (shipped) added the API with an in-memory store and
    # released the reservation immediately at the end of
    # `_check_budget_enforcement`. Phase 1.4 (this PR) migrates to a
    # Redis-backed store for multi-worker fairness AND holds the
    # reservation across the LLM call lifecycle via integration with
    # the existing `call_context` ContextVar. The cost callback
    # (UnifiedCostService.record_usage) reads `budget_reservation_id`
    # from the active context and settles instead of plain record_cost
    # — release + cost record in one atomic operation.
    # See docs/architecture/RESOURCE_GOVERNANCE_PLAN.md.

    # Default reservation TTL. If a caller crashes between reserve and
    # settle, the reservation auto-expires after this duration and is
    # garbage-collected (Redis TTL handles this directly; in-memory
    # falls back to `_gc_expired_reservations`).
    DEFAULT_RESERVATION_TTL_SECONDS = 60

    def reserve(
        self,
        ecosystem_id: int,
        agent_id: Optional[int],
        estimated_cost_usd: Decimal,
        *,
        ttl_seconds: Optional[int] = None,
    ) -> "ReservationResult":
        """Reserve estimated cost against the ecosystem's budget.

        Returns a ReservationResult indicating whether the reservation
        was granted plus the reservation_id (caller must settle later).

        If granted: ecosystem's (spent + reserved + estimated) <= daily_limit.
        If denied: reason explains which limit would be exceeded.
        If budget enforcement is disabled for the ecosystem, returns a
        granted reservation with id="DISABLED" and zero accounting impact
        (caller still calls settle, which is a no-op for DISABLED ids).

        Uses the configured ReservationStore (Redis-backed when
        available, in-memory otherwise) for cross-worker visibility.
        """
        if estimated_cost_usd is None or estimated_cost_usd <= 0:
            # Free or trivially cheap operations don't need reservations.
            return ReservationResult(
                granted=True,
                reservation_id="ZERO",
                amount_usd=Decimal("0.00"),
                reason="zero_or_negative_estimate",
            )

        ttl = int(ttl_seconds or self.DEFAULT_RESERVATION_TTL_SECONDS)
        store = self._reservation_store()

        try:
            store.gc_expired()
            budget = self.get_or_create_budget(ecosystem_id, lock=False)

            if not budget.enabled:
                return ReservationResult(
                    granted=True,
                    reservation_id="DISABLED",
                    amount_usd=Decimal("0.00"),
                    reason="budget_enforcement_disabled",
                )

            reserved_now = store.total_for_ecosystem(int(ecosystem_id))

            # Daily cap check: spent + reserved + new <= limit
            if budget.daily_limit_usd is not None:
                projected = (
                    (budget.daily_spent_usd or Decimal("0.00"))
                    + reserved_now
                    + Decimal(str(estimated_cost_usd))
                )
                if projected > budget.daily_limit_usd:
                    return ReservationResult(
                        granted=False,
                        reservation_id=None,
                        amount_usd=Decimal("0.00"),
                        reason=(
                            f"would_exceed_daily_budget: spent=${budget.daily_spent_usd} "
                            f"+ reserved=${reserved_now} + estimate=${estimated_cost_usd} "
                            f"> limit=${budget.daily_limit_usd}"
                        ),
                    )

            # Monthly cap check
            if budget.monthly_limit_usd is not None:
                projected = (
                    (budget.monthly_spent_usd or Decimal("0.00"))
                    + reserved_now
                    + Decimal(str(estimated_cost_usd))
                )
                if projected > budget.monthly_limit_usd:
                    return ReservationResult(
                        granted=False,
                        reservation_id=None,
                        amount_usd=Decimal("0.00"),
                        reason=(
                            f"would_exceed_monthly_budget: spent=${budget.monthly_spent_usd} "
                            f"+ reserved=${reserved_now} + estimate=${estimated_cost_usd} "
                            f"> limit=${budget.monthly_limit_usd}"
                        ),
                    )

            # Grant the reservation
            res_id = f"res_{uuid.uuid4().hex}"
            amount = Decimal(str(estimated_cost_usd))
            expires_at = datetime.now(timezone.utc) + timedelta(seconds=ttl)
            from modules.services._budget_reservation_store import StoredReservation
            store.add(StoredReservation(
                reservation_id=res_id,
                ecosystem_id=int(ecosystem_id),
                agent_id=agent_id,
                amount_usd=amount,
                expires_at=expires_at,
            ))

            return ReservationResult(
                granted=True,
                reservation_id=res_id,
                amount_usd=amount,
                reason="reserved",
            )
        except Exception as e:
            # Fail-open: reservation system failure should not block
            # the call. Logs the error; caller proceeds (and existing
            # post-hoc check_budget_allowed still provides a backstop).
            logger.warning(
                "Reservation system error for ecosystem=%s; failing open: %s",
                ecosystem_id, e,
            )
            return ReservationResult(
                granted=True,
                reservation_id="FAIL_OPEN",
                amount_usd=Decimal("0.00"),
                reason=f"reservation_system_error:{type(e).__name__}",
            )

    def settle(
        self,
        reservation_id: Optional[str],
        actual_cost_usd: Decimal,
    ) -> bool:
        """Settle a reservation: release the held amount and record actual.

        Returns ``True`` iff a real reservation was found and settled
        (released + cost recorded). Returns ``False`` for sentinel ids
        (DISABLED, ZERO, FAIL_OPEN, None) and for unknown / expired
        reservation_ids.

        Caller contract (UnifiedCostService.record_usage):

            settled = budget_service.settle(res_id, actual_cost)
            if not settled:
                # No reservation held — fall through to the normal
                # post-hoc cost recording path. Settle returns False
                # for ZERO/FAIL_OPEN (no real reservation existed) and
                # also after settle is called a second time for the
                # same id (e.g., when a turn fires multiple LLM calls
                # sharing a single context).
                budget_service.record_cost(ecosystem_id, actual_cost)

        Idempotent: settling an already-settled reservation_id is a
        no-op (returns False). Safe inside try/finally even if the
        call failed.
        """
        # Sentinels: no reservation held; caller should record_cost.
        if reservation_id in (None, "DISABLED", "ZERO", "FAIL_OPEN"):
            return False

        amount_actual = Decimal(str(actual_cost_usd or 0))
        store = self._reservation_store()

        res = store.remove(reservation_id)
        if res is None:
            logger.debug(
                "Settle called with unknown/expired reservation_id=%s; treating as no-op",
                reservation_id,
            )
            return False

        # Record actual cost atomically with the release. record_cost
        # takes its own DB lock and may take a few ms.
        if amount_actual > 0:
            self.record_cost(res.ecosystem_id, amount_actual)
        return True

    # Allow tests to inject a specific store; production uses the
    # process singleton from _budget_reservation_store.
    _reservation_store_override: ClassVar[Optional[object]] = None

    def _reservation_store(self):
        if self._reservation_store_override is not None:
            return self._reservation_store_override
        from modules.services._budget_reservation_store import get_reservation_store
        return get_reservation_store()

    def get_ecosystem_spend_today(
        self,
        ecosystem_id: int,
    ) -> "EcosystemSpendToday":
        """Live spend snapshot for an ecosystem (Phase 1.5).

        Returns the current daily/monthly spend, outstanding
        reservation total, projected end-of-day spend (linear
        extrapolation from elapsed-fraction-of-day), and whether the
        projection exceeds the cap.

        Cheap query — used by the operator dashboard and the
        ``budgets.forecast_within_caps`` integrity check.
        """
        budget = self.get_or_create_budget(ecosystem_id)
        reserved = self.get_reserved_total(ecosystem_id)
        now = datetime.now(timezone.utc)

        daily_spent = budget.daily_spent_usd or Decimal("0.00")
        monthly_spent = budget.monthly_spent_usd or Decimal("0.00")

        # Linear projection: if we've spent $X in Y% of the day,
        # we'll spend X/Y by end of day. Conservative — assumes
        # constant burn rate.
        seconds_elapsed = (now - now.replace(hour=0, minute=0, second=0, microsecond=0)).total_seconds()
        fraction_elapsed = max(0.001, seconds_elapsed / 86400.0)
        projected_eod = daily_spent / Decimal(str(fraction_elapsed))

        daily_pct_used = (
            float(daily_spent / budget.daily_limit_usd) * 100
            if budget.daily_limit_usd
            else 0.0
        )
        monthly_pct_used = (
            float(monthly_spent / budget.monthly_limit_usd) * 100
            if budget.monthly_limit_usd
            else 0.0
        )
        projected_will_exceed = bool(
            budget.daily_limit_usd is not None
            and projected_eod > budget.daily_limit_usd
        )

        return EcosystemSpendToday(
            ecosystem_id=int(ecosystem_id),
            enabled=bool(budget.enabled),
            daily_spent_usd=daily_spent,
            daily_limit_usd=budget.daily_limit_usd,
            daily_pct_used=daily_pct_used,
            monthly_spent_usd=monthly_spent,
            monthly_limit_usd=budget.monthly_limit_usd,
            monthly_pct_used=monthly_pct_used,
            reserved_usd=reserved,
            projected_eod_spend_usd=projected_eod,
            projected_will_exceed_daily=projected_will_exceed,
            is_halted=bool(budget.is_halted),
            halt_reason=budget.halt_reason,
            snapshot_at=now,
        )

    def estimate_chat_call_cost(
        self,
        ecosystem_id: int,
        agent_id: Optional[int] = None,
    ) -> Decimal:
        """Best-effort estimate of the next LLM chat call's cost.

        Estimator hierarchy (most → least specific):
        1. Rolling median of last 30 calls for this (agent_id, model)
        2. Rolling median of last 30 calls for this ecosystem
        3. Hard-coded fallback ($0.01 — small enough to never spuriously
           block, big enough to surface against $10/day budgets after
           ~1000 calls)

        Phase 1.3 uses a simple ecosystem-rolling-median; Phase 1.5
        adds the per-(agent, model) cardinality and model-class
        floor/ceiling clamping. See RESOURCE_GOVERNANCE_PLAN.md.
        """
        try:
            from modules.models import UnifiedCostRecord
            from sqlalchemy import desc

            # Phase 1.3: ecosystem-level rolling sample. Cheap query,
            # good-enough estimate for catching parallel overrun.
            recent_costs = (
                self.db.query(UnifiedCostRecord.cost_usd)
                .filter(UnifiedCostRecord.ecosystem_id == int(ecosystem_id))
                .filter(UnifiedCostRecord.modality == "llm")
                .filter(UnifiedCostRecord.cost_usd.isnot(None))
                .filter(UnifiedCostRecord.cost_usd > 0)
                .order_by(desc(UnifiedCostRecord.created_at))
                .limit(30)
                .all()
            )
            if recent_costs:
                # Sort + take median (median is robust to outliers vs mean)
                sorted_costs = sorted(
                    [Decimal(str(r.cost_usd)) for r in recent_costs]
                )
                mid = len(sorted_costs) // 2
                if len(sorted_costs) % 2 == 1:
                    return sorted_costs[mid]
                else:
                    return (sorted_costs[mid - 1] + sorted_costs[mid]) / Decimal("2")

            # Fallback: small fixed value. Won't block tiny budgets
            # but contributes to projection accuracy at scale.
            return Decimal("0.01")
        except Exception as e:
            logger.debug(
                "estimate_chat_call_cost failed for ecosystem=%s; "
                "using fallback: %s",
                ecosystem_id, e,
            )
            return Decimal("0.01")

    def _gc_expired_reservations(self) -> int:
        """Garbage-collect reservations whose TTL has elapsed.

        Delegates to the reservation store. Redis-backed store relies
        on key TTLs (returns 0 in the common case); in-memory store
        scans + removes. Crashed-before-settle reservations get
        reclaimed this way (60s budget unblocking time worst case).
        """
        released = self._reservation_store().gc_expired()
        if released:
            logger.warning(
                "Released %d expired budget reservation(s); caller likely "
                "crashed between reserve() and settle()",
                released,
            )
        return released

    def get_reserved_total(self, ecosystem_id: int) -> Decimal:
        """Currently-held reservation total for the ecosystem. Public
        for diagnostics + tests."""
        return self._reservation_store().total_for_ecosystem(int(ecosystem_id))

    @classmethod
    def _reset_reservation_state(cls) -> None:
        """Test helper: clear all reservation state in the active store.

        Not for production use. Tests call this between test cases to
        ensure isolation.
        """
        from modules.services._budget_reservation_store import get_reservation_store
        get_reservation_store().reset()

    def _check_alerts(self, budget: EcosystemBudget) -> None:
        """Check and trigger budget alert thresholds."""
        now = datetime.now(timezone.utc)

        # Daily alert
        if (
            budget.daily_limit_usd
            and budget.daily_alert_sent_at is None
            and budget.daily_spent_usd
        ):
            threshold = budget.daily_limit_usd * Decimal(
                budget.daily_alert_threshold_pct
            ) / Decimal("100")
            if budget.daily_spent_usd >= threshold:
                self._send_alert(budget, "daily", budget.daily_spent_usd, budget.daily_limit_usd)
                budget.daily_alert_sent_at = now

        # Monthly alert
        if (
            budget.monthly_limit_usd
            and budget.monthly_alert_sent_at is None
            and budget.monthly_spent_usd
        ):
            threshold = budget.monthly_limit_usd * Decimal(
                budget.monthly_alert_threshold_pct
            ) / Decimal("100")
            if budget.monthly_spent_usd >= threshold:
                self._send_alert(budget, "monthly", budget.monthly_spent_usd, budget.monthly_limit_usd)
                budget.monthly_alert_sent_at = now

    def _send_alert(
        self,
        budget: EcosystemBudget,
        period_type: str,
        spent: Decimal,
        limit: Decimal,
    ) -> None:
        """Send a budget alert via the diagnostic event system."""
        try:
            from modules.services.diagnostic_alert_service import DiagnosticAlertService

            alert_service = DiagnosticAlertService(self.db)
            pct = int((spent / limit) * 100)
            alert_service.create_alert(
                title=f"Budget Alert: {period_type.capitalize()} limit at {pct}%",
                message=(
                    f"Ecosystem {budget.ecosystem_id} has used ${spent} of ${limit} "
                    f"{period_type} budget ({pct}%). "
                    f"{'Auto-halt is enabled.' if budget.auto_halt_on_exceed else 'Auto-halt is disabled.'}"
                ),
                severity="warning",
                ecosystem_id=budget.ecosystem_id,
                category="budget",
                metadata={
                    "period_type": period_type,
                    "spent_usd": float(spent),
                    "limit_usd": float(limit),
                    "usage_pct": pct,
                    "auto_halt_enabled": budget.auto_halt_on_exceed,
                },
            )
        except Exception as e:
            logger.error(f"Failed to send budget alert: {e}")

    def get_budget_status(self, ecosystem_id: int) -> BudgetStatus:
        """Get detailed budget status for an ecosystem."""
        budget = self.get_or_create_budget(ecosystem_id)
        self._check_and_reset_periods(budget)

        status = BudgetStatus(
            ecosystem_id=ecosystem_id,
            enabled=budget.enabled,
            daily_spent_usd=budget.daily_spent_usd or Decimal("0.00"),
            monthly_spent_usd=budget.monthly_spent_usd or Decimal("0.00"),
            is_halted=budget.is_halted,
            halt_reason=budget.halt_reason,
            auto_halt_enabled=budget.auto_halt_on_exceed,
        )

        # Daily calculations
        if budget.daily_limit_usd:
            status.daily_limit_usd = budget.daily_limit_usd
            status.daily_remaining_usd = max(
                Decimal("0.00"), budget.daily_limit_usd - status.daily_spent_usd
            )
            status.daily_usage_pct = float(
                (status.daily_spent_usd / budget.daily_limit_usd) * 100
            )
            status.daily_alert_triggered = budget.daily_alert_sent_at is not None

        # Monthly calculations
        if budget.monthly_limit_usd:
            status.monthly_limit_usd = budget.monthly_limit_usd
            status.monthly_remaining_usd = max(
                Decimal("0.00"), budget.monthly_limit_usd - status.monthly_spent_usd
            )
            status.monthly_usage_pct = float(
                (status.monthly_spent_usd / budget.monthly_limit_usd) * 100
            )
            status.monthly_alert_triggered = budget.monthly_alert_sent_at is not None

        return status

    def set_budget_limits(
        self,
        ecosystem_id: int,
        daily_limit_usd: Optional[Decimal] = None,
        monthly_limit_usd: Optional[Decimal] = None,
        auto_halt: bool = True,
        enabled: bool = True,
    ) -> EcosystemBudget:
        """Set or update budget limits for an ecosystem."""
        budget = self.get_or_create_budget(ecosystem_id)

        budget.daily_limit_usd = daily_limit_usd
        budget.monthly_limit_usd = monthly_limit_usd
        budget.auto_halt_on_exceed = auto_halt
        budget.enabled = enabled

        # Clear halt if budget is being increased
        if budget.is_halted:
            if budget.halt_reason == "daily_exceeded" and daily_limit_usd:
                if budget.daily_spent_usd < daily_limit_usd:
                    budget.is_halted = False
                    budget.halt_reason = None
            elif budget.halt_reason == "monthly_exceeded" and monthly_limit_usd:
                if budget.monthly_spent_usd < monthly_limit_usd:
                    budget.is_halted = False
                    budget.halt_reason = None

        self.db.commit()
        self.db.refresh(budget)

        logger.info(
            f"Budget updated for ecosystem {ecosystem_id}: "
            f"daily=${daily_limit_usd}, monthly=${monthly_limit_usd}, "
            f"auto_halt={auto_halt}, enabled={enabled}"
        )

        return budget

    def manually_unhalt(self, ecosystem_id: int, reason: str = "manual_override") -> bool:
        """Manually unhalt an ecosystem that was halted due to budget."""
        budget = self.get_or_create_budget(ecosystem_id)

        if not budget.is_halted:
            return False

        budget.is_halted = False
        halt_reason = budget.halt_reason
        budget.halt_reason = None
        budget.halted_at = None
        budget.notes = (
            (budget.notes or "")
            + f"\n[{datetime.now(timezone.utc).isoformat()}] Manual unhalt: {reason} (was: {halt_reason})"
        )

        self.db.commit()

        logger.info(
            f"Ecosystem {ecosystem_id} manually unhalted by admin: {reason} "
            f"(previous reason: {halt_reason})"
        )

        return True

    # =========================================================================
    # PREDICTIVE BUDGET ALERTS
    # =========================================================================

    def get_budget_forecast(self, ecosystem_id: int) -> BudgetForecast:
        """
        Calculate budget forecast based on spending velocity.

        Uses historical spending data to predict:
        - When daily/monthly budgets will be exhausted
        - Whether budgets will exceed within their period
        - Spending velocity (rate of spending)

        Returns:
            BudgetForecast with predicted exhaustion times and velocities
        """
        from sqlalchemy import func

        budget = self.get_or_create_budget(ecosystem_id)
        self._check_and_reset_periods(budget)

        forecast = BudgetForecast(ecosystem_id=ecosystem_id)
        now = datetime.now(timezone.utc)

        # Calculate daily velocity
        if budget.daily_spent_usd and budget.last_daily_reset:
            hours_since_reset = max(
                (now - budget.last_daily_reset).total_seconds() / 3600, 0.1
            )
            forecast.daily_velocity_usd_per_hour = (
                budget.daily_spent_usd / Decimal(str(hours_since_reset))
            )

            if budget.daily_limit_usd and forecast.daily_velocity_usd_per_hour > 0:
                remaining = budget.daily_limit_usd - budget.daily_spent_usd
                if remaining > 0:
                    hours_to_exhaustion = float(
                        remaining / forecast.daily_velocity_usd_per_hour
                    )
                    forecast.daily_hours_to_exhaustion = hours_to_exhaustion
                    forecast.daily_exhaustion_at = now + timedelta(hours=hours_to_exhaustion)

                    # Check if will exceed within 24 hours
                    hours_until_reset = 24 - hours_since_reset
                    forecast.daily_will_exceed = hours_to_exhaustion < hours_until_reset
                else:
                    # Already exceeded
                    forecast.daily_will_exceed = True
                    forecast.daily_hours_to_exhaustion = 0

        # Calculate monthly velocity from historical data
        thirty_days_ago = now - timedelta(days=30)
        historical_periods = (
            self.db.query(
                func.sum(EcosystemBudgetPeriod.spent_usd).label("total_spent"),
                func.count(EcosystemBudgetPeriod.id).label("period_count"),
            )
            .filter(
                EcosystemBudgetPeriod.ecosystem_id == ecosystem_id,
                EcosystemBudgetPeriod.period_type == "daily",
                EcosystemBudgetPeriod.period_start >= thirty_days_ago,
            )
            .first()
        )

        # Set confidence based on data availability
        period_count = historical_periods.period_count if historical_periods else 0
        if period_count >= 14:
            forecast.confidence = "high"
        elif period_count >= 7:
            forecast.confidence = "medium"
        else:
            forecast.confidence = "low"

        # Calculate monthly velocity (USD per day)
        if historical_periods and historical_periods.total_spent:
            avg_daily_spend = historical_periods.total_spent / Decimal(str(max(period_count, 1)))
            forecast.monthly_velocity_usd_per_day = avg_daily_spend
        elif budget.monthly_spent_usd and budget.last_monthly_reset:
            days_since_reset = max(
                (now - budget.last_monthly_reset).days, 1
            )
            forecast.monthly_velocity_usd_per_day = (
                budget.monthly_spent_usd / Decimal(str(days_since_reset))
            )

        # Predict monthly exhaustion
        if budget.monthly_limit_usd and forecast.monthly_velocity_usd_per_day > 0:
            remaining = budget.monthly_limit_usd - (budget.monthly_spent_usd or Decimal("0"))
            if remaining > 0:
                days_to_exhaustion = float(
                    remaining / forecast.monthly_velocity_usd_per_day
                )
                forecast.monthly_days_to_exhaustion = days_to_exhaustion
                forecast.monthly_exhaustion_at = now + timedelta(days=days_to_exhaustion)

                # Check if will exceed within month
                days_remaining_in_month = self._days_remaining_in_month(now)
                forecast.monthly_will_exceed = days_to_exhaustion < days_remaining_in_month
            else:
                forecast.monthly_will_exceed = True
                forecast.monthly_days_to_exhaustion = 0

        return forecast

    def _days_remaining_in_month(self, dt: datetime) -> int:
        """Calculate days remaining in the current month."""
        import calendar
        _, days_in_month = calendar.monthrange(dt.year, dt.month)
        return days_in_month - dt.day

    def check_predictive_alerts(self, ecosystem_id: int) -> None:
        """
        Check and send predictive budget alerts.

        Sends alerts when:
        - Daily budget predicted to exceed within 4 hours
        - Monthly budget predicted to exceed within 7 days

        This is called periodically by a scheduled task.
        """
        budget = self.get_or_create_budget(ecosystem_id)
        if not budget.enabled:
            return

        forecast = self.get_budget_forecast(ecosystem_id)

        # Daily prediction alert (4 hours warning)
        if (
            forecast.daily_will_exceed
            and forecast.daily_hours_to_exhaustion is not None
            and forecast.daily_hours_to_exhaustion <= 4
            and forecast.daily_hours_to_exhaustion > 0
        ):
            self._send_predictive_alert(
                budget=budget,
                period_type="daily",
                hours_to_exhaustion=forecast.daily_hours_to_exhaustion,
                exhaustion_at=forecast.daily_exhaustion_at,
                velocity=float(forecast.daily_velocity_usd_per_hour),
                confidence=forecast.confidence,
            )

        # Monthly prediction alert (7 days warning)
        if (
            forecast.monthly_will_exceed
            and forecast.monthly_days_to_exhaustion is not None
            and forecast.monthly_days_to_exhaustion <= 7
            and forecast.monthly_days_to_exhaustion > 0
        ):
            self._send_predictive_alert(
                budget=budget,
                period_type="monthly",
                hours_to_exhaustion=forecast.monthly_days_to_exhaustion * 24,
                exhaustion_at=forecast.monthly_exhaustion_at,
                velocity=float(forecast.monthly_velocity_usd_per_day),
                confidence=forecast.confidence,
            )

    def _send_predictive_alert(
        self,
        budget: EcosystemBudget,
        period_type: str,
        hours_to_exhaustion: float,
        exhaustion_at: Optional[datetime],
        velocity: float,
        confidence: str,
    ) -> None:
        """Send a predictive budget alert via the diagnostic event system."""
        try:
            from modules.services.diagnostic_alert_service import DiagnosticAlertService

            alert_service = DiagnosticAlertService(self.db)

            if period_type == "daily":
                time_str = f"{hours_to_exhaustion:.1f} hours"
                velocity_str = f"${velocity:.4f}/hour"
            else:
                days = hours_to_exhaustion / 24
                time_str = f"{days:.1f} days"
                velocity_str = f"${velocity:.2f}/day"

            exhaustion_str = (
                exhaustion_at.strftime("%Y-%m-%d %H:%M UTC")
                if exhaustion_at
                else "soon"
            )

            alert_service.create_alert(
                title=f"Predicted Budget Overage: {period_type.capitalize()} limit",
                message=(
                    f"Ecosystem {budget.ecosystem_id} is predicted to exhaust "
                    f"{period_type} budget in {time_str} (at {exhaustion_str}). "
                    f"Current spend velocity: {velocity_str}. "
                    f"Confidence: {confidence}. "
                    f"{'Auto-halt will trigger.' if budget.auto_halt_on_exceed else 'Consider adjusting limits.'}"
                ),
                severity="warning",
                ecosystem_id=budget.ecosystem_id,
                category="budget_prediction",
                metadata={
                    "period_type": period_type,
                    "hours_to_exhaustion": hours_to_exhaustion,
                    "exhaustion_at": exhaustion_str,
                    "velocity": velocity,
                    "velocity_unit": "usd_per_hour" if period_type == "daily" else "usd_per_day",
                    "confidence": confidence,
                    "auto_halt_enabled": budget.auto_halt_on_exceed,
                },
            )
        except Exception as e:
            logger.error(f"Failed to send predictive budget alert: {e}")

    # =========================================================================
    # AGENT-LEVEL BUDGET ENFORCEMENT
    # =========================================================================

    def check_agent_budget_allowed(
        self, agent_id: int, ecosystem_id: int
    ) -> Tuple[bool, Optional[str]]:
        """
        Check if an agent can make API calls based on its individual budget.

        Args:
            agent_id: Agent ID to check
            ecosystem_id: Ecosystem the agent belongs to

        Returns:
            Tuple of (is_allowed, reason_if_blocked)
        """
        from modules.models import AgentQuota

        quota = (
            self.db.query(AgentQuota)
            .filter(
                AgentQuota.agent_id == agent_id,
                AgentQuota.ecosystem_id == ecosystem_id,
            )
            .first()
        )

        if not quota:
            # No quota configured = no limit
            return True, None

        if not quota.cost_budget_enabled:
            return True, None

        # Check if already exhausted
        if quota.quota_exhausted:
            return False, f"Agent budget exhausted: {quota.quota_exhausted_reason}"

        now = datetime.now(timezone.utc)

        # Check daily reset
        self._check_agent_daily_reset(quota, now)

        # Check monthly reset
        self._check_agent_monthly_reset(quota, now)

        # Check daily limit
        if quota.daily_cost_budget is not None:
            if (quota.cost_spent_today or Decimal("0")) >= quota.daily_cost_budget:
                quota.quota_exhausted = True
                quota.quota_exhausted_reason = "daily_cost_exceeded"
                self.db.commit()
                return False, f"Agent daily budget exceeded: ${quota.cost_spent_today}/${quota.daily_cost_budget}"

        # Check monthly limit
        if quota.monthly_cost_budget is not None:
            if (quota.cost_spent_this_month or Decimal("0")) >= quota.monthly_cost_budget:
                quota.quota_exhausted = True
                quota.quota_exhausted_reason = "monthly_cost_exceeded"
                self.db.commit()
                return False, f"Agent monthly budget exceeded: ${quota.cost_spent_this_month}/${quota.monthly_cost_budget}"

        return True, None

    def record_agent_cost(
        self, agent_id: int, ecosystem_id: int, cost_usd: Decimal
    ) -> None:
        """
        Record a cost against an agent's budget.

        Args:
            agent_id: Agent ID
            ecosystem_id: Ecosystem ID
            cost_usd: Cost in USD to record
        """
        if cost_usd <= 0:
            return

        from modules.models import AgentQuota

        quota = (
            self.db.query(AgentQuota)
            .filter(
                AgentQuota.agent_id == agent_id,
                AgentQuota.ecosystem_id == ecosystem_id,
            )
            .first()
        )

        if not quota or not quota.cost_budget_enabled:
            return

        now = datetime.now(timezone.utc)

        # Check resets
        self._check_agent_daily_reset(quota, now)
        self._check_agent_monthly_reset(quota, now)

        # Update spending
        quota.cost_spent_today = (quota.cost_spent_today or Decimal("0")) + cost_usd
        quota.cost_spent_this_month = (quota.cost_spent_this_month or Decimal("0")) + cost_usd

        # Check if budget is now exhausted
        if quota.daily_cost_budget and quota.cost_spent_today >= quota.daily_cost_budget:
            quota.quota_exhausted = True
            quota.quota_exhausted_reason = "daily_cost_exceeded"
            logger.warning(
                f"Agent {agent_id} daily budget exhausted: ${quota.cost_spent_today}/${quota.daily_cost_budget}"
            )
        elif quota.monthly_cost_budget and quota.cost_spent_this_month >= quota.monthly_cost_budget:
            quota.quota_exhausted = True
            quota.quota_exhausted_reason = "monthly_cost_exceeded"
            logger.warning(
                f"Agent {agent_id} monthly budget exhausted: ${quota.cost_spent_this_month}/${quota.monthly_cost_budget}"
            )

        self.db.commit()

    def _check_agent_daily_reset(self, quota, now: datetime) -> None:
        """Check and perform daily reset for agent quota."""
        if quota.daily_reset_time:
            # Check if we've crossed midnight since last reset
            if now.date() > quota.daily_reset_time.date():
                quota.cost_spent_today = Decimal("0")
                quota.daily_reset_time = now
                if quota.quota_exhausted and quota.quota_exhausted_reason == "daily_cost_exceeded":
                    quota.quota_exhausted = False
                    quota.quota_exhausted_reason = None
                    logger.info(f"Agent {quota.agent_id} daily budget reset")
        else:
            quota.daily_reset_time = now

    def _check_agent_monthly_reset(self, quota, now: datetime) -> None:
        """Check and perform monthly reset for agent quota."""
        if quota.daily_reset_time:  # Using daily_reset_time to track month
            last_reset = quota.daily_reset_time
            if now.year > last_reset.year or (now.year == last_reset.year and now.month > last_reset.month):
                quota.cost_spent_this_month = Decimal("0")
                if quota.quota_exhausted and quota.quota_exhausted_reason == "monthly_cost_exceeded":
                    quota.quota_exhausted = False
                    quota.quota_exhausted_reason = None
                    logger.info(f"Agent {quota.agent_id} monthly budget reset")

    def set_agent_budget_limits(
        self,
        agent_id: int,
        ecosystem_id: int,
        daily_limit_usd: Optional[Decimal] = None,
        monthly_limit_usd: Optional[Decimal] = None,
        enabled: bool = True,
    ) -> None:
        """
        Set or update budget limits for an agent.

        Args:
            agent_id: Agent ID
            ecosystem_id: Ecosystem ID
            daily_limit_usd: Daily cost limit in USD (None = no limit)
            monthly_limit_usd: Monthly cost limit in USD (None = no limit)
            enabled: Whether cost budget enforcement is enabled
        """
        from modules.models import AgentQuota

        quota = (
            self.db.query(AgentQuota)
            .filter(
                AgentQuota.agent_id == agent_id,
                AgentQuota.ecosystem_id == ecosystem_id,
            )
            .first()
        )

        if not quota:
            # Create new quota record
            quota = AgentQuota(
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                cost_budget_enabled=enabled,
                daily_cost_budget=daily_limit_usd,
                monthly_cost_budget=monthly_limit_usd,
            )
            self.db.add(quota)
        else:
            quota.cost_budget_enabled = enabled
            quota.daily_cost_budget = daily_limit_usd
            quota.monthly_cost_budget = monthly_limit_usd

            # Clear exhaustion if limits increased
            if quota.quota_exhausted:
                if quota.quota_exhausted_reason == "daily_cost_exceeded" and daily_limit_usd:
                    if (quota.cost_spent_today or Decimal("0")) < daily_limit_usd:
                        quota.quota_exhausted = False
                        quota.quota_exhausted_reason = None
                elif quota.quota_exhausted_reason == "monthly_cost_exceeded" and monthly_limit_usd:
                    if (quota.cost_spent_this_month or Decimal("0")) < monthly_limit_usd:
                        quota.quota_exhausted = False
                        quota.quota_exhausted_reason = None

        self.db.commit()
        logger.info(
            f"Agent {agent_id} budget updated: daily=${daily_limit_usd}, "
            f"monthly=${monthly_limit_usd}, enabled={enabled}"
        )

    def get_agent_budget_status(self, agent_id: int, ecosystem_id: int) -> dict:
        """
        Get current budget status for an agent.

        Returns:
            Dict with budget status details
        """
        from modules.models import AgentQuota

        quota = (
            self.db.query(AgentQuota)
            .filter(
                AgentQuota.agent_id == agent_id,
                AgentQuota.ecosystem_id == ecosystem_id,
            )
            .first()
        )

        if not quota:
            return {
                "agent_id": agent_id,
                "cost_budget_enabled": False,
                "daily_limit_usd": None,
                "monthly_limit_usd": None,
                "daily_spent_usd": 0.0,
                "monthly_spent_usd": 0.0,
                "quota_exhausted": False,
                "quota_exhausted_reason": None,
            }

        return {
            "agent_id": agent_id,
            "cost_budget_enabled": quota.cost_budget_enabled,
            "daily_limit_usd": float(quota.daily_cost_budget) if quota.daily_cost_budget else None,
            "monthly_limit_usd": float(quota.monthly_cost_budget) if quota.monthly_cost_budget else None,
            "daily_spent_usd": float(quota.cost_spent_today or 0),
            "monthly_spent_usd": float(quota.cost_spent_this_month or 0),
            "daily_remaining_usd": float(quota.daily_cost_budget - (quota.cost_spent_today or 0)) if quota.daily_cost_budget else None,
            "monthly_remaining_usd": float(quota.monthly_cost_budget - (quota.cost_spent_this_month or 0)) if quota.monthly_cost_budget else None,
            "quota_exhausted": quota.quota_exhausted,
            "quota_exhausted_reason": quota.quota_exhausted_reason,
        }
