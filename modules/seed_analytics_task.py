"""
Seed System Analytics Collection Task

Creates a daily scheduled task for the Admin Agent to collect and analyze
platform analytics autonomously.

This enables the Admin Agent to:
1. Monitor platform health (conversations, agents, users, costs)
2. Identify trends and anomalies
3. Take proactive action (alerts, tasks, reports)
4. Build institutional knowledge via memory

Created: 2025-11-04
"""

import logging
from datetime import datetime, timezone
from sqlalchemy.orm import Session

from modules.models import Task, Agent
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


# Analytics collection prompt template
# NOTE: Intent-based prompt. Tool details come from schemas automatically.
ANALYTICS_COLLECTION_PROMPT = """Perform daily platform analytics collection and review.

**PROCESS:**

1. **COLLECT** - Gather comprehensive metrics:
   - Platform-wide stats (conversations, agents, users, costs)
   - Per-ecosystem breakdown
   - Top agents by activity
   - Agent availability and workload distribution

2. **ANALYZE** - Review and identify:
   - Trends (growing, declining, stable)
   - Anomalies (cost spikes, error increases, low activity)
   - How today compares to yesterday (check your memory)
   - Overall system health assessment

3. **ACT** - Take appropriate actions:
   - **Always**: Save key findings to memory (category: "analytics_reflection", importance: 0.8-0.9)
   - **If issues found**: Create follow-up tasks for investigation
   - **If critical**: Send alerts to admins (error rate >5%, cost spike >25%)
   - **Recommended**: Generate a daily analytics report

**RESPOND WITH:**
1. **Data Collected** (2-3 sentences)
2. **Key Findings** (3-5 bullet points)
3. **System Health** (Healthy/Warning/Critical)
4. **Actions Taken** (tool calls and results)
5. **Recommendations** (what to monitor)

**PRINCIPLES:**
- Act when valuable, don't create busywork
- Prioritize safety and stability
- Build institutional knowledge via memory
- Compare to historical data for context
"""


def _get_analytics_prompt(db: Session) -> str:
    """Get analytics prompt from cascading config (with fallback)."""
    try:
        from modules.cascading_config import CascadingConfigManager
        config_manager = CascadingConfigManager(db)
        prompt_template = config_manager.get_system_prompt_template(
            template_key="system_task.analytics_collection",
            ecosystem_id=ADMIN_ECOSYSTEM_ID  # System ecosystem
        )
        if prompt_template:
            return prompt_template
    except Exception as e:
        logger.warning(f"Failed to get analytics prompt from cascading config, using fallback: {e}")
    return ANALYTICS_COLLECTION_PROMPT  # Fallback


