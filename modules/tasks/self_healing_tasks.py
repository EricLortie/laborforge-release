"""
Self-Healing Tasks

Automated recovery and self-healing for the LaborForge platform.
These tasks run periodically to ensure critical system components remain operational.

Key responsibilities:
1. Admin ecosystem protection - ensure admin ecosystem is always active
2. System agent recovery - re-enable critical system agents if disabled
3. Provider health monitoring - check and recover from provider issues

Backoff Strategy:
- After each failed recovery attempt, backoff period doubles (5min -> 10min -> 20min -> 40min -> 80min)
- After 5 consecutive failures, self-healing pauses and only logs warnings
- Backoff resets on successful recovery or manual reset via launcher
"""

import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional

from celery import shared_task

logger = logging.getLogger(__name__)

# Self-healing backoff configuration
SELF_HEALING_SETTINGS_KEY = "self_healing_state"
MAX_RECOVERY_ATTEMPTS = 5  # After this many failures, stop trying
BASE_BACKOFF_MINUTES = 5  # Initial backoff period


def _get_self_healing_state(db, admin_eco) -> Dict[str, Any]:
    """Get the self-healing state from admin ecosystem settings."""
    settings = admin_eco.settings or {}
    return settings.get(SELF_HEALING_SETTINGS_KEY, {
        "consecutive_failures": 0,
        "last_attempt_at": None,
        "last_failure_reason": None,
        "paused": False,
    })


def _update_self_healing_state(db, admin_eco, state: Dict[str, Any]):
    """Update the self-healing state in admin ecosystem settings."""
    settings = admin_eco.settings or {}
    settings[SELF_HEALING_SETTINGS_KEY] = state
    admin_eco.settings = settings
    db.flush()


def _calculate_backoff_minutes(consecutive_failures: int) -> int:
    """Calculate backoff period based on consecutive failures (exponential)."""
    if consecutive_failures <= 0:
        return 0
    # Exponential backoff: 5, 10, 20, 40, 80 minutes
    return BASE_BACKOFF_MINUTES * (2 ** (consecutive_failures - 1))


def _is_in_backoff_period(state: Dict[str, Any]) -> tuple[bool, int]:
    """
    Check if we're in a backoff period.

    Returns:
        Tuple of (is_in_backoff, minutes_remaining)
    """
    last_attempt = state.get("last_attempt_at")
    failures = state.get("consecutive_failures", 0)

    if not last_attempt or failures == 0:
        return False, 0

    try:
        last_attempt_dt = datetime.fromisoformat(last_attempt.replace("Z", "+00:00"))
        backoff_minutes = _calculate_backoff_minutes(failures)
        backoff_until = last_attempt_dt + timedelta(minutes=backoff_minutes)
        now = datetime.now(timezone.utc)

        if now < backoff_until:
            remaining = int((backoff_until - now).total_seconds() / 60)
            return True, remaining
    except (ValueError, TypeError):
        pass

    return False, 0


@shared_task(name="tasks.self_healing.check_and_recover_admin")
def check_and_recover_admin_task() -> Dict[str, Any]:
    """
    Celery task wrapper for admin ecosystem self-healing check.

    This task runs every 5 minutes to ensure the admin ecosystem remains operational.
    Implements exponential backoff to avoid spamming recovery attempts.
    """
    import asyncio
    return asyncio.run(check_and_recover_admin())


