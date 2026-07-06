"""
Campaign Celery Tasks

Background tasks for campaign orchestration including:
- Phase deadline monitoring
- Agent check-ins
- External provider sync
- Scheduled phase transitions

Note: These tasks check for active campaigns before executing.
If no campaigns exist, they skip execution to save resources.
"""

import logging
from datetime import datetime, timezone, date, timedelta
from typing import Optional

from celery import shared_task
from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.database_rls import rls_ecosystem_context
from modules.models import (
    Agent,
    Campaign,
    CampaignPhase,
    CampaignAgentAssignment,
    CampaignExecution,
    CampaignActivity,
    Task,
)
from modules.campaign_providers import get_internal_campaign_client

logger = logging.getLogger(__name__)


def has_active_campaigns(db: Session) -> bool:
    """Check if any active/scheduled campaigns exist."""
    return db.query(Campaign).filter(
        Campaign.status.in_(["active", "scheduled"])
    ).count() > 0


@shared_task(name="campaign.check_phase_deadlines")
def check_campaign_phase_deadlines():
    """
    Check for phases past deadline and emit warnings.

    Runs periodically to identify:
    - Phases past planned_end_date that are still in progress
    - Campaigns past target_end_date that aren't completed
    """
    db: Session = SessionLocal()
    try:
        # Skip if no active campaigns
        if not has_active_campaigns(db):
            logger.debug("No active campaigns, skipping deadline check")
            return {"status": "skipped", "reason": "No active campaigns"}

        today = date.today()

        # Find phases past deadline
        overdue_phases = (
            db.query(CampaignPhase)
            .filter(
                CampaignPhase.status == "in_progress",
                CampaignPhase.planned_end_date < today,
            )
            .all()
        )

        for phase in overdue_phases:
            days_overdue = (today - phase.planned_end_date).days

            # Log activity
            activity = CampaignActivity(
                campaign_id=phase.campaign_id,
                phase_id=phase.id,
                activity_type="deadline_warning",
                new_value=f"Phase '{phase.name}' is {days_overdue} days past deadline",
                activity_metadata={
                    "planned_end_date": phase.planned_end_date.isoformat(),
                    "days_overdue": days_overdue,
                },
            )
            db.add(activity)

            logger.warning(
                f"Campaign {phase.campaign_id} phase {phase.id} '{phase.name}' "
                f"is {days_overdue} days past deadline"
            )

        # Find campaigns past target date
        overdue_campaigns = (
            db.query(Campaign)
            .filter(
                Campaign.status.in_(["active", "scheduled"]),
                Campaign.target_end_date < today,
            )
            .all()
        )

        for campaign in overdue_campaigns:
            days_overdue = (today - campaign.target_end_date).days

            activity = CampaignActivity(
                campaign_id=campaign.id,
                activity_type="campaign_deadline_warning",
                new_value=f"Campaign '{campaign.name}' is {days_overdue} days past target end date",
                activity_metadata={
                    "target_end_date": campaign.target_end_date.isoformat(),
                    "days_overdue": days_overdue,
                },
            )
            db.add(activity)

            logger.warning(
                f"Campaign {campaign.id} '{campaign.name}' "
                f"is {days_overdue} days past target end date"
            )

        db.commit()

        return {
            "status": "success",
            "overdue_phases": len(overdue_phases),
            "overdue_campaigns": len(overdue_campaigns),
        }

    except Exception as e:
        logger.exception(f"Error checking phase deadlines: {e}")
        db.rollback()
        raise

    finally:
        db.close()