def seed_system_analytics_task(db: Session) -> dict:
    """
    Create a daily scheduled task for the Admin Agent to collect analytics.
    
    This task runs daily at 2 AM (non-peak hours) and prompts the Admin Agent
    to autonomously:
    1. Collect platform, ecosystem, and agent analytics
    2. Analyze the data and identify patterns/anomalies
    3. Take action (save insights, create tasks, send alerts, generate reports)
    
    Args:
        db: Database session
    
    Returns:
        Dict with task creation status and task_id
    """
    try:
        logger.info("[SEED_ANALYTICS_TASK] Starting analytics task seeding")
        
        # Get Admin agent (agent_id=1, ecosystem_id=ADMIN_ECOSYSTEM_ID)
        admin_agent = db.query(Agent).filter(
            Agent.slug == "admin",
            Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID
        ).first()
        
        if not admin_agent:
            error_msg = "Admin agent not found - cannot create analytics task"
            logger.error(f"[SEED_ANALYTICS_TASK] {error_msg}")
            return {
                "status": "error",
                "error": error_msg
            }
        
        logger.info(
            f"[SEED_ANALYTICS_TASK] Found Admin Agent: ID={admin_agent.id}, "
            f"Name={admin_agent.name}"
        )

        # Create task using centralized TaskService with deterministic ID
        from modules.services.task_service import TaskService, DedupeStrategy

        # Deterministic task_id for idempotency
        task_id = "analytics_daily_platform"
        cron = "interval:24h"

        service = TaskService(db)
        result = service.create_task(
            task_id=task_id,
            task_type="analytics_collection",
            dedupe_strategy=DedupeStrategy.TASK_ID,  # Use deterministic ID for idempotency
            ecosystem_id=ADMIN_ECOSYSTEM_ID,
            created_by="system",
            provider="system",
            action_type="agent_conversation",
            description="Daily platform analytics collection: Autonomous monitoring of platform health, performance, costs, and trends",
            target_agent_id=admin_agent.id,
            schedule=cron,
            cron_expression=cron,
            function_name="execute_agent_task",
            task_category="system_operations",
            priority="normal",
            input_data={
                "agent_id": admin_agent.id,
                "message": _get_analytics_prompt(db),  # Use "message" for consistency with other agent tasks
                "reflection_enabled": True,
                "task_type": "analytics_collection",
                "metadata": {
                    "description": "Daily platform analytics collection and analysis",
                    "auto_generated": True,
                    "system_task": True,
                    "requires_tools": [
                        "collect_platform_analytics",
                        "collect_all_ecosystem_analytics",
                        "collect_all_agent_analytics",
                        "save_agent_memory",
                        "recall_agent_memory",
                        "create_agent_task",
                        "send_notification",
                        "author_document"
                    ],
                    "expected_duration_seconds": 60,
                    "cost_estimate_cents": 1,
                    "created_by": "seed_analytics_task",
                    "seeded_at": datetime.now(timezone.utc).isoformat()
                }
            },
        )

        if result.skipped:
            logger.info(
                f"[SEED_ANALYTICS_TASK] Analytics task already exists: "
                f"task_id={result.task.task_id if result.task else task_id}"
            )
            return {
                "status": "skipped",
                "reason": "task_already_exists",
                "task_id": result.task.task_id if result.task else task_id
            }

        if not result.created or not result.task:
            raise Exception(f"Failed to create task: {result.skip_reason}")

        analytics_task = result.task
        
        logger.info(
            f"[SEED_ANALYTICS_TASK] Created analytics task: "
            f"task_id={analytics_task.task_id}, "
            f"schedule='{cron}' (every 24h from launch)"
        )
        
        return {
            "status": "created",
            "task_id": analytics_task.task_id,
            "task_type": analytics_task.task_type,
            "schedule": analytics_task.schedule,
            "agent_id": admin_agent.id,
            "agent_name": admin_agent.name
        }
    
    except Exception as e:
        db.rollback()
        error_msg = f"Failed to create analytics task: {e}"
        logger.error(f"[SEED_ANALYTICS_TASK] {error_msg}", exc_info=True)
        return {
            "status": "error",
            "error": error_msg
        }


def remove_system_analytics_task(db: Session) -> dict:
    """
    Remove the system analytics collection task.
    
    Args:
        db: Database session
    
    Returns:
        Dict with removal status
    """
    try:
        logger.info("[SEED_ANALYTICS_TASK] Removing analytics task")
        
        # Find and delete analytics task
        task = db.query(Task).filter(
            Task.task_type == "analytics_collection",
            Task.ecosystem_id == ADMIN_ECOSYSTEM_ID
        ).first()
        
        if not task:
            logger.info("[SEED_ANALYTICS_TASK] No analytics task found to remove")
            return {
                "status": "not_found",
                "removed": 0
            }
        
        task_id = task.task_id
        db.delete(task)
        db.commit()
        
        logger.info(f"[SEED_ANALYTICS_TASK] Removed analytics task: {task_id}")
        
        return {
            "status": "removed",
            "removed": 1,
            "task_id": task_id
        }
    
    except Exception as e:
        db.rollback()
        error_msg = f"Failed to remove analytics task: {e}"
        logger.error(f"[SEED_ANALYTICS_TASK] {error_msg}", exc_info=True)
        return {
            "status": "error",
            "error": error_msg
        }


if __name__ == "__main__":
    """
    Standalone script to seed or remove the analytics task.
    
    Usage:
        python modules/seed_analytics_task.py
        python modules/seed_analytics_task.py --remove
    """
    import sys
    from modules.database import SessionLocal
    
    db = SessionLocal()
    
    try:
        if "--remove" in sys.argv:
            result = remove_system_analytics_task(db)
            print(f"Remove result: {result}")
        else:
            result = seed_system_analytics_task(db)
            print(f"Seed result: {result}")
    finally:
        db.close()

