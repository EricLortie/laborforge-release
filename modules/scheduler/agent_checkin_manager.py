"""
Agent Check-In Task Manager

Manages creation, update, and deletion of agent check-in tasks based on
ecosystem and agent-level configuration.
"""

import logging
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List
from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import Agent, Task, Ecosystem
from modules.scheduler.checkin_config import get_agent_checkin_config
from modules.scheduler.agent_checkin_templates import (
    get_checkin_task_description,
    get_admin_initiation_prompt
)

logger = logging.getLogger(__name__)


def get_checkin_cron_expression(interval_hours: int, schedule_hour: int = 9) -> str:
    """
    Convert interval_hours to cron expression.
    
    Args:
        interval_hours: Hours between check-ins (1, 2, 3, 4, 6, 8, 12, 24)
                        Special: 0 means use interval_minutes from config (for rapid testing)
        schedule_hour: Hour of day to run (0-23, only used for daily intervals)
    
    Returns:
        Cron expression string
    """
    if interval_hours < 1:
        interval_hours = 24  # Default to daily
    
    if interval_hours == 24:
        # Daily at specified hour
        return f"0 {schedule_hour} * * *"
    elif interval_hours == 12:
        # Every 12 hours
        return f"0 */12 * * *"
    elif interval_hours == 8:
        # Every 8 hours
        return f"0 */8 * * *"
    elif interval_hours == 6:
        # Every 6 hours
        return f"0 */6 * * *"
    elif interval_hours == 4:
        # Every 4 hours
        return f"0 */4 * * *"
    elif interval_hours == 3:
        # Every 3 hours
        return f"0 */3 * * *"
    elif interval_hours == 2:
        # Every 2 hours
        return f"0 */2 * * *"
    elif interval_hours == 1:
        # Every hour
        return "0 * * * *"
    else:
        # For intervals > 24, fall back to daily at schedule_hour
        logger.warning(f"Interval {interval_hours} hours > 24, falling back to daily at {schedule_hour}:00")
        return f"0 {schedule_hour} * * *"


def get_checkin_schedule_expression(interval_hours: int = 24, interval_minutes: int = 0, schedule_hour: int = 9) -> str:
    """
    Get schedule expression for check-ins, supporting both cron and interval formats.
    
    For rapid testing, set interval_minutes > 0 to use minute-based intervals.
    
    Args:
        interval_hours: Hours between check-ins (used when interval_minutes=0)
        interval_minutes: Minutes between check-ins (takes priority if > 0)
        schedule_hour: Hour of day to run (for daily intervals)
    
    Returns:
        Schedule expression:
        - interval:Nm (minute-based interval for rapid testing)
        - <cron 5-field expression> (standard cron: minute hour day month day_of_week)

    NOTE: The scheduler expects raw crontab strings for cron schedules. Older code used a
    "cron:" prefix; the scheduler tolerates it for backward compatibility, but new tasks
    should store raw crontab strings.
    """
    if interval_minutes > 0:
        # Use minute-based interval for rapid testing
        return f"interval:{interval_minutes}m"
    else:
        # Use standard cron expression
        return get_checkin_cron_expression(interval_hours, schedule_hour)


