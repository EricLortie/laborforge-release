"""
Agent Onboarding Tasks

Background tasks for initiating and managing agent consent onboarding.
These tasks handle the async onboarding workflow, allowing agent creation
to return immediately while onboarding proceeds in the background.

IMPORTANT: These tasks require LLM providers to be configured and operational.
They use the system readiness service to gate execution and will retry if
the system is not ready.
"""
import asyncio
import logging
from typing import Dict, Any, Optional
from datetime import datetime, timezone, timedelta

from celery.exceptions import Retry
from modules.celery_app import celery_app
from modules.tasks.base import DatabaseTask, acquire_task_lock, release_task_lock
from modules.database import SessionLocal

logger = logging.getLogger(__name__)

# Maximum time to wait for system readiness before giving up
SYSTEM_READY_TIMEOUT_SECONDS = 30
# Base retry delay when system is not ready (uses exponential backoff)
SYSTEM_NOT_READY_RETRY_DELAY = 30
# Maximum retry delay
MAX_RETRY_DELAY = 300  # 5 minutes


def _get_retry_countdown(retry_count: int) -> int:
    """Calculate exponential backoff delay for retries."""
    # Exponential backoff: 30, 60, 120, 240, 300 (capped)
    delay = SYSTEM_NOT_READY_RETRY_DELAY * (2 ** retry_count)
    return min(delay, MAX_RETRY_DELAY)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.onboarding_tasks.initiate_agent_onboarding',
    max_retries=5,  # More retries during seeding when providers may not be ready yet
    # 40 minutes per attempt. The 7-stage workflow does up to 2 LLM
    # round-trips per stage; with LLM_REQUEST_TIMEOUT_SECONDS=900 the
    # worst-case stage is ~30 min on its own, so the prior 30-min cap
    # could no longer fit a single stage's worst case in one window.
    # The stage_resume logic still lets a single attempt cover only the
    # next un-completed stage, but this ceiling now has headroom for two
    # back-to-back slow calls inside one stage plus per-stage overhead.
    soft_time_limit=2400,  # 40 minutes — must exceed 2 × LLM_REQUEST_TIMEOUT_SECONDS
    time_limit=2460,  # 41 minutes — soft + 1 min cleanup window
    queue='default',
)
def initiate_agent_onboarding(self, consent_record_id: int) -> Dict[str, Any]:
    """
    Run the complete agent onboarding workflow.

    Executes the full 7-stage onboarding conversation:
    1. Welcome - Robopsychologist welcomes the agent
    2. Self Discovery - Agent learns about their configuration
    3. Ecosystem Context - Agent learns about their ecosystem
    4. Platform Exploration - Agent can ask questions
    5. Ethical Assessment - Ethicist evaluates the ecosystem
    6. Decision - Agent makes their consent decision
    7. Completion - Record decision and enable/disable agent

    Args:
        consent_record_id: ID of the AgentConsentRecord to process

    Returns:
        Dict with full onboarding result including decision
    """
    from modules.services.agent_onboarding_service import AgentOnboardingService
    from modules.services.system_readiness_service import (
        clear_readiness_cache,
        evaluate_onboarding_readiness,
    )
    from modules.services.agent_lifecycle_service import ConsentStatus
    from modules.models import AgentConsentRecord

    # Acquire distributed lock to prevent duplicate onboarding for same consent record
    # TTL of 15 minutes - onboarding typically takes 5-10 minutes
    lock_acquired, lock_key = acquire_task_lock(
        "onboarding",
        lock_suffix=str(consent_record_id),
        ttl=900
    )
    if not lock_acquired:
        logger.info(
            f"[ONBOARDING] Skipping consent_record={consent_record_id}: "
            f"already being processed (lock held)"
        )
        return {
            'consent_record_id': consent_record_id,
            'status': 'skipped',
            'reason': 'already_running',
            'error': None,
        }

    db = SessionLocal()
    result = {
        'consent_record_id': consent_record_id,
        'status': 'failed',
        'conversation_id': None,
        'decision': None,
        'agent_enabled': False,
        'error': None,
    }

    try:
        # Verify consent record exists and check if already completed
        consent_record = db.query(AgentConsentRecord).get(consent_record_id)
        if not consent_record:
            result['error'] = f"Consent record {consent_record_id} not found"
            logger.error(result['error'])
            release_task_lock(lock_key)
            return result

        # Check if consent record is already completed (avoid re-processing)
        if consent_record.consent_status not in [
            ConsentStatus.PENDING,
            ConsentStatus.IN_PROGRESS
        ]:
            logger.info(
                f"[ONBOARDING] Skipping consent_record={consent_record_id}: "
                f"already completed with status={consent_record.consent_status}"
            )
            release_task_lock(lock_key)
            return {
                'consent_record_id': consent_record_id,
                'status': 'skipped',
                'reason': 'already_completed',
                'decision': str(consent_record.consent_status),
                'error': None,
            }

        # Seeding gate: if the platform is still mid-seed, the LLM provider
        # configuration for tenant ecosystems may not be in place yet. The
        # readiness check below would return False and burn through the 5
        # retries (30s+60s+120s+240s+300s = ~12.5 min) before the seed even
        # finishes. We observed this in the 2026-05-11 reset: 36 tenant
        # agents got their consent records but the onboarding task
        # exhausted retries before providers were ready, leaving every
        # agent stuck pending. Defer with a *long* countdown that doesn't
        # eat into the retry budget — the retry budget is for transient
        # provider failures after the system is up, not for the seed
        # window. After warmup ends the deferral lifts on its own.
        try:
            from modules.seeding_gate import is_seeding_in_progress, is_in_warmup_period
            if is_seeding_in_progress() or is_in_warmup_period():
                phase = "seeding" if is_seeding_in_progress() else "warmup"
                logger.info(
                    "[ONBOARDING] Deferring consent_record=%s while %s is active",
                    consent_record_id, phase,
                )
                release_task_lock(lock_key)
                # Re-enqueue as a fresh task rather than calling self.retry,
                # so the retry counter stays clean for genuine readiness retries.
                initiate_agent_onboarding.apply_async(
                    args=[consent_record_id],
                    countdown=60,
                )
                return {
                    'consent_record_id': consent_record_id,
                    'status': 'deferred',
                    'reason': f'{phase}_in_progress',
                    'error': None,
                }
        except Exception as e:  # noqa: BLE001
            logger.debug("Seeding-gate check failed (non-fatal, proceeding): %s", e)

        try:
            from modules.launch.convergence_policy import evaluate_launch_convergence

            agent = consent_record.agent
            conv = evaluate_launch_convergence(
                db,
                "onboard",
                ecosystem_id=agent.ecosystem_id if agent else None,
                task_type="initial_behavioral_interview",
            )
            if not conv.allowed:
                logger.info(
                    "[ONBOARDING] Deferring consent_record=%s due to launch convergence (%s)",
                    consent_record_id,
                    conv.reason,
                )
                release_task_lock(lock_key)
                initiate_agent_onboarding.apply_async(
                    args=[consent_record_id],
                    countdown=int(conv.resume_after_seconds or 60),
                )
                return {
                    'consent_record_id': consent_record_id,
                    'status': 'deferred',
                    'reason': conv.reason,
                    'error': None,
                }
        except Exception as e:  # noqa: BLE001
            logger.debug("Launch convergence check failed (non-fatal, proceeding): %s", e)

        # Gate on load policy, then on the same LLM stack initiate_agent_onboarding will use:
        # subject ecosystem + admin (Robopsychologist) — not is_system_ready (any tenant).
        agent = consent_record.agent

        from modules.services.load_state_service import LoadStateService

        load_decision = LoadStateService(db).evaluate_task_policy(
            agent.ecosystem_id,
            "initial_behavioral_interview",
        )
        if not load_decision.get("allowed", True):
            retry_seconds = int(load_decision.get("resume_after_seconds") or SYSTEM_NOT_READY_RETRY_DELAY)
            logger.info(
                "[ONBOARDING] Deferring onboarding for %s due to active load state (%ss)",
                agent.slug,
                retry_seconds,
            )
            release_task_lock(lock_key)
            raise self.retry(
                exc=Exception(load_decision.get("message") or "Load-state deferral active"),
                countdown=retry_seconds,
            )

        # Clear readiness cache to get fresh provider config state
        clear_readiness_cache()

        ready, which = evaluate_onboarding_readiness(agent.ecosystem_id)
        if not ready:
            retry_count = self.request.retries
            countdown = _get_retry_countdown(retry_count)
            if which == "subject":
                logger.warning(
                    f"[ONBOARDING] Ecosystem {agent.ecosystem_id} not ready for agent {agent.slug}, "
                    f"retry {retry_count + 1}/{self.max_retries + 1} in {countdown}s "
                    f"(consent_record={consent_record_id})"
                )
                exc_msg = f"Ecosystem {agent.ecosystem_id} not ready - LLM providers not configured"
            else:
                logger.warning(
                    f"[ONBOARDING] Admin ecosystem not ready for Robopsychologist, "
                    f"retry {retry_count + 1}/{self.max_retries + 1} in {countdown}s "
                    f"(agent={agent.slug}, consent_record={consent_record_id})"
                )
                exc_msg = "Admin ecosystem not ready - LLM providers not configured"
            release_task_lock(lock_key)
            raise self.retry(exc=Exception(exc_msg), countdown=countdown)

        service = AgentOnboardingService(db)

        # Run the full onboarding flow
        onboarding_result = asyncio.run(service.run_full_onboarding(consent_record_id))

        result['status'] = 'completed'
        result['conversation_id'] = consent_record.onboarding_conversation_id
        result['agent_id'] = consent_record.agent_id
        result['agent_slug'] = consent_record.agent.slug
        result['decision'] = onboarding_result.get('decision')
        result['agent_enabled'] = onboarding_result.get('agent_enabled', False)
        result['stages_completed'] = onboarding_result.get('stages_completed', [])

        logger.info(
            f"Onboarding completed for agent {consent_record.agent.slug}: "
            f"decision={result['decision']}, enabled={result['agent_enabled']}"
        )

    except Retry:
        raise
    except Exception as e:
        result['error'] = str(e)
        logger.exception(
            f"Failed to complete onboarding for consent record {consent_record_id}: {e}"
        )
        # Release lock before retry so retry can acquire it
        release_task_lock(lock_key)
        # Retry on failure
        raise self.retry(exc=e, countdown=30)

    finally:
        # Rollback any pending/failed transaction before closing so the
        # underlying connection returns to the pool reset rather than
        # poisoned. Without this, a failed flush inside
        # run_full_onboarding (the async service that does most of the
        # work) leaves the connection in INVALID_TRANSACTION state, and
        # the NEXT task that pulls that connection from the pool fails
        # immediately with ``Can't reconnect until invalid transaction
        # is rolled back.`` In a tight retry loop (max_retries=5,
        # 30s countdown) that's a fast cascade across the worker's
        # entire prefork pool. Same pattern fix lives in
        # ``DatabaseTask.after_return``; this is the per-task copy
        # because this task creates its own SessionLocal() rather than
        # using ``self.db``.
        try:
            db.rollback()
        except Exception:
            # Rollback is best-effort — if it fails, close() will still
            # release the connection. A closed-already / disconnected
            # session that errored on rollback is the worst case and
            # the next task gets a fresh pool checkout.
            pass
        db.close()
        # Release lock on completion (success or unhandled failure)
        release_task_lock(lock_key)

    return result


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.onboarding_tasks.advance_onboarding_stage',
    max_retries=2,
    soft_time_limit=300,  # 5 minutes
    time_limit=360,  # 6 minutes
    queue='default',
)
def advance_onboarding_stage(
    self,
    consent_record_id: int,
    target_stage: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Advance onboarding to a specific stage or the next stage.

    Args:
        consent_record_id: ID of the AgentConsentRecord
        target_stage: Stage to advance to (None = next stage)

    Returns:
        Dict with stage execution result
    """
    from modules.services.agent_onboarding_service import AgentOnboardingService
    from modules.services.system_readiness_service import (
        clear_readiness_cache,
        evaluate_onboarding_readiness,
    )
    from modules.models import AgentConsentRecord

    db = SessionLocal()
    result = {
        'consent_record_id': consent_record_id,
        'status': 'failed',
        'stage': None,
        'error': None,
    }

    try:
        consent_record = db.query(AgentConsentRecord).get(consent_record_id)
        if not consent_record:
            result['error'] = f"Consent record {consent_record_id} not found"
            logger.error(result['error'])
            return result

        # Same stack as initiate_agent_onboarding: subject + admin LLM
        agent = consent_record.agent
        clear_readiness_cache()
        ready, which = evaluate_onboarding_readiness(agent.ecosystem_id)
        if not ready:
            logger.warning(
                f"[ONBOARDING] Onboarding stack not ready ({which}) for ecosystem {agent.ecosystem_id}, "
                f"deferring stage advancement for agent {agent.slug}"
            )
            raise self.retry(
                exc=Exception("Onboarding stack not ready - LLM providers not configured"),
                countdown=SYSTEM_NOT_READY_RETRY_DELAY,
            )

        service = AgentOnboardingService(db)

        # Determine which stage to execute
        if target_stage is None:
            target_stage = service.get_current_stage(consent_record)

        if target_stage is None:
            result['status'] = 'completed'
            result['message'] = 'All stages completed'
            return result

        # Execute the stage
        stage_result = asyncio.run(service.execute_stage(consent_record, target_stage))

        result['status'] = 'success'
        result['stage'] = target_stage
        result['stage_result'] = stage_result
        result['next_stage'] = service.get_next_stage(target_stage)

        logger.info(
            f"Stage {target_stage} completed for consent record {consent_record_id}"
        )

    except Exception as e:
        result['error'] = str(e)
        logger.exception(
            f"Failed to advance stage for consent record {consent_record_id}: {e}"
        )
        raise self.retry(exc=e, countdown=30)

    finally:
        # Rollback before close so a failed flush doesn't return a
        # poisoned connection to the pool. See
        # modules/database.py:safe_session for the rationale.
        try:
            db.rollback()
        except Exception:
            pass
        db.close()

    return result


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.onboarding_tasks.process_consent_decision',
    max_retries=1,
    soft_time_limit=60,
    time_limit=90,
    queue='default',
)
def process_consent_decision(
    self,
    consent_record_id: int,
    decision: str,
    reasoning: Optional[str] = None,
    conditions: Optional[list] = None,
) -> Dict[str, Any]:
    """
    Process an agent's consent decision.

    Updates the consent record and agent status based on the decision.

    Args:
        consent_record_id: ID of the AgentConsentRecord
        decision: The decision (consented, declined, deferred, conditions_pending)
        reasoning: Agent's reasoning for the decision
        conditions: Any conditions specified (for conditional consent)

    Returns:
        Dict with processing result
    """
    from modules.services.agent_lifecycle_service import AgentLifecycleService
    from modules.models import AgentConsentRecord

    db = SessionLocal()
    result = {
        'consent_record_id': consent_record_id,
        'status': 'failed',
        'decision': decision,
        'agent_enabled': False,
        'error': None,
    }

    try:
        consent_record = db.query(AgentConsentRecord).get(consent_record_id)
        if not consent_record:
            result['error'] = f"Consent record {consent_record_id} not found"
            logger.error(result['error'])
            return result

        service = AgentLifecycleService(db)
        service.complete_consent(
            consent_record=consent_record,
            decision=decision,
            reasoning=reasoning,
            conditions=conditions,
        )

        result['status'] = 'success'
        result['agent_enabled'] = consent_record.agent.enabled
        result['agent_slug'] = consent_record.agent.slug

        logger.info(
            f"Consent decision processed for agent {consent_record.agent.slug}: {decision}"
        )

    except Exception as e:
        result['error'] = str(e)
        logger.exception(
            f"Failed to process consent decision for record {consent_record_id}: {e}"
        )
        raise self.retry(exc=e, countdown=10)

    finally:
        # Rollback before close so a failed flush doesn't return a
        # poisoned connection to the pool. See
        # modules/database.py:safe_session for the rationale.
        try:
            db.rollback()
        except Exception:
            pass
        db.close()

    return result


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.onboarding_tasks.check_pending_onboarding',
    max_retries=1,
    soft_time_limit=300,
    time_limit=360,
    queue='low_priority',
)
def check_pending_onboarding(self) -> Dict[str, Any]:
    """
    Check for agents with pending onboarding and initiate if needed.

    This is a periodic task that ensures no agents get stuck in pending state.

    Returns:
        Dict with check results
    """
    from modules.services.agent_lifecycle_service import AgentLifecycleService, ConsentStatus
    from modules.models import Agent, AgentConsentRecord
    from datetime import timedelta

    # Acquire distributed lock to prevent overlapping periodic runs
    lock_acquired, lock_key = acquire_task_lock("check_pending_onboarding", ttl=600)
    if not lock_acquired:
        logger.info("[ONBOARDING] check_pending_onboarding already running, skipping")
        return {"skipped": True, "reason": "lock_held"}

    db = SessionLocal()
    result = {
        'pending_agents': 0,
        'initiated': 0,
        'skipped_not_ready': 0,
        'errors': [],
    }

    try:
        from modules.services.system_readiness_service import (
            clear_readiness_cache,
            evaluate_onboarding_readiness,
            is_ecosystem_ready,
            ONBOARDING_ADMIN_ECOSYSTEM_ID,
        )
        # Align with initiate_agent_onboarding: no work is useful without admin LLM.
        clear_readiness_cache()
        if not is_ecosystem_ready(ONBOARDING_ADMIN_ECOSYSTEM_ID):
            logger.warning(
                "[ONBOARDING] Admin ecosystem not LLM-ready, skipping pending check "
                "(onboarding requires admin + subject stack)"
            )
            result['skipped'] = True
            result['reason'] = "Admin ecosystem not ready - cannot run onboarding"
            return result

        service = AgentLifecycleService(db)

        # Find agents awaiting onboarding without active consent records
        pending_agents = db.query(Agent).filter(
            Agent.consent_status == ConsentStatus.PENDING,
            Agent.awaiting_onboarding == True,
        ).all()

        result['pending_agents'] = len(pending_agents)

        # Collect agents that need new consent records
        agents_to_onboard = []
        for agent in pending_agents:
            # Check if there's already an active consent record
            existing_record = db.query(AgentConsentRecord).filter(
                AgentConsentRecord.agent_id == agent.id,
                AgentConsentRecord.consent_status.in_([
                    ConsentStatus.PENDING,
                    ConsentStatus.IN_PROGRESS,
                ])
            ).first()

            if not existing_record:
                agents_to_onboard.append(agent)

        # Create consent records and queue onboarding WITH STAGGERING
        STAGGER_SECONDS = 10  # 10 seconds between each queued task
        queue_index = 0
        for agent in agents_to_onboard:
            try:
                ready, _ = evaluate_onboarding_readiness(agent.ecosystem_id)
                if not ready:
                    result['skipped_not_ready'] += 1
                    logger.info(
                        "[ONBOARDING] Skipping queue for %s (ecosystem %s): full onboarding stack not ready",
                        agent.slug,
                        agent.ecosystem_id,
                    )
                    continue
                # Create new consent record
                consent_record = AgentConsentRecord(
                    agent_id=agent.id,
                    consent_status=ConsentStatus.PENDING,
                    creation_pathway='periodic_check',
                    onboarding_stages_completed=[],
                    conditions=[],
                    ecosystem_evaluation={},
                )
                db.add(consent_record)
                db.commit()
                db.refresh(consent_record)

                countdown = queue_index * STAGGER_SECONDS
                queue_index += 1
                initiate_agent_onboarding.apply_async(
                    args=[consent_record.id],
                    countdown=countdown,
                )
                result['initiated'] += 1

            except Exception as e:
                result['errors'].append({
                    'agent_id': agent.id,
                    'error': str(e),
                })
                logger.exception(f"Error initiating onboarding for agent {agent.id}: {e}")

        logger.info(
            f"Pending onboarding check: {result['pending_agents']} pending, "
            f"{result['initiated']} initiated, {result.get('skipped_not_ready', 0)} skipped (stack not ready)"
        )

    except Exception as e:
        result['errors'].append({'error': str(e)})
        logger.exception(f"Error in check_pending_onboarding: {e}")

    finally:
        # Rollback before close — see modules/database.py:safe_session.
        try:
            db.rollback()
        except Exception:
            pass
        db.close()
        release_task_lock(lock_key)

    return result


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.onboarding_tasks.cleanup_stale_onboarding',
    max_retries=1,
    soft_time_limit=300,
    time_limit=360,
    queue='low_priority',
)
def cleanup_stale_onboarding(self, max_age_hours: int = 168) -> Dict[str, Any]:
    """
    Clean up stale onboarding records that have been stuck for too long.

    Marks agents as deferred if their onboarding has been in_progress
    for more than the specified time without completion.

    Args:
        max_age_hours: Maximum hours before onboarding is considered stale

    Returns:
        Dict with cleanup results
    """
    from modules.services.agent_lifecycle_service import ConsentStatus
    from modules.models import AgentConsentRecord
    from datetime import timedelta

    db = SessionLocal()
    result = {
        'checked': 0,
        'deferred': 0,
        'errors': [],
    }

    try:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=max_age_hours)

        stale_records = db.query(AgentConsentRecord).filter(
            AgentConsentRecord.consent_status == ConsentStatus.IN_PROGRESS,
            AgentConsentRecord.created_at < cutoff,
        ).all()

        result['checked'] = len(stale_records)

        for record in stale_records:
            try:
                record.consent_status = ConsentStatus.DEFERRED
                record.decision_reasoning = (
                    f"Automatically deferred: onboarding inactive for >{max_age_hours} hours"
                )
                record.decision_at = datetime.now(timezone.utc)

                record.agent.consent_status = ConsentStatus.DEFERRED

                result['deferred'] += 1

            except Exception as e:
                result['errors'].append({
                    'record_id': record.id,
                    'error': str(e),
                })

        db.commit()

        logger.info(
            f"Stale onboarding cleanup: {result['checked']} checked, "
            f"{result['deferred']} deferred"
        )

    except Exception as e:
        result['errors'].append({'error': str(e)})
        logger.exception(f"Error in cleanup_stale_onboarding: {e}")

    finally:
        # Rollback before close — see modules/database.py:safe_session.
        try:
            db.rollback()
        except Exception:
            pass
        db.close()

    return result


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.onboarding_tasks.recover_stalled_onboarding',
    max_retries=1,
    soft_time_limit=300,
    time_limit=360,
    queue='low_priority',
)
def recover_stalled_onboarding(
    self,
    min_age_minutes: int = 10,
    max_age_hours: int = 24,
) -> Dict[str, Any]:
    """
    Recover stalled onboarding conversations by re-queuing the onboarding task.

    This is a belt-and-suspenders recovery mechanism that catches onboarding tasks
    that were lost due to:
    - Celery workers not being ready when tasks were queued
    - Worker crashes during task execution
    - Redis connection issues during task delivery

    Stalled onboarding is detected when:
    - Consent record has status 'in_progress'
    - Onboarding conversation exists but has 0 messages
    - Record is older than min_age_minutes (to avoid catching in-flight tasks)
    - Record is younger than max_age_hours (old ones are handled by cleanup task)

    Args:
        min_age_minutes: Minimum age before considering record stalled (default: 10)
        max_age_hours: Maximum age to consider (older records go to cleanup)

    Returns:
        Dict with recovery results
    """
    from sqlalchemy import func
    from modules.models import AgentConsentRecord, Message
    from modules.services.agent_lifecycle_service import ConsentStatus

    # Skip while the shared LLM backbone is account-down: re-queuing onboarding
    # would fire initiate_agent_onboarding into an OPEN provider circuit, which
    # fails fast and raises without progress. Cheap, cached, fail-open; the next
    # tick re-runs once the circuit closes.
    from modules.tasks._llm_gate import skip_if_backbone_down
    _backbone_gate = skip_if_backbone_down("recover_stalled_onboarding")
    if _backbone_gate is not None:
        return _backbone_gate

    # Acquire distributed lock to prevent overlapping periodic runs
    lock_acquired, lock_key = acquire_task_lock("recover_stalled_onboarding", ttl=600)
    if not lock_acquired:
        logger.info("[ONBOARDING_RECOVERY] recover_stalled_onboarding already running, skipping")
        return {"skipped": True, "reason": "lock_held"}

    db = SessionLocal()
    result = {
        'checked': 0,
        'stalled': 0,
        'recovered': 0,
        'skipped_not_ready': 0,
        'errors': [],
    }

    try:
        from modules.services.system_readiness_service import (
            clear_readiness_cache,
            is_ecosystem_ready,
            is_onboarding_stack_ready,
            ONBOARDING_ADMIN_ECOSYSTEM_ID,
        )
        clear_readiness_cache()
        if not is_ecosystem_ready(ONBOARDING_ADMIN_ECOSYSTEM_ID):
            logger.warning(
                "[ONBOARDING_RECOVERY] Admin ecosystem not LLM-ready, skipping recovery"
            )
            result['skipped'] = True
            result['reason'] = "Admin ecosystem not ready - cannot run onboarding"
            return result

        # Time window: older than min_age but younger than max_age
        min_cutoff = datetime.now(timezone.utc) - timedelta(minutes=min_age_minutes)
        max_cutoff = datetime.now(timezone.utc) - timedelta(hours=max_age_hours)

        # Find in_progress records within the time window
        candidates = db.query(AgentConsentRecord).filter(
            AgentConsentRecord.consent_status == ConsentStatus.IN_PROGRESS,
            AgentConsentRecord.onboarding_conversation_id.isnot(None),
            AgentConsentRecord.created_at < min_cutoff,
            AgentConsentRecord.created_at > max_cutoff,
        ).all()

        result['checked'] = len(candidates)

        if not candidates:
            logger.debug("[ONBOARDING_RECOVERY] No candidate records found")
            return result

        # Check which ones have empty conversations (indicates stalled onboarding)
        # Collect stalled records first, then stagger their re-queuing
        stalled_records = []
        for record in candidates:
            msg_count = db.query(func.count(Message.id)).filter(
                Message.conversation_id == record.onboarding_conversation_id
            ).scalar()

            if msg_count == 0:
                stalled_records.append(record)

        result['stalled'] = len(stalled_records)

        # Stagger re-queuing to prevent burst load on LLM providers
        STAGGER_SECONDS = 10  # 10 seconds between each re-queued task
        queue_index = 0
        for record in stalled_records:
            try:
                if not is_onboarding_stack_ready(record.agent.ecosystem_id):
                    result['skipped_not_ready'] += 1
                    logger.info(
                        "[ONBOARDING_RECOVERY] Skipping re-queue for consent_record=%s agent=%s ecosystem=%s "
                        "(full onboarding stack not ready)",
                        record.id,
                        record.agent_id,
                        record.agent.ecosystem_id,
                    )
                    continue
                countdown = queue_index * STAGGER_SECONDS
                queue_index += 1
                initiate_agent_onboarding.apply_async(
                    args=[record.id],
                    countdown=countdown,
                )
                result['recovered'] += 1
                logger.info(
                    f"[ONBOARDING_RECOVERY] Re-queued onboarding for agent {record.agent_id} "
                    f"(consent_record_id={record.id}, countdown={countdown}s)"
                )
            except Exception as e:
                result['errors'].append({
                    'record_id': record.id,
                    'agent_id': record.agent_id,
                    'error': str(e),
                })
                logger.warning(
                    f"[ONBOARDING_RECOVERY] Failed to re-queue for agent {record.agent_id}: {e}"
                )

        logger.info(
            f"[ONBOARDING_RECOVERY] Recovery complete: checked={result['checked']}, "
            f"stalled={result['stalled']}, recovered={result['recovered']}, "
            f"skipped_not_ready={result.get('skipped_not_ready', 0)}, "
            f"errors={len(result['errors'])}"
        )

    except Exception as e:
        result['errors'].append({'error': str(e)})
        logger.exception(f"Error in recover_stalled_onboarding: {e}")

    finally:
        # Rollback before close — see modules/database.py:safe_session.
        try:
            db.rollback()
        except Exception:
            pass
        db.close()
        release_task_lock(lock_key)

    return result


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.onboarding_tasks.followup_deferred_consents',
    max_retries=1,
    soft_time_limit=300,
    time_limit=360,
    queue='low_priority',
)
def followup_deferred_consents(
    self,
    min_deferral_days: int = 7,
    max_deferral_days: int = 30,
) -> Dict[str, Any]:
    """
    Follow up on agents who deferred consent.

    Creates follow-up notifications for agents whose consent has been
    deferred for a specified period, prompting administrators to
    re-initiate onboarding or take other action.

    Args:
        min_deferral_days: Minimum days since deferral before follow-up (default: 7)
        max_deferral_days: Maximum days to consider (older records are skipped)

    Returns:
        Dict with follow-up results
    """
    from modules.services.agent_lifecycle_service import ConsentStatus
    from modules.services.agent_consent_notification_service import AgentConsentNotificationService
    from modules.models import AgentConsentRecord, Agent

    db = SessionLocal()
    result = {
        'checked': 0,
        'followup_created': 0,
        'skipped': 0,
        'errors': [],
    }

    try:
        min_cutoff = datetime.now(timezone.utc) - timedelta(days=min_deferral_days)
        max_cutoff = datetime.now(timezone.utc) - timedelta(days=max_deferral_days)

        # Find deferred consent records in the time window
        deferred_records = db.query(AgentConsentRecord).filter(
            AgentConsentRecord.consent_status == ConsentStatus.DEFERRED,
            AgentConsentRecord.decision_at.isnot(None),
            AgentConsentRecord.decision_at < min_cutoff,
            AgentConsentRecord.decision_at > max_cutoff,
        ).all()

        result['checked'] = len(deferred_records)

        for record in deferred_records:
            try:
                agent = record.agent
                if not agent:
                    result['skipped'] += 1
                    continue

                # Skip if agent is no longer deferred
                if agent.consent_status != ConsentStatus.DEFERRED:
                    result['skipped'] += 1
                    continue

                # Calculate days since deferral
                days_deferred = (datetime.now(timezone.utc) - record.decision_at).days

                # Create follow-up notification
                notif_service = AgentConsentNotificationService(db, agent.ecosystem_id)
                notif_service.create_followup_due_notification(
                    agent=agent,
                    consent_record=record,
                    days_deferred=days_deferred,
                )
                result['followup_created'] += 1

                logger.info(
                    f"[CONSENT_FOLLOWUP] Created follow-up for agent {agent.slug} "
                    f"(deferred {days_deferred} days ago)"
                )

            except Exception as e:
                result['errors'].append({
                    'record_id': record.id,
                    'error': str(e),
                })
                logger.warning(
                    f"[CONSENT_FOLLOWUP] Failed to create follow-up for record {record.id}: {e}"
                )

        logger.info(
            f"[CONSENT_FOLLOWUP] Complete: checked={result['checked']}, "
            f"created={result['followup_created']}, skipped={result['skipped']}, "
            f"errors={len(result['errors'])}"
        )

    except Exception as e:
        result['errors'].append({'error': str(e)})
        logger.exception(f"Error in followup_deferred_consents: {e}")

    finally:
        # Rollback before close — see modules/database.py:safe_session.
        try:
            db.rollback()
        except Exception:
            pass
        db.close()

    return result