async def check_and_recover_admin() -> Dict[str, Any]:
    """
    Check and recover admin ecosystem and critical system agents.

    This is the core self-healing function that ensures:
    1. Admin ecosystem (ID 1) is always active
    2. Critical system agents (Admin Agent, Summarizer) are enabled
    3. Degradation states for admin ecosystem are cleared or recovered

    Implements exponential backoff to prevent spam on persistent failures.

    Returns:
        Dict with recovery results
    """
    from modules.database import SessionLocal
    from modules.models import Ecosystem, Agent, DegradationState
    from modules.constants import ADMIN_ECOSYSTEM_ID

    db = SessionLocal()
    results = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "admin_ecosystem": {"status": "ok", "action_taken": None},
        "system_agents": {"status": "ok", "recovered": []},
        "degradation_states": {"status": "ok", "cleared": []},
        "backoff": {"active": False, "reason": None},
    }

    try:
        admin_eco = db.query(Ecosystem).filter(
            Ecosystem.id == ADMIN_ECOSYSTEM_ID
        ).first()

        if not admin_eco:
            # Check if database is seeded at all
            ecosystem_count = db.query(Ecosystem).count()
            if ecosystem_count == 0:
                # Database not seeded yet - this is expected during startup
                logger.info("[SELF-HEALING] Database not seeded yet, skipping check")
                return {**results, "skipped": True, "reason": "Database not seeded"}
            else:
                # Ecosystems exist but admin is missing - this is unexpected
                logger.error("[SELF-HEALING] Admin ecosystem not found!")
                return {**results, "error": "Admin ecosystem not found"}

        # Check backoff state
        healing_state = _get_self_healing_state(db, admin_eco)

        # Check if self-healing is paused due to too many failures
        if healing_state.get("paused"):
            results["backoff"]["active"] = True
            results["backoff"]["reason"] = (
                f"Self-healing paused after {healing_state.get('consecutive_failures', 0)} "
                f"consecutive failures. Last error: {healing_state.get('last_failure_reason', 'Unknown')}. "
                f"Use launcher 'Degradation Management > Run Self-Healing Check' to reset."
            )
            logger.warning(f"[SELF-HEALING] {results['backoff']['reason']}")
            return results

        # Check if we're in backoff period
        in_backoff, minutes_remaining = _is_in_backoff_period(healing_state)
        if in_backoff:
            results["backoff"]["active"] = True
            results["backoff"]["reason"] = (
                f"In backoff period ({minutes_remaining} minutes remaining) after "
                f"{healing_state.get('consecutive_failures', 0)} consecutive failures"
            )
            logger.debug(f"[SELF-HEALING] Skipping - {results['backoff']['reason']}")
            return results

        # Track if any recovery was needed and attempted
        recovery_needed = False
        recovery_succeeded = True

        # 1. Check and recover admin ecosystem
        if admin_eco and not admin_eco.is_active:
            recovery_needed = True
            logger.warning(
                "[SELF-HEALING] Admin ecosystem found INACTIVE - attempting recovery"
            )
            admin_eco.is_active = True
            results["admin_ecosystem"]["status"] = "recovered"
            results["admin_ecosystem"]["action_taken"] = "re-enabled"

            # Clear degradation state for admin ecosystem
            degradation_state = db.query(DegradationState).filter(
                DegradationState.scope == "ecosystem",
                DegradationState.entity_id == ADMIN_ECOSYSTEM_ID,
            ).first()

            if degradation_state:
                degradation_state.status = "healthy"
                degradation_state.recovered_at = datetime.now(timezone.utc)
                degradation_state.recovered_by = "self_healing"
                results["degradation_states"]["cleared"].append({
                    "scope": "ecosystem",
                    "entity_id": ADMIN_ECOSYSTEM_ID,
                })

        # 2. Check and recover critical system agents
        critical_agent_slugs = [
            "admin-agent",
            "summarizer",  # Needed for social features
        ]

        critical_agents = db.query(Agent).filter(
            Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
            Agent.slug.in_(critical_agent_slugs),
        ).all()

        for agent in critical_agents:
            if not agent.enabled:
                recovery_needed = True
                logger.warning(
                    f"[SELF-HEALING] Critical system agent '{agent.name}' found DISABLED - recovering"
                )
                agent.enabled = True

                # Clear disabled_by tracking
                settings = agent.settings or {}
                if settings.get("disabled_by") == "degradation":
                    settings.pop("disabled_by", None)
                    settings.pop("disabled_reason", None)
                    settings.pop("disabled_at", None)
                    agent.settings = settings

                results["system_agents"]["recovered"].append({
                    "id": agent.id,
                    "name": agent.name,
                    "slug": agent.slug,
                })

        if results["system_agents"]["recovered"]:
            results["system_agents"]["status"] = "recovered"

        # 3. Clear any disabled degradation states for admin ecosystem agents
        admin_agent_ids = [a.id for a in critical_agents]
        if admin_agent_ids:
            disabled_states = db.query(DegradationState).filter(
                DegradationState.scope == "agent",
                DegradationState.entity_id.in_(admin_agent_ids),
                DegradationState.status == "disabled",
            ).all()

            for state in disabled_states:
                state.status = "healthy"
                state.recovered_at = datetime.now(timezone.utc)
                state.recovered_by = "self_healing"
                results["degradation_states"]["cleared"].append({
                    "scope": "agent",
                    "entity_id": state.entity_id,
                })

        if results["degradation_states"]["cleared"]:
            results["degradation_states"]["status"] = "recovered"

        # Update backoff state based on results
        if recovery_needed:
            # Reset consecutive failures on successful recovery
            healing_state["consecutive_failures"] = 0
            healing_state["last_attempt_at"] = datetime.now(timezone.utc).isoformat()
            healing_state["last_failure_reason"] = None
            healing_state["paused"] = False
            _update_self_healing_state(db, admin_eco, healing_state)
            logger.info(f"[SELF-HEALING] Recovery successful - backoff reset")

        db.commit()

        # Log summary
        if any(r.get("status") == "recovered" for r in results.values() if isinstance(r, dict)):
            logger.info(f"[SELF-HEALING] Recovery actions taken: {results}")
        else:
            logger.debug("[SELF-HEALING] Check complete - no recovery needed")

        return results

    except Exception as e:
        logger.error(f"[SELF-HEALING] Error during self-healing check: {e}")

        # Record failure and update backoff
        try:
            admin_eco = db.query(Ecosystem).filter(
                Ecosystem.id == ADMIN_ECOSYSTEM_ID
            ).first()

            if admin_eco:
                healing_state = _get_self_healing_state(db, admin_eco)
                healing_state["consecutive_failures"] = healing_state.get("consecutive_failures", 0) + 1
                healing_state["last_attempt_at"] = datetime.now(timezone.utc).isoformat()
                healing_state["last_failure_reason"] = str(e)[:200]

                # Pause if too many failures
                if healing_state["consecutive_failures"] >= MAX_RECOVERY_ATTEMPTS:
                    healing_state["paused"] = True
                    logger.error(
                        f"[SELF-HEALING] Pausing after {healing_state['consecutive_failures']} "
                        f"consecutive failures. Manual intervention required."
                    )
                else:
                    backoff_mins = _calculate_backoff_minutes(healing_state["consecutive_failures"])
                    logger.warning(
                        f"[SELF-HEALING] Recovery failed ({healing_state['consecutive_failures']}/{MAX_RECOVERY_ATTEMPTS}). "
                        f"Next attempt in {backoff_mins} minutes."
                    )

                _update_self_healing_state(db, admin_eco, healing_state)
                db.commit()
        except Exception as state_error:
            logger.error(f"[SELF-HEALING] Failed to update backoff state: {state_error}")
            db.rollback()

        return {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "error": str(e),
        }
    finally:
        db.close()


