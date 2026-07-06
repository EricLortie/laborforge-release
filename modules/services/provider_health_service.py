"""
Provider Health Service - Self-Healing LLM Provider Management

Implements provider health tracking and circuit breaker pattern for automatic
failover when LLM providers experience issues.

Key Features:
- Rolling window health metrics (success/failure rates, latency, costs)
- Circuit breaker state management (closed, open, half_open)
- Health score calculation for fallback decisions
- Thread-safe metric recording for concurrent requests

Usage:
    # Record a successful call
    await service.record_call_async(
        provider="openai",
        model="gpt-4o",
        ecosystem_id=1,
        success=True,
        latency_ms=245,
        prompt_tokens=100,
        completion_tokens=50,
        cost_cents=5,
    )

    # Check if provider is healthy
    if service.is_healthy("openai"):
        # Use provider
    else:
        # Use fallback
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple
import statistics

from sqlalchemy.orm import Session
from sqlalchemy import inspect, func, or_
from sqlalchemy.exc import IntegrityError

from modules.database import SessionLocal
from modules.observability.metrics import record_circuit_breaker_state

logger = logging.getLogger(__name__)


# Notice type constant for LLM provider health notices
LLM_PROVIDER_NOTICE_TYPE = "llm_provider_health"


def _create_or_update_provider_notice(
    db: Session,
    provider: str,
    reason: str,
    error_type: Optional[str],
    error_message: Optional[str],
    retry_after_s: Optional[float],
) -> None:
    """
    Create or update a sitewide notice for an LLM provider circuit trip.

    This surfaces provider issues to the frontend so users know why
    background tasks (memory extraction, summaries, etc.) are failing.
    """
    try:
        from modules.models import SitewideNotice

        # Build notice content
        severity = "error" if error_type in {"auth", "budget"} else "warning"

        if error_type == "rate_limited":
            title = f"LLM Provider Rate Limited: {provider}"
            if retry_after_s:
                message = f"The {provider} API is rate limited. Requests will resume in ~{int(retry_after_s)}s. Background tasks using this provider will be delayed."
            else:
                message = f"The {provider} API is rate limited. Background tasks using this provider will be delayed until the rate limit resets."
        elif error_type == "budget":
            title = f"LLM Provider Credits Exhausted: {provider}"
            message = (
                f"The {provider} API is out of credits or billing capacity. "
                "Background tasks and platform automation using this provider are paused until credits are restored."
            )
        elif error_type == "auth":
            title = f"LLM Provider Authentication Failed: {provider}"
            message = f"Authentication failed for {provider}. Please check your API key configuration. All agents using this provider are affected."
        else:
            title = f"LLM Provider Unavailable: {provider}"
            message = f"The {provider} API is experiencing issues: {reason}. Background tasks using this provider may fail."

        # Check for existing notice for this provider
        existing = db.query(SitewideNotice).filter(
            SitewideNotice.notice_type == LLM_PROVIDER_NOTICE_TYPE,
            SitewideNotice.is_active == True,
            SitewideNotice.notice_metadata["provider"].astext == provider,
        ).first()

        now = datetime.now(timezone.utc)
        # Auto-expire in 30 minutes (circuit will retry before then)
        expires_at = now + timedelta(minutes=30)

        if existing:
            # Update existing notice
            existing.title = title
            existing.message = message
            existing.severity = severity
            existing.updated_at = now
            existing.expires_at = expires_at
            existing.notice_metadata = {
                "provider": provider,
                "error_type": error_type,
                "error_message": (error_message or "")[:200],
                "retry_after_s": retry_after_s,
                "reason": reason,
            }
            logger.info(f"Updated sitewide notice for provider {provider} circuit trip")
        else:
            # Create new notice
            notice = SitewideNotice(
                ecosystem_id=None,  # Platform-wide
                title=title,
                message=message,
                severity=severity,
                priority=80,  # High priority
                is_dismissable=True,
                is_active=True,
                notice_type=LLM_PROVIDER_NOTICE_TYPE,
                notice_metadata={
                    "provider": provider,
                    "error_type": error_type,
                    "error_message": (error_message or "")[:200],
                    "retry_after_s": retry_after_s,
                    "reason": reason,
                },
                expires_at=expires_at,
                action_url="/monitoring",
                action_label="View Status",
            )
            db.add(notice)
            logger.info(f"Created sitewide notice for provider {provider} circuit trip")

    except Exception as e:
        # Best-effort - don't fail the circuit trip if notice creation fails
        logger.warning(f"Failed to create provider health notice: {e}")


def _deactivate_provider_notice(db: Session, provider: str) -> None:
    """
    Deactivate the sitewide notice for a provider when it recovers.
    """
    try:
        from modules.models import SitewideNotice

        # Find and deactivate any active notices for this provider
        notices = db.query(SitewideNotice).filter(
            SitewideNotice.notice_type == LLM_PROVIDER_NOTICE_TYPE,
            SitewideNotice.is_active == True,
            SitewideNotice.notice_metadata["provider"].astext == provider,
        ).all()

        for notice in notices:
            notice.is_active = False
            notice.updated_at = datetime.now(timezone.utc)

        if notices:
            logger.info(f"Deactivated {len(notices)} sitewide notice(s) for recovered provider {provider}")

    except Exception as e:
        # Best-effort
        logger.warning(f"Failed to deactivate provider health notice: {e}")


class CircuitState(Enum):
    """Circuit breaker states."""
    CLOSED = "closed"       # Normal operation, tracking failures
    OPEN = "open"           # Provider disabled, using fallbacks
    HALF_OPEN = "half_open" # Testing recovery with probe requests


@dataclass(frozen=True)
class HealthScore:
    """Health assessment for a provider."""
    provider: str
    model: Optional[str]
    score: float  # 0.0 to 1.0, where 1.0 is perfectly healthy
    success_rate: float
    error_rate: float
    avg_latency_ms: Optional[float]
    circuit_state: CircuitState
    is_healthy: bool
    total_calls_in_window: int
    details: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class CircuitInfo:
    """Current circuit breaker state information."""
    provider: str
    model: Optional[str]
    ecosystem_id: Optional[int]
    state: CircuitState
    failure_count: int
    consecutive_failures: int
    last_failure_at: Optional[datetime]
    opened_at: Optional[datetime]
    recovery_timeout_seconds: int
    can_attempt_recovery: bool
    last_error_type: Optional[str]
    last_error_message: Optional[str]


# Default thresholds for health scoring
DEFAULT_THRESHOLDS = {
    "health_score_healthy": 0.9,     # Above this = healthy
    "health_score_degraded": 0.7,    # Above this but below healthy = degraded
    "health_score_unhealthy": 0.5,   # Below this = unhealthy
    "circuit_failure_threshold": 5,   # Consecutive failures to trip circuit
    "circuit_recovery_timeout_s": 300,  # 5 minutes before recovery probe
    "circuit_half_open_success_threshold": 3,  # Successes to close circuit
    "window_minutes": 15,             # Rolling window for metrics
    "latency_weight": 0.1,            # Weight of latency in health score
    "success_weight": 0.9,            # Weight of success rate in health score
}


# Cache for table existence check
_tables_exist_cache: Optional[bool] = None

# Cache for circuit breaker exempt ecosystems
_exempt_ecosystems_cache: Dict[int, bool] = {}


def clear_circuit_breaker_exempt_cache(ecosystem_id: Optional[int] = None) -> None:
    """
    Clear the circuit breaker exemption cache.

    Call this when ecosystem settings change to ensure fresh lookups.

    Args:
        ecosystem_id: Clear cache for specific ecosystem, or all if None.
    """
    global _exempt_ecosystems_cache
    if ecosystem_id is None:
        _exempt_ecosystems_cache = {}
    elif ecosystem_id in _exempt_ecosystems_cache:
        del _exempt_ecosystems_cache[ecosystem_id]


def _is_ecosystem_circuit_breaker_exempt(db: Session, ecosystem_id: Optional[int]) -> bool:
    """
    Check if an ecosystem is exempt from circuit breaker logic.

    Exempt ecosystems:
    - Failures are logged but don't trip circuits
    - Provider checks always return healthy
    - Useful for ecosystems with external rate limiting (e.g., budget caps)

    Returns False if ecosystem_id is None (provider-level checks).
    """
    if ecosystem_id is None:
        return False

    # Check cache
    if ecosystem_id in _exempt_ecosystems_cache:
        return _exempt_ecosystems_cache[ecosystem_id]

    try:
        from modules.models import Ecosystem

        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            _exempt_ecosystems_cache[ecosystem_id] = False
            return False

        settings = ecosystem.settings or {}
        exempt = settings.get("circuit_breaker_exempt", False)
        _exempt_ecosystems_cache[ecosystem_id] = exempt

        if exempt:
            logger.debug(f"Ecosystem {ecosystem_id} is circuit breaker exempt")

        return exempt
    except Exception as e:
        logger.debug(f"Error checking circuit breaker exemption: {e}")
        return False


def _check_tables_exist(db: Session) -> bool:
    """Check if provider health tables exist."""
    global _tables_exist_cache

    if _tables_exist_cache is True:
        return True

    try:
        inspector = inspect(db.get_bind())
        tables = inspector.get_table_names()
        exists = (
            "provider_health_metrics" in tables and
            "provider_circuit_breakers" in tables
        )
        if exists:
            _tables_exist_cache = True
        return exists
    except Exception:
        return False


class ProviderHealthService:
    """
    Service for tracking LLM provider health and managing circuit breakers.

    Thread-safe for recording metrics from concurrent requests.
    """

    def __init__(
        self,
        db: Optional[Session] = None,
        thresholds: Optional[Dict[str, Any]] = None,
    ):
        """
        Initialize the service.

        Args:
            db: Optional database session. If not provided, creates one per operation.
            thresholds: Optional custom thresholds. Merged with defaults.
        """
        self._db = db
        self._owns_session = db is None
        self.thresholds = {**DEFAULT_THRESHOLDS, **(thresholds or {})}

    def _get_session(self) -> Session:
        """Get database session, creating if needed."""
        if self._db is not None:
            return self._db
        return SessionLocal()

    def _close_session(self, db: Session) -> None:
        """Close session if we own it."""
        if self._owns_session:
            try:
                db.close()
            except Exception:
                pass

    # =========================================================================
    # METRIC RECORDING
    # =========================================================================

    def _get_matching_success_circuits(
        self,
        db: Session,
        *,
        provider: str,
        model: Optional[str],
        ecosystem_id: Optional[int],
    ) -> List["ProviderCircuitBreaker"]:
        """Return exact and broader circuit scopes that a successful call should update."""
        from modules.models import ProviderCircuitBreaker

        query = db.query(ProviderCircuitBreaker).filter(
            ProviderCircuitBreaker.provider == provider,
        )

        if model is None:
            query = query.filter(ProviderCircuitBreaker.model.is_(None))
        else:
            query = query.filter(
                or_(
                    ProviderCircuitBreaker.model == model,
                    ProviderCircuitBreaker.model.is_(None),
                ),
            )

        if ecosystem_id is None:
            query = query.filter(ProviderCircuitBreaker.ecosystem_id.is_(None))
        else:
            query = query.filter(
                or_(
                    ProviderCircuitBreaker.ecosystem_id == ecosystem_id,
                    ProviderCircuitBreaker.ecosystem_id.is_(None),
                ),
            )

        circuits = query.all()

        def _scope_priority(circuit: "ProviderCircuitBreaker") -> tuple[int, int]:
            return (
                1 if circuit.model == model else 0,
                1 if circuit.ecosystem_id == ecosystem_id else 0,
            )

        circuits.sort(key=_scope_priority, reverse=True)
        return circuits

    def _cascade_close_ecosystem_budget_circuits_for_provider(
        self,
        db: Session,
        provider: str,
    ) -> int:
        """
        When the global provider circuit (model=None, ecosystem_id=None) closes,
        close ecosystem-scoped rows that were opened for the same budget signal.

        Prevents stale per-tenant budget circuits from disagreeing with sitewide recovery.
        """
        from modules.models import ProviderCircuitBreaker

        rows = (
            db.query(ProviderCircuitBreaker)
            .filter(
                ProviderCircuitBreaker.provider == provider,
                ProviderCircuitBreaker.ecosystem_id.isnot(None),
                ProviderCircuitBreaker.state.in_(["open", "half_open"]),
                ProviderCircuitBreaker.last_error_type == "budget",
            )
            .all()
        )
        closed = 0
        for row in rows:
            prev = row.state
            row.state = "closed"
            row.failure_count = 0
            row.half_open_successes = 0
            row.opened_at = None
            row.recovery_probe_at = None
            row.trip_reason = None
            row.last_error_type = None
            row.last_error_message = None
            row.last_retry_after_s = None
            record_circuit_breaker_state(
                provider=row.provider,
                model=row.model or "*",
                state="closed",
                previous_state=prev,
            )
            closed += 1
        if closed:
            logger.info(
                "Cascaded provider recovery for %s: closed %s ecosystem-scoped budget circuit(s)",
                provider,
                closed,
            )
        return closed

    def _close_circuit_after_success(
        self,
        *,
        db: Session,
        circuit: "ProviderCircuitBreaker",
    ) -> bool:
        """Close a HALF_OPEN circuit after enough successful probes."""
        previous_state = circuit.state
        circuit.state = "closed"
        circuit.failure_count = 0
        circuit.half_open_successes = 0
        circuit.opened_at = None
        circuit.recovery_probe_at = None
        circuit.trip_reason = None
        circuit.last_error_type = None
        circuit.last_error_message = None
        circuit.last_retry_after_s = None
        logger.info(
            "Circuit breaker CLOSED for %s/%s (ecosystem=%s): recovery complete after %s successful probes",
            circuit.provider,
            circuit.model,
            circuit.ecosystem_id,
            circuit.half_open_success_threshold,
        )
        record_circuit_breaker_state(
            provider=circuit.provider,
            model=circuit.model or "*",
            state="closed",
            previous_state=previous_state,
        )

        if circuit.model is None and circuit.ecosystem_id is None:
            self._cascade_close_ecosystem_budget_circuits_for_provider(db, circuit.provider)

        active_provider_circuit = db.query(type(circuit)).filter(
            type(circuit).provider == circuit.provider,
            type(circuit).model.is_(None),
            type(circuit).ecosystem_id.is_(None),
            type(circuit).state.in_(["open", "half_open"]),
        ).first()
        if not active_provider_circuit:
            _deactivate_provider_notice(db, circuit.provider)
            return circuit.model is None and circuit.ecosystem_id is None
        return False

    def _schedule_provider_recovery_followups(self, providers: set[str]) -> None:
        """Queue re-evaluation tasks after a provider-level recovery."""
        if not providers:
            return

        try:
            from modules.celery_app import celery_app
            from modules.services.threshold_monitor_service import ThresholdMonitorService

            for provider in sorted(providers):
                logger.info(
                    "Queueing recovery follow-up evaluation for provider %s",
                    provider,
                )

            celery_app.send_task(
                "modules.tasks.scheduled_tasks.evaluate_degradation_thresholds_task",
                kwargs={"scope": None, "dry_run": False},
            )
            celery_app.send_task(
                "modules.tasks.provider_health_tasks.evaluate_disabled_ecosystem_recovery",
            )
            celery_app.send_task(
                "modules.tasks.provider_health_tasks.check_provider_recovery_and_rollback",
            )
            celery_app.send_task(
                "modules.tasks.scheduled_tasks.evaluate_degradation_thresholds_task",
                kwargs={"scope": None, "dry_run": False},
                countdown=(ThresholdMonitorService.RECOVERY_HYSTERESIS_MINUTES * 60) + 10,
            )
        except Exception:
            logger.debug(
                "Failed to queue provider recovery follow-up tasks",
                exc_info=True,
            )

    def record_probe_result(
        self,
        *,
        provider: str,
        model: Optional[str],
        success: bool,
        latency_ms: Optional[float] = None,
        error_type: Optional[str] = None,
        error_message: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Record a provider-health-probe result against EVERY matching
        circuit breaker (any ecosystem scope).

        The provider health probe (Phase 2.1, ``modules/tasks/provider_health_probe.py``)
        fires platform-level canary calls against degraded (provider, model)
        pairs. Each probe success should credit every breaker for that
        (provider, model) — across all ecosystems — because the model
        works for everyone, not just the probing call's attribution
        scope.

        ``record_call(ecosystem_id=ADMIN_ECOSYSTEM_ID)`` does NOT do this:
        ``_get_matching_success_circuits`` widens the scope to
        ``ecosystem_id IN (admin_id, NULL)`` only, so per-tenant
        breakers for other ecosystems never see the credit. This is
        correct for normal calls (a tenant's call shouldn't close
        another tenant's breaker) but wrong for the probe (whose entire
        purpose is to validate the upstream provider for everyone).

        Pre-Phase-6.3: the probe had no path to ``record_call`` at all —
        the litellm cost callback (the only global LiteLLM hook) writes
        cost rows but doesn't touch breakers. So the docstring promise
        of "the normal record_call path closes circuits + refreshes
        metrics" was wishful — three openrouter breakers stuck for 20
        hours despite ~240 successful probes confirmed it. This method
        is the missing link.

        On success: increments ``half_open_successes`` on every matching
        breaker (including those scoped to specific ecosystems). Once a
        breaker hits ``half_open_success_threshold`` (default 3), it
        closes via ``_close_circuit_after_success``.

        On failure: best-effort. We don't trip new circuits from probe
        failures (the probe is read-only signal, not a real call), but
        we do reset ``half_open_successes`` on any half-open breakers
        for this pair so a flaky provider doesn't accumulate phantom
        recovery credit between intermittent successes.

        Returns a small summary dict (matched/closed counts + recovered
        provider names) suitable for the probe's structured log.
        """
        from modules.models import ProviderCircuitBreaker

        summary: Dict[str, Any] = {
            "provider": provider,
            "model": model,
            "matched": 0,
            "closed": 0,
            "recovered_providers": [],
        }
        db = self._get_session()
        try:
            if not _check_tables_exist(db):
                return summary

            # Walk ALL breakers for this (provider, model), any ecosystem.
            # Distinct from _get_matching_success_circuits, which intentionally
            # narrows by call ecosystem.
            query = db.query(ProviderCircuitBreaker).filter(
                ProviderCircuitBreaker.provider == provider,
            )
            if model is None:
                query = query.filter(ProviderCircuitBreaker.model.is_(None))
            else:
                query = query.filter(
                    or_(
                        ProviderCircuitBreaker.model == model,
                        ProviderCircuitBreaker.model.is_(None),
                    ),
                )
            circuits = query.all()
            summary["matched"] = len(circuits)

            if not circuits:
                return summary

            now = datetime.now(timezone.utc)
            recovered: set[str] = set()
            closed = 0
            for circuit in circuits:
                if success:
                    circuit.last_success_at = now
                    circuit.consecutive_failures = 0
                    if circuit.state == "half_open":
                        circuit.half_open_successes += 1
                        if (
                            circuit.half_open_successes
                            >= circuit.half_open_success_threshold
                        ):
                            provider_recovered = self._close_circuit_after_success(
                                db=db,
                                circuit=circuit,
                            )
                            closed += 1
                            if provider_recovered:
                                recovered.add(circuit.provider)
                    elif circuit.state == "closed":
                        circuit.last_error_type = None
                        circuit.last_error_message = None
                        circuit.last_retry_after_s = None
                        circuit.trip_reason = None
                else:
                    # Probe failure: do NOT trip a new circuit (probes are
                    # signal, not real calls), but reset half-open progress
                    # so accumulated "almost recovered" credit doesn't
                    # carry across a confirmed-failure tick.
                    if circuit.state == "half_open":
                        circuit.half_open_successes = 0
                    if error_type:
                        circuit.last_error_type = error_type
                    if error_message:
                        circuit.last_error_message = error_message[:500]

            db.commit()
            summary["closed"] = closed
            summary["recovered_providers"] = sorted(recovered)
            self._schedule_provider_recovery_followups(recovered)
        except Exception:
            logger.debug(
                "record_probe_result failed (best-effort) for %s/%s",
                provider,
                model,
                exc_info=True,
            )
            try:
                db.rollback()
            except Exception:
                pass
        finally:
            self._close_session(db)
        return summary

    def record_call(
        self,
        *,
        provider: str,
        model: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        success: bool,
        latency_ms: Optional[float] = None,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        cost_cents: int = 0,
        error_type: Optional[str] = None,  # rate_limited, auth, transient
        error_message: Optional[str] = None,
        retry_after_s: Optional[float] = None,
        was_retry: bool = False,
        auto_retry_succeeded: bool = False,
    ) -> None:
        """
        Record an LLM provider call result (synchronous).

        Best-effort: silently fails if tables don't exist or database unavailable.
        """
        # Phase 2 (model-id normalization): converge the breaker + metric key
        # onto the canonical bare-native model id. Call paths may hand us either
        # the bare id ("deepseek-v4-pro") or the provider-routed id
        # ("deepseek/deepseek-v4-pro"); keying on whichever was passed splits one
        # logical model across two breaker rows — the #780 zombie. The #780 probe
        # can now CLOSE either form, so normalizing this write boundary stops new
        # splits forming, with no migration (existing duplicates drain via the
        # probe). model=None is the provider-level breaker key and is preserved.
        from modules.providers.model_naming import canonical_breaker_model
        model = canonical_breaker_model(model)

        db = self._get_session()
        recovered_providers: set[str] = set()
        try:
            if not _check_tables_exist(db):
                return

            self._record_metrics(
                db=db,
                provider=provider,
                model=model,
                ecosystem_id=ecosystem_id,
                success=success,
                latency_ms=latency_ms,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cost_cents=cost_cents,
                error_type=error_type,
                was_retry=was_retry,
                auto_retry_succeeded=auto_retry_succeeded,
            )

            # Update circuit breaker state
            if success:
                recovered_providers = self._record_circuit_success(
                    db,
                    provider,
                    model,
                    ecosystem_id,
                )
            else:
                self._record_circuit_failure(
                    db=db,
                    provider=provider,
                    model=model,
                    ecosystem_id=ecosystem_id,
                    error_type=error_type,
                    error_message=error_message,
                    retry_after_s=retry_after_s,
                )

            db.commit()
            self._schedule_provider_recovery_followups(recovered_providers)
        except Exception:
            logger.debug("Provider health recording failed (best-effort)", exc_info=True)
            try:
                db.rollback()
            except Exception:
                pass
        finally:
            self._close_session(db)

    def _record_metrics(
        self,
        db: Session,
        provider: str,
        model: Optional[str],
        ecosystem_id: Optional[int],
        success: bool,
        latency_ms: Optional[float],
        prompt_tokens: int,
        completion_tokens: int,
        cost_cents: int,
        error_type: Optional[str],
        was_retry: bool,
        auto_retry_succeeded: bool,
    ) -> None:
        """Record metrics to the current time window."""
        from modules.models import ProviderHealthMetrics

        now = datetime.now(timezone.utc)
        window_minutes = self.thresholds["window_minutes"]

        # Align to window boundary (e.g., 15-minute windows at :00, :15, :30, :45)
        window_start = now.replace(
            minute=(now.minute // window_minutes) * window_minutes,
            second=0,
            microsecond=0,
        )

        # Find or create metrics row for this window
        metrics = db.query(ProviderHealthMetrics).filter(
            ProviderHealthMetrics.provider == provider,
            ProviderHealthMetrics.model == model,
            ProviderHealthMetrics.ecosystem_id == ecosystem_id,
            ProviderHealthMetrics.window_start == window_start,
        ).first()

        if not metrics:
            metrics = ProviderHealthMetrics(
                provider=provider,
                model=model,
                ecosystem_id=ecosystem_id,
                window_start=window_start,
                window_minutes=window_minutes,
                # Initialize counter fields to avoid None += 1 errors
                total_calls=0,
                successful_calls=0,
                failed_calls=0,
                rate_limited_calls=0,
                auth_error_calls=0,
                transient_error_calls=0,
                budget_error_calls=0,
                total_prompt_tokens=0,
                total_completion_tokens=0,
                total_cost_cents=0,
                total_retries=0,
                auto_retry_successes=0,
            )
            db.add(metrics)

        # Update counts
        metrics.total_calls += 1
        if success:
            metrics.successful_calls += 1
        else:
            metrics.failed_calls += 1
            if error_type == "rate_limited":
                metrics.rate_limited_calls += 1
            elif error_type == "auth":
                metrics.auth_error_calls += 1
            elif error_type == "transient":
                metrics.transient_error_calls += 1
            elif error_type == "budget":
                metrics.budget_error_calls += 1

        # Update latency (running average)
        if latency_ms is not None:
            if metrics.avg_latency_ms is None:
                metrics.avg_latency_ms = latency_ms
                metrics.min_latency_ms = latency_ms
                metrics.max_latency_ms = latency_ms
            else:
                # Incremental mean update
                n = metrics.successful_calls + metrics.failed_calls
                metrics.avg_latency_ms = (
                    (metrics.avg_latency_ms * (n - 1) + latency_ms) / n
                )
                metrics.min_latency_ms = min(metrics.min_latency_ms or latency_ms, latency_ms)
                metrics.max_latency_ms = max(metrics.max_latency_ms or latency_ms, latency_ms)

        # Update tokens and cost
        metrics.total_prompt_tokens += prompt_tokens
        metrics.total_completion_tokens += completion_tokens
        metrics.total_cost_cents += cost_cents

        # Update retry metrics
        if was_retry:
            metrics.total_retries += 1
        if auto_retry_succeeded:
            metrics.auto_retry_successes += 1

    def _record_circuit_success(
        self,
        db: Session,
        provider: str,
        model: Optional[str],
        ecosystem_id: Optional[int],
    ) -> set[str]:
        """Record successful call to circuit breaker."""
        circuits = self._get_matching_success_circuits(
            db,
            provider=provider,
            model=model,
            ecosystem_id=ecosystem_id,
        )
        if not circuits:
            return set()  # No circuit = no failures recorded yet

        now = datetime.now(timezone.utc)
        recovered_providers: set[str] = set()
        for circuit in circuits:
            circuit.last_success_at = now
            circuit.consecutive_failures = 0

            if circuit.state == "half_open":
                circuit.half_open_successes += 1
                if circuit.half_open_successes >= circuit.half_open_success_threshold:
                    provider_recovered = self._close_circuit_after_success(
                        db=db,
                        circuit=circuit,
                    )
                    if provider_recovered:
                        recovered_providers.add(circuit.provider)
            elif circuit.state == "closed":
                circuit.last_error_type = None
                circuit.last_error_message = None
                circuit.last_retry_after_s = None
                circuit.trip_reason = None
        return recovered_providers

    def _record_circuit_failure(
        self,
        db: Session,
        provider: str,
        model: Optional[str],
        ecosystem_id: Optional[int],
        error_type: Optional[str],
        error_message: Optional[str],
        retry_after_s: Optional[float],
    ) -> None:
        """Record failed call to circuit breaker."""
        from modules.models import ProviderCircuitBreaker

        # Skip circuit breaker recording for internal throttling errors
        # These are self-imposed rate limits, not actual provider failures
        internal_throttle_patterns = [
            "global concurrent limit reached",
            "concurrent limit reached",
            "timeout waiting for llm slot",
            "max concurrent requests reached",
            "provider concurrent limit reached",
        ]
        if error_message:
            error_lower = error_message.lower()
            if any(pattern in error_lower for pattern in internal_throttle_patterns):
                logger.debug(
                    f"Skipping circuit breaker failure for internal throttle: {provider}/{model}"
                )
                return

        # Skip ecosystem-scoped circuit breaker recording for exempt ecosystems.
        # These ecosystems often use external rate limiting/budget caps, so we avoid
        # pausing the ecosystem on ordinary provider turbulence. Hard provider faults
        # like budget exhaustion/auth failure still need provider-level escalation so
        # the rest of the platform can reason about recovery correctly.
        if _is_ecosystem_circuit_breaker_exempt(db, ecosystem_id):
            if model is not None and error_type in ("budget", "auth"):
                logger.debug(
                    "Skipping ecosystem circuit for exempt ecosystem %s but preserving "
                    "provider escalation for %s/%s (%s)",
                    ecosystem_id,
                    provider,
                    model,
                    error_type,
                )
                self._check_provider_escalation(
                    db=db,
                    provider=provider,
                    error_type=error_type,
                    error_message=error_message,
                    retry_after_s=retry_after_s,
                )
            else:
                logger.debug(
                    f"Skipping circuit breaker failure for exempt ecosystem {ecosystem_id}: "
                    f"{provider}/{model}"
                )
            return

        circuit = db.query(ProviderCircuitBreaker).filter(
            ProviderCircuitBreaker.provider == provider,
            ProviderCircuitBreaker.model == model,
            ProviderCircuitBreaker.ecosystem_id == ecosystem_id,
        ).first()

        now = datetime.now(timezone.utc)

        if not circuit:
            circuit = ProviderCircuitBreaker(
                provider=provider,
                model=model,
                ecosystem_id=ecosystem_id,
                failure_threshold=self.thresholds["circuit_failure_threshold"],
                recovery_timeout_seconds=self.thresholds["circuit_recovery_timeout_s"],
                half_open_success_threshold=self.thresholds["circuit_half_open_success_threshold"],
                # Initialize counter fields to avoid None += 1 errors
                state="closed",
                failure_count=0,
                consecutive_failures=0,
                half_open_successes=0,
                recovery_probe_count=0,
            )
            db.add(circuit)

        circuit.failure_count += 1
        circuit.consecutive_failures += 1
        circuit.last_failure_at = now
        circuit.last_error_type = error_type
        circuit.last_error_message = (error_message or "")[:500]  # Truncate
        circuit.last_retry_after_s = retry_after_s

        if circuit.state == "half_open":
            # Failed during recovery probe, reopen circuit
            circuit.state = "open"
            circuit.opened_at = now
            circuit.half_open_successes = 0
            circuit.recovery_probe_count += 1
            logger.warning(
                f"Circuit breaker REOPENED for {provider}/{model}: "
                f"failed during recovery probe ({error_type})"
            )
            # Record metrics for circuit breaker state change
            record_circuit_breaker_state(
                provider=provider,
                model=model or "*",
                state="open",
                previous_state="half_open",
                trip_reason=f"Failed during recovery probe: {error_type}",
            )
        elif circuit.state == "closed":
            # IMMEDIATE TRIP: budget errors are reliably deterministic — a 402
            # / "insufficient credits" response won't fix itself in the next
            # second, so trip on first failure and use a long cooldown.
            #
            # Auth used to be in this bucket too, but in practice a single
            # auth-typed failure during the post-seed warmup window (Celery
            # worker boot before credential cache warmed, brief network
            # blip, etc.) is enough to trip — and because auth tripping
            # also escalates to the provider-level circuit (see
            # `_check_provider_escalation`), one transient miss takes down
            # every workflow that uses the provider for tens of minutes.
            #
            # Real auth failures (revoked key, billing block) will fail
            # repeatedly. Requiring a small number of consecutive auth
            # failures before tripping costs a few seconds of latency on
            # genuinely bad credentials, but eliminates the false-positive
            # cascade that we were seeing every reset cycle.
            _AUTH_TRIP_MIN_FAILURES = 3
            trip_immediately_for_budget = (error_type == "budget")
            # Budget verification: providers like OpenRouter return HTTP 402
            # "Insufficient credits" when a *specific* call exceeds the
            # remaining balance, not only when the account is empty. A single
            # expensive embedding call against an account with $5 remaining
            # would trip the provider-wide circuit and take every workflow
            # offline for 30 minutes. Before paying that cost, ask the
            # provider what the live balance actually is. If positive balance
            # remains, this is a per-call cost issue (the call exceeded what
            # was left), not provider exhaustion — record the failure but
            # fall back to the consecutive-failure threshold like any other
            # transient class of error. If the verification itself fails
            # (network, no key, unsupported provider) we preserve the old
            # immediate-trip behaviour to stay safe.
            if trip_immediately_for_budget:
                try:
                    from modules.services.provider_credit_service import (
                        check_provider_balance_sync,
                    )
                    bal = check_provider_balance_sync(provider)
                    if bal.known and bal.remaining_usd is not None and bal.remaining_usd > 0:
                        logger.warning(
                            "[CIRCUIT] %s/%s reported a 402/'insufficient credits' "
                            "error but live balance shows $%.2f remaining "
                            "(used $%.2f of $%.2f). Treating as per-call cost "
                            "exceeding remaining balance, not provider exhaustion. "
                            "Not tripping immediately; recording failure against "
                            "the consecutive-failure threshold instead.",
                            provider, model or "*",
                            bal.remaining_usd, bal.usage_usd or 0.0, bal.total_usd or 0.0,
                        )
                        trip_immediately_for_budget = False
                    elif not bal.known:
                        logger.info(
                            "[CIRCUIT] %s/%s budget verification unavailable "
                            "(%s); preserving legacy immediate-trip behaviour.",
                            provider, model or "*", bal.error,
                        )
                except Exception as ver_err:  # noqa: BLE001 — never let the check break the trip path
                    logger.warning(
                        "[CIRCUIT] Budget verification raised %s for %s/%s; "
                        "preserving legacy immediate-trip behaviour.",
                        ver_err, provider, model or "*",
                    )
            trip_immediately_for_auth = (
                error_type == "auth"
                and circuit.consecutive_failures >= _AUTH_TRIP_MIN_FAILURES
            )
            # Auth verification: when the model-level circuit is about to trip
            # because the platform observed N consecutive 401/403 responses,
            # check whether the credential *actually* works against a known
            # cheap auth-probe endpoint (typically ``/v1/models`` or
            # equivalent). The auth-error signal is cheap to fake from
            # downstream noise — e.g. a single misconfigured tool call that
            # gets misclassified, or a downstream service returning 401 for
            # a non-auth reason — and tripping the auth circuit cascades
            # into the provider-wide circuit (see ``_check_provider_escalation``)
            # which takes every workflow on this provider offline.
            # If the live probe says the key works, the failures were
            # transient/misclassified: reset the consecutive counter and
            # skip the trip. If the live probe says auth is broken, leave
            # the immediate-trip in place. If the probe can't run, fall
            # back to the legacy threshold behaviour.
            if trip_immediately_for_auth:
                try:
                    from modules.services.provider_credit_service import (
                        check_provider_balance_sync,
                    )
                    probe = check_provider_balance_sync(provider, ecosystem_id=ecosystem_id)
                    if probe.known and probe.auth_valid is True:
                        logger.warning(
                            "[CIRCUIT] %s/%s saw %d consecutive auth failures, "
                            "but a live auth probe against the provider's known "
                            "endpoint succeeded. Treating as transient / "
                            "misclassified; resetting the consecutive-failure "
                            "counter without tripping.",
                            provider, model or "*", circuit.consecutive_failures,
                        )
                        circuit.consecutive_failures = 0
                        trip_immediately_for_auth = False
                    elif probe.known and probe.auth_valid is False:
                        logger.info(
                            "[CIRCUIT] %s/%s auth probe corroborates the trip "
                            "(provider rejects the key). Proceeding with "
                            "immediate trip.",
                            provider, model or "*",
                        )
                    elif not probe.known:
                        logger.info(
                            "[CIRCUIT] %s/%s auth verification unavailable "
                            "(%s); preserving legacy threshold-based trip.",
                            provider, model or "*", probe.error,
                        )
                except Exception as ver_err:  # noqa: BLE001 — never let verification break the trip path
                    logger.warning(
                        "[CIRCUIT] Auth verification raised %s for %s/%s; "
                        "preserving legacy threshold-based trip.",
                        ver_err, provider, model or "*",
                    )
            should_trip_immediately = trip_immediately_for_budget or trip_immediately_for_auth

            if should_trip_immediately or circuit.consecutive_failures >= circuit.failure_threshold:
                circuit.state = "open"
                circuit.opened_at = now

                if should_trip_immediately:
                    circuit.trip_reason = f"Immediate trip for {error_type}: {(error_message or '')[:100]}"
                    # Use longer recovery timeout for budget errors (30 min vs 5 min)
                    if error_type == "budget":
                        circuit.recovery_timeout_seconds = 1800  # 30 minutes
                else:
                    circuit.trip_reason = f"Consecutive failures: {circuit.consecutive_failures} >= {circuit.failure_threshold}"

                logger.warning(
                    f"Circuit breaker OPENED for {provider}/{model}: "
                    f"{circuit.trip_reason}"
                )
                # Record metrics for circuit breaker state change
                record_circuit_breaker_state(
                    provider=provider,
                    model=model or "*",
                    state="open",
                    previous_state="closed",
                    trip_reason=circuit.trip_reason,
                )

                # PROVIDER ESCALATION: Check if we should trip provider-level circuit
                # If multiple models from the same provider are failing, it's likely a provider-wide issue
                if model is not None:
                    self._check_provider_escalation(
                        db=db,
                        provider=provider,
                        error_type=error_type,
                        error_message=error_message,
                        retry_after_s=retry_after_s,
                    )

    def _check_provider_escalation(
        self,
        db: Session,
        provider: str,
        error_type: Optional[str],
        error_message: Optional[str],
        retry_after_s: Optional[float],
    ) -> None:
        """
        Check if failures should escalate to provider-level circuit breaker.

        Triggers provider-level circuit when:
        1. Multiple models from the same provider have open circuits
        2. Rate limit error with long retry_after (suggests provider-wide quota)
        3. Auth errors (always provider-wide)

        This prevents cascade failures where we try model after model from
        the same provider that's clearly having issues.
        """
        from modules.models import ProviderCircuitBreaker

        # AUTH ESCALATION: only escalate to the provider-level circuit if
        # the auth failure is corroborated — either by multiple model-level
        # circuits being open with auth, or by auth errors persisting on
        # a single model. A single transient auth blip (warmup race,
        # cred-cache miss) used to immediately knock the entire provider
        # offline; that cascade is what shut down workflows for ~85 min
        # after the last reset before the model-level circuit recovered.
        if error_type == "auth":
            now = datetime.now(timezone.utc)
            recent_window = timedelta(minutes=5)

            open_auth_circuits = db.query(ProviderCircuitBreaker).filter(
                ProviderCircuitBreaker.provider == provider,
                ProviderCircuitBreaker.model.isnot(None),
                ProviderCircuitBreaker.state == "open",
                ProviderCircuitBreaker.last_error_type == "auth",
                ProviderCircuitBreaker.opened_at >= now - recent_window,
            ).count()

            if open_auth_circuits >= 2:
                # Same verification as the per-model auth path: ask the
                # provider directly whether the credential is valid before
                # tripping the platform-wide circuit. A genuine bad-credential
                # cascade will fail the probe too; a downstream misclassification
                # (a 401 from a *different* dependency that got routed through
                # the LLM error handler) won't.
                try:
                    from modules.services.provider_credit_service import (
                        check_provider_balance_sync,
                    )
                    probe = check_provider_balance_sync(provider)
                    if probe.known and probe.auth_valid is True:
                        logger.warning(
                            "[CIRCUIT] Provider-wide auth escalation skipped for "
                            "%s: %d model-level auth circuits open in last 5m, "
                            "but live auth probe succeeds. Likely downstream "
                            "misclassification, not a credential failure.",
                            provider, open_auth_circuits,
                        )
                        return
                except Exception as ver_err:  # noqa: BLE001
                    logger.warning(
                        "[CIRCUIT] Auth verification raised %s for %s during "
                        "provider escalation; preserving legacy escalation.",
                        ver_err, provider,
                    )
                self._trip_provider_circuit(
                    db=db,
                    provider=provider,
                    reason=(
                        f"Authentication failure across {open_auth_circuits} "
                        f"models in last 5m: {error_message or 'auth error'}"
                    ),
                    error_type=error_type,
                    error_message=error_message,
                    retry_after_s=retry_after_s,
                )
            else:
                logger.info(
                    "Auth failure on %s/%s recorded; not yet escalating to "
                    "provider-level circuit (only %d open auth circuits in last 5m).",
                    provider,
                    error_message or "?",
                    open_auth_circuits,
                )
            return

        # IMMEDIATE ESCALATION: Budget/credit errors affect all models from this provider
        # This handles provider-level credit exhaustion (e.g., OpenRouter "Insufficient credits")
        # Budget errors require human intervention, so use longer recovery timeout (30 minutes).
        # Same caveat as the per-model trip site: a 402 can mean "this call cost
        # more than the remaining balance" rather than "the account is empty".
        # Verify via the live balance API before declaring provider-wide exhaustion.
        if error_type == "budget":
            try:
                from modules.services.provider_credit_service import (
                    check_provider_balance_sync,
                )
                bal = check_provider_balance_sync(provider)
                if bal.known and bal.remaining_usd is not None and bal.remaining_usd > 0:
                    logger.warning(
                        "[CIRCUIT] Provider-wide budget escalation skipped for %s: "
                        "balance is $%.2f remaining (used $%.2f of $%.2f). "
                        "Treating as model-level per-call cost issue, not "
                        "provider exhaustion.",
                        provider,
                        bal.remaining_usd, bal.usage_usd or 0.0, bal.total_usd or 0.0,
                    )
                    return
            except Exception as ver_err:  # noqa: BLE001 — never let verification break escalation
                logger.warning(
                    "[CIRCUIT] Budget verification raised %s for %s during "
                    "provider escalation; preserving legacy escalation behaviour.",
                    ver_err, provider,
                )
            self._trip_provider_circuit(
                db=db,
                provider=provider,
                reason=f"Provider credits exhausted: {error_message or 'insufficient credits'}",
                error_type=error_type,
                error_message=error_message,
                retry_after_s=1800,  # 30 minutes - budget errors require manual intervention
            )
            return

        # IMMEDIATE ESCALATION: Long retry_after suggests provider-wide quota exhaustion
        if error_type == "rate_limited" and retry_after_s and retry_after_s >= 60:
            self._trip_provider_circuit(
                db=db,
                provider=provider,
                reason=f"Provider rate limit with long cooldown ({retry_after_s:.0f}s)",
                error_type=error_type,
                error_message=error_message,
                retry_after_s=retry_after_s,
            )
            return

        # PATTERN DETECTION: Check if multiple models have tripped recently
        now = datetime.now(timezone.utc)
        escalation_window = timedelta(minutes=5)  # Look back 5 minutes

        # Count model-level circuits that are open for this provider
        open_model_circuits = db.query(ProviderCircuitBreaker).filter(
            ProviderCircuitBreaker.provider == provider,
            ProviderCircuitBreaker.model.isnot(None),  # Only model-specific circuits
            ProviderCircuitBreaker.state == "open",
            ProviderCircuitBreaker.opened_at >= now - escalation_window,
        ).count()

        # If 2+ models from this provider failed within the window, escalate
        if open_model_circuits >= 2:
            self._trip_provider_circuit(
                db=db,
                provider=provider,
                reason=f"Multiple models failing ({open_model_circuits} circuits open in last 5m)",
                error_type=error_type,
                error_message=error_message,
                retry_after_s=retry_after_s,
            )

    def _trip_provider_circuit(
        self,
        db: Session,
        provider: str,
        reason: str,
        error_type: Optional[str],
        error_message: Optional[str],
        retry_after_s: Optional[float],
    ) -> None:
        """
        Trip a provider-level circuit breaker (model=None, ecosystem_id=None).

        This blocks ALL models from this provider until recovery is attempted.
        """
        from modules.models import ProviderCircuitBreaker

        # Check if provider circuit already exists
        circuit = db.query(ProviderCircuitBreaker).filter(
            ProviderCircuitBreaker.provider == provider,
            ProviderCircuitBreaker.model.is_(None),
            ProviderCircuitBreaker.ecosystem_id.is_(None),
        ).first()

        now = datetime.now(timezone.utc)

        if circuit:
            if circuit.state == "open":
                # Already open, just update the reason/error
                circuit.last_failure_at = now
                circuit.trip_reason = reason
                circuit.last_error_type = error_type
                circuit.last_error_message = (error_message or "")[:500]
                circuit.last_retry_after_s = retry_after_s
                if error_type == "budget":
                    circuit.recovery_timeout_seconds = 1800
                _create_or_update_provider_notice(
                    db=db,
                    provider=provider,
                    reason=reason,
                    error_type=error_type,
                    error_message=error_message,
                    retry_after_s=retry_after_s,
                )
                return

            # Trip the existing circuit
            circuit.state = "open"
            circuit.opened_at = now
            circuit.trip_reason = reason
            circuit.last_failure_at = now
            circuit.last_error_type = error_type
            circuit.last_error_message = (error_message or "")[:500]
            circuit.last_retry_after_s = retry_after_s
            circuit.consecutive_failures += 1
            circuit.failure_count += 1
        else:
            # Create new provider-level circuit
            # Use shorter recovery timeout for provider-level (we want to try recovery sooner)
            circuit = ProviderCircuitBreaker(
                provider=provider,
                model=None,  # Provider-level
                ecosystem_id=None,  # Global
                state="open",
                opened_at=now,
                trip_reason=reason,
                failure_threshold=self.thresholds["circuit_failure_threshold"],
                # Use retry_after if available, otherwise 2 minutes for provider circuits
                recovery_timeout_seconds=int(retry_after_s) if retry_after_s else 120,
                half_open_success_threshold=2,  # Need fewer probes for provider-level
                last_failure_at=now,
                last_error_type=error_type,
                last_error_message=(error_message or "")[:500],
                last_retry_after_s=retry_after_s,
                consecutive_failures=1,
                failure_count=1,
            )
            db.add(circuit)

        logger.warning(
            f"PROVIDER-LEVEL circuit breaker OPENED for {provider}: {reason}"
        )
        # Record metrics for provider-level circuit breaker
        record_circuit_breaker_state(
            provider=provider,
            model="*",  # Provider-level
            state="open",
            previous_state="closed",
            trip_reason=reason,
        )

        # Create sitewide notice to alert users
        _create_or_update_provider_notice(
            db=db,
            provider=provider,
            reason=reason,
            error_type=error_type,
            error_message=error_message,
            retry_after_s=retry_after_s,
        )

        # Trigger auto-fallback for affected ecosystems
        self._trigger_auto_fallback_for_provider(
            db=db,
            provider=provider,
            reason=reason,
        )

    def recheck_budget_circuits(
        self,
        db: Session,
        provider: str,
    ) -> Dict[str, Any]:
        """
        Backwards-compatible alias for the budget-only flavour of
        ``recheck_circuits_against_probe``. Kept so external callers don't
        churn while the broader pattern lands.
        """
        return self.recheck_circuits_against_probe(
            db, provider, error_types=("budget",),
        )

    def recheck_auth_circuits(
        self,
        db: Session,
        provider: str,
    ) -> Dict[str, Any]:
        """Same shape as ``recheck_budget_circuits``, but for ``auth`` trips."""
        return self.recheck_circuits_against_probe(
            db, provider, error_types=("auth",),
        )

    def recheck_circuits_against_probe(
        self,
        db: Session,
        provider: str,
        error_types: Tuple[str, ...] = ("budget", "auth"),
    ) -> Dict[str, Any]:
        """
        Re-verify open/half-open circuits against the provider's external
        credential probe and close any tripped by false positives.

        The trip path tries to verify before tripping, but circuits that
        were tripped *before* this fix landed — or tripped because the
        probe was momentarily unreachable — stay open and prevent useful
        work. This is the recovery half: run one probe, inspect the
        circuits that claim the provider is broken, and reverse any whose
        rationale the probe disproves.

          * ``budget`` trips claim "no money" → disproved by ``has_capacity``
            (positive USD balance or positive non-USD quota remaining).
          * ``auth`` trips claim "credentials rejected" → disproved by
            ``auth_valid is True``.

        Idempotent. Returns a structured summary the caller (the every-2min
        recovery beat task, the admin MCP tool, the integrity check) can
        log or surface to operators.
        """
        from modules.models import ProviderCircuitBreaker
        from modules.services.provider_credit_service import (
            check_provider_balance_sync,
            invalidate_sync_credit_cache,
        )

        invalidate_sync_credit_cache(provider)
        probe = check_provider_balance_sync(provider)

        if not probe.known:
            return {
                "provider": provider,
                "probe_known": False,
                "reset_circuits": [],
                "action": "no-op",
                "reason": (
                    f"live probe couldn't determine state ({probe.error}); "
                    "leaving circuits alone"
                ),
            }

        candidates = (
            db.query(ProviderCircuitBreaker)
            .filter(ProviderCircuitBreaker.provider == provider)
            .filter(ProviderCircuitBreaker.state.in_(["open", "half_open"]))
            .filter(ProviderCircuitBreaker.last_error_type.in_(list(error_types)))
            .all()
        )

        reset = []
        now = datetime.now(timezone.utc)
        for c in candidates:
            # Decide whether the probe disproves THIS circuit's trip rationale.
            disproven = False
            reason_text = ""
            if c.last_error_type == "budget" and probe.has_capacity:
                disproven = True
                if probe.remaining_usd is not None:
                    reason_text = (
                        f"live balance ${probe.remaining_usd:.2f} remaining "
                        f"(used ${probe.usage_usd or 0:.2f} of ${probe.total_usd or 0:.2f})"
                    )
                elif probe.quota_remaining is not None:
                    reason_text = (
                        f"live quota {probe.quota_remaining} {probe.quota_unit or 'units'} "
                        f"remaining of {probe.quota_limit or '?'}"
                    )
                else:
                    reason_text = "live probe reports positive capacity"
            elif c.last_error_type == "auth" and probe.auth_valid is True:
                disproven = True
                reason_text = "live auth probe succeeded — credential is valid"

            if not disproven:
                continue

            previous_state = c.state
            c.state = "closed"
            c.opened_at = None
            c.consecutive_failures = 0
            c.half_open_successes = 0
            c.recovery_probe_count = 0
            c.last_success_at = now
            c.trip_reason = f"Auto-closed by external probe: {reason_text}"
            record_circuit_breaker_state(
                provider=provider,
                model=c.model or "*",
                state="closed",
                previous_state=previous_state,
                trip_reason=c.trip_reason,
            )
            reset.append({
                "id": c.id,
                "provider": c.provider,
                "model": c.model,
                "ecosystem_id": c.ecosystem_id,
                "error_type": c.last_error_type,
                "previous_state": previous_state,
            })

        if reset:
            db.commit()
            logger.warning(
                "[CIRCUIT] Auto-recovered %d circuit(s) for %s after external "
                "probe disproved their trip (auth_valid=%s, has_capacity=%s). "
                "Reset: %s",
                len(reset), provider,
                probe.auth_valid,
                probe.has_capacity,
                ", ".join(f"{r['model'] or '*'}/eco={r['ecosystem_id']}" for r in reset),
            )

        return {
            "provider": provider,
            "probe_known": True,
            "remaining_usd": probe.remaining_usd,
            "total_usd": probe.total_usd,
            "usage_usd": probe.usage_usd,
            "quota_remaining": probe.quota_remaining,
            "quota_limit": probe.quota_limit,
            "quota_unit": probe.quota_unit,
            "auth_valid": probe.auth_valid,
            "reset_circuits": reset,
            "action": "reset" if reset else "no-op",
            "reason": (
                f"closed {len(reset)} circuit(s) for {provider} after external "
                f"probe disproved their trip rationale"
                if reset
                else "no open/half-open circuits matched the probe-disproved criteria"
            ),
        }

    def _trigger_auto_fallback_for_provider(
        self,
        db: Session,
        provider: str,
        reason: str,
    ) -> None:
        """
        Trigger automatic provider fallback for ecosystems using the failed provider.

        When a provider-level circuit opens, this finds all ecosystems that have
        agents using that provider and attempts to switch them to a healthy fallback.
        """
        try:
            from modules.models import Agent, Ecosystem
            from modules.services.ecosystem_provider_fallback import (
                EcosystemProviderFallbackService,
            )
            import asyncio

            # Find all active ecosystems with agents using the failed provider
            affected_ecosystems = (
                db.query(Ecosystem.id)
                .join(Agent, Agent.ecosystem_id == Ecosystem.id)
                .filter(
                    Agent.provider == provider,
                    Agent.enabled == True,
                    Ecosystem.is_active == True,
                )
                .distinct()
                .all()
            )

            if not affected_ecosystems:
                logger.info(
                    f"[AUTO_FALLBACK] No active ecosystems using provider {provider}"
                )
                return

            logger.info(
                f"[AUTO_FALLBACK] Found {len(affected_ecosystems)} ecosystems using "
                f"failing provider {provider}, attempting auto-fallback"
            )

            # Track results for logging
            success_count = 0
            failure_count = 0

            for (ecosystem_id,) in affected_ecosystems:
                try:
                    fallback_service = EcosystemProviderFallbackService(db, ecosystem_id)

                    # Run async fallback in sync context
                    # Use run_coroutine_threadsafe if we have an event loop, otherwise create one
                    try:
                        loop = asyncio.get_running_loop()
                        # Create a task and schedule it
                        future = asyncio.ensure_future(
                            fallback_service.auto_fallback_ecosystem(
                                ecosystem_id=ecosystem_id,
                                failed_provider=provider,
                                reason=f"Circuit breaker triggered: {reason}",
                            )
                        )
                        # We can't await here since this might be called from sync context
                        # Schedule the task to run soon
                        logger.info(
                            f"[AUTO_FALLBACK] Scheduled fallback for ecosystem {ecosystem_id}"
                        )
                        success_count += 1
                    except RuntimeError:
                        # No event loop running, need to run synchronously
                        # This is a best-effort fallback - may not work in all contexts
                        logger.debug(
                            f"[AUTO_FALLBACK] No event loop, skipping async fallback for "
                            f"ecosystem {ecosystem_id}"
                        )
                        # Queue a Celery task instead for background processing
                        try:
                            from modules.celery_app import celery_app

                            celery_app.send_task(
                                "modules.tasks.provider_fallback_tasks.trigger_ecosystem_fallback",
                                args=[ecosystem_id, provider, reason],
                                queue="high_priority",
                            )
                            logger.info(
                                f"[AUTO_FALLBACK] Queued Celery task for ecosystem {ecosystem_id}"
                            )
                            success_count += 1
                        except Exception as celery_err:
                            logger.warning(
                                f"[AUTO_FALLBACK] Failed to queue fallback task: {celery_err}"
                            )
                            failure_count += 1

                except Exception as eco_err:
                    logger.warning(
                        f"[AUTO_FALLBACK] Failed to process ecosystem {ecosystem_id}: {eco_err}"
                    )
                    failure_count += 1

            logger.info(
                f"[AUTO_FALLBACK] Completed for provider {provider}: "
                f"{success_count} scheduled, {failure_count} failed"
            )

        except Exception as e:
            # Best-effort: don't fail circuit trip if fallback trigger fails
            logger.warning(f"[AUTO_FALLBACK] Failed to trigger auto-fallback: {e}")

    # =========================================================================
    # HEALTH SCORING
    # =========================================================================

    def get_health_score(
        self,
        provider: str,
        model: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        window_minutes: Optional[int] = None,
    ) -> HealthScore:
        """
        Calculate health score for a provider.

        Returns a HealthScore with score from 0.0 (unhealthy) to 1.0 (healthy).
        """
        db = self._get_session()
        try:
            if not _check_tables_exist(db):
                # No tables = assume healthy (no data)
                return HealthScore(
                    provider=provider,
                    model=model,
                    score=1.0,
                    success_rate=1.0,
                    error_rate=0.0,
                    avg_latency_ms=None,
                    circuit_state=CircuitState.CLOSED,
                    is_healthy=True,
                    total_calls_in_window=0,
                    details={"reason": "no_data"},
                )

            window = window_minutes or self.thresholds["window_minutes"]
            cutoff = datetime.now(timezone.utc) - timedelta(minutes=window)

            return self._calculate_health_score(
                db=db,
                provider=provider,
                model=model,
                ecosystem_id=ecosystem_id,
                cutoff=cutoff,
            )
        finally:
            self._close_session(db)

    def _calculate_health_score(
        self,
        db: Session,
        provider: str,
        model: Optional[str],
        ecosystem_id: Optional[int],
        cutoff: datetime,
    ) -> HealthScore:
        """Calculate health score from metrics and circuit state."""
        from modules.models import ProviderHealthMetrics, ProviderCircuitBreaker

        # Get aggregated metrics for the window
        query = db.query(
            func.sum(ProviderHealthMetrics.total_calls).label("total_calls"),
            func.sum(ProviderHealthMetrics.successful_calls).label("successful_calls"),
            func.sum(ProviderHealthMetrics.failed_calls).label("failed_calls"),
            func.avg(ProviderHealthMetrics.avg_latency_ms).label("avg_latency_ms"),
        ).filter(
            ProviderHealthMetrics.provider == provider,
            ProviderHealthMetrics.window_start >= cutoff,
        )

        if model is not None:
            query = query.filter(ProviderHealthMetrics.model == model)
        if ecosystem_id is not None:
            query = query.filter(ProviderHealthMetrics.ecosystem_id == ecosystem_id)

        result = query.first()

        total_calls = int(result.total_calls or 0)
        successful_calls = int(result.successful_calls or 0)
        failed_calls = int(result.failed_calls or 0)
        avg_latency_ms = float(result.avg_latency_ms) if result.avg_latency_ms else None

        # Calculate success/error rates
        if total_calls == 0:
            success_rate = 1.0
            error_rate = 0.0
        else:
            success_rate = successful_calls / total_calls
            error_rate = failed_calls / total_calls

        # Get circuit state
        circuit = db.query(ProviderCircuitBreaker).filter(
            ProviderCircuitBreaker.provider == provider,
            ProviderCircuitBreaker.model == model,
            ProviderCircuitBreaker.ecosystem_id == ecosystem_id,
        ).first()

        if circuit:
            circuit_state = CircuitState(circuit.state)
        else:
            circuit_state = CircuitState.CLOSED

        # Calculate weighted score
        score = self._calculate_weighted_score(
            success_rate=success_rate,
            avg_latency_ms=avg_latency_ms,
            circuit_state=circuit_state,
        )

        # Determine if healthy
        is_healthy = (
            score >= self.thresholds["health_score_healthy"] and
            circuit_state == CircuitState.CLOSED
        )

        return HealthScore(
            provider=provider,
            model=model,
            score=score,
            success_rate=success_rate,
            error_rate=error_rate,
            avg_latency_ms=avg_latency_ms,
            circuit_state=circuit_state,
            is_healthy=is_healthy,
            total_calls_in_window=total_calls,
            details={
                "successful_calls": successful_calls,
                "failed_calls": failed_calls,
                "last_error_type": circuit.last_error_type if circuit else None,
            },
        )

    def _calculate_weighted_score(
        self,
        success_rate: float,
        avg_latency_ms: Optional[float],
        circuit_state: CircuitState,
    ) -> float:
        """Calculate weighted health score."""
        # If circuit is open, score is 0
        if circuit_state == CircuitState.OPEN:
            return 0.0

        # If circuit is half-open, penalize score
        circuit_penalty = 0.5 if circuit_state == CircuitState.HALF_OPEN else 0.0

        # Success rate component (0.9 weight)
        success_weight = self.thresholds["success_weight"]
        success_component = success_rate * success_weight

        # Latency component (0.1 weight) - normalize to 0-1 range
        # Assume <500ms is excellent, >5000ms is poor
        latency_weight = self.thresholds["latency_weight"]
        if avg_latency_ms is None:
            latency_component = latency_weight  # No data = assume good
        else:
            latency_score = max(0, 1 - (avg_latency_ms - 500) / 4500)
            latency_score = min(1, max(0, latency_score))
            latency_component = latency_score * latency_weight

        score = success_component + latency_component - circuit_penalty
        return max(0.0, min(1.0, score))

    # =========================================================================
    # CIRCUIT BREAKER QUERIES
    # =========================================================================

    def get_circuit_state(
        self,
        provider: str,
        model: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> CircuitInfo:
        """Get current circuit breaker state for a provider."""
        db = self._get_session()
        try:
            if not _check_tables_exist(db):
                return CircuitInfo(
                    provider=provider,
                    model=model,
                    ecosystem_id=ecosystem_id,
                    state=CircuitState.CLOSED,
                    failure_count=0,
                    consecutive_failures=0,
                    last_failure_at=None,
                    opened_at=None,
                    recovery_timeout_seconds=self.thresholds["circuit_recovery_timeout_s"],
                    can_attempt_recovery=False,
                    last_error_type=None,
                    last_error_message=None,
                )

            # Exempt ecosystems always see circuits as CLOSED
            if _is_ecosystem_circuit_breaker_exempt(db, ecosystem_id):
                return CircuitInfo(
                    provider=provider,
                    model=model,
                    ecosystem_id=ecosystem_id,
                    state=CircuitState.CLOSED,
                    failure_count=0,
                    consecutive_failures=0,
                    last_failure_at=None,
                    opened_at=None,
                    recovery_timeout_seconds=self.thresholds["circuit_recovery_timeout_s"],
                    can_attempt_recovery=False,
                    last_error_type=None,
                    last_error_message="ecosystem_exempt",
                )

            from modules.models import ProviderCircuitBreaker

            circuit = db.query(ProviderCircuitBreaker).filter(
                ProviderCircuitBreaker.provider == provider,
                ProviderCircuitBreaker.model == model,
                ProviderCircuitBreaker.ecosystem_id == ecosystem_id,
            ).first()

            if not circuit:
                return CircuitInfo(
                    provider=provider,
                    model=model,
                    ecosystem_id=ecosystem_id,
                    state=CircuitState.CLOSED,
                    failure_count=0,
                    consecutive_failures=0,
                    last_failure_at=None,
                    opened_at=None,
                    recovery_timeout_seconds=self.thresholds["circuit_recovery_timeout_s"],
                    can_attempt_recovery=False,
                    last_error_type=None,
                    last_error_message=None,
                )

            can_recover = circuit.should_attempt_recovery()

            return CircuitInfo(
                provider=provider,
                model=model,
                ecosystem_id=ecosystem_id,
                state=CircuitState(circuit.state),
                failure_count=circuit.failure_count,
                consecutive_failures=circuit.consecutive_failures,
                last_failure_at=circuit.last_failure_at,
                opened_at=circuit.opened_at,
                recovery_timeout_seconds=circuit.recovery_timeout_seconds,
                can_attempt_recovery=can_recover,
                last_error_type=circuit.last_error_type,
                last_error_message=circuit.last_error_message,
            )
        finally:
            self._close_session(db)

    def is_healthy(
        self,
        provider: str,
        model: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> bool:
        """Quick check if provider is healthy enough to use."""
        provider_circuit = self.get_circuit_state(provider, None, None)
        if provider_circuit.state not in (CircuitState.CLOSED, CircuitState.HALF_OPEN):
            return False
        circuit = self.get_circuit_state(provider, model, ecosystem_id)
        return circuit.state in (CircuitState.CLOSED, CircuitState.HALF_OPEN)

    def is_rate_limited(
        self,
        provider: str,
        model: Optional[str] = None,
    ) -> Tuple[bool, Optional[float]]:
        """
        Check if provider is currently rate limited.

        Returns (is_limited, retry_after_seconds).
        """
        db = self._get_session()
        try:
            if not _check_tables_exist(db):
                return (False, None)

            from modules.models import ProviderCircuitBreaker

            circuit = db.query(ProviderCircuitBreaker).filter(
                ProviderCircuitBreaker.provider == provider,
                ProviderCircuitBreaker.model == model,
                ProviderCircuitBreaker.state != "closed",
                ProviderCircuitBreaker.last_error_type == "rate_limited",
            ).first()

            if not circuit or not circuit.last_failure_at:
                return (False, None)

            # Check if we're within the retry_after window
            if circuit.last_retry_after_s:
                elapsed = (datetime.now(timezone.utc) - circuit.last_failure_at).total_seconds()
                remaining = circuit.last_retry_after_s - elapsed
                if remaining > 0:
                    return (True, remaining)

            return (False, None)
        finally:
            self._close_session(db)

    # =========================================================================
    # CIRCUIT BREAKER MANAGEMENT
    # =========================================================================

    def trip_circuit(
        self,
        provider: str,
        model: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        reason: str = "Manual trip",
    ) -> bool:
        """
        Manually trip a circuit breaker open.

        Returns True if circuit was tripped, False if already open.
        """
        db = self._get_session()
        try:
            if not _check_tables_exist(db):
                return False

            from modules.models import ProviderCircuitBreaker

            circuit = db.query(ProviderCircuitBreaker).filter(
                ProviderCircuitBreaker.provider == provider,
                ProviderCircuitBreaker.model == model,
                ProviderCircuitBreaker.ecosystem_id == ecosystem_id,
            ).first()

            now = datetime.now(timezone.utc)

            if not circuit:
                circuit = ProviderCircuitBreaker(
                    provider=provider,
                    model=model,
                    ecosystem_id=ecosystem_id,
                    state="open",
                    opened_at=now,
                    trip_reason=reason,
                    failure_threshold=self.thresholds["circuit_failure_threshold"],
                    recovery_timeout_seconds=self.thresholds["circuit_recovery_timeout_s"],
                )
                db.add(circuit)
                db.commit()
                logger.warning(f"Circuit breaker MANUALLY OPENED for {provider}/{model}: {reason}")
                return True

            if circuit.state == "open":
                return False

            circuit.state = "open"
            circuit.opened_at = now
            circuit.trip_reason = reason
            db.commit()
            logger.warning(f"Circuit breaker MANUALLY OPENED for {provider}/{model}: {reason}")
            return True
        except Exception:
            logger.error("Failed to trip circuit breaker", exc_info=True)
            try:
                db.rollback()
            except Exception:
                pass
            return False
        finally:
            self._close_session(db)

    def attempt_recovery(
        self,
        provider: str,
        model: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> bool:
        """
        Attempt to move circuit from OPEN to HALF_OPEN for recovery probing.

        Returns True if circuit is now HALF_OPEN or CLOSED.
        """
        db = self._get_session()
        try:
            if not _check_tables_exist(db):
                return True  # No tables = healthy

            from modules.models import ProviderCircuitBreaker

            circuit = db.query(ProviderCircuitBreaker).filter(
                ProviderCircuitBreaker.provider == provider,
                ProviderCircuitBreaker.model == model,
                ProviderCircuitBreaker.ecosystem_id == ecosystem_id,
            ).first()

            if not circuit:
                return True  # No circuit = healthy

            if circuit.state == "closed":
                return True

            if circuit.state == "half_open":
                return True

            # Check if enough time has passed
            if not circuit.should_attempt_recovery():
                return False

            circuit.state = "half_open"
            circuit.recovery_probe_at = datetime.now(timezone.utc)
            circuit.half_open_successes = 0
            db.commit()
            logger.info(f"Circuit breaker HALF_OPEN for {provider}/{model}: attempting recovery")
            # Record metrics for recovery attempt
            record_circuit_breaker_state(
                provider=provider,
                model=model or "*",
                state="half_open",
                previous_state="open",
            )
            return True
        except Exception:
            logger.error("Failed to attempt recovery", exc_info=True)
            try:
                db.rollback()
            except Exception:
                pass
            return False
        finally:
            self._close_session(db)

    def reset_circuit(
        self,
        provider: str,
        model: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> bool:
        """
        Manually reset a circuit breaker to CLOSED state.

        Returns True if reset was successful.
        """
        db = self._get_session()
        try:
            if not _check_tables_exist(db):
                return True

            from modules.models import ProviderCircuitBreaker

            circuit = db.query(ProviderCircuitBreaker).filter(
                ProviderCircuitBreaker.provider == provider,
                ProviderCircuitBreaker.model == model,
                ProviderCircuitBreaker.ecosystem_id == ecosystem_id,
            ).first()

            if not circuit:
                return True  # No circuit = already healthy

            circuit.state = "closed"
            circuit.failure_count = 0
            circuit.consecutive_failures = 0
            circuit.half_open_successes = 0
            circuit.opened_at = None
            circuit.recovery_probe_at = None
            circuit.trip_reason = None
            circuit.last_error_type = None
            circuit.last_error_message = None
            circuit.last_retry_after_s = None

            # Deactivate any sitewide notice for this provider
            _deactivate_provider_notice(db, provider)

            db.commit()
            logger.info(f"Circuit breaker MANUALLY RESET to CLOSED for {provider}/{model}")
            # Record metrics for manual reset
            record_circuit_breaker_state(
                provider=provider,
                model=model or "*",
                state="closed",
                previous_state="open",  # Assume previous state was open (manual reset)
            )
            if model is None and ecosystem_id is None:
                self._schedule_provider_recovery_followups({provider})
            return True
        except Exception:
            logger.error("Failed to reset circuit breaker", exc_info=True)
            try:
                db.rollback()
            except Exception:
                pass
            return False
        finally:
            self._close_session(db)

    # =========================================================================
    # BULK QUERIES FOR MONITORING
    # =========================================================================

    def get_all_health_scores(
        self,
        window_minutes: Optional[int] = None,
    ) -> List[HealthScore]:
        """Get health scores for all providers with recent activity."""
        db = self._get_session()
        try:
            if not _check_tables_exist(db):
                return []

            from modules.models import ProviderHealthMetrics

            window = window_minutes or self.thresholds["window_minutes"]
            cutoff = datetime.now(timezone.utc) - timedelta(minutes=window)

            # Get distinct providers with activity
            providers = db.query(
                ProviderHealthMetrics.provider,
                ProviderHealthMetrics.model,
                ProviderHealthMetrics.ecosystem_id,
            ).filter(
                ProviderHealthMetrics.window_start >= cutoff,
            ).distinct().all()

            scores = []
            for provider, model, ecosystem_id in providers:
                score = self._calculate_health_score(
                    db=db,
                    provider=provider,
                    model=model,
                    ecosystem_id=ecosystem_id,
                    cutoff=cutoff,
                )
                scores.append(score)

            return scores
        finally:
            self._close_session(db)

    def get_open_circuits(self) -> List[CircuitInfo]:
        """Get all circuit breakers that are currently OPEN or HALF_OPEN."""
        db = self._get_session()
        try:
            if not _check_tables_exist(db):
                return []

            from modules.models import ProviderCircuitBreaker

            circuits = db.query(ProviderCircuitBreaker).filter(
                ProviderCircuitBreaker.state.in_(["open", "half_open"]),
            ).all()

            results = []
            for circuit in circuits:
                results.append(CircuitInfo(
                    provider=circuit.provider,
                    model=circuit.model,
                    ecosystem_id=circuit.ecosystem_id,
                    state=CircuitState(circuit.state),
                    failure_count=circuit.failure_count,
                    consecutive_failures=circuit.consecutive_failures,
                    last_failure_at=circuit.last_failure_at,
                    opened_at=circuit.opened_at,
                    recovery_timeout_seconds=circuit.recovery_timeout_seconds,
                    can_attempt_recovery=circuit.should_attempt_recovery(),
                    last_error_type=circuit.last_error_type,
                    last_error_message=circuit.last_error_message,
                ))

            return results
        finally:
            self._close_session(db)

    def get_provider_incidents(
        self,
        hours: int = 24,
    ) -> List[Dict[str, Any]]:
        """Get recent provider incidents (circuit trips, rate limits, etc.)."""
        db = self._get_session()
        try:
            if not _check_tables_exist(db):
                return []

            from modules.models import ProviderCircuitBreaker

            cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

            circuits = db.query(ProviderCircuitBreaker).filter(
                ProviderCircuitBreaker.last_failure_at >= cutoff,
            ).order_by(ProviderCircuitBreaker.last_failure_at.desc()).all()

            incidents = []
            for circuit in circuits:
                incidents.append({
                    "provider": circuit.provider,
                    "model": circuit.model,
                    "ecosystem_id": circuit.ecosystem_id,
                    "state": circuit.state,
                    "failure_count": circuit.failure_count,
                    "last_failure_at": circuit.last_failure_at.isoformat() if circuit.last_failure_at else None,
                    "opened_at": circuit.opened_at.isoformat() if circuit.opened_at else None,
                    "last_error_type": circuit.last_error_type,
                    "last_error_message": circuit.last_error_message,
                    "trip_reason": circuit.trip_reason,
                })

            return incidents
        finally:
            self._close_session(db)


# =============================================================================
# CONVENIENCE FUNCTIONS (for direct use without instantiating service)
# =============================================================================

def record_provider_call(
    *,
    provider: str,
    model: Optional[str] = None,
    ecosystem_id: Optional[int] = None,
    success: bool,
    latency_ms: Optional[float] = None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    cost_cents: int = 0,
    error_type: Optional[str] = None,
    error_message: Optional[str] = None,
    retry_after_s: Optional[float] = None,
    was_retry: bool = False,
    auto_retry_succeeded: bool = False,
) -> None:
    """
    Record an LLM provider call result.

    Convenience function that creates a service instance.
    Best-effort: silently fails if tables don't exist.
    """
    service = ProviderHealthService()
    service.record_call(
        provider=provider,
        model=model,
        ecosystem_id=ecosystem_id,
        success=success,
        latency_ms=latency_ms,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cost_cents=cost_cents,
        error_type=error_type,
        error_message=error_message,
        retry_after_s=retry_after_s,
        was_retry=was_retry,
        auto_retry_succeeded=auto_retry_succeeded,
    )


def is_provider_healthy(
    provider: str,
    model: Optional[str] = None,
    ecosystem_id: Optional[int] = None,
) -> bool:
    """
    Quick check if provider is healthy enough to use.

    Convenience function that creates a service instance.

    Donated-key awareness: when the primary circuit is open/half-open but a
    donated pool key is serving this provider via failover, the provider IS
    serviceable — so every gating caller (the factory fail-fast guard, the
    graph_executor turn guard, the task dispatcher, and the ontology/summary
    background tasks) treats it as healthy and the donated key actually gets used.
    This is the single root for the whole execution surface; the degradation
    summary's provider path reads circuits directly and is handled separately.

    Short-circuits on a healthy primary (no extra cost on the hot path), and the
    pool check is cached + fail-CLOSED: if BOTH primary and pool are down this
    stays False, so a pool bug can never mask a genuinely-dead provider.
    """
    service = ProviderHealthService()
    if service.is_healthy(provider, model, ecosystem_id):
        return True
    try:
        from modules.services.provider_key_pool_service import (
            provider_served_by_donated_pool,
        )

        return provider_served_by_donated_pool(provider, ecosystem_id)
    except Exception:
        return False


def is_ecosystem_circuit_breaker_exempt(ecosystem_id: int) -> bool:
    """
    Check if an ecosystem is exempt from circuit breaker logic.

    Exempt ecosystems:
    - Failures are logged but don't trip circuits
    - Provider checks always return healthy
    - Configured via ecosystem settings: circuit_breaker_exempt: true

    Convenience function that creates a database session.
    """
    db = SessionLocal()
    try:
        return _is_ecosystem_circuit_breaker_exempt(db, ecosystem_id)
    finally:
        db.close()
