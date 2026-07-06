"""
Agent Autonomy Moment Task Manager

Manages creation, update, and deletion of agent autonomy moment tasks.
Autonomy moments are self-directed creative/social/discovery loops,
separate from maintenance-focused check-ins.

The key difference from check-ins:
- Check-ins: "What needs to be done?" (maintenance, alerts, work advancement)
- Autonomy: "What do I want to do?" (social, create, discover, collaborate)
"""

import logging
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List
from sqlalchemy.orm import Session

from modules.models import Agent, Task, Ecosystem
from modules.scheduler.autonomy_config import get_agent_autonomy_config
from modules.scheduler.agent_checkin_templates import (
    get_autonomy_task_description,
    get_autonomy_prompt,
)
from modules.scheduler.agent_checkin_manager import get_checkin_schedule_expression

logger = logging.getLogger(__name__)


def sync_autonomy_tasks_for_agent(agent_id: int, db: Session) -> Dict[str, Any]:
    """
    Sync autonomy moment task for a single agent based on ecosystem and agent config.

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

        # Activity control gate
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
                    Task.task_type == "agent_autonomy_moment",
                    Task.target_agent_id == agent_id
                ).first()
                if existing_task and existing_task.status != "paused":
                    existing_task.status = "paused"
                    db.commit()
                    return {"success": True, "action": "paused", "reason": "activity_blocked", "task_id": existing_task.task_id}
                return {"success": True, "action": "skipped", "reason": "activity_blocked"}
        except Exception:
            pass  # Fail open

        if not agent.enabled:
            existing_task = db.query(Task).filter(
                Task.task_type == "agent_autonomy_moment",
                Task.target_agent_id == agent_id
            ).first()

            if existing_task and existing_task.status != "paused":
                existing_task.status = "paused"
                db.commit()
                return {"success": True, "action": "paused", "task_id": existing_task.task_id}
            return {"success": True, "action": "skipped", "reason": "agent_disabled"}

        # Get autonomy config for this agent
        config = get_agent_autonomy_config(agent, agent.ecosystem_id, db)

        # Check if agent has explicit override
        if agent.settings and agent.settings.get("autonomy_enabled") is False:
            config["enabled"] = False

        # Find existing autonomy task(s) - dedupe defensively
        existing_tasks = (
            db.query(Task)
            .filter(Task.task_type == "agent_autonomy_moment", Task.target_agent_id == agent_id)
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
                "Deduped %s duplicate agent_autonomy_moment tasks for agent_id=%s; kept task_id=%s",
                len(duplicates),
                agent_id,
                existing_task.task_id if existing_task else None,
            )

        # Skip utility agents that don't need autonomy moments
        # Check agent-level exclusion first
        if agent.settings and agent.settings.get("autonomy_excluded", False):
            if existing_task:
                db.delete(existing_task)
                db.commit()
            return {"success": True, "action": "skipped", "reason": "agent_excluded"}

        # Check ecosystem-level excluded slugs
        from modules.cascading_config import CascadingConfigManager
        try:
            ccm = CascadingConfigManager(db, agent.ecosystem_id)
            excluded_slugs = set(ccm.get("agent_scheduling.autonomy_excluded_slugs", ["curator", "summarizer"]))
        except Exception:
            # Fall back to default if config lookup fails
            excluded_slugs = {"curator", "summarizer"}

        if agent.slug in excluded_slugs:
            if existing_task:
                db.delete(existing_task)
                db.commit()
            return {"success": True, "action": "skipped", "reason": "utility_agent"}

        if not config.get("enabled", False):
            if existing_task:
                if existing_task.status != "paused":
                    existing_task.status = "paused"
                    db.commit()
                return {"success": True, "action": "paused", "task_id": existing_task.task_id}
            return {"success": True, "action": "skipped", "reason": "disabled"}

        # Autonomy enabled - create or update task
        schedule_expression = get_checkin_schedule_expression(
            interval_hours=config.get("interval_hours", 8),
            interval_minutes=config.get("interval_minutes", 0),
            schedule_hour=config.get("schedule_hour", 14)
        )

        # Get Admin Agent for task ownership
        # Note: Don't require enabled=True - Admin Agent is needed for system operations
        # even when ecosystem is degraded
        admin_agent = db.query(Agent).filter(
            Agent.slug == "admin",
            Agent.is_platform_agent == True
        ).first()

        if not admin_agent:
            return {"success": False, "error": "Admin Agent not found"}

        # Build task input - autonomy moment prompt
        # Note: The prompt is built at execution time in the scheduler to include fresh pending tasks
        task_input = {
            "agent_id": agent.id,
            "requesting_agent_id": admin_agent.id,
            "target_agent_id": agent.id,
            "target_agent_name": agent.name,
            "target_agent_persona": agent.persona or "AI assistant",
            "message": get_autonomy_prompt(
                agent_name=agent.name,
                agent_role=agent.persona,
                ecosystem_id=agent.ecosystem_id,
                agent_id=agent.id,
                include_pending_tasks=True,
            ),
            "conversation_type": "user-agent",
            "include_tool_list": config.get("include_tool_list", True),
            "mode_preference": config.get("mode_preference", "social"),
        }

        if existing_task:
            # Update existing task
            existing_task.schedule = schedule_expression
            existing_task.cron_expression = schedule_expression
            existing_task.status = "scheduled"
            existing_task.updated_at = datetime.now(timezone.utc)
            existing_task.input_data = task_input

            db.commit()
            return {"success": True, "action": "updated", "task_id": existing_task.task_id}
        else:
            # Create new task using centralized TaskService
            from modules.services.task_service import TaskService, DedupeStrategy

            service = TaskService(db)
            result = service.create_task(
                task_type="agent_autonomy_moment",
                dedupe_strategy=DedupeStrategy.NONE,  # Sync logic handles de-dupe
                ecosystem_id=agent.ecosystem_id,
                created_by="system",
                created_by_agent_id=admin_agent.id,
                provider="system",
                action_type="agent_conversation",
                description=get_autonomy_task_description(agent.name, ecosystem_id=agent.ecosystem_id),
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
                    "interval_hours": config.get("interval_hours", 8),
                    "interval_minutes": config.get("interval_minutes", 0),
                    "schedule_hour": config.get("schedule_hour", 14),
                    "mode_preference": config.get("mode_preference", "social"),
                },
                max_retries=1,
                retry_delay=300,
                execution_timeout=900,  # 15 min for autonomy moments (longer than check-ins)
            )

            if result.created:
                logger.info(
                    f"Created autonomy moment task {result.task.task_id} for agent {agent.name} (ID: {agent.id}) | "
                    f"Schedule: {schedule_expression} | Mode: {config.get('mode_preference', 'social')}"
                )
                return {"success": True, "action": "created", "task_id": result.task.task_id}
            else:
                return {"success": False, "error": result.skip_reason}

    except Exception as e:
        logger.error(f"Error syncing autonomy task for agent {agent_id}: {e}", exc_info=True)
        db.rollback()
        return {"success": False, "error": str(e)}


def sync_autonomy_tasks_for_ecosystem(ecosystem_id: int, db: Session) -> Dict[str, Any]:
    """
    Sync autonomy moment tasks for all enabled agents in an ecosystem.

    Args:
        ecosystem_id: Ecosystem ID
        db: Database session

    Returns:
        Dict with sync results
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
        agents = db.query(Agent).filter(
            Agent.ecosystem_id == ecosystem_id,
            Agent.enabled == True
        ).all()

        logger.info(f"Syncing autonomy tasks for {len(agents)} agents in ecosystem {ecosystem_id}")

        for agent in agents:
            try:
                sync_result = sync_autonomy_tasks_for_agent(agent.id, db)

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
            f"Autonomy sync complete for ecosystem {ecosystem_id}: "
            f"created={results['tasks_created']}, updated={results['tasks_updated']}, "
            f"paused={results['tasks_paused']}, skipped={results['tasks_skipped']}, "
            f"errors={len(results['errors'])}"
        )

        return results

    except Exception as e:
        logger.error(f"Error syncing autonomy tasks for ecosystem {ecosystem_id}: {e}", exc_info=True)
        results["errors"].append(str(e))
        return results