def reset_self_healing_backoff() -> Dict[str, Any]:
    """
    Reset the self-healing backoff state.

    Call this from the launcher or manually to clear backoff and allow
    immediate retry of self-healing.

    Returns:
        Dict with reset results
    """
    from modules.database import SessionLocal
    from modules.models import Ecosystem
    from modules.constants import ADMIN_ECOSYSTEM_ID

    db = SessionLocal()
    try:
        admin_eco = db.query(Ecosystem).filter(
            Ecosystem.id == ADMIN_ECOSYSTEM_ID
        ).first()

        if not admin_eco:
            return {"success": False, "error": "Admin ecosystem not found"}

        healing_state = _get_self_healing_state(db, admin_eco)
        old_failures = healing_state.get("consecutive_failures", 0)
        old_paused = healing_state.get("paused", False)

        # Reset state
        healing_state = {
            "consecutive_failures": 0,
            "last_attempt_at": None,
            "last_failure_reason": None,
            "paused": False,
        }
        _update_self_healing_state(db, admin_eco, healing_state)
        db.commit()

        logger.info(
            f"[SELF-HEALING] Backoff reset - was {old_failures} failures, paused={old_paused}"
        )

        return {
            "success": True,
            "previous_failures": old_failures,
            "was_paused": old_paused,
        }

    except Exception as e:
        logger.error(f"[SELF-HEALING] Failed to reset backoff: {e}")
        db.rollback()
        return {"success": False, "error": str(e)}
    finally:
        db.close()


@shared_task(name="tasks.self_healing.run_recovery_diagnostics")
def run_recovery_diagnostics_task() -> Dict[str, Any]:
    """
    Celery task wrapper for running recovery diagnostics.

    This is a more comprehensive check that runs less frequently (hourly).
    """
    import asyncio
    return asyncio.run(run_recovery_diagnostics())