def sync_checkin_tasks_for_agent(agent_id: int, db: Session) -> Dict[str, Any]:
    """
    Sync check-in task for a single agent based on ecosystem and agent config.
    
    Args:
        agent_id: Agent ID
        db: Database session
    
    Returns:
        Dict with sync results
    """
    try:
        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            return {"success": False, "error": f"Agent {agent_id} not found"}

        # Activity control gate: check-ins are autonomous scheduled work.
        try:
            from modules.activity_control.gates import check_activity_allowed
            decision = check_activity_allowed(
                db,
                ecosystem_id=int(agent.ecosystem_id),
                category="autonomous_tasks",
                agent_id=int(agent.id),
                conversation_id=None,
            )
            if not decision.allowed:
                existing_task = db.query(Task).filter(
                    Task.task_type == "agent_check_in",
                    Task.target_agent_id == agent_id
                ).first()
                if existing_task and existing_task.status != "paused":
                    existing_task.status = "paused"
                    db.commit()
                    return {"success": True, "action": "paused", "reason": "activity_blocked", "task_id": existing_task.task_id}
                return {"success": True, "action": "skipped", "reason": "activity_blocked"}
        except Exception:
            # Fail open: do not break check-in scheduling.
            pass

        if not agent.enabled:
            # Agent is disabled, pause any existing check-in task
            existing_task = db.query(Task).filter(
                Task.task_type == "agent_check_in",
                Task.target_agent_id == agent_id
            ).first()
            
            if existing_task and existing_task.status != "paused":
                existing_task.status = "paused"
                db.commit()
                return {"success": True, "action": "paused", "task_id": existing_task.task_id}
            return {"success": True, "action": "skipped", "reason": "agent_disabled"}
        
        # Get check-in config for this agent
        config = get_agent_checkin_config(agent, agent.ecosystem_id, db)
        
        # Check if agent has explicit override
        if agent.settings and agent.settings.get("checkin_enabled") is False:
            config["enabled"] = False
        
        # Find existing check-in task(s). Historically, duplicates could exist; dedupe defensively.
        existing_tasks = (
            db.query(Task)
            .filter(Task.task_type == "agent_check_in", Task.target_agent_id == agent_id)
            .order_by(Task.updated_at.desc().nullslast(), Task.created_at.desc().nullslast())
            .all()
        )
        existing_task = existing_tasks[0] if existing_tasks else None
        if len(existing_tasks) > 1:
            duplicates = existing_tasks[1:]
            for t in duplicates:
                db.delete(t)
            db.commit()
            logger.warning(
                "Deduped %s duplicate agent_check_in tasks for agent_id=%s; kept task_id=%s",
                len(duplicates),
                agent_id,
                existing_task.task_id if existing_task else None,
            )
        
        # Skip utility agents that don't need autonomous check-ins
        # Check agent-level exclusion first
        if agent.settings and agent.settings.get("checkin_excluded", False):
            if existing_task:
                db.delete(existing_task)
                db.commit()
            return {"success": True, "action": "skipped", "reason": "agent_excluded"}

        # Check ecosystem-level excluded slugs
        from modules.cascading_config import CascadingConfigManager
        try:
            ccm = CascadingConfigManager(db, agent.ecosystem_id)
            excluded_slugs = set(ccm.get("agent_scheduling.checkin_excluded_slugs", ["curator", "summarizer"]))
        except Exception:
            # Fall back to default if config lookup fails
            excluded_slugs = {"curator", "summarizer"}

        if agent.slug in excluded_slugs:
            if existing_task:
                db.delete(existing_task)
                db.commit()
            return {"success": True, "action": "skipped", "reason": "utility_agent"}

        # Reflex Instincts are reactive (invoked on demand with a typed input,
        # no conversation) — they must never run an autonomous self-reflection
        # check-in, which would burn a full LLM turn and produce output that
        # violates their constrained contract. Categorical so every reflex
        # instinct (current and future) is covered without a per-package flag.
        # See docs/architecture/INSTINCTS.md.
        from modules.services.instinct_service import instinct_reflex_kind
        if instinct_reflex_kind(agent) is not None:
            if existing_task:
                db.delete(existing_task)
                db.commit()
            return {"success": True, "action": "skipped", "reason": "reflex_instinct"}

        if not config.get("enabled", False):
            # Check-ins disabled - pause or remove task
            if existing_task:
                if existing_task.status != "paused":
                    existing_task.status = "paused"
                    db.commit()
                return {"success": True, "action": "paused", "task_id": existing_task.task_id}
            return {"success": True, "action": "skipped", "reason": "disabled"}
        
        # Check-ins enabled - create or update task
        # Use interval_minutes if set (for rapid testing), otherwise use interval_hours
        schedule_expression = get_checkin_schedule_expression(
            interval_hours=config.get("interval_hours", 24),
            interval_minutes=config.get("interval_minutes", 0),
            schedule_hour=config.get("schedule_hour", 9)
        )
        
        # Get Admin Agent for task ownership
        # Note: Don't require enabled=True - Admin Agent is needed for system operations
        # even when ecosystem is degraded
        admin_agent = db.query(Agent).filter(
            Agent.slug == "admin",
            Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
            Agent.is_platform_agent == True,
        ).first()

        if not admin_agent:
            return {"success": False, "error": "Admin Agent not found"}
        
        if existing_task:
            # Update existing task
            existing_task.schedule = schedule_expression
            existing_task.cron_expression = schedule_expression
            existing_task.status = "scheduled"
            existing_task.updated_at = datetime.now(timezone.utc)
            
            # Update input_data with current config
            existing_task.input_data = {
                # For check-ins, the agent that should RESPOND is the target agent.
                # Use metadata to record the initiator separately (admin agent / system).
                "agent_id": agent.id,
                "requesting_agent_id": admin_agent.id,
                "target_agent_id": agent.id,
                "target_agent_name": agent.name,
                "target_agent_persona": agent.persona or "AI assistant",
                "message": get_admin_initiation_prompt(
                    agent_id=agent.id,
                    agent_name=agent.name,
                    agent_persona=agent.persona or "AI assistant",
                    ecosystem_id=agent.ecosystem_id
                ),
                # Check-ins execute as a single-agent conversation topology.
                "conversation_type": "user-agent",
                "include_tool_list": config.get("include_tool_list", True)
            }
            
            db.commit()
            return {"success": True, "action": "updated", "task_id": existing_task.task_id}
        else:
            # Create new task using centralized TaskService
            from modules.services.task_service import TaskService, DedupeStrategy

            task_input = {
                # For check-ins, the agent that should RESPOND is the target agent.
                "agent_id": agent.id,
                "requesting_agent_id": admin_agent.id,
                "target_agent_id": agent.id,
                "target_agent_name": agent.name,
                "target_agent_persona": agent.persona or "AI assistant",
                "message": get_admin_initiation_prompt(
                    agent_id=agent.id,
                    agent_name=agent.name,
                    agent_persona=agent.persona or "AI assistant",
                    ecosystem_id=agent.ecosystem_id
                ),
                "conversation_type": "user-agent",
                "include_tool_list": config.get("include_tool_list", True)
            }

            service = TaskService(db)
            result = service.create_task(
                task_type="agent_check_in",
                dedupe_strategy=DedupeStrategy.NONE,  # Sync logic handles de-dupe
                ecosystem_id=agent.ecosystem_id,
                created_by="system",
                created_by_agent_id=admin_agent.id,
                provider="system",
                action_type="agent_conversation",
                description=get_checkin_task_description(agent.name, ecosystem_id=agent.ecosystem_id),
                input_data=task_input,
                scheduled_for=datetime.now(timezone.utc),
                schedule=schedule_expression,
                cron_expression=schedule_expression,
                priority="low",
                task_category="agent_operations",
                target_agent_id=agent.id,
                function_name="execute_agent_task",
                function_params={
                    "target_agent_id": agent.id,
                    "target_agent_name": agent.name,
                    "interval_hours": config.get("interval_hours", 24),
                    "interval_minutes": config.get("interval_minutes", 0),
                    "schedule_hour": config.get("schedule_hour", 9)
                },
                max_retries=1,
                retry_delay=300,
                execution_timeout=600,
            )

            if result.created:
                logger.info(
                    f"Created check-in task {result.task.task_id} for agent {agent.name} (ID: {agent.id}) | "
                    f"Schedule: {schedule_expression}"
                )
                return {"success": True, "action": "created", "task_id": result.task.task_id}
            else:
                return {"success": False, "error": result.skip_reason}
    
    except Exception as e:
        logger.error(f"Error syncing check-in task for agent {agent_id}: {e}", exc_info=True)
        db.rollback()
        return {"success": False, "error": str(e)}