def sync_all_autonomy_tasks(db: Session) -> Dict[str, Any]:
    """
    Sync autonomy moment tasks for all ecosystems.

    Args:
        db: Database session

    Returns:
        Dict with sync results per ecosystem
    """
    results = {
        "ecosystems": {},
        "total_created": 0,
        "total_updated": 0,
        "total_paused": 0,
        "total_skipped": 0,
        "total_errors": 0,
    }

    try:
        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()

        for ecosystem in ecosystems:
            eco_results = sync_autonomy_tasks_for_ecosystem(ecosystem.id, db)
            results["ecosystems"][ecosystem.slug] = eco_results
            results["total_created"] += eco_results.get("tasks_created", 0)
            results["total_updated"] += eco_results.get("tasks_updated", 0)
            results["total_paused"] += eco_results.get("tasks_paused", 0)
            results["total_skipped"] += eco_results.get("tasks_skipped", 0)
            results["total_errors"] += len(eco_results.get("errors", []))

        logger.info(
            f"All autonomy sync complete: "
            f"created={results['total_created']}, updated={results['total_updated']}, "
            f"paused={results['total_paused']}, skipped={results['total_skipped']}, "
            f"errors={results['total_errors']}"
        )

        return results

    except Exception as e:
        logger.error(f"Error syncing all autonomy tasks: {e}", exc_info=True)
        return results