async def run_recovery_diagnostics() -> Dict[str, Any]:
    """
    Run comprehensive recovery diagnostics.

    This function:
    1. Checks all degradation states
    2. Identifies entities eligible for auto-recovery
    3. Executes recovery for entities with AUTO recovery mode
    4. Reports on entities needing manual attention

    Returns:
        Dict with diagnostic results
    """
    from modules.database import SessionLocal
    from modules.models import DegradationState, Ecosystem, Agent
    from modules.services.degradation_action_service import DegradationActionService
    from modules.services.degradation_thresholds import DegradationScope, RecoveryMode

    db = SessionLocal()
    results = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "checked": 0,
        "auto_recovered": [],
        "needs_attention": [],
        "errors": [],
    }

    try:
        # Get all non-healthy degradation states
        degraded_states = db.query(DegradationState).filter(
            DegradationState.status.in_(["degraded", "disabled"])
        ).all()

        results["checked"] = len(degraded_states)
        service = DegradationActionService(db)

        for state in degraded_states:
            try:
                # Skip if recovery mode is MANUAL
                if state.recovery_mode == RecoveryMode.MANUAL.value:
                    entity_name = _get_entity_name(db, state.scope, state.entity_id)
                    results["needs_attention"].append({
                        "scope": state.scope,
                        "entity_id": state.entity_id,
                        "entity_name": entity_name,
                        "status": state.status,
                        "reason": state.reason,
                        "recovery_mode": state.recovery_mode,
                        "recovery_attempts": state.recovery_attempts or 0,
                    })
                    continue

                # For AUTO recovery mode, check if metrics have improved
                # The threshold monitor service handles the actual recovery logic
                # Here we just report on the state

                if state.recovery_mode == RecoveryMode.AUTO.value:
                    # Check if there's ongoing recovery tracking
                    trigger_metrics = state.trigger_metrics or {}
                    recovery_stable_since = trigger_metrics.get("recovery_stable_since")

                    if recovery_stable_since:
                        entity_name = _get_entity_name(db, state.scope, state.entity_id)
                        logger.info(
                            f"[DIAGNOSTICS] {state.scope}:{state.entity_id} ({entity_name}) "
                            f"has recovery pending since {recovery_stable_since}"
                        )
                    else:
                        entity_name = _get_entity_name(db, state.scope, state.entity_id)
                        results["needs_attention"].append({
                            "scope": state.scope,
                            "entity_id": state.entity_id,
                            "entity_name": entity_name,
                            "status": state.status,
                            "reason": state.reason,
                            "recovery_mode": state.recovery_mode,
                            "note": "AUTO recovery - waiting for metrics to improve",
                        })

                # For AGENT recovery mode, this should be handled by Admin Agent
                elif state.recovery_mode == RecoveryMode.AGENT.value:
                    entity_name = _get_entity_name(db, state.scope, state.entity_id)
                    results["needs_attention"].append({
                        "scope": state.scope,
                        "entity_id": state.entity_id,
                        "entity_name": entity_name,
                        "status": state.status,
                        "reason": state.reason,
                        "recovery_mode": state.recovery_mode,
                        "note": "Requires Admin Agent review for recovery",
                    })

            except Exception as e:
                results["errors"].append({
                    "scope": state.scope,
                    "entity_id": state.entity_id,
                    "error": str(e),
                })

        logger.info(
            f"[DIAGNOSTICS] Complete - checked {results['checked']}, "
            f"needs attention: {len(results['needs_attention'])}, "
            f"errors: {len(results['errors'])}"
        )

        # Run configuration repair tasks as part of diagnostics
        try:
            vector_repair = await repair_vector_provider_config()
            results["vector_provider_repair"] = {
                "repaired": len(vector_repair.get("repaired", [])),
                "skipped": len(vector_repair.get("skipped", [])),
                "errors": len(vector_repair.get("errors", [])),
            }
            if vector_repair.get("repaired"):
                logger.info(f"[DIAGNOSTICS] Vector provider repair: {len(vector_repair['repaired'])} fixed")
        except Exception as e:
            logger.warning(f"[DIAGNOSTICS] Vector provider repair failed: {e}")
            results["vector_provider_repair"] = {"error": str(e)}

        return results

    except Exception as e:
        logger.error(f"[DIAGNOSTICS] Error during recovery diagnostics: {e}")
        return {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "error": str(e),
        }
    finally:
        db.close()


def _get_entity_name(db, scope: str, entity_id: Optional[int]) -> str:
    """Get entity name for logging."""
    from modules.models import Agent, Ecosystem

    if scope == "agent" and entity_id:
        agent = db.query(Agent).filter(Agent.id == entity_id).first()
        return agent.name if agent else f"Agent {entity_id}"
    elif scope == "ecosystem" and entity_id:
        eco = db.query(Ecosystem).filter(Ecosystem.id == entity_id).first()
        return eco.name if eco else f"Ecosystem {entity_id}"
    return "Platform"


# =============================================================================
# UTILITY FUNCTIONS FOR MANUAL RECOVERY
# =============================================================================

