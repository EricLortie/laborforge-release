"""
Provider Health Tasks

Celery tasks for automated provider health monitoring and circuit breaker recovery.

Key Features:
- Automatic circuit breaker recovery attempts (OPEN -> HALF_OPEN)
- Provider health monitoring and alerting
- Fallback rollback when providers recover

The circuit breaker pattern prevents cascading failures when LLM providers
are unavailable. This module ensures circuits don't stay OPEN forever by
automatically attempting recovery when the configured timeout expires.

Recovery Flow:
1. Circuit trips OPEN due to consecutive failures
2. After recovery_timeout_seconds (default 300s), circuit becomes eligible
3. This task attempts recovery by moving to HALF_OPEN state
4. Next successful call moves circuit to CLOSED
5. If call fails during HALF_OPEN, circuit returns to OPEN

Scheduled via Celery Beat every 1 minute for responsive recovery.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, List, Optional

from celery import shared_task

from modules.celery_app import celery_llm_priority_context

logger = logging.getLogger(__name__)


def _donated_key_bypasses_cooldown(provider: Optional[str], ecosystem_id: Optional[int]) -> bool:
    """A healthy donated pool key makes the provider immediately serviceable, so
    the ``open -> half_open`` recovery back-off — which exists to avoid hammering
    a genuinely dead provider — should be skipped: recover now instead of waiting
    out a timeout for a failure the donated key already resolves.

    Scoped: the pool is per-ecosystem (platform = admin ecosystem), so a tenant
    circuit only bypasses when THAT tenant has a donated key; the platform / admin
    circuits bypass on the platform pool. Fail-closed: any error keeps the normal
    timeout, so a pool bug can never weaken circuit protection.
    """
    if not provider or "openrouter" not in provider:
        return False
    try:
        from modules.constants import ADMIN_ECOSYSTEM_ID
        from modules.services.provider_key_pool_service import has_pool_failover

        return has_pool_failover("openrouter", ecosystem_id or ADMIN_ECOSYSTEM_ID)
    except Exception:
        return False


@shared_task(
    name="modules.tasks.provider_health_tasks.attempt_circuit_recovery",
    bind=True,
    max_retries=1,
    default_retry_delay=30,
    queue="default",
)
def attempt_circuit_recovery(self) -> Dict[str, Any]:
    """
    Attempt recovery for all eligible open circuit breakers.

    This task runs every minute to check for open circuits that have
    passed their recovery timeout. For each eligible circuit, it attempts
    to transition from OPEN to HALF_OPEN state.

    The HALF_OPEN state allows a limited number of requests to probe
    whether the provider has recovered. If those requests succeed,
    the circuit closes and normal traffic resumes.

    Returns:
        Dict containing:
        - checked: Number of open circuits found
        - recovered: List of circuits moved to HALF_OPEN
        - skipped: List of circuits not yet eligible for recovery
        - errors: List of any errors encountered
    """
    from modules.services.provider_health_service import ProviderHealthService

    results = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "checked": 0,
        "recovered": [],
        "skipped": [],
        "errors": [],
    }

    try:
        with celery_llm_priority_context("default"):
            service = ProviderHealthService()

            # External-probe recovery (runs before the time-based recovery
            # below). Circuits with ``last_error_type`` of ``budget`` or
            # ``auth`` can both be tripped by per-call signals — a 402 from
            # one expensive call, a single 401 from a mis-routed downstream
            # error — rather than genuine provider exhaustion or credential
            # failure. The trip path now verifies before tripping, but
            # circuits tripped before that fix landed (or where the probe
            # was momentarily unreachable) stay open. Re-verify each on
            # every recovery pass: if the provider directly disproves the
            # trip rationale (positive balance/quota for budget, valid auth
            # for auth), close the circuit immediately instead of waiting
            # for the time-based half-open probe — which keeps failing if
            # the original failure condition is intrinsic to the probe call.
            from modules.database import SessionLocal
            from modules.models import ProviderCircuitBreaker
            probe_providers_session = SessionLocal()
            try:
                probe_providers = [
                    row[0]
                    for row in probe_providers_session.query(ProviderCircuitBreaker.provider)
                    .filter(ProviderCircuitBreaker.state.in_(["open", "half_open"]))
                    .filter(ProviderCircuitBreaker.last_error_type.in_(["budget", "auth"]))
                    .distinct()
                    .all()
                ]
            finally:
                probe_providers_session.close()

            probe_recovery_summaries = []
            for prov in probe_providers:
                probe_session = SessionLocal()
                try:
                    summary = service.recheck_circuits_against_probe(
                        probe_session, prov, error_types=("budget", "auth"),
                    )
                    if summary.get("reset_circuits"):
                        probe_recovery_summaries.append(summary)
                except Exception as e:  # noqa: BLE001 — don't let a single provider break the pass
                    logger.warning(
                        "[CIRCUIT_RECOVERY] External-probe recheck for %s raised: %s",
                        prov, e,
                    )
                finally:
                    probe_session.close()

            if probe_recovery_summaries:
                results["probe_auto_recovered"] = probe_recovery_summaries

            # Get all open circuits
            open_circuits = service.get_open_circuits()
            results["checked"] = len(open_circuits)

            if not open_circuits:
                if probe_recovery_summaries:
                    logger.info(
                        "[CIRCUIT_RECOVERY] Auto-recovered circuits for %d "
                        "provider(s) via external probe; no remaining open circuits.",
                        len(probe_recovery_summaries),
                    )
                else:
                    logger.debug("[CIRCUIT_RECOVERY] No open circuits found")
                return results

            logger.info(f"[CIRCUIT_RECOVERY] Found {len(open_circuits)} open circuit(s)")

            for circuit in open_circuits:
                try:
                    circuit_key = f"{circuit.provider}/{circuit.model or '*'}"

                    # A healthy donated pool key makes the provider immediately
                    # serviceable, so skip the recovery_timeout back-off — it
                    # guards against hammering a dead provider, not one a donated
                    # key already recovers. See _donated_key_bypasses_cooldown.
                    pool_bypass = _donated_key_bypasses_cooldown(
                        circuit.provider, circuit.ecosystem_id
                    )
                    if pool_bypass and not circuit.can_attempt_recovery:
                        logger.info(
                            "[CIRCUIT_RECOVERY] %s: bypassing recovery cooldown "
                            "(donated pool key available)",
                            circuit_key,
                        )

                    # Check if eligible for recovery (a donated key short-circuits the back-off)
                    if not pool_bypass and not circuit.can_attempt_recovery:
                        # Calculate time remaining until eligible
                        if circuit.opened_at and circuit.recovery_timeout_seconds:
                            elapsed = (datetime.now(timezone.utc) - circuit.opened_at).total_seconds()
                            remaining = circuit.recovery_timeout_seconds - elapsed
                            results["skipped"].append({
                                "circuit": circuit_key,
                                "state": circuit.state.value,
                                "seconds_until_eligible": max(0, int(remaining)),
                            })
                        else:
                            results["skipped"].append({
                                "circuit": circuit_key,
                                "state": circuit.state.value,
                                "reason": "Not eligible for recovery",
                            })
                        continue

                    # Skip circuits already in half_open (being probed)
                    if circuit.state.value == "half_open":
                        results["skipped"].append({
                            "circuit": circuit_key,
                            "state": "half_open",
                            "reason": "Already in recovery probe state",
                        })
                        continue

                    # Attempt recovery
                    logger.info(f"[CIRCUIT_RECOVERY] Attempting recovery for {circuit_key}")
                    success = service.attempt_recovery(
                        provider=circuit.provider,
                        model=circuit.model,
                        ecosystem_id=circuit.ecosystem_id,
                    )

                    if success:
                        results["recovered"].append({
                            "circuit": circuit_key,
                            "previous_state": circuit.state.value,
                            "new_state": "half_open",
                            "opened_at": circuit.opened_at.isoformat() if circuit.opened_at else None,
                        })
                        logger.info(f"[CIRCUIT_RECOVERY] Successfully moved {circuit_key} to HALF_OPEN")
                    else:
                        results["skipped"].append({
                            "circuit": circuit_key,
                            "reason": "Recovery attempt returned False",
                        })

                except Exception as e:
                    circuit_key = f"{circuit.provider}/{circuit.model or '*'}"
                    results["errors"].append({
                        "circuit": circuit_key,
                        "error": str(e),
                    })
                    logger.warning(f"[CIRCUIT_RECOVERY] Error recovering {circuit_key}: {e}")

            # Log summary
            if results["recovered"]:
                logger.info(
                    f"[CIRCUIT_RECOVERY] Complete - recovered: {len(results['recovered'])}, "
                    f"skipped: {len(results['skipped'])}, errors: {len(results['errors'])}"
                )

            return results

    except Exception as e:
        logger.error(f"[CIRCUIT_RECOVERY] Task failed: {e}", exc_info=True)
        results["errors"].append({"error": str(e)})
        return results


@shared_task(
    name="modules.tasks.provider_health_tasks.check_provider_recovery_and_rollback",
    bind=True,
    max_retries=2,
    default_retry_delay=60,
    queue="default",
)
def check_provider_recovery_and_rollback(self) -> Dict[str, Any]:
    """
    Check if providers have recovered and rollback any temporary fallbacks.

    This task:
    1. Finds providers that were previously failing but are now healthy
    2. Checks for agents that were switched to fallback providers
    3. Rolls them back to their original provider

    Runs every 10 minutes to catch provider recoveries.

    Returns:
        Dict containing recovery and rollback results
    """
    from modules.database import SessionLocal
    from modules.services.provider_health_service import ProviderHealthService
    from modules.tasks.provider_fallback_tasks import check_provider_recovery

    results = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "providers_checked": [],
        "rollbacks_triggered": [],
        "errors": [],
    }

    db = SessionLocal()
    try:
        service = ProviderHealthService()

        # Get recently recovered providers (circuits that closed in last hour)
        from modules.models import ProviderCircuitBreaker
        from datetime import timedelta

        one_hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)

        # Find circuits that are now CLOSED but have recent activity
        recently_closed = db.query(ProviderCircuitBreaker).filter(
            ProviderCircuitBreaker.state == "closed",
            ProviderCircuitBreaker.opened_at.isnot(None),
            ProviderCircuitBreaker.updated_at >= one_hour_ago,
        ).all()

        # Get unique providers that may need rollback
        providers_to_check = set()
        for circuit in recently_closed:
            if service.is_healthy(circuit.provider):
                providers_to_check.add(circuit.provider)
                results["providers_checked"].append(circuit.provider)

        # Trigger rollback check for each recovered provider
        for provider in providers_to_check:
            try:
                # Use the existing fallback task
                check_provider_recovery.delay(provider)
                results["rollbacks_triggered"].append(provider)
                logger.info(f"[PROVIDER_RECOVERY] Triggered rollback check for {provider}")
            except Exception as e:
                results["errors"].append({
                    "provider": provider,
                    "error": str(e),
                })
                logger.warning(f"[PROVIDER_RECOVERY] Error triggering rollback for {provider}: {e}")

        if results["rollbacks_triggered"]:
            logger.info(
                f"[PROVIDER_RECOVERY] Triggered {len(results['rollbacks_triggered'])} "
                f"rollback check(s)"
            )

        return results

    except Exception as e:
        logger.error(f"[PROVIDER_RECOVERY] Task failed: {e}", exc_info=True)
        results["errors"].append({"error": str(e)})
        return results
    finally:
        db.close()


@shared_task(
    name="modules.tasks.provider_health_tasks.evaluate_disabled_ecosystem_recovery",
    bind=True,
    max_retries=2,
    default_retry_delay=60,
    queue="default",
)
def evaluate_disabled_ecosystem_recovery(self) -> Dict[str, Any]:
    """
    Evaluate disabled ecosystems for recovery when provider health improves.

    This task breaks the catch-22 where disabled ecosystems can't generate
    internal metrics to prove they're healthy enough to recover.

    Instead of relying on internal metrics, this task:
    1. Finds providers that recently recovered (circuit OPEN -> CLOSED)
    2. Identifies disabled ecosystems that use those providers
    3. Evaluates if those ecosystems should be re-enabled

    This is called by check_provider_recovery_and_rollback when a provider
    recovers, and also runs independently every 5 minutes.

    Returns:
        Dict containing recovery evaluation results
    """
    from modules.database import SessionLocal
    from modules.models import Ecosystem, Agent, DegradationState
    from modules.services.degradation_thresholds import (
        DegradationScope,
        DegradationStatus,
        RecoveryMode,
    )
    from modules.services.provider_health_service import ProviderHealthService, CircuitState
    import asyncio

    results = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "disabled_ecosystems_found": 0,
        "ecosystems_evaluated": [],
        "recoveries_triggered": [],
        "errors": [],
    }

    db = SessionLocal()
    try:
        # Find disabled ecosystems with auto-recovery mode
        disabled_states = db.query(DegradationState).filter(
            DegradationState.scope == DegradationScope.ECOSYSTEM.value,
            DegradationState.status == DegradationStatus.DISABLED.value,
            DegradationState.recovery_mode.in_([
                RecoveryMode.AUTO.value,
                RecoveryMode.AGENT.value,
            ]),
        ).all()

        results["disabled_ecosystems_found"] = len(disabled_states)

        if not disabled_states:
            logger.debug("[ECOSYSTEM_RECOVERY] No disabled ecosystems with auto-recovery mode")
            return results

        logger.info(
            f"[ECOSYSTEM_RECOVERY] Evaluating {len(disabled_states)} disabled ecosystem(s) "
            f"for provider-based recovery"
        )

        provider_service = ProviderHealthService(db)

        for state in disabled_states:
            try:
                ecosystem_id = state.entity_id
                ecosystem = db.query(Ecosystem).filter(
                    Ecosystem.id == ecosystem_id
                ).first()

                if not ecosystem:
                    continue

                # Get providers used by this ecosystem
                providers = db.query(Agent.provider).filter(
                    Agent.ecosystem_id == ecosystem_id,
                    Agent.provider.isnot(None),
                ).distinct().all()

                provider_names = [p[0] for p in providers if p[0]]

                if not provider_names:
                    results["ecosystems_evaluated"].append({
                        "ecosystem_id": ecosystem_id,
                        "ecosystem_name": ecosystem.name,
                        "status": "skipped",
                        "reason": "no_providers",
                    })
                    continue

                # Check provider health for all providers used by this ecosystem
                all_healthy = True
                provider_statuses = []

                for provider in provider_names:
                    circuit = provider_service.get_circuit_state(
                        provider=provider,
                        model=None,
                        ecosystem_id=None,
                    )

                    is_healthy = circuit.state == CircuitState.CLOSED
                    provider_statuses.append({
                        "provider": provider,
                        "state": circuit.state.value,
                        "healthy": is_healthy,
                    })

                    if not is_healthy:
                        all_healthy = False

                if all_healthy:
                    # All providers are healthy - trigger recovery evaluation
                    results["ecosystems_evaluated"].append({
                        "ecosystem_id": ecosystem_id,
                        "ecosystem_name": ecosystem.name,
                        "status": "eligible_for_recovery",
                        "providers": provider_statuses,
                    })

                    # Run the threshold monitor's evaluation for this ecosystem
                    # This will handle hysteresis and actually perform the recovery
                    try:
                        from modules.services.threshold_monitor_service import (
                            ThresholdMonitorService,
                        )

                        monitor = ThresholdMonitorService(db)
                        recovery_result = asyncio.run(
                            monitor.run_evaluation(scope="ecosystem", dry_run=False)
                        )

                        if recovery_result.actions_taken > 0:
                            results["recoveries_triggered"].append({
                                "ecosystem_id": ecosystem_id,
                                "ecosystem_name": ecosystem.name,
                                "actions_taken": recovery_result.actions_taken,
                            })
                            logger.info(
                                f"[ECOSYSTEM_RECOVERY] Recovery triggered for "
                                f"ecosystem {ecosystem.name} (ID: {ecosystem_id})"
                            )
                    except Exception as e:
                        logger.warning(
                            f"[ECOSYSTEM_RECOVERY] Error running threshold evaluation "
                            f"for ecosystem {ecosystem_id}: {e}"
                        )
                        results["errors"].append({
                            "ecosystem_id": ecosystem_id,
                            "error": str(e),
                        })
                else:
                    # Some providers still unhealthy
                    results["ecosystems_evaluated"].append({
                        "ecosystem_id": ecosystem_id,
                        "ecosystem_name": ecosystem.name,
                        "status": "providers_unhealthy",
                        "providers": provider_statuses,
                    })

            except Exception as e:
                results["errors"].append({
                    "ecosystem_id": state.entity_id,
                    "error": str(e),
                })
                logger.warning(
                    f"[ECOSYSTEM_RECOVERY] Error evaluating ecosystem {state.entity_id}: {e}"
                )

        if results["recoveries_triggered"]:
            logger.info(
                f"[ECOSYSTEM_RECOVERY] Complete - triggered {len(results['recoveries_triggered'])} "
                f"recovery action(s)"
            )

        return results

    except Exception as e:
        logger.error(f"[ECOSYSTEM_RECOVERY] Task failed: {e}", exc_info=True)
        results["errors"].append({"error": str(e)})
        return results
    finally:
        db.close()


@shared_task(
    name="modules.tasks.provider_health_tasks.monitor_stuck_half_open_circuits",
    bind=True,
    queue="low_priority",
)
def monitor_stuck_half_open_circuits(self) -> Dict[str, Any]:
    """
    Monitor for circuits stuck in HALF_OPEN state too long.

    If a circuit has been in HALF_OPEN for longer than 2x its recovery timeout,
    it may be stuck (no traffic to close it). This task:
    1. Detects such circuits
    2. Logs a warning for visibility
    3. Creates an alert if configured

    Returns:
        Dict containing stuck circuit information
    """
    from modules.database import SessionLocal
    from modules.models import ProviderCircuitBreaker

    results = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "stuck_circuits": [],
        "healthy_circuits": [],
    }

    db = SessionLocal()
    try:
        # Find circuits in half_open state
        half_open_circuits = db.query(ProviderCircuitBreaker).filter(
            ProviderCircuitBreaker.state == "half_open",
        ).all()

        now = datetime.now(timezone.utc)

        for circuit in half_open_circuits:
            circuit_key = f"{circuit.provider}/{circuit.model or '*'}"

            if circuit.recovery_probe_at:
                # Check if stuck (2x recovery timeout)
                stuck_threshold = timedelta(seconds=circuit.recovery_timeout_seconds * 2)
                time_in_half_open = now - circuit.recovery_probe_at

                if time_in_half_open > stuck_threshold:
                    results["stuck_circuits"].append({
                        "circuit": circuit_key,
                        "probe_started_at": circuit.recovery_probe_at.isoformat(),
                        "seconds_stuck": int(time_in_half_open.total_seconds()),
                        "half_open_successes": circuit.half_open_successes,
                        "required_successes": circuit.half_open_success_threshold,
                    })
                    logger.warning(
                        f"[CIRCUIT_MONITOR] Circuit {circuit_key} stuck in HALF_OPEN for "
                        f"{int(time_in_half_open.total_seconds())}s "
                        f"(successes: {circuit.half_open_successes}/{circuit.half_open_success_threshold})"
                    )
                else:
                    results["healthy_circuits"].append({
                        "circuit": circuit_key,
                        "seconds_in_half_open": int(time_in_half_open.total_seconds()),
                    })

        if results["stuck_circuits"]:
            logger.warning(
                f"[CIRCUIT_MONITOR] Found {len(results['stuck_circuits'])} stuck HALF_OPEN circuit(s)"
            )

        return results

    except Exception as e:
        logger.error(f"[CIRCUIT_MONITOR] Task failed: {e}", exc_info=True)
        return {"error": str(e)}
    finally:
        db.close()