@shared_task(name="campaign.execute_agent_checkin")
def execute_campaign_phase_checkin(
    campaign_id: int,
    phase_id: int,
    agent_id: int,
    ecosystem_id: int,
):
    """
    Trigger an agent check-in for campaign phase work.

    Creates a task that prompts the agent to:
    1. Report progress on their current phase
    2. Update campaign status using their MCP tools
    3. Log any blockers or issues
    4. Advance the phase if work is complete
    """
    import uuid

    db: Session = SessionLocal()
    try:
        # Get assignment
        assignment = (
            db.query(CampaignAgentAssignment)
            .filter(
                CampaignAgentAssignment.campaign_id == campaign_id,
                CampaignAgentAssignment.agent_id == agent_id,
            )
            .first()
        )

        if not assignment:
            logger.warning(
                f"No assignment found for agent {agent_id} on campaign {campaign_id}"
            )
            return {"status": "skipped", "reason": "no_assignment"}

        # Get agent, phase, and campaign details
        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        phase = db.query(CampaignPhase).filter(CampaignPhase.id == phase_id).first()
        campaign = db.query(Campaign).filter(Campaign.id == campaign_id).first()

        if not agent or not phase or not campaign:
            return {"status": "error", "reason": "not_found"}

        # Check if agent is enabled
        if not agent.enabled:
            logger.info(f"Skipping check-in for disabled agent {agent_id}")
            return {"status": "skipped", "reason": "agent_disabled"}

        # Check quota before creating check-in task
        from modules.resource_management.quota_manager import QuotaManager
        from modules.resource_management.action_costs import get_action_cost_service, ActionType

        cost_service = get_action_cost_service()
        action_cost = cost_service.get_action_cost(
            ecosystem_id, ActionType.SCHEDULED_TASK.value, db=db
        )

        quota_manager = QuotaManager(db)
        quota_check = quota_manager.check_action_allowed_sync(
            agent_id=agent_id,
            action_type=ActionType.SCHEDULED_TASK.value,
            context={"campaign_id": campaign_id, "phase_id": phase_id},
            estimated_cost=action_cost.cost,
        )

        if not quota_check.allowed:
            logger.info(
                f"Skipping check-in for agent {agent_id} due to quota: {quota_check.reason}",
                extra={
                    "agent_id": agent_id,
                    "campaign_id": campaign_id,
                    "remaining_quota": quota_check.remaining_quota,
                    "category": "quota",
                }
            )
            return {
                "status": "skipped",
                "reason": "quota_exceeded",
                "quota_reason": quota_check.reason,
                "retry_after": quota_check.retry_after,
            }

        # Update last check-in time
        assignment.last_checkin_at = datetime.now(timezone.utc)

        # Log check-in activity
        activity = CampaignActivity(
            campaign_id=campaign_id,
            phase_id=phase_id,
            activity_type="agent_checkin_triggered",
            actor_agent_id=agent_id,
            activity_metadata={
                "assignment_id": assignment.id,
                "role": assignment.role,
            },
        )
        db.add(activity)
        db.commit()

        # Build check-in prompt for the agent
        checkin_message = _build_checkin_prompt(
            agent=agent,
            campaign=campaign,
            phase=phase,
            assignment=assignment,
        )

        # Create a task to trigger a conversation with the agent
        # This uses the same pattern as trigger_task_recovery
        # conversation_type must be "user-agent" for single-agent conversations
        checkin_task = Task(
            task_id=str(uuid.uuid4()),
            ecosystem_id=ecosystem_id,
            created_by="system",
            provider="system",
            action_type="campaign_checkin",
            target_agent_id=agent_id,
            function_name="execute_agent_task",
            task_type="agent_task",
            task_category="campaigns",
            description=f"Campaign check-in: {campaign.name} - {phase.name}",
            input_data={
                "agent_id": agent_id,
                "message": checkin_message,
                "conversation_type": "user-agent",  # Standard single-agent conversation
                "priority": "normal",
                "campaign_id": campaign_id,
                "phase_id": phase_id,
            },
            status="scheduled",
            next_run=datetime.now(timezone.utc),
            scheduled_for=datetime.now(timezone.utc),
            priority=5,  # Normal priority
            max_retries=2,
        )

        db.add(checkin_task)
        db.commit()

        # Deduct action points for scheduling the task
        deduction_result = quota_manager.deduct_action_points(
            agent_id=agent_id,
            action_type=ActionType.SCHEDULED_TASK.value,
            cost=action_cost.cost,
            action_details={
                "task_type": "campaign_checkin",
                "campaign_id": campaign_id,
                "phase_id": phase_id,
            },
        )

        logger.info(
            f"Created check-in task for agent {agent.slug} on campaign '{campaign.name}' "
            f"phase '{phase.name}'",
            extra={
                "points_deducted": deduction_result.get("points_deducted", 0),
                "remaining_quota": deduction_result.get("remaining_quota"),
            }
        )

        return {
            "status": "success",
            "agent_id": agent_id,
            "agent_slug": agent.slug,
            "campaign_id": campaign_id,
            "phase_id": phase_id,
            "task_id": checkin_task.task_id,
            "points_deducted": deduction_result.get("points_deducted", 0),
        }

    except Exception as e:
        logger.exception(f"Error executing agent check-in: {e}")
        db.rollback()
        raise

    finally:
        db.close()