async def recover_ecosystem_and_agents(
    ecosystem_id: int,
    include_agents: bool = True,
    actor_id: int = 1,
) -> Dict[str, Any]:
    """
    Recover an ecosystem and optionally its agents.

    This is a convenience function for recovering an entire ecosystem
    including all its agents that were disabled by degradation.

    Args:
        ecosystem_id: ID of ecosystem to recover
        include_agents: Also recover disabled agents in this ecosystem
        actor_id: User ID for audit trail

    Returns:
        Recovery results
    """
    from modules.database import SessionLocal
    from modules.models import Ecosystem, Agent, DegradationState
    from modules.services.degradation_action_service import DegradationActionService
    from modules.services.degradation_thresholds import DegradationScope

    db = SessionLocal()
    results = {
        "ecosystem": None,
        "agents": [],
        "errors": [],
    }

    try:
        service = DegradationActionService(db)

        # Recover ecosystem
        eco = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if eco:
            if not eco.is_active:
                eco.is_active = True

                # Clear degradation state
                state = db.query(DegradationState).filter(
                    DegradationState.scope == "ecosystem",
                    DegradationState.entity_id == ecosystem_id,
                ).first()

                if state:
                    state.status = "healthy"
                    state.recovered_at = datetime.now(timezone.utc)
                    state.recovered_by = f"manual:{actor_id}"

                results["ecosystem"] = {
                    "id": eco.id,
                    "name": eco.name,
                    "status": "recovered",
                }
            else:
                results["ecosystem"] = {
                    "id": eco.id,
                    "name": eco.name,
                    "status": "already_active",
                }

        # Recover agents
        if include_agents:
            agents = db.query(Agent).filter(
                Agent.ecosystem_id == ecosystem_id,
                Agent.enabled == False,
            ).all()

            for agent in agents:
                try:
                    settings = agent.settings or {}
                    disabled_by = settings.get("disabled_by")

                    # Only recover agents disabled by degradation
                    if disabled_by == "degradation":
                        agent.enabled = True
                        settings.pop("disabled_by", None)
                        settings.pop("disabled_reason", None)
                        settings.pop("disabled_at", None)
                        agent.settings = settings

                        # Clear degradation state
                        state = db.query(DegradationState).filter(
                            DegradationState.scope == "agent",
                            DegradationState.entity_id == agent.id,
                        ).first()

                        if state:
                            state.status = "healthy"
                            state.recovered_at = datetime.now(timezone.utc)
                            state.recovered_by = f"manual:{actor_id}"

                        results["agents"].append({
                            "id": agent.id,
                            "name": agent.name,
                            "status": "recovered",
                        })
                    else:
                        results["agents"].append({
                            "id": agent.id,
                            "name": agent.name,
                            "status": "skipped",
                            "reason": f"disabled_by={disabled_by}",
                        })

                except Exception as e:
                    results["errors"].append({
                        "agent_id": agent.id,
                        "error": str(e),
                    })

        db.commit()
        return results

    except Exception as e:
        logger.error(f"Error recovering ecosystem {ecosystem_id}: {e}")
        db.rollback()
        return {"error": str(e)}
    finally:
        db.close()


# =============================================================================
# VECTOR PROVIDER CONFIGURATION REPAIR
# =============================================================================

@shared_task(name="tasks.self_healing.repair_vector_provider_config")
def repair_vector_provider_config_task() -> Dict[str, Any]:
    """
    Celery task wrapper for vector provider configuration repair.

    This task syncs embedding_model from ecosystem settings to vector providers
    that are missing this configuration.
    """
    import asyncio
    return asyncio.run(repair_vector_provider_config())


async def repair_vector_provider_config(
    ecosystem_id: Optional[int] = None
) -> Dict[str, Any]:
    """
    Repair vector provider configurations by syncing embedding_model from ecosystem settings.

    This function:
    1. Finds active vector providers missing embedding_model
    2. Looks up the embedding model from ecosystem settings
    3. Updates the provider with the model from settings

    Args:
        ecosystem_id: Optional - repair only this ecosystem. If None, repairs all.

    Returns:
        Dict with repair results
    """
    from modules.database import SessionLocal
    from modules.models import Ecosystem, EcosystemVectorProvider

    db = SessionLocal()
    results = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "repaired": [],
        "skipped": [],
        "errors": [],
    }

    try:
        # Build query
        query = db.query(EcosystemVectorProvider).filter(
            EcosystemVectorProvider.is_active == True,
            EcosystemVectorProvider.embedding_model == None,
        )

        if ecosystem_id:
            query = query.filter(EcosystemVectorProvider.ecosystem_id == ecosystem_id)

        providers_to_repair = query.all()

        if not providers_to_repair:
            logger.info("[VECTOR-REPAIR] No providers need repair")
            return {**results, "message": "No providers need repair"}

        for provider in providers_to_repair:
            try:
                eco = db.query(Ecosystem).filter(Ecosystem.id == provider.ecosystem_id).first()
                if not eco:
                    results["skipped"].append({
                        "provider_id": provider.id,
                        "ecosystem_id": provider.ecosystem_id,
                        "reason": "Ecosystem not found",
                    })
                    continue

                # Try to find embedding model in ecosystem settings
                embedding_model = None

                if eco.settings:
                    # Check model_config.embedding (enhanced format)
                    model_cfg = eco.settings.get("model_config", {}).get("embedding")
                    if isinstance(model_cfg, dict) and "provider" in model_cfg and "model" in model_cfg:
                        embedding_model = f"{model_cfg['provider']}:{model_cfg['model']}"

                    # Check capability_models.embedding (YAML seeder format)
                    if not embedding_model:
                        cap_model = eco.settings.get("capability_models", {}).get("embedding")
                        if cap_model:
                            embedding_model = cap_model

                    # Check default_models.embedding
                    if not embedding_model:
                        default_model = eco.settings.get("default_models", {}).get("embedding")
                        if default_model:
                            embedding_model = default_model

                if embedding_model:
                    provider.embedding_model = embedding_model
                    results["repaired"].append({
                        "provider_id": provider.id,
                        "ecosystem_id": provider.ecosystem_id,
                        "ecosystem_name": eco.name,
                        "provider_name": provider.provider_name,
                        "embedding_model": embedding_model,
                    })
                    logger.info(
                        f"[VECTOR-REPAIR] Repaired {provider.provider_name} for {eco.name}: "
                        f"embedding_model={embedding_model}"
                    )
                else:
                    results["skipped"].append({
                        "provider_id": provider.id,
                        "ecosystem_id": provider.ecosystem_id,
                        "ecosystem_name": eco.name,
                        "reason": "No embedding model in ecosystem settings",
                    })

            except Exception as e:
                results["errors"].append({
                    "provider_id": provider.id,
                    "ecosystem_id": provider.ecosystem_id,
                    "error": str(e),
                })
                logger.error(f"[VECTOR-REPAIR] Error repairing provider {provider.id}: {e}")

        db.commit()

        logger.info(
            f"[VECTOR-REPAIR] Complete - repaired {len(results['repaired'])}, "
            f"skipped {len(results['skipped'])}, errors {len(results['errors'])}"
        )

        return results

    except Exception as e:
        logger.error(f"[VECTOR-REPAIR] Error during repair: {e}")
        db.rollback()
        return {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "error": str(e),
        }
    finally:
        db.close()


