"""
Job and Task Management Tools Mixin

Provides MCP tools for scheduled job management and failed task recovery.
Extracted from AdminServer for maintainability.
"""

import logging
from typing import Any, Dict, Optional
from datetime import datetime, timezone

from modules.mcp_servers._framework import mcp_tool
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


class JobToolsMixin:
    """
    Mixin providing job scheduling and task recovery tools.

    Tools:
        Scheduler:
        - list_scheduled_jobs: List all scheduled jobs
        - trigger_job: Manually trigger a scheduled job

        Task Recovery:
        - list_failed_tasks: List failed tasks
        - retry_failed_task: Retry a specific failed task
        - retry_all_ecosystem_tasks: Batch retry for ecosystem recovery
    """

    # ========================================================================
    # SCHEDULER AND JOB TOOLS
    # ========================================================================

    @mcp_tool()
    async def list_scheduled_jobs(self) -> Dict[str, Any]:
        """
        List all scheduled jobs and their status.

        Returns:
            Information about configured scheduled tasks
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Task

            db = SessionLocal()
            try:
                # Get tasks that are scheduled
                tasks = db.query(Task).filter(
                    Task.schedule.isnot(None) | Task.cron_expression.isnot(None)
                ).order_by(
                    Task.next_run
                ).all()

                job_list = []
                for task in tasks:
                    job_list.append({
                        "id": task.id,
                        "task_id": task.task_id,
                        "description": task.description,
                        "task_type": task.task_type,
                        "task_category": task.task_category,
                        "status": task.status,
                        "schedule": task.schedule or task.cron_expression,
                        "last_run": task.last_run.isoformat() if task.last_run else None,
                        "next_run": task.next_run.isoformat() if task.next_run else None,
                        "ecosystem_id": task.ecosystem_id,
                        "target_agent_id": task.target_agent_id,
                        "priority": task.priority,
                        "error": task.error[:100] if task.error else None,
                    })

                return {
                    "success": True,
                    "count": len(job_list),
                    "jobs": job_list,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to list scheduled jobs: {str(e)}")
            return {"success": False, "error": str(e), "jobs": []}

    @mcp_tool()
    async def trigger_job(
        self,
        job_id: str,
    ) -> Dict[str, Any]:
        """
        Manually trigger a scheduled job.

        Args:
            job_id: The ID of the job to trigger

        Returns:
            Execution result
        """
        try:
            from modules.database import SessionLocal
            from modules.models import ScheduledTask

            db = SessionLocal()
            try:
                # Convert job_id to int if it's numeric
                try:
                    task_id = int(job_id)
                except ValueError:
                    # job_id might be a name, search by name
                    task = db.query(ScheduledTask).filter(
                        ScheduledTask.name == job_id
                    ).first()
                    if task:
                        task_id = task.id
                    else:
                        return {"success": False, "error": f"Job '{job_id}' not found", "job_id": job_id}

                task = db.query(ScheduledTask).filter(ScheduledTask.id == task_id).first()

                if not task:
                    return {"success": False, "error": f"Job {job_id} not found", "job_id": job_id}

                # Mark task for immediate execution
                task.next_run_at = datetime.now(timezone.utc)
                db.commit()

                logger.info(f"Job triggered: {job_id} (task_id={task_id})")
                return {
                    "success": True,
                    "job_id": job_id,
                    "task_id": task_id,
                    "message": f"Job '{task.name}' scheduled for immediate execution",
                    "task_type": task.task_type,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to trigger job {job_id}: {str(e)}")
            return {"success": False, "error": str(e), "job_id": job_id}

    # ========================================================================
    # TASK RECOVERY TOOLS
    # ========================================================================

    @mcp_tool()
    async def list_failed_tasks(
        self,
        ecosystem_id: Optional[int] = None,
        include_all_ecosystems: bool = False,
        limit: int = 50,
        retriable_only: bool = False,
    ) -> Dict[str, Any]:
        """
        List failed tasks, optionally filtered by ecosystem.

        By default, agents can only see failed tasks from their own ecosystem.
        Admin agents can set include_all_ecosystems=True to see all failed tasks
        across the platform for system integrity monitoring.

        Args:
            ecosystem_id: Filter to specific ecosystem (defaults to calling agent's ecosystem)
            include_all_ecosystems: If True, show failed tasks from ALL ecosystems (admin only)
            limit: Maximum number of tasks to return (default 50)
            retriable_only: If True, only show tasks that can still be retried

        Returns:
            List of failed tasks with details
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Task, Ecosystem

            db = SessionLocal()
            try:
                # Build query
                query = db.query(Task).filter(Task.status == "failed")

                # Filter by ecosystem unless admin requests all
                if not include_all_ecosystems:
                    if ecosystem_id:
                        query = query.filter(Task.ecosystem_id == ecosystem_id)
                    else:
                        return {
                            "success": False,
                            "error": "Ecosystem ID required unless include_all_ecosystems=True",
                            "tasks": []
                        }

                # Filter to retriable tasks if requested
                if retriable_only:
                    query = query.filter(
                        Task.retry_count < Task.max_retries,
                        Task.circuit_breaker_status != 'open'
                    )

                # Order by most recent failures first
                query = query.order_by(Task.updated_at.desc()).limit(limit)

                tasks = query.all()

                # Group by ecosystem for the response
                ecosystems_map = {}
                for eco in db.query(Ecosystem).all():
                    ecosystems_map[eco.id] = eco.name

                task_list = []
                for task in tasks:
                    max_retries = task.max_retries or 3
                    can_retry = (
                        task.retry_count < max_retries and
                        task.circuit_breaker_status != 'open'
                    )

                    task_list.append({
                        "id": task.id,
                        "task_id": task.task_id,
                        "description": task.description,
                        "task_type": task.task_type,
                        "function_name": task.function_name,
                        "ecosystem_id": task.ecosystem_id,
                        "ecosystem_name": ecosystems_map.get(task.ecosystem_id, "Unknown"),
                        "error": task.error[:500] if task.error else None,
                        "last_error": task.last_error[:500] if task.last_error else None,
                        "retry_count": task.retry_count or 0,
                        "max_retries": max_retries,
                        "can_retry": can_retry,
                        "consecutive_failures": task.consecutive_failures or 0,
                        "circuit_breaker_status": task.circuit_breaker_status or 'closed',
                        "last_failure_at": task.last_failure_at.isoformat() if task.last_failure_at else None,
                        "updated_at": task.updated_at.isoformat() if task.updated_at else None,
                        "target_agent_id": task.target_agent_id,
                    })

                # Summary by ecosystem
                ecosystem_summary = {}
                for task in task_list:
                    eco_name = task["ecosystem_name"]
                    if eco_name not in ecosystem_summary:
                        ecosystem_summary[eco_name] = {"total": 0, "retriable": 0}
                    ecosystem_summary[eco_name]["total"] += 1
                    if task["can_retry"]:
                        ecosystem_summary[eco_name]["retriable"] += 1

                return {
                    "success": True,
                    "count": len(task_list),
                    "ecosystem_summary": ecosystem_summary,
                    "tasks": task_list,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to list failed tasks: {str(e)}")
            return {"success": False, "error": str(e), "tasks": []}

    @mcp_tool(action_cost=5)
    async def retry_failed_task(
        self,
        task_id: str,
        ecosystem_id: Optional[int] = None,
        force: bool = False,
    ) -> Dict[str, Any]:
        """
        Retry a failed task by scheduling it for immediate re-execution.

        Agents can only retry tasks from their own ecosystem unless they have
        admin privileges. The task must not have exceeded max_retries and must
        not have an open circuit breaker (unless force=True).

        Args:
            task_id: The task_id (UUID string) of the task to retry
            ecosystem_id: The calling agent's ecosystem (for ownership verification)
            force: If True, retry even if max_retries exceeded or circuit open (admin only)

        Returns:
            Success status and updated task info
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Task

            db = SessionLocal()
            try:
                # Find the task
                task = db.query(Task).filter(Task.task_id == task_id).first()

                if not task:
                    return {"success": False, "error": f"Task '{task_id}' not found"}

                # Check ecosystem ownership (unless admin ecosystem)
                is_admin = ecosystem_id == ADMIN_ECOSYSTEM_ID
                if not is_admin and task.ecosystem_id != ecosystem_id:
                    return {
                        "success": False,
                        "error": f"Task belongs to ecosystem {task.ecosystem_id}, not {ecosystem_id}. "
                                 "Agents can only retry tasks from their own ecosystem."
                    }

                # Check if task is actually failed
                if task.status != "failed":
                    return {
                        "success": False,
                        "error": f"Task status is '{task.status}', not 'failed'. Cannot retry."
                    }

                # Check retry eligibility
                max_retries = task.max_retries or 3
                can_retry = (
                    task.retry_count < max_retries and
                    task.circuit_breaker_status != 'open'
                )

                if not can_retry and not force:
                    reasons = []
                    if task.retry_count >= max_retries:
                        reasons.append(f"exceeded max_retries ({task.retry_count}/{max_retries})")
                    if task.circuit_breaker_status == 'open':
                        reasons.append("circuit breaker is open")
                    return {
                        "success": False,
                        "error": f"Task cannot be retried: {', '.join(reasons)}. "
                                 "Use force=True to override (admin only).",
                        "retry_count": task.retry_count,
                        "max_retries": max_retries,
                        "circuit_breaker_status": task.circuit_breaker_status,
                    }

                # If forcing, reset circuit breaker
                if force and task.circuit_breaker_status == 'open':
                    task.circuit_breaker_status = 'half_open'
                    logger.info(f"Force-resetting circuit breaker for task {task_id}")

                # Schedule for immediate execution
                now = datetime.now(timezone.utc)
                task.status = "scheduled"
                task.next_run = now
                task.scheduled_for = now
                task.error = None

                db.commit()

                logger.info(f"Task {task_id} scheduled for retry (attempt #{task.retry_count + 1})")

                return {
                    "success": True,
                    "message": f"Task '{task.description}' scheduled for immediate retry",
                    "task_id": task_id,
                    "retry_attempt": task.retry_count + 1,
                    "max_retries": max_retries,
                    "forced": force,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to retry task {task_id}: {str(e)}")
            return {"success": False, "error": str(e)}

    @mcp_tool(action_cost=10)
    async def retry_all_ecosystem_tasks(
        self,
        target_ecosystem_id: int,
        max_tasks: int = 20,
    ) -> Dict[str, Any]:
        """
        Retry all retriable failed tasks for an ecosystem.

        This is a batch operation for ecosystem recovery. Only retries tasks that:
        - Have not exceeded max_retries
        - Do not have an open circuit breaker

        Args:
            target_ecosystem_id: The ecosystem to recover tasks for
            max_tasks: Maximum number of tasks to retry in one call (default 20)

        Returns:
            Summary of retried tasks
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Task

            db = SessionLocal()
            try:
                # Find retriable failed tasks
                tasks = db.query(Task).filter(
                    Task.ecosystem_id == target_ecosystem_id,
                    Task.status == "failed",
                    Task.retry_count < Task.max_retries,
                    Task.circuit_breaker_status != 'open'
                ).limit(max_tasks).all()

                if not tasks:
                    return {
                        "success": True,
                        "message": "No retriable failed tasks found for this ecosystem",
                        "retried_count": 0,
                        "tasks": []
                    }

                now = datetime.now(timezone.utc)
                retried = []

                for task in tasks:
                    task.status = "scheduled"
                    task.next_run = now
                    task.scheduled_for = now
                    task.error = None
                    retried.append({
                        "task_id": task.task_id,
                        "description": task.description,
                        "retry_attempt": (task.retry_count or 0) + 1,
                    })

                db.commit()

                logger.info(f"Batch retry: {len(retried)} tasks scheduled for ecosystem {target_ecosystem_id}")

                return {
                    "success": True,
                    "message": f"Scheduled {len(retried)} tasks for retry",
                    "retried_count": len(retried),
                    "tasks": retried,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to batch retry tasks for ecosystem {target_ecosystem_id}: {str(e)}")
            return {"success": False, "error": str(e), "retried_count": 0}