def _build_checkin_prompt(
    agent: "Agent",
    campaign: Campaign,
    phase: CampaignPhase,
    assignment: CampaignAgentAssignment,
) -> str:
    """
    Build a check-in prompt for an agent assigned to a campaign phase.

    The prompt reminds the agent of their current work and encourages them
    to use their campaign MCP tools to report progress.
    """
    # Calculate phase progress
    phase_start = phase.actual_start_date or phase.planned_start_date
    phase_end = phase.planned_end_date
    days_in_phase = 0
    if phase_start:
        days_in_phase = (date.today() - phase_start).days

    # Build deliverables list from phase description
    deliverables_hint = ""
    if phase.description:
        deliverables_hint = f"\n**Phase objective:** {phase.description[:300]}"

    prompt = f"""## Campaign Check-in: {campaign.name}

Hello {agent.name}! This is your scheduled check-in for the **{phase.name}** phase.

**Campaign:** {campaign.name}
**Current Phase:** {phase.name} (Phase {phase.sequence_order})
**Phase Status:** {phase.status}
**Your Role:** {assignment.role}
**Days in Phase:** {days_in_phase}
{deliverables_hint}

---

### What to do now:

1. **Review your progress** on this phase's objectives
2. **Log progress** using `log_progress` with a brief status update
3. **Report any blockers** that are slowing you down
4. **Advance the phase** if the work is complete (use `complete_phase` or `advance_phase`)

### Available Campaign Tools:

- `get_campaign` - Review full campaign details
- `get_current_phase` - Check current phase status
- `log_progress` - Log a progress update
- `create_artifact` - Record deliverables you've created
- `complete_phase` - Mark this phase as complete when done
- `advance_phase` - Move to the next phase

---

Please provide a brief update on your progress. If you've completed this phase's work,
use the appropriate tools to advance the campaign. If you're blocked, describe what's
preventing progress.
"""

    return prompt


@shared_task(name="campaign.process_scheduled_transitions")
def process_scheduled_phase_transitions():
    """
    Process phases with scheduled gate transitions.

    Checks for phases with gate_type='scheduled' whose scheduled time has passed
    and automatically transitions them.
    """
    db: Session = SessionLocal()
    try:
        # Skip if no active campaigns
        if not has_active_campaigns(db):
            logger.debug("No active campaigns, skipping scheduled transitions")
            return {"status": "skipped", "reason": "No active campaigns"}

        now = datetime.now(timezone.utc)
        today = date.today()
        transitions_processed = 0

        # Find phases with scheduled gates that should trigger
        scheduled_phases = (
            db.query(CampaignPhase)
            .filter(
                CampaignPhase.status == "pending",
                CampaignPhase.gate_type == "scheduled",
            )
            .all()
        )

        for phase in scheduled_phases:
            gate_config = phase.gate_config or {}
            scheduled_at = gate_config.get("scheduled_at")

            if not scheduled_at:
                continue

            # Parse scheduled time
            try:
                if isinstance(scheduled_at, str):
                    if "T" in scheduled_at:
                        # Full datetime
                        scheduled_dt = datetime.fromisoformat(scheduled_at.replace("Z", "+00:00"))
                        if now >= scheduled_dt:
                            _transition_phase(db, phase, "scheduled")
                            transitions_processed += 1
                    else:
                        # Date only
                        scheduled_date = date.fromisoformat(scheduled_at)
                        if today >= scheduled_date:
                            _transition_phase(db, phase, "scheduled")
                            transitions_processed += 1
            except (ValueError, TypeError) as e:
                logger.warning(f"Invalid scheduled_at format for phase {phase.id}: {e}")
                continue

        db.commit()

        logger.info(f"Processed {transitions_processed} scheduled phase transitions")

        return {
            "status": "success",
            "transitions_processed": transitions_processed,
        }

    except Exception as e:
        logger.exception(f"Error processing scheduled transitions: {e}")
        db.rollback()
        raise

    finally:
        db.close()