# =============================================================================
# OSPREY SELF-HEALING: enforce -> observe downgrade + controlled restore
# =============================================================================

OSPREY_DOWNGRADE_WINDOW_MINUTES = 10
OSPREY_RESTORE_WINDOW_MINUTES = 30


@shared_task(name="tasks.self_healing.osprey_mode_watchdog")
def osprey_mode_watchdog() -> Dict[str, Any]:
    """Evaluate Osprey health and auto-downgrade enforce -> observe if unhealthy.

    Anti-flap: requires sustained unhealthy state for OSPREY_DOWNGRADE_WINDOW_MINUTES
    before downgrading. Restore requires sustained healthy state for
    OSPREY_RESTORE_WINDOW_MINUTES.
    """
    from modules.database import SessionLocal
    from modules.models import OspreyIntegrationConfig, OspreyEventOutbox, OspreyActionExecution
    from modules.integrations.osprey.mode_service import ModeService

    db = SessionLocal()
    try:
        results: Dict[str, Any] = {"timestamp": datetime.now(timezone.utc).isoformat(), "actions": []}

        configs = (
            db.query(OspreyIntegrationConfig)
            .filter(OspreyIntegrationConfig.enabled == True)
            .all()
        )

        for config in configs:
            eco_id = config.ecosystem_id
            now = datetime.now(timezone.utc)
            settings = config.settings or {}
            osprey_state = settings.get("self_healing", {})

            is_enforcing = config.mode in ("enforce_selected", "enforce_full")
            was_downgraded = osprey_state.get("downgraded_from") is not None

            unhealthy = _osprey_is_unhealthy(db, eco_id)

            if unhealthy and is_enforcing:
                first_unhealthy = osprey_state.get("first_unhealthy_at")
                if not first_unhealthy:
                    osprey_state["first_unhealthy_at"] = now.isoformat()
                    config.settings = {**settings, "self_healing": osprey_state}
                    db.flush()
                    continue

                elapsed = (now - datetime.fromisoformat(first_unhealthy)).total_seconds() / 60
                if elapsed >= OSPREY_DOWNGRADE_WINDOW_MINUTES:
                    old_mode = config.mode
                    config.mode = "observe"
                    osprey_state["downgraded_from"] = old_mode
                    osprey_state["downgraded_at"] = now.isoformat()
                    osprey_state["first_unhealthy_at"] = None
                    config.settings = {**settings, "self_healing": osprey_state}
                    db.flush()
                    logger.warning(
                        "Osprey auto-downgrade: ecosystem %d from %s to observe (unhealthy for %d min)",
                        eco_id, old_mode, int(elapsed),
                    )
                    results["actions"].append({
                        "ecosystem_id": eco_id,
                        "action": "downgrade",
                        "from": old_mode,
                        "to": "observe",
                    })

            elif not unhealthy and was_downgraded:
                first_healthy = osprey_state.get("first_healthy_at")
                if not first_healthy:
                    osprey_state["first_healthy_at"] = now.isoformat()
                    config.settings = {**settings, "self_healing": osprey_state}
                    db.flush()
                    continue

                elapsed = (now - datetime.fromisoformat(first_healthy)).total_seconds() / 60
                if elapsed >= OSPREY_RESTORE_WINDOW_MINUTES:
                    restore_mode = osprey_state.get("downgraded_from", "enforce_selected")
                    config.mode = restore_mode
                    osprey_state["downgraded_from"] = None
                    osprey_state["downgraded_at"] = None
                    osprey_state["first_healthy_at"] = None
                    config.settings = {**settings, "self_healing": osprey_state}
                    db.flush()
                    logger.info(
                        "Osprey auto-restore: ecosystem %d restored to %s after %d min healthy",
                        eco_id, restore_mode, int(elapsed),
                    )
                    results["actions"].append({
                        "ecosystem_id": eco_id,
                        "action": "restore",
                        "to": restore_mode,
                    })

            elif not unhealthy and is_enforcing:
                if osprey_state.get("first_unhealthy_at"):
                    osprey_state["first_unhealthy_at"] = None
                    config.settings = {**settings, "self_healing": osprey_state}
                    db.flush()

        db.commit()
        return results

    except Exception as e:
        logger.error("Osprey mode watchdog failed: %s", e)
        db.rollback()
        return {"error": str(e)}
    finally:
        db.close()