def sync_checkin_tasks_for_ecosystem(ecosystem_id: int, db: Session) -> Dict[str, Any]:
    """
    Sync check-in tasks for all enabled agents in an ecosystem.
    
    Args:
        ecosystem_id: Ecosystem ID
        db: Database session
    
    Returns:
        Dict with sync results (counts of created, updated, paused, skipped)
    """
    results = {
        "ecosystem_id": ecosystem_id,
        "tasks_created": 0,
        "tasks_updated": 0,
        "tasks_paused": 0,
        "tasks_skipped": 0,
        "errors": []
    }
    
    try:
        # Get all enabled agents in ecosystem
        agents = db.query(Agent).filter(
            Agent.ecosystem_id == ecosystem_id,
            Agent.enabled == True
        ).all()
        
        logger.info(f"Syncing check-in tasks for {len(agents)} agents in ecosystem {ecosystem_id}")
        
        for agent in agents:
            try:
                sync_result = sync_checkin_tasks_for_agent(agent.id, db)
                
                if sync_result.get("success"):
                    action = sync_result.get("action", "unknown")
                    if action == "created":
                        results["tasks_created"] += 1
                    elif action == "updated":
                        results["tasks_updated"] += 1
                    elif action == "paused":
                        results["tasks_paused"] += 1
                    elif action == "skipped":
                        results["tasks_skipped"] += 1
                else:
                    error_msg = f"Agent {agent.id} ({agent.name}): {sync_result.get('error', 'Unknown error')}"
                    results["errors"].append(error_msg)
                    logger.error(error_msg)
            
            except Exception as e:
                error_msg = f"Agent {agent.id} ({agent.name}): {str(e)}"
                results["errors"].append(error_msg)
                logger.error(error_msg, exc_info=True)
        
        logger.info(
            f"Check-in sync complete for ecosystem {ecosystem_id}: "
            f"created={results['tasks_created']}, updated={results['tasks_updated']}, "
            f"paused={results['tasks_paused']}, skipped={results['tasks_skipped']}, "
            f"errors={len(results['errors'])}"
        )
        
        return results
    
    except Exception as e:
        logger.error(f"Error syncing check-in tasks for ecosystem {ecosystem_id}: {e}", exc_info=True)
        results["errors"].append(str(e))
        return results