@shared_task(name="campaign.process_agent_checkins")
def process_campaign_agent_checkins():
    """
    Process pending agent check-ins for all campaigns.

    Finds agents with checkin_enabled=True whose last check-in
    was longer ago than their checkin_interval_hours.
    """
    # Skip cheaply when the shared LLM backbone is account-down — check-ins
    # queue LLM-backed phase prompts; firing them at an open provider circuit
    # just churns failures until the next tick re-runs once it closes.
    from modules.tasks._llm_gate import skip_if_backbone_down
    _gate = skip_if_backbone_down("CAMPAIGN.process_agent_checkins")
    if _gate is not None:
        return _gate

    db: Session = SessionLocal()
    try:
        # Skip if no active campaigns
        if not has_active_campaigns(db):
            logger.debug("No active campaigns, skipping agent checkins")
            return {"status": "skipped", "reason": "No active campaigns"}

        now = datetime.now(timezone.utc)
        checkins_scheduled = 0

        # Find assignments needing check-in
        assignments = (
            db.query(CampaignAgentAssignment)
            .join(CampaignPhase, CampaignAgentAssignment.phase_id == CampaignPhase.id)
            .filter(
                CampaignAgentAssignment.checkin_enabled == True,  # noqa: E712
                CampaignPhase.status == "in_progress",
            )
            .all()
        )

        for assignment in assignments:
            # Calculate if check-in is due
            interval = timedelta(hours=assignment.checkin_interval_hours)
            last_checkin = assignment.last_checkin_at

            if last_checkin:
                next_checkin = last_checkin + interval
                if now < next_checkin:
                    continue  # Not yet due

            # Get campaign for ecosystem_id
            campaign = (
                db.query(Campaign)
                .filter(Campaign.id == assignment.campaign_id)
                .first()
            )

            if not campaign:
                continue

            # Schedule check-in task
            execute_campaign_phase_checkin.delay(
                campaign_id=assignment.campaign_id,
                phase_id=assignment.phase_id,
                agent_id=assignment.agent_id,
                ecosystem_id=campaign.ecosystem_id,
            )

            checkins_scheduled += 1

        logger.info(f"Scheduled {checkins_scheduled} agent check-ins")

        return {
            "status": "success",
            "checkins_scheduled": checkins_scheduled,
        }

    except Exception as e:
        logger.exception(f"Error processing agent check-ins: {e}")
        raise

    finally:
        db.close()


@shared_task(name="campaign.sync_external_campaign")
def sync_external_campaign(campaign_id: int, ecosystem_id: int):
    """
    Sync a campaign's state with its external provider.

    Pulls latest data from external provider (Linear, Jira, GitHub, etc.)
    and updates local state.
    """
    db: Session = SessionLocal()
    try:
        with rls_ecosystem_context(ecosystem_id):
            return _sync_external_campaign_impl(db, campaign_id, ecosystem_id)
    finally:
        db.close()


def _sync_external_campaign_impl(db: Session, campaign_id: int, ecosystem_id: int):
    """Implementation of sync_external_campaign (runs within RLS context)."""
    try:
        campaign = (
            db.query(Campaign)
            .filter(
                Campaign.id == campaign_id,
                Campaign.ecosystem_id == ecosystem_id,
            )
            .first()
        )

        if not campaign:
            return {"status": "error", "reason": "campaign_not_found"}

        if not campaign.external_provider or campaign.sync_status == "local_only":
            return {"status": "skipped", "reason": "no_external_provider"}

        # Get the appropriate provider client
        from modules.campaign_providers import get_campaign_client

        try:
            client = get_campaign_client(
                provider_name=campaign.external_provider,
                ecosystem_id=ecosystem_id,
                db=db,
            )
        except (ValueError, NotImplementedError) as e:
            logger.warning(f"Cannot sync campaign {campaign_id}: {e}")
            return {"status": "error", "reason": str(e)}

        # TODO: Implement actual sync when external providers are ready
        # For now, log that sync was attempted

        logger.info(
            f"Sync requested for campaign {campaign_id} "
            f"(provider: {campaign.external_provider})"
        )

        activity = CampaignActivity(
            campaign_id=campaign_id,
            activity_type="sync_attempted",
            activity_metadata={
                "provider": campaign.external_provider,
                "external_id": campaign.external_id,
            },
        )
        db.add(activity)
        db.commit()

        return {
            "status": "pending",
            "reason": "external_provider_not_implemented",
            "provider": campaign.external_provider,
        }

    except Exception as e:
        logger.exception(f"Error syncing campaign {campaign_id}: {e}")
        raise


def _transition_phase(db: Session, phase: CampaignPhase, trigger: str):
    """Helper to transition a phase to in_progress."""
    old_status = phase.status
    phase.status = "in_progress"
    phase.actual_start_date = date.today()

    activity = CampaignActivity(
        campaign_id=phase.campaign_id,
        phase_id=phase.id,
        activity_type="phase_auto_transitioned",
        old_value=old_status,
        new_value="in_progress",
        activity_metadata={"trigger": trigger},
    )
    db.add(activity)

    logger.info(
        f"Auto-transitioned phase {phase.id} '{phase.name}' "
        f"from {old_status} to in_progress (trigger: {trigger})"
    )