def _osprey_is_unhealthy(db, ecosystem_id: int) -> bool:
    """Assess whether Osprey integration is unhealthy for an ecosystem."""
    from modules.models import OspreyEventOutbox, OspreyActionExecution

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=1)

    dead_letters = (
        db.query(OspreyEventOutbox)
        .filter(
            OspreyEventOutbox.ecosystem_id == ecosystem_id,
            OspreyEventOutbox.publish_status == "dead_letter",
            OspreyEventOutbox.updated_at >= cutoff,
        )
        .count()
    )
    if dead_letters > 3:
        return True

    pending_backlog = (
        db.query(OspreyEventOutbox)
        .filter(
            OspreyEventOutbox.ecosystem_id == ecosystem_id,
            OspreyEventOutbox.publish_status == "pending",
        )
        .count()
    )
    if pending_backlog > 100:
        return True

    failed_actions = (
        db.query(OspreyActionExecution)
        .filter(
            OspreyActionExecution.ecosystem_id == ecosystem_id,
            OspreyActionExecution.status == "failed",
            OspreyActionExecution.created_at >= cutoff,
        )
        .count()
    )
    total_actions = (
        db.query(OspreyActionExecution)
        .filter(
            OspreyActionExecution.ecosystem_id == ecosystem_id,
            OspreyActionExecution.created_at >= cutoff,
        )
        .count()
    )
    if total_actions > 5 and (failed_actions / total_actions) > 0.5:
        return True

    return False


# =============================================================================
# Misconfigured agent provider auto-heal
#
# Background: a fallback bug previously wrote non-LLM provider names
# (heygen, tavily, sendgrid, …) onto agents.provider when a real LLM
# provider's circuit broke and `_get_available_providers` leaked non-LLM
# candidates through. The candidate filter and write-side guard now refuse
# such writes, but this beat task self-heals any rows that already carry a
# non-LLM provider — including pollution that lands on a fresh stack from a
# regression in a future code path. Idempotent: rows whose provider is null
# or text-gen are skipped.
# =============================================================================


@shared_task(name="tasks.self_healing.heal_misconfigured_agent_providers")
def heal_misconfigured_agent_providers_task() -> Dict[str, Any]:
    """Celery wrapper around heal_misconfigured_agent_providers."""
    return heal_misconfigured_agent_providers()


def heal_misconfigured_agent_providers() -> Dict[str, Any]:
    """Auto-heal agents whose `provider` field is not a text-generation LLM.

    For each offender:
      1. Append a `provider_switch_history` entry preserving the bad value
         (so later forensics can see what was cleared and why).
      2. Null `agent.provider` and `agent.model` so the cascade re-resolves
         on the next chat turn.
      3. Insert a `DegradationEvent` audit row (visible in the admin
         dashboard via the existing degradation surface).
      4. Mark any open `DegradationState` for the agent as recovered.

    Returns a dict with `checked`, `healed`, and `errors` for observability.
    """
    from modules.database import SessionLocal
    from modules.models import Agent, DegradationEvent, DegradationState
    from modules.providers.factory import is_text_generation_provider
    from modules.conversations.external_agent_router import (
        EXTERNAL_PROVIDERS,
        PULL_EXTERNAL_PROVIDERS,
    )

    # Routing sentinels, not LLM misconfigurations. Push/A2A agents
    # (openclaw, elevenlabs, ...) and pull/mcp_direct agents ("external",
    # e.g. the Local Coding Agent) carry these values on purpose so the
    # chat turn routes around local LLM execution. Clearing them breaks
    # external-agent routing — observed live: this sweep nulled the Local
    # Coding Agent's provider="external" minutes after bootstrap, which
    # silently disabled the pull-agent chat path.
    external_agent_providers = EXTERNAL_PROVIDERS | PULL_EXTERNAL_PROVIDERS

    db = SessionLocal()
    results: Dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "checked": 0,
        "healed": [],
        "errors": [],
    }

    try:
        agents = db.query(Agent).filter(Agent.provider.isnot(None)).all()
        results["checked"] = len(agents)

        for agent in agents:
            if is_text_generation_provider(agent.provider):
                continue
            if (agent.provider or "").strip().lower() in external_agent_providers:
                continue

            try:
                bad_provider = agent.provider
                bad_model = agent.model
                now = datetime.now(timezone.utc)

                settings = dict(agent.settings or {})
                history = list(settings.get("provider_switch_history") or [])
                history.append({
                    "original": bad_provider,
                    "original_model": bad_model,
                    "new": None,
                    "reason": "self_healed_misconfigured_provider",
                    "switched_at": now.isoformat(),
                })
                settings["provider_switch_history"] = history
                agent.settings = settings

                agent.provider = None
                agent.model = None

                db.add(DegradationEvent(
                    scope="agent",
                    entity_id=agent.id,
                    previous_status=None,
                    new_status="healthy",
                    event_type="recovery",
                    reason=f"Auto-cleared non-LLM provider {bad_provider!r} from agent",
                    triggered_by="self_healing",
                    actor_type="system",
                    metrics_snapshot={
                        "bad_provider": bad_provider,
                        "bad_model": bad_model,
                        "task": "heal_misconfigured_agent_providers",
                    },
                ))

                open_state = (
                    db.query(DegradationState)
                    .filter(
                        DegradationState.scope == "agent",
                        DegradationState.entity_id == agent.id,
                        DegradationState.status.in_(["degraded", "disabled"]),
                    )
                    .first()
                )
                if open_state is not None:
                    open_state.status = "healthy"
                    open_state.recovered_at = now
                    open_state.recovered_by = "self_healing"

                results["healed"].append({
                    "agent_id": agent.id,
                    "agent_name": agent.name,
                    "ecosystem_id": agent.ecosystem_id,
                    "bad_provider": bad_provider,
                })
                logger.warning(
                    "[SELF-HEALING] Cleared non-LLM provider %r from agent %s "
                    "(id=%s, ecosystem=%s); cascade will re-resolve next call",
                    bad_provider, agent.name, agent.id, agent.ecosystem_id,
                )
            except Exception as agent_err:
                logger.error(
                    "[SELF-HEALING] Failed to heal agent %s: %s",
                    agent.id, agent_err,
                )
                results["errors"].append({
                    "agent_id": agent.id,
                    "error": str(agent_err)[:200],
                })

        if results["healed"] or any(results["errors"]):
            db.commit()

        if results["healed"]:
            logger.info(
                "[SELF-HEALING] heal_misconfigured_agent_providers: cleared %d agents",
                len(results["healed"]),
            )
        else:
            logger.debug(
                "[SELF-HEALING] heal_misconfigured_agent_providers: no offenders (%d agents checked)",
                results["checked"],
            )

        return results

    except Exception as e:
        logger.error(
            "[SELF-HEALING] heal_misconfigured_agent_providers failed: %s", e
        )
        db.rollback()
        return {**results, "error": str(e)}
    finally:
        db.close()


def heal_vendor_routing_provider_slop() -> Dict[str, Any]:
    """Rewrite vendor-as-provider agent rows to the ecosystem routing provider."""
    from modules.database import SessionLocal
    from modules.models import Agent
    from modules.providers.routing_provider import remap_vendor_provider_to_routing

    db = SessionLocal()
    results: Dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "checked": 0,
        "healed": [],
        "errors": [],
    }
    try:
        agents = db.query(Agent).filter(
            Agent.provider.isnot(None),
            Agent.model.isnot(None),
        ).all()
        results["checked"] = len(agents)
        for agent in agents:
            try:
                new_provider, new_model = remap_vendor_provider_to_routing(
                    db,
                    agent.ecosystem_id,
                    agent.provider,
                    agent.model,
                )
                if (
                    not new_provider
                    or not new_model
                    or (
                        new_provider == agent.provider
                        and new_model == agent.model
                    )
                ):
                    continue
                old_provider, old_model = agent.provider, agent.model
                agent.provider = new_provider
                agent.model = new_model
                results["healed"].append(
                    {
                        "agent_id": agent.id,
                        "agent_name": agent.name,
                        "ecosystem_id": agent.ecosystem_id,
                        "from": [old_provider, old_model],
                        "to": [new_provider, new_model],
                    }
                )
                logger.warning(
                    "[SELF-HEALING] Remapped vendor provider slop for agent %s "
                    "(id=%s): %s/%s -> %s/%s",
                    agent.name,
                    agent.id,
                    old_provider,
                    old_model,
                    new_provider,
                    new_model,
                )
            except Exception as agent_err:
                results["errors"].append(
                    {"agent_id": agent.id, "error": str(agent_err)[:200]}
                )
        if results["healed"]:
            db.commit()
        return results
    except Exception as exc:
        logger.error("[SELF-HEALING] heal_vendor_routing_provider_slop failed: %s", exc)
        db.rollback()
        return {**results, "error": str(exc)}
    finally:
        db.close()


@shared_task(name="tasks.self_healing.heal_vendor_routing_provider_slop")
def heal_vendor_routing_provider_slop_task() -> Dict[str, Any]:
    return heal_vendor_routing_provider_slop()
