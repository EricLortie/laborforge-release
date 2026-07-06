"""
Task Execution Module for LaborForge

NOTE: As of 2025-11-12, ALL scheduling is handled by Celery Beat (see modules/celery_app.py).
APScheduler is NO LONGER used for scheduling. This module now serves as:

1. Task Execution Router - The _execute_* methods handle different task types
2. Task Management - CRUD operations for Task records in the database
3. Enums/Constants - TaskStatus, TaskPriority, TaskType, TaskCategory

The scheduling flow is:
  Celery Beat (celery_app.py beat_schedule)
    -> check_and_execute_due_tasks (every minute)
    -> Finds Task records with next_run <= now
    -> Calls execute_scheduled_task Celery task
    -> Which calls UnifiedTaskScheduler._execute_task_by_id()

APScheduler has been fully removed. All scheduling is via Celery Beat.
"""

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, Optional, List, Union
from sqlalchemy.orm import Session
from sqlalchemy import and_, func
import json
import uuid
from enum import Enum

from modules.database import SessionLocal, get_db
from modules.models import Task, Conversation, Message, User, Agent, Ecosystem, UserEcosystemMembership, FileProcessingJob
from modules.constants import ADMIN_ECOSYSTEM_ID, get_system_user_or_raise
from modules.log_handlers.database_handler import LoggingContext

# APScheduler imports - optional, used for backward compatibility only
# APScheduler is NOT used for scheduling (Celery Beat handles that)
try:
    from apscheduler.schedulers.asyncio import AsyncIOScheduler
    from apscheduler.jobstores.memory import MemoryJobStore
    from apscheduler.executors.asyncio import AsyncIOExecutor
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.date import DateTrigger
    APSCHEDULER_AVAILABLE = True
except ImportError:
    AsyncIOScheduler = None
    MemoryJobStore = None
    AsyncIOExecutor = None
    CronTrigger = None
    DateTrigger = None
    APSCHEDULER_AVAILABLE = False

# Stub modules for backward compatibility
from modules.scheduler.config import SchedulerConfig
from modules.scheduler.datastores import SchedulerDataStore, SQLAlchemyDataStore
from modules.scheduler.executors import JobExecutor, AsyncJobExecutor, ThreadPoolJobExecutor

logger = logging.getLogger(__name__)

class TaskStatus(Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    PAUSED = "paused"
    SCHEDULED = "scheduled"
    SKIPPED = "skipped"  # Task skipped due to inactive ecosystem/disabled agent

class TaskPriority(Enum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    CRITICAL = "critical"

class TaskType(Enum):
    SYSTEM = "system"
    AGENT = "agent"
    ECOSYSTEM = "ecosystem"
    BUSINESS = "business"

class TaskCategory(Enum):
    MAINTENANCE = "maintenance"
    ANALYTICS = "analytics"
    COMMUNICATION = "communication"
    WORKFLOW = "workflow"

# Simple job function that works in Docker - just updates task status
def execute_task_job(task_id: str):
    """Simple job function that just marks a task as ready to run"""
    try:
        from modules.database import SessionLocal
        from modules.models import Task
        
        db = SessionLocal()
        task = db.query(Task).filter(Task.task_id == task_id).first()
        if task:
            task.status = TaskStatus.PENDING.value
            task.updated_at = datetime.now(timezone.utc)
            db.commit()
            logger.info(f"Task {task_id} marked as ready to run")
        db.close()
    except Exception as e:
        logger.error(f"Error in task job {task_id}: {e}")

class UnifiedTaskScheduler:
    """
    Unified task scheduler using APScheduler with enhanced abstractions.
    
    This is the v1 production implementation following APScheduler best practices:
    - Datastore abstraction for flexible persistence
    - Job executor abstraction for different execution strategies
    - Comprehensive configuration system
    - Production-grade features (misfire handling, resource management)
    
    Optimized for Dockerized environment.
    """
    
    def __init__(
        self,
        config: Optional[SchedulerConfig] = None,
        datastore: Optional[SchedulerDataStore] = None,
        executor: Optional[JobExecutor] = None
    ):
        """
        Initialize the unified task scheduler.
        
        Args:
            config: Scheduler configuration (loads from env if not provided)
            datastore: Task persistence layer (uses SQLAlchemy if not provided)
            executor: Job execution strategy (uses async executor if not provided)
        """
        # Load configuration (from env vars or defaults)
        self.config = config or SchedulerConfig.from_env()
        self.config.validate()
        
        # Initialize datastore abstraction
        self.datastore = datastore or SQLAlchemyDataStore()
        
        # Initialize job executor abstraction
        if executor:
            self.executor = executor
        else:
            # Create executor based on configuration
            if self.config.default_job_executor == "async":
                self.executor = AsyncJobExecutor(
                    max_concurrent_jobs=self.config.async_executor_max_jobs
                )
            elif self.config.default_job_executor == "thread":
                self.executor = ThreadPoolJobExecutor(
                    max_workers=self.config.thread_executor_max_workers
                )
            else:
                # Default to async
                self.executor = AsyncJobExecutor(
                    max_concurrent_jobs=self.config.async_executor_max_jobs
                )
        
        # APScheduler instance (initialized lazily)
            self.scheduler = None
            self.is_running = False
            self.system_tasks_paused = False
        
        logger.info(
            f"UnifiedTaskScheduler initialized with "
            f"executor={self.executor.__class__.__name__}, "
            f"max_concurrent_jobs={self.config.max_concurrent_jobs}"
        )
    
    def _get_scheduler(self):
        """
        Get the APScheduler instance (lazy initialization).
        
        Uses configuration from self.config for all settings.
        """
        if self.scheduler is None:
            # Initialize APScheduler with in-memory job store
            # Using MemoryJobStore because LaborForge already has its own Task table for persistence.
            # APScheduler is just used for triggering, not storage.
            jobstores = {
                'default': MemoryJobStore()
            }
            
            # Use native APScheduler executor (our custom executor wraps task execution)
            executors = {
                'default': AsyncIOExecutor()
            }
            
            # Configure job defaults from SchedulerConfig
            misfire_grace_seconds = None
            if self.config.misfire_grace_time:
                misfire_grace_seconds = int(self.config.misfire_grace_time.total_seconds())
            
            job_defaults = {
                'coalesce': self.config.coalesce_policy != "none",
                'max_instances': self.config.max_running_jobs_per_task,
                'misfire_grace_time': misfire_grace_seconds
            }
            
            self.scheduler = AsyncIOScheduler(
                jobstores=jobstores,
                executors=executors,
                job_defaults=job_defaults
            )
            
            logger.info(
                f"APScheduler initialized with "
                f"misfire_grace_time={misfire_grace_seconds}s, "
                f"max_instances={self.config.max_running_jobs_per_task}"
            )
        
        return self.scheduler
    
    # REMOVED: Task creation methods (_setup_default_system_tasks, setup_default_system_tasks)
    # Task creation has been moved to the seed flow: modules/seed_complete_database.py:seed_scheduled_tasks()
    # The scheduler should only LOAD and SCHEDULE existing tasks from the database, not create them
    
    async def start(self):
        """
        Start the scheduler and load existing tasks.
        
        Initializes:
        - Job executor (resource setup)
        - APScheduler instance
        - Task loading from datastore
        - Background task processor
        """
        if self.is_running:
            logger.warning("Scheduler already running")
            return
        
        try:
            # Initialize executor resources
            logger.info("Initializing job executor...")
            await self.executor.start()
            
            # Get the scheduler instance
            scheduler = self._get_scheduler()
            
            # Add a small delay to ensure database is fully ready
            await asyncio.sleep(2)
            
            # Start the scheduler FIRST (required to access job store)
            scheduler.start()
            self.is_running = True
            
            # Clear existing APScheduler jobs to prevent conflicts on restart
            # (APScheduler persists jobs in database, so we need a clean slate)
            # Must be done AFTER scheduler.start() to access the job store
            try:
                scheduler.remove_all_jobs()
                logger.info("Cleared existing APScheduler jobs for clean startup")
            except Exception as e:
                logger.warning(f"Could not clear APScheduler jobs (may be first run): {e}")
            
            # Load existing tasks from datastore and schedule them
            await self._load_tasks_from_database()
            
            # Auto-run overdue one-time tasks
            await self._run_overdue_one_time_tasks()
            
            # Start background task processor
            asyncio.create_task(self._task_processor_loop())
            
            # Start workflow scheduler loop
            asyncio.create_task(self._workflow_scheduler_loop())
            
            # Start workflow queue processor
            from modules.workflows.queue_processor import start_queue_processor
            await start_queue_processor()
            
            logger.info(
                f"Unified task scheduler started successfully "
                f"(executor: {self.executor.__class__.__name__})"
            )
            
        except Exception as e:
            logger.error(f"Failed to start unified task scheduler: {e}")
            # Cleanup on failure
            await self.executor.shutdown(wait=False)
            raise
    
    async def _load_tasks_from_database(self):
        """
        Load existing tasks from the database and schedule them in APScheduler.
        
        This method:
        1. Queries all tasks from the database
        2. For recurring tasks (cron), schedules them in APScheduler
        3. For one-time tasks, they'll be handled by _run_overdue_one_time_tasks
        """
        try:
            db = SessionLocal()
            try:
                # Get all tasks from database
                tasks = db.query(Task).filter(
                    Task.status.in_(['scheduled', 'pending', 'failed'])
                ).all()
                
                logger.info(f"Loading {len(tasks)} tasks from database")
                
                for task in tasks:
                    # Only schedule recurring tasks in APScheduler
                    # One-time tasks will be handled separately
                    # Skip paused tasks
                    if task.schedule and task.schedule != 'one-time' and task.status != 'paused':
                        try:
                            self.add_task(task)
                            logger.debug(f"Scheduled recurring task: {task.task_id} - {task.description}")
                        except Exception as e:
                            logger.error(f"Failed to schedule task {task.task_id}: {e}")
                
            finally:
                db.close()
                
        except Exception as e:
            logger.error(f"Error loading tasks from database: {e}", exc_info=True)
    
    async def _run_overdue_one_time_tasks(self):
        """
        Auto-run overdue one-time tasks on scheduler startup.
        
        This method:
        1. Finds all one-time tasks that are overdue (next_run < now)
        2. Marks them as pending to be executed by the task processor
        3. Logs the actions taken
        
        This ensures that if the system was down when a task was scheduled to run,
        it will run when the system comes back up.
        """
        try:
            db = SessionLocal()
            try:
                now = datetime.now(timezone.utc)
                
                # Find overdue one-time tasks
                # Tasks are overdue if they're scheduled for the past and not yet completed/running/paused
                # Include both schedule='one-time' and schedule=None (some tasks like RAG are created with None)
                overdue_tasks = db.query(Task).filter(
                    and_(
                        Task.status == 'scheduled',
                        Task.next_run < now,
                        Task.next_run != None  # Must have a next_run time
                    )
                ).all()
                
                # Filter to only non-recurring tasks (one-time or None schedule)
                overdue_tasks = [t for t in overdue_tasks if not t.schedule or t.schedule == 'one-time']
                
                if overdue_tasks:
                    logger.info(f"Found {len(overdue_tasks)} overdue one-time tasks, queuing for execution")
                    
                    for task in overdue_tasks:
                        # Mark as pending so the task processor will pick it up
                        task.status = TaskStatus.PENDING.value
                        task.updated_at = now
                        logger.info(f"Queued overdue task: {task.task_id} - {task.description} (was scheduled for {task.next_run})")
                    
                    db.commit()
                else:
                    logger.info("No overdue one-time tasks found")
                    
            finally:
                db.close()
                
        except Exception as e:
            # Don't fail startup if this fails
            logger.error(f"Error checking for overdue one-time tasks: {e}", exc_info=True)
    
    async def _task_processor_loop(self):
        """
        Background loop that processes due tasks.
        
        Uses datastore abstraction for efficient querying.
        Configurable polling interval from SchedulerConfig.
        """
        logger.info(
            f"================== TASK PROCESSOR LOOP STARTED ================== "
            f"(poll_interval={self.config.task_poll_interval}s)"
        )
        
        while self.is_running:
            try:
                # Get tasks that are due:
                # - status="pending"
                # - OR status="scheduled" and scheduled_for <= now
                # This enables one-time scheduled tasks (e.g., seed-time welcome posts) to execute.
                due_tasks = await self.datastore.get_due_tasks(limit=100)
                
                if due_tasks:
                    logger.info(f"Found {len(due_tasks)} due tasks to execute")
                
                for task in due_tasks:
                    logger.info(f"==> Executing due task: {task.task_id} - {task.description} (status={task.status})")
                    # Execute the task by ID (this will handle its own database session)
                    await self._execute_task_by_id(task.task_id)
                
                # Wait before checking again (configurable)
                await asyncio.sleep(self.config.task_poll_interval)
                
            except Exception as e:
                # Gracefully handle missing tables during startup/seeding
                if "does not exist" in str(e) or "UndefinedTable" in str(e):
                    logger.warning(f"Tasks table not yet created (likely during initial setup), skipping poll cycle")
                else:
                    logger.error(f"Error in task processor loop: {e}", exc_info=True)
                await asyncio.sleep(self.config.task_poll_interval * 5)  # Wait longer on error
    
    async def _workflow_scheduler_loop(self):
        """
        Background loop that checks for scheduled workflows and executes them.
        
        Polls for workflows with schedule_cron and executes if due.
        Runs every 30 seconds to check for workflows that need execution.
        """
        logger.info("================== WORKFLOW SCHEDULER LOOP STARTED ==================")
        
        while self.is_running:
            try:
                from modules.models import LangGraphWorkflow
                from modules.workflows.executor import WorkflowExecutor
                from croniter import croniter
                
                db = SessionLocal()
                try:
                    # Get all active workflows with schedule_cron
                    workflows = db.query(LangGraphWorkflow).filter(
                        LangGraphWorkflow.is_active == True,
                        LangGraphWorkflow.schedule_cron.isnot(None)
                    ).all()
                    
                    if workflows:
                        logger.debug(f"Checking {len(workflows)} scheduled workflows")
                    
                    now = datetime.now(timezone.utc)
                    
                    for workflow in workflows:
                        try:
                            # Parse cron expression
                            cron = croniter(workflow.schedule_cron, now)
                            
                            # Get the last time this cron should have run
                            prev_run = cron.get_prev(datetime)
                            
                            # Check if workflow should run now
                            # Run if: no last_executed_at OR last execution was before the previous cron time
                            should_run = False
                            if workflow.last_executed_at is None:
                                should_run = True
                                logger.info(f"Workflow '{workflow.name}' has never run, scheduling execution")
                            elif workflow.last_executed_at < prev_run:
                                should_run = True
                                logger.info(
                                    f"Workflow '{workflow.name}' is due "
                                    f"(last run: {workflow.last_executed_at}, should have run: {prev_run})"
                                )
                            
                            if should_run:
                                # Execute workflow asynchronously
                                logger.info(f"Executing scheduled workflow: {workflow.name} (ID: {workflow.id})")
                                
                                try:
                                    # Execute workflow using WorkflowExecutor (streams events).
                                    executor = WorkflowExecutor()
                                    execution_id = None
                                    final_status = None
                                    async for event in executor.execute_workflow(
                                        workflow=workflow,
                                        input_state={"ecosystem_id": workflow.ecosystem_id},
                                        trigger_type="scheduled",
                                        triggered_by_user_id=None,
                                    ):
                                        if isinstance(event, dict):
                                            if event.get("execution_id") is not None:
                                                execution_id = event.get("execution_id")
                                            if event.get("status"):
                                                final_status = event.get("status")
                                            if event.get("completed"):
                                                break
                                    
                                    # Update last_executed_at
                                    workflow.last_executed_at = now
                                    workflow.execution_count = (workflow.execution_count or 0) + 1
                                    db.commit()
                                    
                                    logger.info(
                                        "Scheduled workflow '%s' executed (execution_id=%s, status=%s)",
                                        workflow.name,
                                        execution_id,
                                        final_status or "unknown",
                                    )
                                    
                                except Exception as e:
                                    logger.error(
                                        f"Failed to execute scheduled workflow '{workflow.name}' (ID: {workflow.id}): {e}",
                                        exc_info=True
                                    )
                                    # Don't fail the entire loop if one workflow fails
                                    continue
                        
                        except Exception as e:
                            logger.error(
                                f"Error processing scheduled workflow '{workflow.name}' (ID: {workflow.id}): {e}",
                                exc_info=True
                            )
                            # Continue to next workflow
                            continue
                
                finally:
                    db.close()
                
                # Wait 30 seconds before checking again
                await asyncio.sleep(30)
                
            except Exception as e:
                # Gracefully handle missing tables during startup/seeding
                if "does not exist" in str(e) or "UndefinedTable" in str(e):
                    logger.warning(f"Workflows table not yet created (likely during initial setup), skipping poll cycle")
                else:
                    logger.error(f"Error in workflow scheduler loop: {e}", exc_info=True)
                await asyncio.sleep(60)  # Wait longer on error
    
    async def stop(self):
        """
        Stop the scheduler gracefully.
        
        Performs:
        - Stop accepting new jobs
        - Wait for running jobs to complete (with timeout)
        - Shutdown executor resources
        - Shutdown APScheduler
        """
        if not self.is_running:
            logger.warning("Scheduler not running")
            return
        
        logger.info("Stopping unified task scheduler...")
        self.is_running = False
        
        # Stop workflow queue processor
        from modules.workflows.queue_processor import stop_queue_processor
        await stop_queue_processor()
        
        # Shutdown executor (wait for running jobs)
        logger.info("Shutting down job executor...")
        await self.executor.shutdown(wait=True)
        
        # Shutdown APScheduler
        if self.scheduler:
            self.scheduler.shutdown()
        
        logger.info("Unified task scheduler stopped successfully")
    
    async def _load_tasks_from_database(self):
        """Load existing tasks from database and schedule them"""
        db = SessionLocal()
        try:
            # Get all scheduled tasks
            tasks = db.query(Task).filter(
                Task.status.in_(["scheduled", "pending"]),
                Task.schedule.isnot(None)
            ).all()
            
            scheduler = self._get_scheduler()
            
            for task in tasks:
                try:
                    # Interval schedules are executed via DB polling (Celery beat / check_and_execute_due_tasks),
                    # not APScheduler CronTrigger.
                    if isinstance(task.schedule, str) and task.schedule.strip().lower().startswith("interval:"):
                        continue
                    schedule_str = task.schedule.strip() if isinstance(task.schedule, str) else str(task.schedule)
                    # Backward compatibility: older code stored cron schedules as "cron:<crontab>".
                    if schedule_str.lower().startswith("cron:"):
                        schedule_str = schedule_str.split(":", 1)[1].strip()

                    # Remove existing job if it exists
                    try:
                        existing_job = scheduler.get_job(task.task_id)
                        if existing_job:
                            scheduler.remove_job(task.task_id)
                            logger.debug(f"Removed existing job for task {task.task_id}")
                    except:
                        pass  # Job doesn't exist, that's fine
                    
                    # Schedule the task using the simple job function
                    scheduler.add_job(
                        execute_task_job,
                        CronTrigger.from_crontab(schedule_str),
                        id=task.task_id,
                        name=task.description,
                        args=[task.task_id]
                    )
                    logger.info(f"Scheduled task: {task.description} ({task.task_id})")
                except Exception as e:
                    logger.error(f"Error scheduling task {task.task_id}: {e}")
            
            logger.info(f"Loaded {len(tasks)} tasks from database")
            
        except Exception as e:
            # Gracefully handle missing tables during startup/seeding
            if "does not exist" in str(e) or "UndefinedTable" in str(e):
                logger.warning(f"Tasks table not yet created (likely during initial setup): {e}")
            else:
                logger.error(f"Error loading tasks from database: {e}")
        finally:
            db.close()

    def _compute_next_run(
        self,
        schedule: str,
        now: datetime,
        last_run: Optional[datetime] = None,
    ) -> Optional[datetime]:
        """
        Compute next_run for a schedule.

        Supports:
        - interval:<n>[s|m|h|d|w] (e.g., interval:10m, interval:24h, interval:7d)
        - Cron expressions (fallback)
        """
        s = (schedule or "").strip()
        if s.lower().startswith("cron:"):
            s = s.split(":", 1)[1].strip()
        if not s:
            return None

        import re

        m = re.match(r"^interval:(\d+)\s*([smhdwSMHDW]?)$", s)
        if m:
            value = int(m.group(1))
            unit = (m.group(2) or "s").lower()
            mult = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}.get(unit, 1)
            interval_seconds = value * mult

            # Calculate next_run based on last_run, but ensure it's always in the future
            base = last_run or now
            next_run = base + timedelta(seconds=interval_seconds)

            # If next_run is still in the past (e.g., system was down for a while),
            # skip forward to the next valid interval time from now.
            # This prevents tasks from re-executing every minute when catching up.
            if next_run <= now:
                # Calculate how many intervals have passed since last_run
                elapsed = (now - base).total_seconds()
                intervals_passed = int(elapsed / interval_seconds)
                # Next run is the next interval boundary from now
                next_run = base + timedelta(seconds=(intervals_passed + 1) * interval_seconds)

            return next_run

        from croniter import croniter

        cron = croniter(s, now)
        next_timestamp = cron.get_next(float)
        return datetime.fromtimestamp(next_timestamp, tz=timezone.utc)

    def _apply_failure_tracking(self, task: Task, error_message: str) -> tuple[int, bool]:
        """
        Apply failure tracking with exponential backoff and circuit breaker logic.

        Args:
            task: The failed task
            error_message: The error message to record

        Returns:
            Tuple of (delay_seconds, circuit_opened) where:
            - delay_seconds: How long to wait before next retry (with exponential backoff)
            - circuit_opened: True if circuit breaker was triggered
        """
        now = datetime.now(timezone.utc)

        # Update failure tracking
        task.retry_count = (task.retry_count or 0) + 1
        task.consecutive_failures = (task.consecutive_failures or 0) + 1
        task.total_failures = (task.total_failures or 0) + 1
        task.last_failure_at = now
        task.last_error = error_message

        # Check circuit breaker
        max_retries = task.max_retries or self.config.default_max_retries
        if self.config.should_open_circuit(task.consecutive_failures):
            task.circuit_breaker_status = 'open'
            task.circuit_opened_at = now
            logger.warning(
                "Circuit breaker OPENED for task %s after %d consecutive failures",
                task.task_id, task.consecutive_failures
            )
            return 0, True

        # Check if max retries exceeded for non-recurring tasks
        if not task.schedule and task.retry_count >= max_retries:
            logger.warning(
                "Task %s exceeded max retries (%d/%d), marking as failed",
                task.task_id, task.retry_count, max_retries
            )
            return 0, False  # Don't retry, but circuit not opened

        # Calculate backoff delay
        delay_seconds = self.config.get_backoff_delay(task.consecutive_failures - 1)

        logger.info(
            "Task %s failure #%d, next retry in %ds (backoff)",
            task.task_id, task.consecutive_failures, delay_seconds
        )

        return delay_seconds, False

    def _reset_failure_tracking(self, task: Task) -> None:
        """Reset failure tracking on successful task completion."""
        task.consecutive_failures = 0
        task.circuit_breaker_status = 'closed'
        task.circuit_opened_at = None
        task.error = None
        task.last_error = None
        # LF-3: a successful run ends any LLM-backbone-down deferral streak.
        task.deferral_count = 0
        # Note: We don't reset retry_count or total_failures - those are lifetime counters

    def _reschedule_open_circuit_task(self, task: Task) -> None:
        """Return a queued task to the scheduler while its task-level circuit cools down."""
        now = datetime.now(timezone.utc)
        delay_seconds = 60
        if task.circuit_opened_at:
            elapsed = now - task.circuit_opened_at
            remaining = self.config.circuit_breaker_reset_time - elapsed
            delay_seconds = max(60, int(remaining.total_seconds()))

        task.status = TaskStatus.SCHEDULED.value
        task.next_run = now + timedelta(seconds=delay_seconds)
        task.scheduled_for = task.next_run
        task.updated_at = now
        task.error = "Deferred: task circuit breaker open"

    def _check_circuit_breaker(self, task: Task) -> bool:
        """
        Check if task should be skipped due to open circuit breaker.

        Returns True if circuit is open and task should be skipped.
        If circuit has been open long enough, transition to half-open.
        """
        if task.circuit_breaker_status != 'open':
            return False

        now = datetime.now(timezone.utc)
        if task.circuit_opened_at:
            time_open = now - task.circuit_opened_at
            if time_open >= self.config.circuit_breaker_reset_time:
                # Transition to half-open - allow one attempt
                task.circuit_breaker_status = 'half_open'
                logger.info(
                    "Circuit breaker half-open for task %s after %s",
                    task.task_id, time_open
                )
                return False

        # Circuit is still open
        logger.debug(
            "Skipping task %s - circuit breaker open",
            task.task_id
        )
        return True

    @staticmethod
    def _resolve_execution_deadline_seconds(task) -> float:
        """OPS-21: the in-task execution deadline for a scheduled task, in seconds.

        Uses the task's configured timeout (``get_task_timeout``: explicit
        ``execution_timeout``, then per-action/type default), but never above the
        Celery soft-time-limit minus a small cancellation headroom. Capping below
        the Celery limit guarantees the asyncio deadline fires and cancels the
        turn CLEANLY first; otherwise Celery's signal-based limit SIGKILLs the
        prefork child, which — under ``acks_late`` + ``reject_on_worker_lost`` —
        redelivers the task, so one stuck turn accumulated hours of wall-clock
        (four compliance jobs ran 7h16m before being cancelled).
        """
        from modules.tasks.task_recovery import get_task_timeout
        from modules.celery_app import celery_app

        configured = float(get_task_timeout(task))
        annotations = celery_app.conf.task_annotations or {}
        soft_limit = (
            (annotations.get("*") or {}).get("soft_time_limit")
            or celery_app.conf.task_soft_time_limit
        )
        if soft_limit:
            # Headroom for asyncio cancellation + the failure-tracking commit to
            # finish before Celery's SIGUSR1/SIGKILL. Derived from the
            # authoritative soft limit; not a tunable policy value.
            ceiling = max(float(soft_limit) - 30.0, 1.0)
            return min(configured, ceiling)
        return configured

    async def _route_task_function(self, task, db, func_name):
        """Dispatch a claimed task to its handler by ``function_name``.

        Extracted from :meth:`_execute_task_by_id` so the entire dispatch can be
        wrapped in a single asyncio deadline (OPS-21). Returns the handler result.
        """
        # Some tasks are executed by dedicated Celery workers and only use the
        # Task row for progress/audit tracking. If they do not provide a
        # scheduler-routable function_name, skip instead of failing loudly.
        if not func_name and task.celery_task_id:
            logger.info(
                "Skipping externally managed task %s (celery_task_id=%s) with empty function_name",
                task.task_id,
                task.celery_task_id,
            )
            return {
                "skipped": True,
                "skip_reason": "externally_managed_task",
                "external_celery_task_id": task.celery_task_id,
            }
        elif func_name == "execute_agent_task":
            return await self._execute_agent_task(task, db)
        elif func_name == "execute_deferred_conversation_response":
            return await self._execute_deferred_conversation_response(task, db)
        elif func_name == "calculate_platform_metrics":
            return await self._execute_system_metric_calculation(task)
        elif func_name == "calculate_system_health":
            return await self._execute_system_health_check(task)
        elif func_name == "calculate_platform_costs":
            return await self._execute_system_cost_calculation(task)
        elif func_name == "cleanup_old_data":
            return await self._execute_system_data_cleanup(task)
        elif func_name == "archive_expired_agents":
            return await self._execute_archive_expired_agents(task, db)
        elif func_name == "run_conversation_summarization_cadence":
            return await self._execute_conversation_summarization_cadence(task, db)
        elif func_name == "run_social_post_summarization_cadence":
            return await self._execute_social_post_summarization_cadence(task, db)
        elif func_name == "fetch_pricing_data":
            return await self._execute_system_pricing_data_fetch(task)
        elif func_name == "collect_platform_analytics":
            return await self._execute_system_analytics_collection(task)
        elif func_name == "collect_ecosystem_analytics":
            return await self._execute_ecosystem_analytics_collection(task)
        elif func_name == "collect_agent_analytics":
            return await self._execute_agent_analytics_collection(task)
        elif func_name == "generate_dashboard_snapshot":
            return await self._execute_dashboard_snapshot_generation(task)
        elif func_name == "generate_system_integrity_report":
            return await self._execute_system_integrity_generation(task)
        elif func_name == "evaluate_degradation_thresholds":
            return await self._execute_degradation_threshold_evaluation(task)
        elif func_name == "rag_document_processing":
            return await self._execute_rag_document_processing(task, db)
        elif func_name == "rag_collection_maintenance":
            return await self._execute_rag_collection_maintenance(task)
        elif func_name == "rag_index_rebuild":
            return await self._execute_rag_index_rebuild(task)
        elif func_name == "rag_embedding_update":
            return await self._execute_rag_embedding_update(task)
        elif func_name and func_name.startswith("process_file_"):
            return await self._execute_file_processing_task(task, db)
        elif func_name == "conversation_analysis":
            # Route conversation analysis tasks to agent task executor (has monitoring events)
            return await self._execute_agent_task(task, db)
        elif func_name == "agent_outreach":
            # Route agent outreach tasks (spawned by agent-outreach-pipeline workflow)
            return await self._execute_agent_outreach(task, db)
        elif func_name == "agent_introduction":
            # Route agent introduction task (one-off contact_human test)
            return await self._execute_agent_task(task, db)
        elif func_name == "curator_generate_artifacts":
            return await self._execute_curator_generate_artifacts(task, db)
        elif func_name == "run_job_schedules":
            return await self._execute_job_schedule_runner(task, db)
        elif func_name == "stack_diagnostics.collect":
            return await self._execute_stack_diagnostics(task)
        else:
            return await self._execute_custom_task(task)

    async def _run_task_function_with_deadline(self, task, db, func_name, deadline_seconds):
        """Run :meth:`_route_task_function` under an in-task asyncio deadline (OPS-21).

        On timeout ``asyncio.wait_for`` cancels the hung turn; we re-raise it as a
        descriptive ``TimeoutError`` (a bare ``asyncio.TimeoutError`` stringifies
        to ``""``) so the failure handler in :meth:`_execute_task_by_id` records a
        useful ``last_error`` and reschedules/fails the task. ``TimeoutError`` is
        an ``Exception`` subclass, so it is caught there — unlike ``CancelledError``.
        """
        try:
            return await asyncio.wait_for(
                self._route_task_function(task, db, func_name),
                timeout=deadline_seconds,
            )
        except asyncio.TimeoutError:
            raise TimeoutError(
                f"Task '{task.task_id}' exceeded its {deadline_seconds:.0f}s "
                f"execution deadline and was cancelled"
            )

    async def _execute_task_by_id(self, task_id: str):
        """Execute a specific task by ID"""
        db = SessionLocal()
        logging_ctx = None
        try:
            # Get fresh task from database to ensure we're working with the latest data
            task = db.query(Task).filter(Task.task_id == task_id).first()
            if not task:
                logger.error(f"Task not found: {task_id}")
                return

            # Set up logging context for all subsequent logs in this task execution
            # This ensures task_id and ecosystem_id appear in LogEntry fields
            logging_ctx = LoggingContext(
                ecosystem_id=task.ecosystem_id,
                task_id=task_id,
            )
            logging_ctx.__enter__()

            # Check circuit breaker before attempting execution
            if self._check_circuit_breaker(task):
                self._reschedule_open_circuit_task(task)
                db.commit()  # Save any half-open transition
                return

            logger.info(f"Starting execution of task: {task_id}, current status: {task.status}")

            # Atomic claim: only one worker may transition this task to RUNNING.
            claim_time = datetime.now(timezone.utc)
            claimed = (
                db.query(Task)
                .filter(
                    Task.task_id == task_id,
                    Task.status.in_(
                        [
                            TaskStatus.SCHEDULED.value,
                            "queued",
                            TaskStatus.PENDING.value,
                        ]
                    ),
                )
                .update(
                    {
                        Task.status: TaskStatus.RUNNING.value,
                        Task.last_run: claim_time,
                        Task.updated_at: claim_time,
                    },
                    synchronize_session=False,
                )
            )
            db.commit()
            if claimed == 0:
                logger.info("Task %s was already claimed by another worker", task_id)
                return

            task = db.query(Task).filter(Task.task_id == task_id).first()
            if not task:
                logger.error("Task disappeared after claim: %s", task_id)
                return
            
            logger.info(f"Task {task_id} status updated to RUNNING, last_run set to: {task.last_run}")
            logger.info(f"Executing task: {task.description} ({task.task_id}) - Type: {task.task_type}")
            
            # Execute based on function name (preserves all existing execution logic)
            # Normalize function name to handle whitespace/encoding issues
            func_name = task.function_name.strip() if task.function_name else None
            
            # Debug log to diagnose routing issues
            if func_name != task.function_name:
                logger.warning(f"Function name had whitespace/encoding issues. Original: '{task.function_name}', Normalized: '{func_name}'")
            logger.debug(f"Routing task with function_name='{func_name}' (type={type(func_name).__name__})")

            # OPS-21: bound the whole task-function dispatch with an in-task
            # deadline. Without it a hung agent turn or job runner ran until
            # Celery's signal-based soft limit SIGKILLed the prefork child, which
            # under acks_late + reject_on_worker_lost redelivered the task — a
            # single stuck turn then accumulated hours of wall-clock (four
            # compliance jobs ran 7h16m before being cancelled). asyncio.wait_for
            # cancels the turn cleanly *below* the Celery limit, so the resulting
            # TimeoutError flows into the `except Exception` failure handler below
            # (recurring tasks reschedule, one-shots fail) and the task is acked —
            # never SIGKILLed and redelivered.
            deadline_seconds = self._resolve_execution_deadline_seconds(task)
            result = await self._run_task_function_with_deadline(
                task, db, func_name, deadline_seconds
            )

            # Debug logging to see what result we got
            logger.info(f"Task {task.task_id} execution result: {result}")

            # Check if the result indicates a skip (ecosystem inactive or agent disabled)
            # IMPORTANT: Skipped tasks should NOT be counted as failures to avoid feedback loops
            if isinstance(result, dict) and result.get('skipped'):
                skip_reason = result.get('skip_reason', 'Task skipped')
                logger.info(f"[AGENT_TASK] Task {task.task_id} skipped: {skip_reason}")
                task.updated_at = datetime.now(timezone.utc)
                task.result = str(result)
                task.error = None
                task.last_error = None
                if isinstance(result.get("quality_gate_result"), dict):
                    tool_results = task.tool_results if isinstance(task.tool_results, dict) else {}
                    tool_results["quality_gate"] = result["quality_gate_result"]
                    if isinstance(result.get("outcome_verification"), dict):
                        tool_results["outcome_verification"] = result["outcome_verification"]
                    task.tool_results = tool_results

                # If task has a schedule, keep it scheduled for next run
                # Otherwise mark as skipped (not failed)
                if task.schedule:
                    try:
                        now = datetime.now(timezone.utc)
                        next_run = self._compute_next_run(task.schedule, now, task.last_run)
                        if next_run is not None:
                            task.next_run = next_run
                            task.scheduled_for = task.next_run
                            task.status = TaskStatus.SCHEDULED.value
                            logger.info(f"[AGENT_TASK] Skipped task {task.task_id} rescheduled for {next_run}")
                        else:
                            task.status = TaskStatus.SKIPPED.value
                    except Exception as e:
                        logger.warning(f"Could not calculate next run for skipped task {task.task_id}: {e}")
                        task.status = TaskStatus.SKIPPED.value
                else:
                    task.status = TaskStatus.SKIPPED.value

                db.commit()
                return

            if isinstance(result, dict) and result.get("deferred"):
                logger.info("[AGENT_TASK] Task %s deferred: %s", task.task_id, result.get("deferred_reason"))
                task.updated_at = datetime.now(timezone.utc)
                task.result = str(result)
                task.error = None
                task.last_error = None
                if isinstance(result.get("tool_results"), dict):
                    task.tool_results = result["tool_results"]
                elif isinstance(result.get("quality_gate_result"), dict):
                    tool_results = task.tool_results if isinstance(task.tool_results, dict) else {}
                    tool_results["quality_gate"] = result["quality_gate_result"]
                    task.tool_results = tool_results

                retry_after = result.get("retry_after")
                if retry_after:
                    task.next_run = datetime.now(timezone.utc) + timedelta(seconds=int(retry_after))
                    task.scheduled_for = task.next_run

                task.status = TaskStatus.SCHEDULED.value if task.schedule or retry_after else TaskStatus.PENDING.value
                db.commit()
                return

            # Check if the result indicates an error (for RAG tasks)
            if isinstance(result, dict) and result.get('error'):
                error_message = result.get('error', 'Unknown error')
                logger.info(f"RAG task {task.task_id} returned error result: {result}")

                # Apply failure tracking with retry logic
                delay_seconds, circuit_opened = self._apply_failure_tracking(task, error_message)
                task.updated_at = datetime.now(timezone.utc)

                if circuit_opened:
                    task.status = TaskStatus.FAILED.value
                    logger.warning(f"RAG task {task.task_id} circuit breaker opened")
                elif delay_seconds > 0 and (task.schedule or task.retry_count < (task.max_retries or 3)):
                    task.status = TaskStatus.SCHEDULED.value
                    task.next_run = datetime.now(timezone.utc) + timedelta(seconds=delay_seconds)
                    task.scheduled_for = task.next_run
                    logger.info(f"RAG task {task.task_id} scheduled for retry #{task.retry_count} in {delay_seconds}s")
                else:
                    task.status = TaskStatus.FAILED.value
                    logger.error(f"RAG task {task.task_id} permanently failed after {task.retry_count} retries")

                db.commit()
                return
            
            # Update task status and result (only for successful tasks)
            task.updated_at = datetime.now(timezone.utc)
            task.result = str(result)
            
            # Calculate next run time if task has a schedule
            if task.schedule:
                try:
                    now = datetime.now(timezone.utc)
                    next_run = self._compute_next_run(task.schedule, now, task.last_run)
                    if next_run is not None:
                        task.next_run = next_run
                        task.scheduled_for = task.next_run
                        task.status = TaskStatus.SCHEDULED.value
                    else:
                        task.status = TaskStatus.COMPLETED.value
                except Exception as e:
                    logger.warning(f"Could not calculate next run for task {task.task_id}: {e}")
                    task.status = TaskStatus.COMPLETED.value
            else:
                task.status = TaskStatus.COMPLETED.value

            # Reset failure tracking on successful completion
            self._reset_failure_tracking(task)

            db.commit()
            logger.info(f"Task completed: {task.description} ({task.task_id}), final status: {task.status}, last_run: {task.last_run}")

        except Exception as e:
            # Get fresh task again in case of error
            task = db.query(Task).filter(Task.task_id == task_id).first()
            if task:
                error_message = str(e)

                # Apply failure tracking with retry logic
                delay_seconds, circuit_opened = self._apply_failure_tracking(task, error_message)

                task.updated_at = datetime.now(timezone.utc)

                from modules.services.behavioral_interview_service import apply_interview_retry_schedule

                interview_delay = apply_interview_retry_schedule(
                    task,
                    error_message=error_message,
                    circuit_opened=circuit_opened,
                    backoff_delay=delay_seconds,
                )
                if interview_delay is not None:
                    task.status = TaskStatus.SCHEDULED.value
                    task.next_run = datetime.now(timezone.utc) + timedelta(seconds=interview_delay)
                    task.scheduled_for = task.next_run
                    db.commit()
                    logger.info(
                        "Interview task %s scheduled for retry in %ss after execution error",
                        task_id,
                        interview_delay,
                    )
                    return

                if circuit_opened:
                    # Circuit breaker opened - mark as failed, no retry
                    task.status = TaskStatus.FAILED.value
                    logger.warning(f"Task {task_id} circuit breaker opened after {task.consecutive_failures} failures")
                elif delay_seconds > 0 and (task.schedule or task.retry_count < (task.max_retries or 3)):
                    # Schedule retry with backoff
                    task.status = TaskStatus.SCHEDULED.value
                    task.next_run = datetime.now(timezone.utc) + timedelta(seconds=delay_seconds)
                    task.scheduled_for = task.next_run
                    logger.info(f"Task {task_id} scheduled for retry #{task.retry_count} in {delay_seconds}s")
                else:
                    # Max retries exceeded or non-retriable
                    task.status = TaskStatus.FAILED.value
                    logger.error(f"Task {task_id} permanently failed after {task.retry_count} retries")

                db.commit()

            logger.error(f"Task failed: {task.description if task else 'Unknown'} ({task_id}) - Error: {e}")

        finally:
            # Clean up logging context
            if logging_ctx is not None:
                try:
                    logging_ctx.__exit__(None, None, None)
                except Exception:
                    pass
            db.close()
    
    async def _execute_task(self, task: Task):
        """Execute a specific task"""
        db = SessionLocal()
        try:
            # Get fresh task from database to ensure we're working with the latest data
            task = db.query(Task).filter(Task.task_id == task.task_id).first()
            if not task:
                logger.error(f"Task not found: {task.task_id}")
                return
            
            claim_time = datetime.now(timezone.utc)
            claimed = (
                db.query(Task)
                .filter(
                    Task.task_id == task.task_id,
                    Task.status.in_(
                        [
                            TaskStatus.SCHEDULED.value,
                            TaskStatus.PENDING.value,
                            "queued",
                        ]
                    ),
                )
                .update(
                    {
                        Task.status: TaskStatus.RUNNING.value,
                        Task.last_run: claim_time,
                        Task.updated_at: claim_time,
                    },
                    synchronize_session=False,
                )
            )
            db.commit()
            if claimed == 0:
                logger.info("Task %s already claimed; skipping duplicate execution", task.task_id)
                return
            db.refresh(task)  # Refresh the object to get updated values
            
            logger.info(f"Executing task: {task.description} ({task.task_id}) - Type: {task.task_type}")
            
            # Execute based on function name (preserves all existing execution logic)
            # Normalize function name to handle whitespace/encoding issues
            func_name = task.function_name.strip() if task.function_name else None

            # NOTE: We intentionally do NOT normalize legacy function_name aliases here.
            # Invalid function_name values should be fixed at the source (seeders/APIs) so we don't
            # silently accept schema drift and hide bugs.
            
            # Debug log to diagnose routing issues
            if func_name != task.function_name:
                logger.warning(f"Function name had whitespace/encoding issues. Original: '{task.function_name}', Normalized: '{func_name}'")
            logger.debug(f"Routing task with function_name='{func_name}' (type={type(func_name).__name__})")
            
            if func_name == "execute_agent_task":
                result = await self._execute_agent_task(task, db)
            elif func_name == "execute_deferred_conversation_response":
                result = await self._execute_deferred_conversation_response(task, db)
            elif func_name == "calculate_platform_metrics":
                result = await self._execute_system_metric_calculation(task)
            elif func_name == "calculate_system_health":
                result = await self._execute_system_health_check(task)
            elif func_name == "calculate_platform_costs":
                result = await self._execute_system_cost_calculation(task)
            elif func_name == "cleanup_old_data":
                result = await self._execute_system_data_cleanup(task)
            elif func_name == "archive_expired_agents":
                result = await self._execute_archive_expired_agents(task, db)
            elif func_name == "run_conversation_summarization_cadence":
                result = await self._execute_conversation_summarization_cadence(task, db)
            elif func_name == "run_social_post_summarization_cadence":
                result = await self._execute_social_post_summarization_cadence(task, db)
            elif func_name == "fetch_pricing_data":
                result = await self._execute_system_pricing_data_fetch(task)
            elif func_name == "collect_platform_analytics":
                result = await self._execute_system_analytics_collection(task)
            elif func_name == "collect_ecosystem_analytics":
                result = await self._execute_ecosystem_analytics_collection(task)
            elif func_name == "collect_agent_analytics":
                result = await self._execute_agent_analytics_collection(task)
            elif func_name == "generate_dashboard_snapshot":
                result = await self._execute_dashboard_snapshot_generation(task)
            elif func_name == "generate_system_integrity_report":
                result = await self._execute_system_integrity_generation(task)
            elif func_name == "evaluate_degradation_thresholds":
                result = await self._execute_degradation_threshold_evaluation(task)
            elif func_name == "rag_document_processing":
                result = await self._execute_rag_document_processing(task, db)
            elif func_name == "rag_collection_maintenance":
                result = await self._execute_rag_collection_maintenance(task)
            elif func_name == "rag_index_rebuild":
                result = await self._execute_rag_index_rebuild(task)
            elif func_name == "rag_embedding_update":
                result = await self._execute_rag_embedding_update(task)
            elif func_name and func_name.startswith("process_file_"):
                result = await self._execute_file_processing_task(task, db)
            elif func_name == "conversation_analysis":
                # Route conversation analysis tasks to agent task executor (has monitoring events)
                result = await self._execute_agent_task(task, db)
            elif func_name == "agent_outreach":
                # Route agent outreach tasks (spawned by agent-outreach-pipeline workflow)
                result = await self._execute_agent_outreach(task, db)
            elif func_name == "agent_introduction":
                # Route agent introduction task (one-off contact_human test)
                result = await self._execute_agent_task(task, db)
            elif func_name == "curator_generate_artifacts":
                result = await self._execute_curator_generate_artifacts(task, db)
            elif func_name == "run_job_schedules":
                result = await self._execute_job_schedule_runner(task, db)
            elif func_name == "stack_diagnostics.collect":
                result = await self._execute_stack_diagnostics(task)
            else:
                result = await self._execute_custom_task(task)

            # Special-case: quota/concurrency deferrals should NOT be treated as task failures.
            # They are a normal control-plane mechanism to back off and retry later without
            # polluting error rate metrics or the /logging incident ledger.
            if isinstance(result, dict) and result.get("deferred"):
                try:
                    now = datetime.now(timezone.utc)
                    retry_after = None
                    try:
                        retry_after = result.get("retry_after")
                    except Exception:
                        retry_after = None
                    if retry_after is None:
                        try:
                            retry_after = (result.get("quota_check") or {}).get("retry_after")
                        except Exception:
                            retry_after = None

                    delay_s = max(30, int(retry_after or 60))

                    task.updated_at = now
                    task.result = str(result)
                    task.error = None
                    task.last_error = None
                    if isinstance(result.get("tool_results"), dict):
                        task.tool_results = result["tool_results"]
                    task.status = TaskStatus.SCHEDULED.value
                    task.next_run = now + timedelta(seconds=delay_s)
                    # `scheduled_for` is NOT NULL in our Task model; keep it aligned.
                    task.scheduled_for = task.next_run
                    db.commit()

                    logger.info(
                        "Task deferred (quota/concurrency) | task_id=%s | delay_s=%s | reason=%s",
                        task.task_id,
                        delay_s,
                        result.get("deferred_reason") or result.get("reason"),
                    )
                    return
                except Exception as defer_err:
                    # If deferral bookkeeping fails, fall back to normal error handling below.
                    logger.warning("Failed to apply task deferral logic for %s: %s", task.task_id, defer_err)

            # Handle skipped tasks (ecosystem inactive or agent disabled)
            # IMPORTANT: Skipped tasks should NOT be counted as failures to avoid feedback loops
            if isinstance(result, dict) and result.get('skipped'):
                try:
                    skip_reason = result.get('skip_reason', 'Task skipped')
                    logger.info(f"[TASK] Task {task.task_id} skipped: {skip_reason}")
                    now = datetime.now(timezone.utc)
                    task.updated_at = now
                    task.result = str(result)
                    task.error = None
                    task.last_error = None

                    # If task has a schedule, keep it scheduled for next run
                    if task.schedule:
                        next_run = self._compute_next_run(task.schedule, now, task.last_run)
                        if next_run is not None:
                            task.next_run = next_run
                            task.scheduled_for = task.next_run
                            task.status = TaskStatus.SCHEDULED.value
                            logger.info(f"[TASK] Skipped task {task.task_id} rescheduled for {next_run}")
                        else:
                            task.status = TaskStatus.SKIPPED.value
                    else:
                        task.status = TaskStatus.SKIPPED.value

                    db.commit()
                    return
                except Exception as skip_err:
                    logger.warning("Failed to apply task skip logic for %s: %s", task.task_id, skip_err)

            # Check if the result indicates an error (for RAG tasks)
            if isinstance(result, dict) and result.get('error'):
                error_message = result.get('error', 'Unknown error')
                now = datetime.now(timezone.utc)

                # Apply failure tracking with backoff and circuit breaker
                backoff_delay, circuit_opened = self._apply_failure_tracking(task, error_message)

                task.status = TaskStatus.FAILED.value
                task.updated_at = now
                task.error = error_message

                if circuit_opened:
                    # Circuit breaker opened - don't reschedule
                    logger.error(
                        "Task circuit breaker opened: %s (%s) after %d failures",
                        task.description, task.task_id, task.consecutive_failures
                    )
                elif task.schedule:
                    # Recurring task - reschedule with backoff
                    # Special-case: quota-blocked tasks get priority retry timing
                    quota_retry_after = None
                    try:
                        quota_retry_after = (result.get("quota_check") or {}).get("retry_after")
                    except Exception:
                        quota_retry_after = None

                    try:
                        if quota_retry_after is not None:
                            # Use quota retry timing if available
                            delay_s = max(30, int(quota_retry_after))
                        else:
                            # Use exponential backoff delay
                            delay_s = backoff_delay

                        task.next_run = now + timedelta(seconds=delay_s)
                        task.scheduled_for = task.next_run
                        task.status = TaskStatus.SCHEDULED.value
                    except Exception as schedule_err:
                        logger.warning(
                            "Could not calculate next run for failed scheduled task %s: %s",
                            task.task_id, schedule_err
                        )
                elif backoff_delay > 0:
                    # Non-recurring task with retries remaining - schedule retry with backoff
                    task.next_run = now + timedelta(seconds=backoff_delay)
                    task.scheduled_for = task.next_run
                    task.status = TaskStatus.SCHEDULED.value

                db.commit()
                logger.error(
                    "Task failed: %s (%s) - Error: %s | retry=%d/%d | backoff=%ds",
                    task.description, task.task_id, error_message,
                    task.retry_count or 0, task.max_retries or self.config.default_max_retries,
                    backoff_delay
                )
                return
            
            # Update task status and result (only for successful tasks)
            task.updated_at = datetime.now(timezone.utc)
            task.result = str(result)

            # Reset failure tracking on success
            self._reset_failure_tracking(task)

            # Calculate next run time if task has a schedule
            if task.schedule:
                try:
                    now = datetime.now(timezone.utc)
                    next_run = self._compute_next_run(task.schedule, now, task.last_run)
                    if next_run is not None:
                        task.next_run = next_run
                        # Keep scheduled_for aligned for NOT NULL column semantics.
                        task.scheduled_for = task.next_run
                        # Recurring tasks must remain runnable
                        task.status = TaskStatus.SCHEDULED.value
                    else:
                        task.status = TaskStatus.COMPLETED.value
                except Exception as e:
                    logger.warning(f"Could not calculate next run for task {task.task_id}: {e}")
                    task.status = TaskStatus.COMPLETED.value
            else:
                task.status = TaskStatus.COMPLETED.value

            db.commit()
            logger.info(f"Task completed: {task.description} ({task.task_id})")
            
        except Exception as e:
            # Get fresh task again in case of error
            task = db.query(Task).filter(Task.task_id == task.task_id).first()
            if task:
                error_message = str(e)
                now = datetime.now(timezone.utc)

                # Apply failure tracking with backoff and circuit breaker
                backoff_delay, circuit_opened = self._apply_failure_tracking(task, error_message)

                from modules.services.behavioral_interview_service import apply_interview_retry_schedule

                interview_delay = apply_interview_retry_schedule(
                    task,
                    error_message=error_message,
                    circuit_opened=circuit_opened,
                    backoff_delay=backoff_delay,
                )
                if interview_delay is not None:
                    task.status = TaskStatus.SCHEDULED.value
                    task.updated_at = now
                    task.error = error_message
                    task.next_run = now + timedelta(seconds=interview_delay)
                    task.scheduled_for = task.next_run
                    db.commit()
                    logger.info(
                        "Interview task %s scheduled for retry in %ss after execution error",
                        task.task_id,
                        interview_delay,
                    )
                    return

                task.status = TaskStatus.FAILED.value
                task.updated_at = now
                task.error = error_message

                if circuit_opened:
                    # Circuit breaker opened - don't reschedule
                    logger.error(
                        "Task circuit breaker opened: %s (%s) after %d failures",
                        task.description, task.task_id, task.consecutive_failures
                    )
                elif task.schedule:
                    # Recurring task - reschedule with backoff
                    try:
                        task.next_run = now + timedelta(seconds=backoff_delay)
                        task.scheduled_for = task.next_run
                        task.status = TaskStatus.SCHEDULED.value
                    except Exception as schedule_err:
                        logger.warning(
                            "Could not calculate next run for failed scheduled task %s: %s",
                            task.task_id, schedule_err
                        )
                elif backoff_delay > 0:
                    # Non-recurring task with retries remaining
                    task.next_run = now + timedelta(seconds=backoff_delay)
                    task.scheduled_for = task.next_run
                    task.status = TaskStatus.SCHEDULED.value

                db.commit()

            logger.error(
                "Task failed: %s (%s) - Error: %s",
                task.description if task else 'Unknown',
                task.task_id if task else 'Unknown',
                e
            )
            
        finally:
            db.close()
    
    # Preserve all existing execution functions
    async def _execute_system_metric_calculation(self, task: Task) -> Dict[str, Any]:
        """Execute system metric calculation"""
        db = SessionLocal()
        try:
            # Calculate platform metrics
            total_ecosystems = db.query(Ecosystem).count()
            active_ecosystems = db.query(Ecosystem).filter_by(is_active=True).count()
            total_users = db.query(User).count()
            total_agents = db.query(Agent).count()
            
            # Recent activity (last 30 days)
            recent_cutoff = datetime.now(timezone.utc) - timedelta(days=30)
            recent_conversations = db.query(Conversation).filter(
                Conversation.created_at >= recent_cutoff
            ).count()
            recent_messages = db.query(Message).filter(
                Message.created_at >= recent_cutoff
            ).count()
            
            # Resource usage calculations
            database_usage = min((total_users + total_agents + recent_conversations) / 1000 * 100, 95.0)
            storage_usage = min((recent_messages / 100) * 100, 90.0)
            api_call_volume = recent_conversations * 3 + recent_messages * 2
            
            result = {
                "total_ecosystems": total_ecosystems,
                "active_ecosystems": active_ecosystems,
                "total_users": total_users,
                "total_agents": total_agents,
                "recent_conversations": recent_conversations,
                "recent_messages": recent_messages,
                "database_usage": database_usage,
                "storage_usage": storage_usage,
                "api_call_volume": api_call_volume,
                "calculated_at": datetime.now(timezone.utc).isoformat()
            }
            
            return result
            
        finally:
            db.close()
    
    async def _execute_system_health_check(self, task: Task) -> Dict[str, Any]:
        """Execute system health check"""
        try:
            # Basic health check implementation
            result = {
                "status": "healthy",
                "uptime": 99.9,
                "response_time": 150,
                "error_rate": 0.1,
                "checked_at": datetime.now(timezone.utc).isoformat()
            }
            return result
        except Exception as e:
            logger.error(f"Health check failed: {e}")
            return {"status": "error", "error": str(e)}
    
    async def _execute_system_cost_calculation(self, task: Task) -> Dict[str, Any]:
        """Execute system cost calculation"""
        try:
            # Basic cost calculation implementation
            result = {
                "total_cost": 0.0,
                "cost_by_provider": {},
                "cost_by_ecosystem": {},
                "calculated_at": datetime.now(timezone.utc).isoformat()
            }
            return result
        except Exception as e:
            logger.error(f"Cost calculation failed: {e}")
            return {"error": str(e)}
    
    async def _execute_system_data_cleanup(self, task: Task) -> Dict[str, Any]:
        """Execute system data cleanup"""
        try:
            # Basic cleanup implementation
            result = {
                "cleaned_logs": 0,
                "cleaned_conversations": 0,
                "cleaned_at": datetime.now(timezone.utc).isoformat()
            }
            return result
        except Exception as e:
            logger.error(f"Data cleanup failed: {e}")
            return {"error": str(e)}

    async def _execute_archive_expired_agents(self, task: Task, db: Session) -> Dict[str, Any]:
        """
        Archive agents whose lifecycle_status='archiving' and expires_at <= now().
        This is a system maintenance task, intended to run daily.
        """
        try:
            from modules.agents.lifecycle import apply_archive_now

            now = datetime.now(timezone.utc)
            agents = (
                db.query(Agent)
                .filter(
                    Agent.lifecycle_status == "archiving",
                    Agent.expires_at.isnot(None),
                    Agent.expires_at <= now,
                    Agent.enabled == True,
                )
                .all()
            )

            archived_ids: List[int] = []
            for a in agents:
                apply_archive_now(agent=a, now=now)
                archived_ids.append(int(a.id))

            if archived_ids:
                db.commit()

            return {
                "success": True,
                "archived_count": len(archived_ids),
                "archived_agent_ids": archived_ids,
                "archived_at": now.isoformat(),
            }
        except Exception as e:
            try:
                db.rollback()
            except Exception:
                pass
            logger.error(f"Archive expired agents task failed: {e}", exc_info=True)
            return {"error": str(e)}

    async def _execute_conversation_summarization_cadence(self, task: Task, db: Session) -> Dict[str, Any]:
        """
        Periodic runner that enqueues conversation_analysis tasks for eligible *active* conversations.

        This runner is intentionally deterministic (no LLM calls). It:
        - Uses cascading ecosystem settings for summarization cadence
        - Applies strict activity gating to avoid scanning dead conversations
        - Creates bounded fan-out Task rows (idempotent per conversation)
        """
        from datetime import datetime, timedelta, timezone
        from sqlalchemy import and_, or_

        from modules.cascading_config import CascadingConfigManager
        from modules.models import Ecosystem, Agent, Conversation, Summary, Task as TaskModel

        now = datetime.now(timezone.utc)
        cfg_mgr = CascadingConfigManager(db)

        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).order_by(Ecosystem.id.asc()).all()

        totals = {
            "ecosystems_scanned": 0,
            "ecosystems_enabled": 0,
            "conversations_considered": 0,
            "tasks_enqueued": 0,
            "skipped_existing_task": 0,
        }

        for eco in ecosystems:
            totals["ecosystems_scanned"] += 1

            cfg, _source, _inherited = cfg_mgr.get_conversation_summarization_config(int(eco.id))
            if not (isinstance(cfg, dict) and cfg.get("enabled") is True):
                continue
            totals["ecosystems_enabled"] += 1

            eligible_types = cfg.get("eligible_types") or []
            cadence = cfg.get("cadence") or {}
            mode = (cadence.get("mode") or "hybrid").strip().lower()
            time_ramp_minutes = cadence.get("time_ramp_minutes") or [15, 60, 360, 1440]
            message_milestones = cadence.get("message_milestones") or [2, 5, 10, 20]
            max_interval_minutes = int(cadence.get("max_interval_minutes") or 1440)
            min_messages_to_consider = int(cadence.get("min_messages_to_consider") or 2)
            reset_on_new_user_message = bool(cadence.get("reset_on_new_user_message", True))
            max_per_run = int(cfg.get("max_conversations_per_run") or 200)

            activity_window_days_by_type = cfg.get("activity_window_days_by_type") or {}
            activity_basis_by_type = cfg.get("activity_basis_by_type") or {}

            # Resolve summarizer for this ecosystem: local override -> admin
            # system agent -> primary-agent fallback (solo installs).
            from modules.services.entity_management.agent_service import AgentService

            summarizer = AgentService(db, ecosystem_id=eco.id).resolve_role_agent(
                "summarizer", require_enabled=True
            )
            if summarizer is None:
                # Nothing to enqueue if summarizer isn't available.
                continue

            # Build strict activity gate OR expression by type.
            type_activity_clauses = []
            for t in eligible_types:
                days = int(activity_window_days_by_type.get(t, 0) or 0)
                if days <= 0:
                    continue
                cutoff = now - timedelta(days=days)
                basis = str(activity_basis_by_type.get(t) or "last_activity_at")
                basis_col = getattr(Conversation, basis, None) or Conversation.last_activity_at
                # For user-facing conversations, prefer last_user_message_at and require it (no fallback),
                # so agent/system churn cannot keep a thread “alive” for scheduled summarization.
                if basis == "last_user_message_at":
                    type_activity_clauses.append(
                        and_(Conversation.conversation_type == t, basis_col.isnot(None), basis_col >= cutoff)
                    )
                    continue
                type_activity_clauses.append(
                    and_(
                        Conversation.conversation_type == t,
                        or_(
                            and_(basis_col.isnot(None), basis_col >= cutoff),
                            and_(basis_col.is_(None), Conversation.updated_at >= cutoff),
                        ),
                    )
                )

            if not type_activity_clauses:
                continue

            query = (
                db.query(Conversation)
                .filter(
                    Conversation.ecosystem_id == eco.id,
                    Conversation.status == "active",
                    Conversation.message_count >= min_messages_to_consider,
                    or_(*type_activity_clauses),
                )
                .order_by(Conversation.last_activity_at.desc().nullslast(), Conversation.updated_at.desc())
                .limit(max_per_run)
            )

            conversations = query.all()
            totals["conversations_considered"] += len(conversations)

            for conv in conversations:
                # Load summary + prior cadence metadata
                summary = (
                    db.query(Summary)
                    .filter(Summary.subject_type == "conversation", Summary.subject_id == conv.id)
                    .first()
                )
                cmeta = conv.conversation_metadata or {}
                smeta = cmeta.get("summarization") if isinstance(cmeta.get("summarization"), dict) else {}
                smeta = smeta or {}

                last_summary_at = None
                if summary is not None:
                    last_summary_at = summary.updated_at
                elif isinstance(smeta.get("last_success_at"), str):
                    # best-effort parse is handled downstream; avoid heavy parsing here
                    last_summary_at = None

                message_count_at_summary = int(smeta.get("message_count_at_summary") or 0)
                ramp_index = int(smeta.get("ramp_index") or 0)
                last_scheduled_at = smeta.get("last_scheduled_at")

                # Reset ramp when a newer user message exists since the last successful summary.
                # This keeps the cadence responsive for active user-agent conversations.
                if (
                    reset_on_new_user_message
                    and conv.last_user_message_at is not None
                    and last_summary_at is not None
                    and conv.last_user_message_at > last_summary_at
                ):
                    ramp_index = 0

                # Compute due conditions
                due_by_time = False
                due_by_messages = False

                if mode in ("hybrid", "time_only"):
                    # Choose interval by ramp index.
                    try:
                        idx = max(0, min(ramp_index, len(time_ramp_minutes) - 1))
                        interval_minutes = int(time_ramp_minutes[idx] or 0)
                    except Exception:
                        interval_minutes = 60
                    interval_minutes = min(max_interval_minutes, max(1, interval_minutes))

                    if last_summary_at is None:
                        # No summary yet: allow immediate run for eligible conversations.
                        due_by_time = True
                    else:
                        due_by_time = now >= (last_summary_at + timedelta(minutes=interval_minutes))

                if mode in ("hybrid", "message_only"):
                    # Run when crossing the next milestone after message_count_at_summary.
                    next_milestone = None
                    for m in message_milestones:
                        try:
                            mm = int(m)
                        except Exception:
                            continue
                        if mm > message_count_at_summary:
                            next_milestone = mm
                            break
                    if next_milestone is not None and int(conv.message_count or 0) >= next_milestone:
                        due_by_messages = True

                if not (due_by_time or due_by_messages):
                    continue

                # Idempotency: skip if an analysis task is already pending/queued/running for this conversation.
                existing_task = (
                    db.query(TaskModel)
                    .filter(
                        TaskModel.action_type == "conversation_analysis",
                        TaskModel.source_conversation_id == conv.id,
                        TaskModel.status.in_(["pending", "queued", "scheduled", "running"]),
                    )
                    .order_by(TaskModel.created_at.desc())
                    .first()
                )
                if existing_task is not None:
                    totals["skipped_existing_task"] += 1
                    continue

                # Create the analysis task assigned to the summarizer.
                import uuid

                t = TaskModel(
                    task_id=f"scheduled_summarize_conv_{conv.id}_{uuid.uuid4().hex[:8]}",
                    ecosystem_id=eco.id,
                    created_by="system",
                    provider="system",
                    action_type="conversation_analysis",
                    description=f"Scheduled conversation summarization (conversation_id={conv.id})",
                    input_data={
                        "conversation_id": conv.id,
                        "trigger_reason": "scheduled",
                        "requested_by": "scheduler",
                    },
                    scheduled_for=now,
                    status="scheduled",  # Must be 'scheduled' for task checker to pick up
                    requires_approval=False,
                    schedule=None,
                    priority="normal",
                    task_type="conversation_summarization",
                    task_category="workflow",
                    target_agent_id=summarizer.id,
                    function_name="conversation_analysis",
                    function_params={},
                    timezone="UTC",
                    max_retries=2,
                    retry_delay=600,
                    execution_timeout=900,
                    source_conversation_id=conv.id,
                    created_by_agent_id=None,
                )
                db.add(t)

                # Update conversation metadata indicator (non-blocking; used by UI).
                try:
                    # Advance the time-ramp when we schedule due-by-time work.
                    ramp_index_next = ramp_index
                    if due_by_time:
                        try:
                            ramp_index_next = min(int(ramp_index) + 1, max(0, len(time_ramp_minutes) - 1))
                        except Exception:
                            ramp_index_next = ramp_index

                    smeta_next = dict(smeta)
                    smeta_next.update(
                        {
                            "status": "queued",
                            "reason": "scheduled",
                            "queued_at": now.isoformat(),
                            "last_scheduled_at": now.isoformat(),
                            "summary_id": summary.id if summary else smeta.get("summary_id"),
                            "summary_version": summary.version if summary else smeta.get("summary_version"),
                            "summary_updated_at": (summary.updated_at.isoformat() if summary else smeta.get("summary_updated_at")),
                            "message_count_at_summary": message_count_at_summary,
                            "ramp_index": ramp_index_next,
                        }
                    )
                    cmeta_next = dict(cmeta)
                    cmeta_next["summarization"] = smeta_next
                    conv.conversation_metadata = cmeta_next
                except Exception:
                    pass

                db.commit()
                totals["tasks_enqueued"] += 1

                # Best-effort: queue task immediately via Celery if available.
                try:
                    from modules.tasks.scheduled_tasks import execute_scheduled_task

                    celery_task = execute_scheduled_task.delay(task_id=t.task_id, ecosystem_id=int(eco.id))
                    t.celery_task_id = celery_task.id
                    t.status = "queued"
                    db.commit()
                except Exception:
                    # Scheduler polling will pick it up.
                    pass

        return {"success": True, **totals}

    async def _execute_social_post_summarization_cadence(self, task: Task, db: Session) -> Dict[str, Any]:
        """
        Periodic runner that enqueues Summarizer tasks for social posts that are missing summaries or are stale.

        Deterministic (no LLM calls). It creates bounded fan-out Task rows that route to _execute_agent_task
        via the existing `conversation_analysis` handler.
        """
        from datetime import datetime, timedelta, timezone
        from sqlalchemy import cast, Integer, String

        from modules.models import Ecosystem, Agent, SocialPost, Summary, Task as TaskModel

        now = datetime.now(timezone.utc)
        input_data = task.input_data if isinstance(getattr(task, "input_data", None), dict) else {}

        lookback_days = int(input_data.get("lookback_days") or 14)
        max_posts_per_run = int(input_data.get("max_posts_per_run") or 200)
        stale_after_days = int(input_data.get("stale_after_days") or 30)
        vis = input_data.get("visibility")
        if not isinstance(vis, list) or not vis:
            vis = ["public", "ecosystem"]
        vis = [str(v) for v in vis if str(v).strip()]

        cutoff = now - timedelta(days=max(1, lookback_days))
        stale_cutoff = now - timedelta(days=max(1, stale_after_days))

        totals = {
            "ecosystems_scanned": 0,
            "posts_considered": 0,
            "posts_missing_summary": 0,
            "posts_stale_summary": 0,
            "tasks_enqueued": 0,
            "skipped_existing_task": 0,
        }

        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).order_by(Ecosystem.id.asc()).all()
        for eco in ecosystems:
            totals["ecosystems_scanned"] += 1

            from modules.services.entity_management.agent_service import AgentService
            summarizer = AgentService(db, ecosystem_id=eco.id).resolve_role_agent(
                "summarizer", require_enabled=True
            )
            if summarizer is None:
                continue

            posts = (
                db.query(SocialPost)
                .filter(
                    SocialPost.ecosystem_id == eco.id,
                    SocialPost.parent_post_id.is_(None),
                    SocialPost.visibility.in_(vis),
                    SocialPost.created_at >= cutoff,
                )
                .order_by(SocialPost.created_at.desc())
                .limit(max_posts_per_run)
                .all()
            )
            if not posts:
                continue

            totals["posts_considered"] += len(posts)

            post_ids = [int(p.id) for p in posts if getattr(p, "id", None) is not None]
            if not post_ids:
                continue

            summaries = (
                db.query(Summary)
                .filter(Summary.subject_type == "social_post", Summary.subject_id.in_(post_ids))
                .all()
            )
            summary_by_post_id = {
                int(s.subject_id): s for s in summaries if getattr(s, "subject_id", None) is not None
            }

            for p in posts:
                pid = int(p.id)
                s = summary_by_post_id.get(pid)
                needs = False
                if s is None:
                    totals["posts_missing_summary"] += 1
                    needs = True
                else:
                    try:
                        # Change-aware: do NOT enqueue refreshes if nothing has changed.
                        # We rely on a deterministic fingerprint stored in Summary.extended_data.snapshots.social_post_fingerprint_v1,
                        # set server-side when summaries are created/updated.
                        #
                        # Refresh conditions:
                        # - Summary is missing a fingerprint (legacy summary) and is stale -> allow refresh once.
                        # - Summary fingerprint differs from current post fingerprint -> refresh.
                        snapshots = None
                        try:
                            ext = getattr(s, "extended_data", None) or {}
                            snapshots = ext.get("snapshots") if isinstance(ext, dict) else None
                        except Exception:
                            snapshots = None
                        stored_fp = None
                        if isinstance(snapshots, dict):
                            v = snapshots.get("social_post_fingerprint_v1")
                            stored_fp = str(v).strip() if v is not None else None

                        current_fp = None
                        try:
                            import hashlib, json

                            payload = {
                                "id": int(p.id),
                                "title": (p.title or "").strip(),
                                "content": (p.content or "").strip(),
                                "tags": list(p.tags or []),
                                "visibility": (p.visibility or "").strip(),
                                "post_type": (p.post_type or "").strip(),
                                "comment_count": int(p.comment_count or 0),
                                "reaction_counts": p.reaction_counts or {},
                                "edited_at": p.edited_at.isoformat() if getattr(p, "edited_at", None) else None,
                                "created_at": p.created_at.isoformat() if getattr(p, "created_at", None) else None,
                            }
                            raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str).encode(
                                "utf-8", errors="ignore"
                            )
                            current_fp = hashlib.sha256(raw).hexdigest()
                        except Exception:
                            current_fp = None

                        if stored_fp and current_fp and stored_fp != current_fp:
                            totals["posts_stale_summary"] += 1
                            needs = True
                        elif (not stored_fp) and (s.updated_at is None or s.updated_at < stale_cutoff):
                            # Legacy summary without snapshot: allow a refresh occasionally to attach fingerprint.
                            totals["posts_stale_summary"] += 1
                            needs = True
                    except Exception:
                        needs = False

                if not needs:
                    continue

                existing_task = (
                    db.query(TaskModel)
                    .filter(
                        TaskModel.ecosystem_id == eco.id,
                        TaskModel.task_type == "summarization",
                        TaskModel.status.in_(["pending", "queued", "scheduled", "running"]),
                        cast(TaskModel.input_data.op("->>")("subject_type"), String) == "social_post",
                        cast(TaskModel.input_data.op("->>")("subject_id"), Integer) == pid,
                    )
                    .order_by(TaskModel.created_at.desc())
                    .first()
                )
                if existing_task is not None:
                    totals["skipped_existing_task"] += 1
                    continue

                import uuid

                try:
                    content_blob = p.to_summary_text()
                except Exception:
                    content_blob = f"Social post id={pid}"

                task_message = (
                    f"**Summarize Social Post #{pid}**\n\n"
                    "Create a persistent summary for this social post.\n"
                    "Include title, summary (50+ words), and 3-10 tags.\n\n"
                    "---\n\n"
                    f"{content_blob}\n"
                )

                t = TaskModel(
                    task_id=f"scheduled_summarize_social_post_{pid}_{uuid.uuid4().hex[:8]}",
                    ecosystem_id=eco.id,
                    created_by="system",
                    provider="system",
                    action_type="content_summarization",
                    description=f"Scheduled social post summarization (post_id={pid})",
                    input_data={
                        "agent_id": int(summarizer.id),
                        "message": task_message,
                        "subject_type": "social_post",
                        "subject_id": pid,
                        "force_refresh": False,
                    },
                    scheduled_for=now,
                    status="scheduled",  # Must be 'scheduled' for task checker to pick up
                    requires_approval=False,
                    schedule=None,
                    priority="normal",
                    task_type="summarization",
                    task_category="workflow",
                    target_agent_id=int(summarizer.id),
                    function_name="conversation_analysis",
                    function_params={},
                    timezone="UTC",
                    max_retries=2,
                    retry_delay=600,
                    execution_timeout=900,
                )
                db.add(t)
                totals["tasks_enqueued"] += 1

            try:
                db.commit()
            except Exception:
                db.rollback()

        return {"success": True, **totals, "cutoff": cutoff.isoformat(), "stale_cutoff": stale_cutoff.isoformat()}
    
    async def _execute_system_pricing_data_fetch(self, task: Task) -> Dict[str, Any]:
        """Execute system pricing data fetch"""
        db = SessionLocal()
        try:
            from modules.cascading_config import CascadingConfigManager
            from modules.services.model_discovery_service import get_model_discovery_service
            from modules.timeline.emitters import emit_model_event
            from modules.services.llm_cost_service import reconcile_recent_llm_cost_records
            from modules.services.model_pricing_research_service import enqueue_missing_pricing_research_tasks
            from modules.monitoring.event_bus import MonitoringEventType, emit_model_monitoring_event

            ecosystem_id = task.ecosystem_id or 1
            discovery = get_model_discovery_service(db)
            triggered_by_agent_id = getattr(task, "target_agent_id", None) or getattr(task, "created_by_agent_id", None)

            # 1) Refresh global catalog pricing from LiteLLM's pricing database (when available)
            pricing_refresh = discovery.refresh_catalog_pricing_from_litellm()
            try:
                if isinstance(pricing_refresh, dict) and pricing_refresh.get("success"):
                    touched = pricing_refresh.get("models_touched")
                    emit_model_event(
                        db,
                        ecosystem_id=ecosystem_id,
                        agent_id=triggered_by_agent_id,
                        event_type="model_pricing_refreshed",
                        provider="litellm",
                        model_name=None,
                        model_id=None,
                        summary=f"Catalog pricing refreshed for {touched} models" if touched is not None else None,
                        metadata={
                            "models_touched": touched,
                            "trigger": "fetch_pricing_data",
                            "task_id": getattr(task, "task_id", None),
                        },
                        status="completed",
                        include_snapshot=False,
                    )
            except Exception as e:
                logger.debug("Timeline emit for model_pricing_refreshed skipped: %s", str(e))

            # 2) Refresh ecosystem availability snapshots for enabled providers
            cfg = CascadingConfigManager(db).get_all_settings_for_ecosystem(ecosystem_id)
            provider_configs = (cfg or {}).get("provider_configs", {}) or {}

            enabled_providers: List[str] = []
            for p, conf in provider_configs.items():
                if not isinstance(conf, dict):
                    continue
                if conf.get("is_enabled", False) or conf.get("enabled", False):
                    enabled_providers.append(p)

            providers_refreshed: List[Dict[str, Any]] = []
            errors: List[Dict[str, Any]] = []
            for p in sorted(set(enabled_providers)):
                try:
                    res = discovery.refresh_snapshots_for_provider(
                        ecosystem_id=ecosystem_id,
                        provider=p,
                        emit_timeline=True,
                        triggered_by_agent_id=triggered_by_agent_id,
                    )
                    providers_refreshed.append(res)
                except Exception as e:
                    errors.append({"provider": p, "error": str(e)})

            # 3) Reconcile recent LLM costs (best-effort)
            # This persists computed costs when pricing is available and keeps missing pricing as Unknown.
            # Safe no-op if migrations for llm_cost_records haven't been applied yet.
            llm_cost_reconcile: Dict[str, Any] = {}
            try:
                llm_cost_reconcile = reconcile_recent_llm_cost_records(
                    db,
                    days=7,
                    ecosystem_id=ecosystem_id,
                    limit=5000,
                )
            except Exception as e:
                llm_cost_reconcile = {"success": False, "error": str(e)}

            # 4) Enqueue pricing research tasks for missing pricing (best-effort, deduped)
            research_enqueue: Dict[str, Any] = {}
            try:
                research_enqueue = enqueue_missing_pricing_research_tasks(
                    db,
                    ecosystem_id=ecosystem_id,
                    # Batch research to avoid thousands of tiny workflows for large catalogs.
                    max_tasks=3,
                    models_per_task=10,
                    recent_snapshot_days=14,
                    pending_backlog_limit=10,
                )
                if research_enqueue.get("success") and research_enqueue.get("created", 0) > 0:
                    await emit_model_monitoring_event(
                        MonitoringEventType.MODEL_RESEARCH_TASK_ENQUEUED,
                        ecosystem_id=ecosystem_id,
                        provider="system",
                        model_name=None,
                        created=research_enqueue.get("created"),
                        skipped_existing=research_enqueue.get("skipped_existing"),
                    )
                    emit_model_event(
                        db,
                        ecosystem_id=ecosystem_id,
                        event_type="model_research_task_enqueued",
                        provider="system",
                        model_name=None,
                        agent_id=triggered_by_agent_id,
                        summary=f"Enqueued {research_enqueue.get('created')} pricing research tasks",
                        metadata=research_enqueue,
                    )
            except Exception as e:
                research_enqueue = {"success": False, "error": str(e)}

            return {
                "ecosystem_id": ecosystem_id,
                "pricing_refresh": pricing_refresh,
                "providers_refreshed_count": len(providers_refreshed),
                "providers_refreshed": providers_refreshed,
                "llm_cost_reconcile": llm_cost_reconcile,
                "pricing_research_enqueue": research_enqueue,
                "errors": errors,
                "fetched_at": datetime.now(timezone.utc).isoformat(),
            }
        except Exception as e:
            logger.error("Pricing/model refresh task failed: %s", str(e), exc_info=True)
            return {"error": str(e)}
        finally:
            db.close()
    
    async def _execute_system_analytics_collection(self, task: Task) -> Dict[str, Any]:
        """
        Execute system analytics collection.
        
        Note: The recommended approach is to use agent_task with Admin Agent
        calling analytics tools. This function exists for backwards compatibility
        and custom task definitions.
        """
        try:
            from modules.analytics_collector import AnalyticsCollector
            from datetime import date
            
            # Get target date from task input_data, default to today
            target_date = task.input_data.get("target_date") if task.input_data else None
            if target_date:
                target_date = datetime.fromisoformat(target_date).date()
            else:
                target_date = date.today()
            
            time_period = task.input_data.get("time_period", "daily") if task.input_data else "daily"
            
            logger.info(f"Collecting platform analytics for {target_date} ({time_period})")
            
            collector = AnalyticsCollector()
            result = collector.collect_platform_analytics(
                target_date=target_date,
                time_period=time_period
            )
            
            logger.info(
                f"Platform analytics collected: {result['total_conversations']} conversations, "
                f"${result['total_cost']:.2f} cost"
            )
            
            return result
        except Exception as e:
            logger.error(f"Analytics collection failed: {e}", exc_info=True)
            return {"error": str(e)}
    
    async def _execute_ecosystem_analytics_collection(self, task: Task) -> Dict[str, Any]:
        """
        Execute ecosystem analytics collection.
        
        Note: The recommended approach is to use agent_task with Admin Agent
        calling analytics tools. This function exists for backwards compatibility
        and custom task definitions.
        """
        try:
            from modules.analytics_collector import AnalyticsCollector
            from datetime import date
            
            # Get ecosystem_id from task
            ecosystem_id = task.ecosystem_id
            if not ecosystem_id:
                return {"error": "No ecosystem_id specified in task"}
            
            # Get target date from task input_data, default to today
            target_date = task.input_data.get("target_date") if task.input_data else None
            if target_date:
                target_date = datetime.fromisoformat(target_date).date()
            else:
                target_date = date.today()
            
            time_period = task.input_data.get("time_period", "daily") if task.input_data else "daily"
            
            logger.info(f"Collecting ecosystem {ecosystem_id} analytics for {target_date} ({time_period})")
            
            collector = AnalyticsCollector()
            result = collector.collect_ecosystem_analytics(
                ecosystem_id=ecosystem_id,
                target_date=target_date,
                time_period=time_period
            )
            
            logger.info(
                f"Ecosystem {ecosystem_id} analytics: {result['total_conversations']} conversations, "
                f"${result['total_cost']:.2f} cost"
            )
            
            return result
        except Exception as e:
            logger.error(f"Ecosystem analytics collection failed: {e}", exc_info=True)
            return {"error": str(e)}
    
    async def _execute_agent_analytics_collection(self, task: Task) -> Dict[str, Any]:
        """
        Execute agent analytics collection.
        
        Note: The recommended approach is to use agent_task with Admin Agent
        calling analytics tools. This function exists for backwards compatibility
        and custom task definitions.
        """
        try:
            from modules.analytics_collector import AnalyticsCollector
            from datetime import date
            
            # Get agent_id from task
            agent_id = task.agent_id or (task.input_data.get("agent_id") if task.input_data else None)
            if not agent_id:
                return {"error": "No agent_id specified in task"}
            
            # Get target date from task input_data, default to today
            target_date = task.input_data.get("target_date") if task.input_data else None
            if target_date:
                target_date = datetime.fromisoformat(target_date).date()
            else:
                target_date = date.today()
            
            time_period = task.input_data.get("time_period", "daily") if task.input_data else "daily"
            
            logger.info(f"Collecting agent {agent_id} analytics for {target_date} ({time_period})")
            
            collector = AnalyticsCollector()
            result = collector.collect_agent_analytics(
                agent_id=agent_id,
                target_date=target_date,
                time_period=time_period
            )
            
            logger.info(
                f"Agent {agent_id} analytics: {result['conversation_count']} conversations, "
                f"{result['error_rate']:.1f}% error rate"
            )
            
            return result
        except Exception as e:
            logger.error(f"Agent analytics collection failed: {e}", exc_info=True)
            return {"error": str(e)}
    
    async def _execute_agent_outreach(self, task: Task, db: Session) -> Dict[str, Any]:
        """
        Execute agent outreach task (spawned by agent-outreach-pipeline workflow).
        
        Finds or creates agent-agent conversations and sends outreach messages.
        """
        try:
            logger.info(f"Executing agent outreach task: {task.description}")
            
            # Import executor
            from modules.tasks.agent_outreach_executor import execute_agent_outreach
            
            # Execute outreach
            result = await execute_agent_outreach(task.input_data, db)
            
            if result.get("success"):
                logger.info(
                    "Agent outreach completed: %s (conversation: %s)",
                    result.get("message"),
                    result.get("conversation_id"),
                )
            else:
                logger.error("Agent outreach failed: %s", result.get("error"))
            
            return result
            
        except Exception as e:
            logger.error(f"Agent outreach task failed: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e)
            }

    async def _execute_curator_generate_artifacts(self, task: Task, db: Session) -> Dict[str, Any]:
        """
        Execute Curator contextual artifact generation and persist the results into the conversation.

        This is intentionally out-of-band (background task) to avoid blocking interactive chat.
        """
        try:
            from modules.curator.task_runner import run_curator_artifacts_task

            logger.info("Executing curator artifacts task: %s", task.task_id)
            return await run_curator_artifacts_task(db, task=task)
        except Exception as e:
            logger.error("Curator artifacts task failed: %s", e, exc_info=True)
            return {"success": False, "error": str(e)}
    
    async def _execute_dashboard_snapshot_generation(self, task: Task) -> Dict[str, Any]:
        """
        Execute dashboard snapshot generation.
        
        Generates and saves pre-computed dashboard snapshots for:
        - Platform (all data)
        - All active ecosystems
        
        This enables fast dashboard loads (5-10ms vs 500-2000ms).
        """
        try:
            from modules.services.dashboard_snapshot_service import DashboardSnapshotService
            from modules.models import Ecosystem
            
            logger.info("Starting dashboard snapshot generation...")
            start_time = time.time()

            # Dashboard snapshot generation spans every ecosystem and reads
            # RLS-protected tables (agent_memories et al., alembic
            # 7a1e9c0b2d4f). The Celery path uses AdminDatabaseTask for the
            # same reason — see PR #691. This in-process scheduler runs the
            # same generator and needs the same BYPASSRLS role, otherwise
            # memories_total bakes in as 0.
            from modules.database import AdminSessionLocal
            db = AdminSessionLocal()
            try:
                service = DashboardSnapshotService(db)
                results = {
                    "platform": None,
                    "ecosystems": [],
                    "errors": []
                }
                
                windows = []
                if task.input_data:
                    windows = task.input_data.get("windows") or task.input_data.get("time_ranges") or []

                # 1. Generate platform snapshot
                try:
                    platform_data = service.generate_platform_snapshot(windows=windows)
                    platform_snapshot = service.save_snapshot(platform_data)
                    results["platform"] = {
                        "snapshot_id": platform_snapshot.id,
                        "generation_time_ms": platform_snapshot.generation_time_ms
                    }
                    logger.info(f"Platform snapshot generated: ID={platform_snapshot.id}, time={platform_snapshot.generation_time_ms}ms")
                except Exception as e:
                    error_msg = f"Platform snapshot failed: {e}"
                    logger.error(error_msg, exc_info=True)
                    results["errors"].append(error_msg)
                
                # 2. Generate ecosystem snapshots
                try:
                    ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()
                    logger.info(f"Generating snapshots for {len(ecosystems)} active ecosystems...")
                    
                    for ecosystem in ecosystems:
                        try:
                            eco_data = service.generate_ecosystem_snapshot(ecosystem.id, windows=windows)
                            eco_snapshot = service.save_snapshot(eco_data)
                            results["ecosystems"].append({
                                "ecosystem_id": ecosystem.id,
                                "ecosystem_slug": ecosystem.slug,
                                "snapshot_id": eco_snapshot.id,
                                "generation_time_ms": eco_snapshot.generation_time_ms
                            })
                            logger.info(f"Ecosystem {ecosystem.slug} snapshot: ID={eco_snapshot.id}")
                        except Exception as e:
                            error_msg = f"Ecosystem {ecosystem.slug} snapshot failed: {e}"
                            logger.error(error_msg)
                            results["errors"].append(error_msg)
                except Exception as e:
                    error_msg = f"Ecosystem snapshot generation failed: {e}"
                    logger.error(error_msg, exc_info=True)
                    results["errors"].append(error_msg)
                
                # 3. Cleanup old snapshots (optional)
                cleanup = task.input_data.get("cleanup_old", True) if task.input_data else True
                if cleanup:
                    try:
                        deleted_count = service.cleanup_old_snapshots(keep_last_n=100)
                        results["cleaned_up"] = deleted_count
                        if deleted_count > 0:
                            logger.info(f"Cleaned up {deleted_count} old snapshots")
                    except Exception as e:
                        logger.warning(f"Snapshot cleanup failed: {e}")
                
                total_time = time.time() - start_time
                results["total_time_seconds"] = round(total_time, 2)
                results["status"] = "completed" if not results["errors"] else "completed_with_errors"
                
                logger.info(
                    f"Dashboard snapshot generation complete: "
                    f"platform={'success' if results['platform'] else 'failed'}, "
                    f"ecosystems={len(results['ecosystems'])}/{len(ecosystems) if ecosystems else 0}, "
                    f"time={total_time:.2f}s"
                )
                
                return results
            finally:
                db.close()
            
        except Exception as e:
            logger.error(f"Dashboard snapshot generation task failed: {e}", exc_info=True)
            return {"error": str(e), "status": "failed"}

    async def _execute_system_integrity_generation(self, task: Task) -> Dict[str, Any]:
        """
        Execute system integrity report generation.

        Produces:
        - Platform report (scope=platform)
        - Ecosystem reports for all active ecosystems (scope=ecosystem)

        Default is light mode (DB-only). Deep mode should remain manual.
        """
        try:
            from modules.services.platform_integrity_service import (
                PlatformIntegrityService,
                build_integrity_review_task_payload,
            )
            from modules.models import Ecosystem, Agent

            logger.info("Starting system integrity generation...")
            start_time = time.time()

            mode = "light"
            cleanup = True
            if task.input_data:
                mode = (task.input_data.get("mode") or "light").strip()
                cleanup = bool(task.input_data.get("cleanup_old", True))

            db = SessionLocal()
            try:
                service = PlatformIntegrityService(db)

                results: Dict[str, Any] = {
                    "platform": None,
                    "ecosystems": [],
                    "errors": [],
                    "mode": mode,
                }

                # Platform report
                try:
                    platform_report = service.run_and_persist(
                        scope="platform",
                        mode=mode,
                        ecosystem_id=None,
                        metadata={"created_by": "scheduler", "task_id": task.task_id},
                    )
                    results["platform"] = {
                        "report_id": platform_report.id,
                        "status": platform_report.status,
                        "created_at": platform_report.created_at.isoformat() if platform_report.created_at else None,
                    }
                except Exception as e:
                    msg = f"Platform integrity report failed: {e}"
                    logger.error(msg, exc_info=True)
                    results["errors"].append(msg)
                    platform_report = None
                    # Rollback to clear failed transaction state
                    try:
                        db.rollback()
                    except Exception:
                        pass

                # Ecosystem reports
                ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()  # noqa: E712
                for eco in ecosystems:
                    try:
                        eco_report = service.run_and_persist(
                            scope="ecosystem",
                            mode=mode,
                            ecosystem_id=eco.id,
                            metadata={"created_by": "scheduler", "task_id": task.task_id},
                        )
                        results["ecosystems"].append(
                            {
                                "ecosystem_id": eco.id,
                                "ecosystem_slug": eco.slug,
                                "report_id": eco_report.id,
                                "status": eco_report.status,
                            }
                        )
                    except Exception as e:
                        msg = f"Ecosystem {eco.slug} integrity report failed: {e}"
                        logger.error(msg)
                        results["errors"].append(msg)
                        # Rollback to clear failed transaction state
                        try:
                            db.rollback()
                        except Exception:
                            pass

                # Cleanup old reports (best-effort)
                if cleanup:
                    try:
                        # Keep last N per scope
                        from sqlalchemy import func
                        from modules.models import SystemIntegrityReport

                        keep_last_n = 200
                        # Platform
                        keep_ids = (
                            db.query(SystemIntegrityReport.id)
                            .filter(SystemIntegrityReport.scope == "platform")
                            .order_by(SystemIntegrityReport.created_at.desc())
                            .limit(keep_last_n)
                            .all()
                        )
                        keep_ids_flat = [i for (i,) in keep_ids]
                        if keep_ids_flat:
                            db.query(SystemIntegrityReport).filter(
                                SystemIntegrityReport.scope == "platform",
                                ~SystemIntegrityReport.id.in_(keep_ids_flat),
                            ).delete(synchronize_session=False)

                        # Ecosystem (partition by ecosystem_id)
                        eco_ids = [e.id for e in ecosystems]
                        for eco_id in eco_ids:
                            keep_ids = (
                                db.query(SystemIntegrityReport.id)
                                .filter(SystemIntegrityReport.scope == "ecosystem")
                                .filter(SystemIntegrityReport.ecosystem_id == eco_id)
                                .order_by(SystemIntegrityReport.created_at.desc())
                                .limit(keep_last_n)
                                .all()
                            )
                            keep_ids_flat = [i for (i,) in keep_ids]
                            if keep_ids_flat:
                                db.query(SystemIntegrityReport).filter(
                                    SystemIntegrityReport.scope == "ecosystem",
                                    SystemIntegrityReport.ecosystem_id == eco_id,
                                    ~SystemIntegrityReport.id.in_(keep_ids_flat),
                                ).delete(synchronize_session=False)
                        db.commit()
                    except Exception as e:
                        logger.warning("Integrity report cleanup failed: %s", e)
                        db.rollback()

                # Admin Agent follow-up task (uses centralized TaskService for de-duplication)
                try:
                    if platform_report is not None:
                        status = (platform_report.status or "").strip().lower()
                        warn_count = int((platform_report.summary or {}).get("counts", {}).get("warn", 0) or 0)
                        fail_count = int((platform_report.summary or {}).get("counts", {}).get("fail", 0) or 0)

                        should_follow_up = (status == "fail") or (status == "warn" and (fail_count > 0 or warn_count >= 3))
                        if should_follow_up:
                            # Find Admin Agent (system agent slug=admin)
                            admin_agent = (
                                db.query(Agent)
                                .filter(
                                    Agent.slug == "admin",
                                    Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                                    Agent.is_platform_agent == True,  # noqa: E712
                                )
                                .first()
                            )
                            if admin_agent:
                                # Use centralized TaskService for consistent de-duplication
                                from modules.services.task_service import create_integrity_review_task
                                payload = build_integrity_review_task_payload(
                                    report=platform_report,
                                    scope="platform",
                                    ecosystem_id=None,
                                )
                                result = create_integrity_review_task(
                                    db=db,
                                    report_id=platform_report.id,
                                    admin_agent_id=admin_agent.id,
                                    message=payload["message"],
                                    ecosystem_id=ADMIN_ECOSYSTEM_ID,
                                    cooldown_minutes=60,
                                    report_status=status,
                                )
                                if result.created:
                                    logger.info(
                                        "Created integrity review task: id=%s report_id=%s",
                                        result.task.id, platform_report.id
                                    )
                                elif result.skipped:
                                    logger.info(
                                        "Skipped integrity review task: reason=%s existing_id=%s",
                                        result.skip_reason, result.existing_task_id
                                    )
                except Exception as e:
                    logger.warning("Failed to enqueue Admin Agent integrity review task: %s", e)
                    db.rollback()

                total_time = time.time() - start_time
                results["total_time_seconds"] = round(total_time, 2)
                results["status"] = "completed" if not results["errors"] else "completed_with_errors"

                logger.info(
                    "System integrity generation complete: platform=%s, ecosystems=%d, time=%.2fs",
                    "ok" if results.get("platform") else "failed",
                    len(results.get("ecosystems") or []),
                    total_time,
                )
                return results
            finally:
                db.close()
        except Exception as e:
            logger.error("System integrity generation task failed: %s", e, exc_info=True)
            return {"error": str(e), "status": "failed"}

    async def _execute_degradation_threshold_evaluation(self, task: Task) -> Dict[str, Any]:
        """
        Execute degradation threshold evaluation.

        Checks all configured thresholds for agents, ecosystems, and platform,
        and triggers degradation or recovery actions as needed.
        """
        try:
            from modules.services.threshold_monitor_service import ThresholdMonitorService

            logger.info("Starting degradation threshold evaluation...")
            start_time = time.time()

            dry_run = False
            notify = True
            if task.input_data:
                dry_run = bool(task.input_data.get("dry_run", False))
                notify = bool(task.input_data.get("notify_on_change", True))

            db = SessionLocal()
            try:
                monitor = ThresholdMonitorService(db)
                result = await monitor.run_evaluation(dry_run=dry_run)

                total_time = time.time() - start_time

                # Combine all action results into a single list for summary
                all_actions = []
                if result.platform_result:
                    all_actions.append(result.platform_result)
                all_actions.extend(result.ecosystem_results or [])
                all_actions.extend(result.agent_results or [])

                actions_summary = []
                for action in all_actions:
                    actions_summary.append({
                        "scope": action.scope.value if hasattr(action.scope, "value") else action.scope,
                        "entity_id": action.entity_id,
                        "action": action.action,
                        "reason": action.reason[:100] if action.reason else None,
                    })

                logger.info(
                    "Degradation threshold evaluation complete: "
                    "platform=%s, ecosystems=%d, agents=%d, actions=%d, time=%.2fs",
                    result.platform_result.action if result.platform_result else "skipped",
                    len(result.ecosystem_results) if result.ecosystem_results else 0,
                    len(result.agent_results) if result.agent_results else 0,
                    result.actions_taken,
                    total_time,
                )

                return {
                    "status": "completed",
                    "dry_run": dry_run,
                    "platform_action": result.platform_result.action if result.platform_result else None,
                    "ecosystem_count": len(result.ecosystem_results) if result.ecosystem_results else 0,
                    "agent_count": len(result.agent_results) if result.agent_results else 0,
                    "actions_taken": result.actions_taken,
                    "actions": actions_summary[:10],  # Limit to 10 for result storage
                    "total_time_seconds": round(total_time, 2),
                }
            finally:
                db.close()
        except Exception as e:
            logger.error("Degradation threshold evaluation task failed: %s", e, exc_info=True)
            return {"error": str(e), "status": "failed"}

    async def _execute_stack_diagnostics(self, task: Task) -> Dict[str, Any]:
        """
        Execute stack diagnostics collection task.

        Collects platform health metrics and saves snapshots for remote debugging.
        """
        try:
            from modules.diagnostics.stack_diagnostics import run_diagnostic

            # Get window_minutes from task input_data or use default
            input_data = task.input_data or {}
            window_minutes = input_data.get("window_minutes", 15)

            logger.info(f"Running stack diagnostics (window={window_minutes}m)")
            result = run_diagnostic(window_minutes=window_minutes)

            if result.get("status") == "success":
                logger.info(
                    f"Stack diagnostics completed: "
                    f"status={result.get('summary', {}).get('status', 'unknown')}, "
                    f"file={result.get('file')}"
                )
            else:
                logger.warning(f"Stack diagnostics returned non-success: {result}")

            return result

        except ImportError as e:
            logger.error(f"Stack diagnostics module not found: {e}")
            return {"error": f"Module not found: {e}", "status": "failed"}
        except Exception as e:
            logger.error(f"Stack diagnostics task failed: {e}", exc_info=True)
            return {"error": str(e), "status": "failed"}

    async def _execute_agent_task(self, task: Task, db: Session) -> Dict[str, Any]:
        """
        Execute an agent task by creating a conversation and sending a message.

        This is the universal executor for agent-invoked tasks, including:
        - Scheduled agent tasks (weekly model sync, etc.)
        - Conversation analysis (Summarizer agent)
        - Agent-to-agent workflows (Admin Agent → Robopsychologist)

        Includes full quota checking, cost tracking, and monitoring events.

        Args:
            task: Task with input_data containing 'agent_id' and 'message'
            db: Database session

        Returns:
            Dict with execution results, including cost and conversation_id

        LOGICAL SECTIONS (for future decomposition):
        1. Initialization & Imports (lines ~2254-2260)
        2. Parameter Extraction & Conversation Type Resolution (lines ~2262-2321)
        3. Task Started Event Emission (lines ~2331-2339)
        4. Agent Resolution & Validation (lines ~2341-2346)
        5. Quota & Cost Calculation (lines ~2348-2458)
        6. Conversation Mode & Target Selection (lines ~2460-2515)
        7. Journal Continuation Logic (lines ~2516-2540)
        8. New Conversation Creation (lines ~2541-2612)
        9. Message Content Enhancement (lines ~2614-2670)
        10. System Message Persistence (lines ~2671-2699)
        11. Agent Execution via LangGraph (lines ~2700-2768)
        12. Conversation Analysis Workflow (lines ~2770-2778)
        13. Result Compilation & Cost Extraction (lines ~2780-2824)
        14. Task Completion Logging & Events (lines ~2827-2852)
        15. Cost Deduction & Quota Finalization (lines ~2854-2872)
        16. Concurrency Cleanup (lines ~2874-2888)
        17. Error Handling & Recovery (lines ~2892-2964)
        """
        # =================================================================
        # SECTION 1: INITIALIZATION & IMPORTS
        # =================================================================
        start_time = datetime.now(timezone.utc)

        try:
            from modules.models import Conversation, Message, Agent
            from modules.monitoring import emit_task_event, MonitoringEventType
            from modules.resource_management.quota_manager import QuotaManager
            import uuid

            # =============================================================
            # SECTION 2: PARAMETER EXTRACTION & CONVERSATION TYPE RESOLUTION
            # =============================================================
            # Extract parameters
            input_data = task.input_data or {}

            from modules.services.behavioral_interview_service import (
                INTERVIEW_TASK_TYPE,
                has_completed_assessment,
                interview_subject_agent_id,
            )
            if task.task_type == INTERVIEW_TASK_TYPE:
                subject_id = interview_subject_agent_id(input_data, task)
                if subject_id is not None and has_completed_assessment(db, subject_id):
                    logger.info(
                        "[AGENT_TASK] Skipping interview %s: assessment already recorded for agent %s",
                        task.task_id,
                        subject_id,
                    )
                    return {
                        "success": True,
                        "skipped": True,
                        "skip_reason": "assessment_already_recorded",
                        "target_agent_id": subject_id,
                    }

            # Extract MCPTask ID for ecosystem role agents (Curator, Summarizer, etc.)
            # This enables frontend progress visibility via MCPTaskProgress components
            task_metadata = task.task_metadata if isinstance(task.task_metadata, dict) else {}
            mcp_task_id = task_metadata.get("mcp_task_id")
            if mcp_task_id:
                from modules.mcp.ecosystem_roles import sync_update_progress, sync_complete_task, sync_fail_task
                sync_update_progress(mcp_task_id, 0.1, "Starting task...")

            # agent_id in input_data is historically overloaded:
            # - For single-agent tasks: the responding agent
            # - For agent-agent tasks: often the initiating agent (e.g. Admin check-ins)
            agent_id = input_data.get('agent_id') or task.target_agent_id  # Fallback to task.target_agent_id
            # Get message content - standard key is 'message', but also check 'prompt' for backward
            # compatibility with older tasks (e.g., analytics_collection). Falls back to description.
            message_content = input_data.get('message') or input_data.get('prompt') or task.description or ''
            # Conversation model supports: user-agent, agent-agent, supervised-group, network-group, mixed-group.
            # agent_task is treated as an alias for user-agent (system-initiated single-agent execution).
            conversation_type = input_data.get('conversation_type', 'user-agent')
            if conversation_type == "agent-task":
                conversation_type = "user-agent"

            if task.task_type == "agent_social_response" and input_data.get("governed_social_response"):
                return {
                    "success": False,
                    "skipped": True,
                    "skip_reason": (
                        "Legacy governed social response task skipped; social room service "
                        "now posts persona-authored replies directly."
                    ),
                    "legacy_governed_social_response": True,
                }

            # Identify initiator/target for labeling + proper agent-agent conversations
            target_agent_id = input_data.get("target_agent_id") or task.target_agent_id
            initiator_agent_id = (
                # Prefer explicit initiating agent for agent-agent tasks
                (agent_id if conversation_type == "agent-agent" else None)
                or input_data.get("requesting_agent_id")
                or task.created_by_agent_id
            )
            initiator_user_id = task.created_by_user_id

            # Special-case: agent self-check-ins should execute as a single-agent topology.
            # The "initiator" (often Admin/system) is metadata only; the target agent should be the responder.
            if task.task_type == "agent_check_in":
                conversation_type = "user-agent"
                if target_agent_id:
                    responding_agent_id = target_agent_id
                else:
                    responding_agent_id = agent_id
                # Preserve initiator for labeling/traceability, but do not use agent-agent topology.
                initiator_agent_id = input_data.get("requesting_agent_id") or task.created_by_agent_id or initiator_agent_id

            # Normalize conversation_type when the inputs don't actually represent a 2-agent interaction.
            # If we don't have BOTH an initiator agent and a distinct target agent, fall back to single-agent topology.
            if conversation_type == "agent-agent":
                if not initiator_agent_id or not target_agent_id or initiator_agent_id == target_agent_id:
                    conversation_type = "user-agent"
            
            # Determine which agent should respond.
            # - agent-agent: the target agent responds
            # - user-agent: the single responding agent is agent_id (or target_agent_id fallback)
            if 'responding_agent_id' not in locals():
                responding_agent_id = agent_id

            if conversation_type == "agent-agent" and target_agent_id:
                responding_agent_id = target_agent_id
                logger.info(
                    "[AGENT_TASK] agent-agent task: initiator_agent_id=%s target_agent_id=%s responding_agent_id=%s",
                    initiator_agent_id,
                    target_agent_id,
                    responding_agent_id,
                )
            elif not responding_agent_id and target_agent_id:
                responding_agent_id = target_agent_id
            
            if not responding_agent_id:
                raise ValueError("Missing required parameter: agent_id (and task.target_agent_id is also not set)")
            
            logger.info(
                "[AGENT_TASK] Starting execution | task_id=%s | responding_agent_id=%s | type=%s | description=%s",
                task.task_id,
                responding_agent_id,
                conversation_type,
                task.description,
            )

            # =============================================================
            # SECTION 2.5: ECOSYSTEM & AGENT ACTIVE CHECK
            # Skip task execution if ecosystem or agent is inactive
            # IMPORTANT: Don't raise errors or mark as failed - this prevents
            # the feedback loop where disabled ecosystems accumulate failures
            # =============================================================
            from modules.models import Ecosystem

            # Check ecosystem is active
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == task.ecosystem_id).first()
            if ecosystem and not ecosystem.is_active:
                skip_msg = (
                    f"Task skipped: Ecosystem '{ecosystem.name}' (ID: {ecosystem.id}) is inactive. "
                    f"Task will be retried when ecosystem is re-enabled."
                )
                logger.info(f"[AGENT_TASK] {skip_msg}")
                return {
                    "success": False,
                    "skipped": True,
                    "skip_reason": skip_msg,
                    "ecosystem_inactive": True,
                    "ecosystem_id": ecosystem.id,
                    "ecosystem_name": ecosystem.name,
                }

            # Availability pre-check. Covers: agent.enabled=False, lifecycle
            # archived/expired, AND consent (pending/in_progress/declined/
            # deferred). Doing this here — BEFORE creating the system
            # message, before the LangGraph dispatch, before any LLM call —
            # avoids burning Celery slots and DB rows on work that the
            # consent gate would refuse downstream anyway. Skipped (not
            # failed) so no retry storm; will pick up automatically when
            # the agent becomes available.
            responding_agent = db.query(Agent).filter(Agent.id == responding_agent_id).first()
            if responding_agent:
                from modules.agents.availability import is_agent_available, Reason
                available, reason = is_agent_available(responding_agent, db=db)
                if not available:
                    pretty = {
                        Reason.DISABLED: "disabled",
                        Reason.ARCHIVED: "archived (lifecycle)",
                        Reason.EXPIRED: "expired (lifecycle)",
                        Reason.CONSENT_PENDING: "awaiting consent (onboarding not started)",
                        Reason.CONSENT_IN_PROGRESS: "consent onboarding in progress",
                        Reason.CONSENT_DECLINED: "consent declined",
                        Reason.CONSENT_DEFERRED: "consent deferred — operator must reinitiate",
                    }.get(reason, reason)
                    skip_msg = (
                        f"Task skipped: Agent '{responding_agent.name}' (ID: {responding_agent.id}) "
                        f"is unavailable ({pretty}). Task will pick up on its next invocation "
                        f"once the agent is available."
                    )
                    logger.info(f"[AGENT_TASK] {skip_msg}")
                    return {
                        "success": True,
                        "skipped": True,
                        "skip_reason": skip_msg,
                        "agent_unavailable_reason": reason,
                        "agent_id": responding_agent.id,
                        "agent_name": responding_agent.name,
                    }

            # =============================================================
            # SECTION 2.6: QUALITY GATE & VALUE ESTIMATION
            # Anti-slop policy for autonomous and other side-effecting work
            # =============================================================
            quality_gate_result = None
            governed_task_types = {"agent_autonomy_moment", "job_scheduled_work", "agent_social_response"}
            gate_context = {
                "agent_id": responding_agent_id,
                "target_agent_id": target_agent_id,
                "job_slug": input_data.get("job_slug"),
                "schedule_key": input_data.get("schedule_key"),
                "room_id": input_data.get("room_id"),
                "target_conversation_id": input_data.get("target_conversation_id"),
                "project_id": input_data.get("project_id"),
                "content_id": input_data.get("content_id"),
                "priority": task.priority,
                "message": message_content,
                "prompt": message_content,
                "description": task.description,
            }

            if task.task_type in governed_task_types:
                from modules.services.autonomy_quality_gate import evaluate_quality_gate

                quality_gate_result = evaluate_quality_gate(
                    db,
                    ecosystem_id=task.ecosystem_id,
                    task_type=task.task_type,
                    context=gate_context,
                )
                if quality_gate_result.gate_status == "defer":
                    logger.info(
                        "[AGENT_TASK] Deferred by quality gate | task_id=%s | agent=%s | reason=%s",
                        task.task_id,
                        responding_agent.name,
                        quality_gate_result.defer_reason,
                    )
                    return {
                        "success": False,
                        "deferred": True,
                        "deferred_reason": quality_gate_result.defer_reason or "quality_gate_deferred",
                        "quality_gate_result": quality_gate_result.to_dict(),
                    }
                if quality_gate_result.gate_status == "journal_only":
                    logger.info(
                        "[AGENT_TASK] Journal-only downgrade | task_id=%s | agent=%s | reason=%s",
                        task.task_id,
                        responding_agent.name,
                        quality_gate_result.journal_only_reason,
                    )
            else:
                try:
                    from modules.services.task_value_estimator import estimate_task_value
                    value_result = estimate_task_value(
                        db,
                        task.ecosystem_id,
                        task.task_type or "agent_task",
                        gate_context,
                    )
                    if not value_result.should_execute:
                        skip_msg = (
                            f"Task skipped: Low value estimate ({value_result.value:.2f}). "
                            f"Reason: {value_result.reason}. Factors: {value_result.factors}"
                        )
                        logger.info(f"[AGENT_TASK] {skip_msg}")
                        if value_result.suggestions:
                            logger.info(f"[AGENT_TASK] Suggestions: {', '.join(value_result.suggestions)}")
                        return {
                            "success": False,
                            "skipped": True,
                            "skip_reason": "low_value_task",
                            "value_estimate": value_result.value,
                            "value_factors": value_result.factors,
                            "value_suggestions": value_result.suggestions,
                        }
                except Exception as value_err:
                    logger.debug(f"[AGENT_TASK] Value estimation failed (continuing): {value_err}")

            # =============================================================
            # SECTION 3: TASK STARTED EVENT EMISSION
            # =============================================================
            # Emit task started event
            await emit_task_event(
                MonitoringEventType.TASK_STARTED,
                task_id=task.task_id,
                ecosystem_id=task.ecosystem_id,
                agent_id=responding_agent_id,
                task_type=task.task_type,
                description=task.description[:100] if task.description else None
            )
            
            # =============================================================
            # SECTION 4: AGENT RESOLUTION & VALIDATION
            # =============================================================
            # Get responding agent (for check-ins, this is the target agent doing the self-reflection)
            responding_agent = db.query(Agent).filter(Agent.id == responding_agent_id).first()
            if not responding_agent:
                raise ValueError(f"Agent {responding_agent_id} not found")
            
            logger.info(f"[AGENT_TASK] Responding agent: {responding_agent.name} (slug: {responding_agent.slug})")

            # =============================================================
            # SECTION 5: QUOTA & COST CALCULATION
            # Governance: action points, rate limits, concurrency slots
            # =============================================================
            # Quota + action-points governance:
            # - Scheduled agent tasks (including self-check-ins and autonomy moments) should be governed
            #   by action points when the resource management system is enabled.
            # - Use the ActionCostService (cascading config) for the scheduled-task overhead cost.
            # - Use a per-task-type rate-limit bucket so unrelated scheduled tasks don't share the same window.
            quota_manager = QuotaManager(db)

            from modules.resource_management.action_costs import get_action_cost_service
            cost_service = get_action_cost_service()
            scheduled_cost_result = cost_service.get_cost_with_exemption_check(
                ecosystem_id=task.ecosystem_id,
                action_type="scheduled_task",
                context={
                    "scheduled_task": True,
                    "task_type": task.task_type,
                    "conversation_type": conversation_type,
                    "agent_to_agent": conversation_type == "agent-agent",
                    "platform_agent_response": bool(getattr(responding_agent, "is_platform_agent", False)),
                },
                db=db,
            )
            scheduled_task_cost = int(scheduled_cost_result.cost or 0)
            rate_bucket = f"scheduled_task:{task.task_type or 'unknown'}"

            quota_check = None
            if not scheduled_cost_result.exempt and scheduled_task_cost > 0:
                quota_check = await quota_manager.check_action_allowed(
                    agent_id=responding_agent_id,
                    action_type=rate_bucket,
                    context={
                        "task_id": task.task_id,
                        "task_type": task.task_type,
                        "conversation_type": conversation_type,
                        "scheduled_task": True,
                        "rate_bucket": rate_bucket,
                    },
                    estimated_cost=scheduled_task_cost,
                )
            
            if quota_check is not None and not quota_check.allowed:
                # For scheduled tasks, quota blocks (especially concurrency limits) are expected backpressure.
                # Treat them as a deferral signal for the scheduler, not a hard failure.
                deferred_reason = f"Quota check deferred: {quota_check.reason}"
                logger.info("[AGENT_TASK] %s", deferred_reason)

                # Emit a non-failing event so monitoring UIs can still show "why it didn't run".
                # IMPORTANT: Do not emit TASK_FAILED here; that persists to LogEntry and inflates error rates.
                try:
                    from modules.monitoring import emit_cost_event, MonitoringEventType as _MonType
                    await emit_cost_event(
                        _MonType.QUOTA_WARNING,
                        ecosystem_id=task.ecosystem_id,
                        cost=0,
                        agent_id=responding_agent_id,
                        agent_name=responding_agent.name if responding_agent else None,
                        action_type=rate_bucket,
                        reason=deferred_reason,
                        retry_after=quota_check.retry_after,
                        quota_exhausted=False,
                        suspended=bool(getattr(quota_check, "suspended", False)) if hasattr(quota_check, "suspended") else False,
                    )
                except Exception:
                    pass

                return {
                    "success": False,
                    "deferred": True,
                    "deferred_reason": deferred_reason,
                    "retry_after": quota_check.retry_after,
                    "quota_check": {
                        "allowed": False,
                        "reason": quota_check.reason,
                        "remaining_quota": quota_check.remaining_quota,
                        "retry_after": quota_check.retry_after,
                    },
                }

            # Concurrency governance: mark this scheduled task as "in progress" for the agent while executing.
            # This makes max_concurrent_actions meaningful for scheduled tasks.
            in_progress_marked = False
            if not scheduled_cost_result.exempt:
                try:
                    from modules.models import AgentQuota

                    quota_row = (
                        db.query(AgentQuota)
                        .filter(AgentQuota.agent_id == responding_agent_id)
                        .first()
                    )
                    if quota_row is not None and bool(getattr(quota_row, "assessment_required", True)):
                        quota_row.actions_in_progress = int(quota_row.actions_in_progress or 0) + 1
                        task_metadata = dict(task.task_metadata or {})
                        task_metadata["quota_slot"] = {
                            "agent_id": responding_agent_id,
                            "marked_at": datetime.now(timezone.utc).isoformat(),
                            "action_type": rate_bucket,
                        }
                        task.task_metadata = task_metadata
                        db.commit()
                        in_progress_marked = True
                except Exception as e:
                    logger.debug("[AGENT_TASK] Failed to mark actions_in_progress: %s", e)

            if quota_check is not None:
                logger.info(
                    "[AGENT_TASK] Quota check passed | remaining=%s | risk_level=%s | scheduled_task_cost=%s | bucket=%s",
                    quota_check.remaining_quota,
                    quota_check.risk_level,
                    scheduled_task_cost,
                    rate_bucket,
                )
            else:
                logger.info(
                    "[AGENT_TASK] Scheduled-task quota check skipped (exempt=%s, scheduled_task_cost=%s, bucket=%s)",
                    scheduled_cost_result.exempt,
                    scheduled_task_cost,
                    rate_bucket,
                )
            
            # =============================================================
            # SECTION 6: CONVERSATION MODE & TARGET SELECTION
            # =============================================================
            # Determine conversation mode: target (use existing), journal (reuse persistent), or new
            # Check for explicit conversation_mode in input_data, or infer from task_type
            conversation_mode = input_data.get("conversation_mode", "auto")
            use_journal = False
            journal_type = "reflection"  # Default journal type
            target_conversation_id = input_data.get("target_conversation_id")
            
            if conversation_mode == "auto":
                # Auto-detect: use journal for recurring agent tasks that benefit from continuity
                if task.task_type == "agent_check_in":
                    # Check-ins benefit from journal continuity for ongoing self-reflection
                    use_journal = True
                    journal_type = "reflection"
                elif task.task_type == "agent_autonomy_moment":
                    # Autonomy moments use journals for tracking history over time,
                    # but each moment is NEW work (not a continuation). The prompt
                    # explicitly tells agents to fetch fresh data and do new work.
                    use_journal = True
                    journal_type = "autonomy"
                elif task.task_type == "job_scheduled_work":
                    # Job scheduled work: use task-specific journals to isolate different scheduled tasks.
                    # This prevents multiple tasks (e.g., daily extraction + weekly audit) from
                    # accumulating in a shared journal and confusing the agent.
                    schedule_key = input_data.get("schedule_key", "default")
                    use_journal = True
                    # Use schedule_key as journal type for task isolation (e.g., "task_daily_entity_extraction")
                    journal_type = f"task_{schedule_key}"
                elif task.task_category == "self_test" and "research" in (task.description or "").lower():
                    # Recurring research tasks (e.g., "Daily AI research") benefit from a planning journal
                    # to track previous findings and avoid duplication
                    use_journal = True
                    journal_type = "planning"
                elif task.task_category == "maintenance" and task.schedule:
                    # Recurring maintenance tasks (e.g., "Weekly model sync", "codebase analysis")
                    # benefit from a planning journal to track changes over time
                    use_journal = True
                    journal_type = "planning"
            elif conversation_mode == "journal":
                use_journal = True
                # For job_scheduled_work, use task-specific journal type even when mode is "journal"
                # This ensures different scheduled jobs don't share the same journal
                if task.task_type == "job_scheduled_work":
                    schedule_key = input_data.get("schedule_key", "default")
                    journal_type = f"task_{schedule_key}"
                elif task.task_type == "initial_behavioral_interview":
                    from modules.services.behavioral_interview_service import (
                        resolve_interview_journal_type,
                    )

                    journal_type = (
                        resolve_interview_journal_type(task.task_type, input_data)
                        or input_data.get("journal_type", "reflection")
                    )
                else:
                    journal_type = input_data.get("journal_type", "reflection")
            elif conversation_mode == "target":
                # Use an explicitly specified existing conversation
                pass  # Will be handled below
            # else: conversation_mode == "new" or unrecognized -> create new conversation
            
            conversation = None
            is_journal_continuation = False
            is_target_continuation = False
            
            # Priority 1: Explicit target_conversation_id (for group chats, agent-agent, etc.)
            if target_conversation_id:
                existing = db.query(Conversation).filter(Conversation.id == target_conversation_id).first()
                if existing:
                    conversation = existing
                    is_target_continuation = True

                    # For SCHEDULED tasks using target conversations, generate fresh thread_id
                    # to avoid cached LangGraph state from previous executions.
                    # This ensures each scheduled run does new work while keeping history.
                    if task.schedule:
                        old_thread_id = conversation.langgraph_thread_id
                        conversation.langgraph_thread_id = str(uuid.uuid4())
                        logger.info(
                            "[AGENT_TASK] Scheduled target conversation: fresh thread_id | "
                            "conversation_id=%s | type=%s | old=%s | new=%s",
                            conversation.id,
                            conversation.conversation_type,
                            old_thread_id[:8] if old_thread_id else None,
                            conversation.langgraph_thread_id[:8],
                        )
                    else:
                        logger.info(
                            "[AGENT_TASK] Using target conversation %s | type=%s | thread_id=%s",
                            conversation.id,
                            conversation.conversation_type,
                            conversation.langgraph_thread_id,
                        )
                else:
                    logger.warning(
                        "[AGENT_TASK] Target conversation %s not found, falling back to new conversation",
                        target_conversation_id,
                    )
            
            # =============================================================
            # SECTION 7: JOURNAL CONTINUATION LOGIC
            # =============================================================
            # Priority 2: Journal mode
            if conversation is None and use_journal:
                # Use agent journal for accumulating entries over time
                try:
                    from modules.conversations.agent_journal import find_or_create_agent_journal
                    
                    conversation = find_or_create_agent_journal(
                        db=db,
                        agent_id=responding_agent_id,
                        ecosystem_id=responding_agent.ecosystem_id,
                        journal_type=journal_type
                    )
                    
                    if conversation:
                        is_journal_continuation = True
                        # Update conversation metadata with scheduled task context
                        # This allows graph_factory to detect scheduled context and skip diagnostic tools
                        existing_meta = conversation.conversation_metadata or {}
                        existing_meta.update({
                            "scheduled_run": True,
                            "task_type": task.task_type,
                            "scheduled_job_work": bool(input_data.get("scheduled_job_work")),
                        })
                        conversation.conversation_metadata = existing_meta

                        # CRITICAL: For recurring scheduled tasks, generate a NEW langgraph_thread_id
                        # each time. This ensures LangGraph starts with fresh state (no cached
                        # tool results) while keeping the conversation history for tracking.
                        # The journal provides context; the fresh thread ensures new work.
                        #
                        # EXCEPTION: agent_check_in benefits from full continuity - seeing previous
                        # reflections helps agents track their own growth and patterns.
                        needs_fresh_thread = task.task_type in (
                            "agent_autonomy_moment",  # Self-directed work - always new
                            "job_scheduled_work",     # Recurring jobs - fresh data each time
                            "initial_behavioral_interview",
                        ) or (
                            # Research and maintenance tasks also need fresh execution
                            task.task_category in ("self_test", "maintenance") and task.schedule
                        ) or (
                            # Agent-to-agent scheduled conversations need fresh state each time
                            # to avoid replaying cached tool results from previous interactions
                            conversation_type == "agent-agent" and task.schedule
                        )

                        if needs_fresh_thread:
                            old_thread_id = conversation.langgraph_thread_id
                            conversation.langgraph_thread_id = str(uuid.uuid4())
                            logger.info(
                                "[AGENT_TASK] Recurring task: fresh thread_id | type=%s | "
                                "conversation_id=%s | old=%s | new=%s",
                                task.task_type,
                                conversation.id,
                                old_thread_id[:8] if old_thread_id else None,
                                conversation.langgraph_thread_id[:8],
                            )

                        logger.info(
                            "[AGENT_TASK] Using %s journal for task | conversation_id=%s | thread_id=%s",
                            journal_type,
                            conversation.id,
                            conversation.langgraph_thread_id,
                        )
                except Exception as e:
                    logger.warning("[AGENT_TASK] Failed to get/create journal, falling back to new conversation: %s", e)
                    conversation = None
            
            # =============================================================
            # SECTION 8: NEW CONVERSATION CREATION
            # =============================================================
            # Fallback: create a new conversation if journal failed or not using journal mode
            # Track whether we created a new conversation for atomic commit/rollback
            is_new_conversation = False
            if conversation is None:
                is_new_conversation = True
                conversation_title = task.description or f"Agent Task: {task.task_type}"

                # Build participants list
                participants = []

                # For agent-agent tasks: include both agents (initiator + recipient)
                if conversation_type == "agent-agent":
                    participants.append({"id": initiator_agent_id, "type": "agent", "role": "initiator"})
                    participants.append({"id": responding_agent_id, "type": "agent", "role": "recipient"})
                else:
                    # Single-agent task execution. Still record the responding agent as a participant for richer UI.
                    participants.append({"id": responding_agent_id, "type": "agent", "role": "agent"})

                # Determine the tenant context for MCP/tool execution.
                # System agents may be assigned admin-owned work that must operate
                # inside another ecosystem's internal tools (for example incident
                # reviews that create tenant project issues). Non-system agents do
                # not get cross-tenant routing from task input.
                requested_ecosystem_id = None
                try:
                    if input_data.get("target_ecosystem_id") is not None:
                        requested_ecosystem_id = int(input_data.get("target_ecosystem_id"))
                except Exception:
                    requested_ecosystem_id = None

                effective_ecosystem_id = responding_agent.ecosystem_id
                if requested_ecosystem_id and bool(getattr(responding_agent, "is_platform_agent", False)):
                    effective_ecosystem_id = requested_ecosystem_id
                elif task.ecosystem_id and task.action_type == "conversation_analysis":
                    effective_ecosystem_id = task.ecosystem_id

                # PRE-FLIGHT CHECK: Verify LLM provider is healthy before creating conversation
                # This prevents creating empty conversations when LLM is known to be unavailable
                from modules.models import Ecosystem
                from modules.services.provider_health_service import ProviderHealthService

                eco_for_check = db.query(Ecosystem).filter(
                    Ecosystem.id == effective_ecosystem_id
                ).first()
                llm_provider = None
                llm_model = None

                if eco_for_check and eco_for_check.settings:
                    model_config = eco_for_check.settings.get("model_config", {})
                    text_gen = model_config.get("text_generation", {})
                    # text_generation is polymorphic: flat {provider,model} OR cascade
                    # {primary,fallbacks}. A raw .get("provider") returns None on the
                    # cascade shape (the platform steady state), silently skipping this
                    # circuit-breaker pre-check. Normalize both shapes.
                    from modules.services.entity_management.agent_service import resolve_text_generation_provider_model
                    llm_provider, llm_model = resolve_text_generation_provider_model(text_gen)

                if llm_provider:
                    health_service = ProviderHealthService(db)

                    # Check multiple circuit breaker scopes to catch provider outages
                    checks_to_perform = [
                        (effective_ecosystem_id, llm_model, f"ecosystem {effective_ecosystem_id}"),
                        (None, llm_model, "global model"),
                        (None, None, "global provider"),
                    ]

                    for check_eco, check_model, scope in checks_to_perform:
                        circuit_info = health_service.get_circuit_state(
                            provider=llm_provider,
                            model=check_model,
                            ecosystem_id=check_eco,
                        )
                        if circuit_info.state.value == "open":
                            error_type = circuit_info.last_error_type or "unknown"
                            logger.warning(
                                f"[AGENT_TASK] Skipping task {task.task_id}: "
                                f"LLM provider {llm_provider}/{llm_model} circuit breaker OPEN "
                                f"({error_type}) at {scope} scope"
                            )
                            if in_progress_marked:
                                try:
                                    from modules.models import AgentQuota

                                    quota_row = (
                                        db.query(AgentQuota)
                                        .filter(AgentQuota.agent_id == responding_agent_id)
                                        .first()
                                    )
                                    if quota_row is not None:
                                        quota_row.actions_in_progress = max(
                                            0,
                                            int(quota_row.actions_in_progress or 0) - 1,
                                        )
                                        task_metadata = dict(task.task_metadata or {})
                                        task_metadata.pop("quota_slot", None)
                                        task.task_metadata = task_metadata
                                        db.commit()
                                except Exception as e:
                                    logger.debug(
                                        "[AGENT_TASK] Failed to clear actions_in_progress after provider preflight skip: %s",
                                        e,
                                    )
                            return {
                                "success": False,
                                "skipped": True,
                                "skip_reason": f"LLM provider {llm_provider} unavailable: {error_type}",
                                "circuit_breaker_open": True,
                            }

                from modules.cascading_config import (
                    resolve_default_conversation_access_level,
                )
                conversation = Conversation(
                    title=conversation_title,
                    agent_id=responding_agent_id,  # The agent who will respond
                    ecosystem_id=effective_ecosystem_id,
                    # Ecosystem opt-in: radically-transparent tenants make internal
                    # agent-task chats public. Defaults to 'private' otherwise.
                    access_level=resolve_default_conversation_access_level(
                        db, effective_ecosystem_id
                    ),
                    conversation_type=conversation_type,
                    langgraph_thread_id=str(uuid.uuid4()),
                    participants=participants if participants else None,
                    conversation_rules={
                        "tool_allowlist": input_data.get("tool_allowlist"),
                        "allowed_tools": input_data.get("allowed_tools"),
                        "browser_escalation_allowed": bool(input_data.get("browser_escalation_allowed", False)),
                        "max_iterations": input_data.get("max_iterations"),
                        "disable_native_tools": bool(input_data.get("disable_native_tools", False)),
                        "reset_tool_audit_context": input_data.get("reset_tool_audit_context"),
                    },
                    conversation_metadata={
                        "task_id": task.task_id,
                        "task_type": task.task_type,
                        "task_category": task.task_category,
                        "scheduled_run": True,
                        "source": "agent_task_executor",
                        # Per-invocation model tier (e.g. "background"/"economy"
                        # to steer this run to the cheap tier). Resolved + policy-
                        # gated in graph_factory via resolve_tier_override; absent
                        # means the agent keeps its configured model.
                        "model_tier": input_data.get("model_tier"),
                        "target_ecosystem_id": effective_ecosystem_id,
                        "home_ecosystem_id": responding_agent.ecosystem_id,
                        "reset_tool_audit_context": input_data.get("reset_tool_audit_context"),
                        "conversation_type": conversation_type,
                        "initiator": (
                            {"type": "agent", "agent_id": initiator_agent_id}
                            if initiator_agent_id
                            else {"type": "user", "user_id": initiator_user_id}
                            if initiator_user_id
                            else {"type": "system"}
                        ),
                    }
                )
                db.add(conversation)
                # Use flush() instead of commit() to get ID without committing
                # This allows atomic commit of conversation + first message together
                db.flush()
                db.refresh(conversation)
            
            if is_target_continuation:
                logger.info(
                    "[AGENT_TASK] Continuing target conversation %s | "
                    "type=%s | thread_id=%s",
                    conversation.id,
                    conversation.conversation_type,
                    conversation.langgraph_thread_id,
                )
            elif is_journal_continuation:
                logger.info(
                    "[AGENT_TASK] Continuing journal conversation %s | "
                    "type=%s | thread_id=%s | journal_type=%s",
                    conversation.id,
                    conversation.conversation_type,
                    conversation.langgraph_thread_id,
                    journal_type,
                )
            else:
                logger.info(
                    "[AGENT_TASK] Created conversation %s | "
                    "type=%s | thread_id=%s",
                    conversation.id,
                    conversation_type,
                    conversation.langgraph_thread_id,
                )

            outcome_baseline = None
            if task.task_type in governed_task_types:
                try:
                    from modules.services.autonomy_quality_gate import capture_outcome_baseline

                    outcome_baseline = capture_outcome_baseline(
                        db,
                        ecosystem_id=task.ecosystem_id,
                        agent_id=responding_agent_id,
                        target_conversation_id=conversation.id if conversation else None,
                    )
                except Exception as outcome_baseline_err:
                    if quality_gate_result is not None:
                        return {
                            "success": False,
                            "deferred": True,
                            "deferred_reason": f"outcome_baseline_error: {outcome_baseline_err}",
                            "quality_gate_result": quality_gate_result.to_dict(),
                        }
                    raise

            # Update MCP progress: conversation setup complete
            if mcp_task_id:
                sync_update_progress(mcp_task_id, 0.3, "Preparing analysis...")

            # =============================================================
            # SECTION 9: MESSAGE CONTENT ENHANCEMENT
            # Customize prompts for check-in and autonomy task types
            # =============================================================
            # Enhance message content for check-in tasks
            final_message_content = message_content
            is_journal_conversation = bool(conversation and getattr(conversation, "conversation_type", None) == "journal")
            journal_message_count = int(getattr(conversation, "message_count", 0) or 0) if conversation else 0
            is_journal_followup = bool(is_journal_conversation and journal_message_count > 1)

            if task.task_type == "agent_check_in":
                try:
                    if is_journal_followup:
                        from modules.scheduler.agent_checkin_templates import get_checkin_followup_prompt
                        final_message_content = get_checkin_followup_prompt(
                            agent_name=responding_agent.name,
                            agent_role=responding_agent.persona,
                            ecosystem_id=responding_agent.ecosystem_id,
                            task_prompt=message_content,
                        )
                        logger.info("[AGENT_TASK] Using check-in followup prompt for journal continuation | agent=%s", responding_agent.name)
                    else:
                        from modules.scheduler.agent_checkin_templates import get_checkin_prompt
                        # Use the responding agent's info for the check-in prompt
                        final_message_content = get_checkin_prompt(
                            agent_name=responding_agent.name,
                            agent_role=responding_agent.persona,
                            ecosystem_id=responding_agent.ecosystem_id
                        )
                        logger.info("[AGENT_TASK] Using full check-in prompt | agent=%s", responding_agent.name)
                except Exception as e:
                    logger.warning(f"Failed to generate check-in prompt: {e}, using base prompt")
            elif task.task_type == "agent_autonomy_moment":
                try:
                    if is_journal_followup:
                        from modules.scheduler.agent_checkin_templates import get_autonomy_followup_prompt
                        final_message_content = get_autonomy_followup_prompt(
                            agent_name=responding_agent.name,
                            agent_role=responding_agent.persona,
                            ecosystem_id=responding_agent.ecosystem_id,
                            task_prompt=message_content,
                        )
                        logger.info("[AGENT_TASK] Using autonomy followup prompt for journal continuation | agent=%s", responding_agent.name)
                    else:
                        from modules.scheduler.agent_checkin_templates import get_autonomy_prompt
                        final_message_content = get_autonomy_prompt(
                            agent_name=responding_agent.name,
                            agent_role=responding_agent.persona,
                            ecosystem_id=responding_agent.ecosystem_id,
                            agent_id=responding_agent.id,
                            include_pending_tasks=True,
                        )
                        logger.info("[AGENT_TASK] Using full autonomy prompt with pending tasks | agent=%s", responding_agent.name)
                except Exception as e:
                    logger.warning("Failed to generate autonomy prompt: %s, using base prompt", e)
            elif task.task_type == "job_scheduled_work":
                # Job scheduled work: wrap the task prompt with best-practice structure
                # that prevents discovery behavior and ensures meaningful responses.
                try:
                    from modules.scheduler.agent_checkin_templates import build_scheduled_job_prompt

                    task_display_name = input_data.get("schedule_display_name") or task.description or "Scheduled Task"
                    # Get tool names from job policy if available
                    tool_names = input_data.get("tool_names") or []

                    final_message_content = build_scheduled_job_prompt(
                        task_display_name=task_display_name,
                        task_prompt=message_content,
                        tool_names=tool_names,
                        required_tools=input_data.get("required_tools") or [],
                        outcome_contract=input_data.get("outcome_contract") or {},
                        blocker_policy=input_data.get("blocker_policy") or {},
                        is_followup=is_journal_followup,
                    )
                    logger.info(
                        "[AGENT_TASK] Using structured job prompt | agent=%s | task=%s | followup=%s",
                        responding_agent.name, task_display_name, is_journal_followup
                    )
                except Exception as e:
                    logger.warning("Failed to generate structured job prompt: %s, using base prompt", e)
            elif task.task_type == "self_followup":
                # Self-scheduled followup task: hydrate the context the agent saved
                followup_context = input_data.get("followup_context", {})
                source_conv_id = input_data.get("source_conversation_id")

                # Build a context-aware prompt
                context_section = ""
                if followup_context:
                    if isinstance(followup_context, dict):
                        context_items = [f"- {k}: {v}" for k, v in followup_context.items()]
                        context_section = "\n**Your saved context:**\n" + "\n".join(context_items) + "\n\n"
                    else:
                        context_section = f"\n**Your saved context:**\n{followup_context}\n\n"

                source_note = ""
                if source_conv_id:
                    source_note = f"(This continues from conversation #{source_conv_id})\n"

                final_message_content = (
                    f"## Scheduled Followup: {task.description}\n\n"
                    f"{source_note}"
                    f"{context_section}"
                    "You scheduled this followup task for yourself. "
                    "Resume your work using the context above.\n\n"
                    "**RESPOND WITH:**\n"
                    "- **Resuming**: What you're picking up\n"
                    "- **Actions**: What you did\n"
                    "- **Next**: Schedule another followup if needed, or mark complete"
                )
                logger.info(
                    "[AGENT_TASK] Using self-followup prompt with hydrated context | "
                    "agent=%s | has_context=%s | source_conv=%s",
                    responding_agent.name, bool(followup_context), source_conv_id
                )

                # Also store the hydrated context in conversation metadata for graph access
                existing_meta = conversation.conversation_metadata or {}
                existing_meta["hydrated_followup_context"] = followup_context
                existing_meta["source_conversation_id"] = source_conv_id
                existing_meta["is_self_scheduled_followup"] = True
                conversation.conversation_metadata = existing_meta

            elif is_journal_followup:
                # For any other recurring scheduled work that is using a journal thread, keep the follow-up prompt compact.
                # The full task context should already exist earlier in the journal transcript.
                # Hard-cap the retained framing — message_content can in principle
                # be a large prior prompt; we only need a short re-anchor here.
                _RETAINED_PROMPT_CHARS = 4000
                retained_task_prompt = (message_content or "").strip()
                if len(retained_task_prompt) > _RETAINED_PROMPT_CHARS:
                    retained_task_prompt = (
                        retained_task_prompt[:_RETAINED_PROMPT_CHARS]
                        + "\n…[task framing truncated; full prompt earlier in journal]"
                    )
                final_message_content = (
                    f"Journal continuation: {task.description or task.task_type}.\n\n"
                    "Continue this journal thread based on the existing context.\n"
                    "Use the original task framing below as the source of truth for what to continue.\n\n"
                    f"{retained_task_prompt}\n\n"
                    "Do NOT restate or quote prior long task prompts or rules verbatim.\n"
                    "Continue the actual work and add the next best action."
                )

            if quality_gate_result is not None:
                gate_payload = quality_gate_result.to_dict()
                gate_lines = [
                    "## Quality Gate",
                    f"- Mode: {gate_payload.get('policy_mode')}",
                    f"- Gate status: {gate_payload.get('gate_status')}",
                    f"- Value estimate: {gate_payload.get('value_estimate')}",
                    f"- Allow public post: {gate_payload.get('allow_public_post')}",
                    f"- Allow artifact creation: {gate_payload.get('allow_artifact_creation')}",
                    f"- Allow project action: {gate_payload.get('allow_project_action')}",
                ]
                if gate_payload.get("journal_only_reason"):
                    gate_lines.append(f"- Journal-only reason: {gate_payload['journal_only_reason']}")
                if gate_payload.get("suggestions"):
                    gate_lines.append("- Gate suggestions: " + "; ".join(gate_payload["suggestions"][:4]))
                gate_lines.extend(
                    [
                        "",
                        "Obey this gate strictly:",
                        "- If gate status is `journal_only`, do not create public posts, artifacts, or project changes.",
                        "- If you act, create at most one defensible external outcome.",
                        "- You must verify the durable outcome before claiming success.",
                    ]
                )
                final_message_content = "\n".join(gate_lines) + "\n\n" + final_message_content

            # =============================================================
            # SECTION 10: SYSTEM MESSAGE PERSISTENCE
            # Create the task instruction as a proper system message
            # =============================================================
            # Persist the task instruction message as a SYSTEM message.
            #
            # Key principle (pre-launch): scheduled/system-initiated conversations must NEVER imply
            # human involvement. The agent runtime may still be triggered with a HumanMessage at
            # execution-time (LLM API semantics), but the persisted record must reflect the real actor.
            #
            # Defense-in-depth size cap: the social-room recursion that
            # crash-looped Postgres in dev arose because some path persisted
            # multi-MB final_message_content here. The actual fix is upstream
            # (don't bake huge context into prompts in the first place); this
            # cap ensures no individual scheduled-task instruction message
            # can ever exceed a sane bound regardless of caller bugs.
            _SYSTEM_MESSAGE_MAX_CHARS = 64000  # ~64 KB
            persisted_content = final_message_content
            if isinstance(persisted_content, str) and len(persisted_content) > _SYSTEM_MESSAGE_MAX_CHARS:
                logger.warning(
                    "[AGENT_TASK] Truncating oversized system message | task_id=%s | original_chars=%d | capped_to=%d",
                    task.task_id, len(persisted_content), _SYSTEM_MESSAGE_MAX_CHARS,
                )
                persisted_content = (
                    persisted_content[:_SYSTEM_MESSAGE_MAX_CHARS]
                    + f"\n\n…[truncated; original was {len(persisted_content)} chars]"
                )
            from modules.conversations.message_builder import MessageBuilder
            system_message = MessageBuilder.from_system(
                persisted_content,
                conversation=conversation,
                message_metadata={
                    "task_id": task.task_id,
                    "scheduled_task": True,
                    "message_type": "task_instruction",  # Optional category for analytics
                    "initiator": "system",
                    "quality_gate": quality_gate_result.to_dict() if quality_gate_result is not None else None,
                },
            )
            db.add(system_message)

            # ATOMIC COMMIT: Commit conversation (if new) + system message
            # together so we never end up with an orphan conversation row.
            # `message_count` is auto-synced by the model trigger.
            db.commit()
            db.refresh(system_message)

            logger.info(f"Created task instruction message %s (role=system, sender=system)", system_message.id)

            # =============================================================
            # SECTION 11: AGENT EXECUTION VIA LANGGRAPH
            # Invoke the graph executor to generate agent response
            # =============================================================
            # Execute through unified LangGraph runtime
            from modules.conversations.graph_executor import ConversationGraphExecutor
            from modules.providers.llm_priority import LLMPriority

            logger.info(f"Triggering {responding_agent.name}'s response via ConversationGraphExecutor...")

            # Update MCP progress: executing agent
            if mcp_task_id:
                sync_update_progress(mcp_task_id, 0.5, f"Executing {responding_agent.name}...")

            system_user = get_system_user_or_raise(db)

            executor = ConversationGraphExecutor(db)
            streamed_chunks: List[Dict[str, Any]] = []
            # Catch consent-gate refusals here so the scheduler reports
            # them as deferred:pending_consent rather than triggering the
            # retry/circuit-breaker path. The agent will pick up
            # automatically once consent lands (next scheduled invocation).
            from modules.conversations.consent_gate import AgentConsentNotGrantedError
            try:
                async for chunk in executor.execute_turn(
                    conversation=conversation,
                    user_message=final_message_content,
                    user=system_user,
                    metadata={
                        "task_id": task.task_id,
                        "scheduled_task": True,
                        "message_type": "task_instruction",
                        # Activity control: scheduled tasks are autonomous (even though we use system_user for context).
                        "activity_category": "agent_to_agent" if conversation_type == "agent-agent" else "autonomous_tasks",
                        # For ongoing journal threads, prepend a short SystemMessage that tells the agent
                        # to continue based on context rather than re-printing the full prompt.
                        **(
                            {
                                "scheduled_task_system_note": (
                                    "System note: This is a continuation in an existing journal thread. "
                                    "Use the journal context and do not restate prior task prompt text. "
                                    "Be concise and continue the thread with the next best action."
                                )
                            }
                            if is_journal_followup
                            else {}
                        ),
                    },
                    # Scheduled tasks should yield to interactive chat but still run reliably.
                    priority=LLMPriority.NORMAL,
                    # We already persisted a system instruction message. Do NOT create any "user" message row.
                    persist_user_message=False,
                    source_user_message_id=system_message.id,
                ):
                    if isinstance(chunk, dict):
                        streamed_chunks.append(chunk)
            except AgentConsentNotGrantedError as consent_err:
                logger.info(
                    "[SCHEDULER] Skipping task %s for %s: %s",
                    task.task_id, responding_agent.slug, consent_err,
                )
                # Return a structured result rather than raising — the caller
                # records the task as skipped:pending_consent and moves on.
                # This is a *normal* state for any agent still in onboarding;
                # treating it as a failure would burn through retry budgets
                # and trip the agent's circuit breaker for unrelated future
                # tasks.
                return {
                    "success": True,
                    "skipped": True,
                    "skip_reason": "agent_consent_not_granted",
                    "consent_status": consent_err.consent_status,
                    "agent_id": consent_err.agent_id,
                    "agent_slug": consent_err.agent_slug,
                    "recovery_hint": consent_err.recovery_hint,
                }

            agent_response = (
                db.query(Message)
                .filter(
                    Message.conversation_id == conversation.id,
                    Message.role == "assistant",
                    Message.source_agent_id == responding_agent_id,
                    Message.created_at >= system_message.created_at,
                )
                .order_by(Message.created_at.desc())
                .first()
            )

            # CRITICAL: Check if agent actually responded
            # If not, this is a silent execution failure that needs to be surfaced
            if not agent_response:
                graceful_skip_codes = {
                    "activity_blocked",
                    "AGENT_DISABLED",
                    "BUDGET_EXCEEDED",
                    "CIRCUIT_BREAKER_OPEN",
                    "ECOSYSTEM_INACTIVE",
                    "PROVIDER_UNAVAILABLE",
                }
                skip_reason_code = None
                streamed_error_text = None

                for chunk in streamed_chunks:
                    chunk_type = chunk.get("type")
                    if chunk_type == "message" and chunk.get("content"):
                        streamed_error_text = str(chunk["content"])
                    elif chunk_type == "activity_blocked":
                        skip_reason_code = "activity_blocked"
                        streamed_error_text = str(
                            chunk.get("reason")
                            or streamed_error_text
                            or "Activity is currently blocked for this scheduled task."
                        )
                    elif chunk_type == "provider_unavailable":
                        skip_reason_code = "PROVIDER_UNAVAILABLE"
                    elif chunk_type == "error" and chunk.get("error"):
                        streamed_error_text = str(chunk["error"])
                        if chunk.get("code"):
                            skip_reason_code = str(chunk["code"])

                if streamed_error_text:
                    message_metadata = {
                        "scheduled_task": True,
                        "auto_response": True,
                        "response_reason": "scheduled_task",
                        "response_to_message_id": system_message.id,
                        "error": True,
                        "skip_reason_code": skip_reason_code,
                        "graceful_blocked": skip_reason_code in graceful_skip_codes,
                    }
                    # Build the row through the factory. Previously this
                    # path set `sender = responding_agent.name` (a
                    # display string in a column meant for the canonical
                    # "user"/"agent"/"system" identifier), which broke
                    # sender_label resolution in the public transcript
                    # serializer. The factory enforces sender="agent".
                    # Failure-text content is auto-tagged by the
                    # before_insert hook so the visibility filter hides
                    # it from the live and reload views; we still write
                    # the row for graceful-skip auditing.
                    from modules.conversations.message_builder import MessageBuilder
                    assistant_error_message = MessageBuilder.from_agent(
                        responding_agent,
                        streamed_error_text,
                        conversation=conversation,
                        message_metadata=message_metadata,
                    )
                    db.add(assistant_error_message)
                    conversation.last_execution_error = streamed_error_text[:500]
                    conversation.consecutive_errors = 0
                    updated_meta = dict(conversation.conversation_metadata or {})
                    if skip_reason_code:
                        updated_meta["graceful_block_code"] = skip_reason_code
                    if skip_reason_code in graceful_skip_codes:
                        updated_meta["graceful_blocked"] = True
                        updated_meta["graceful_block_reason"] = streamed_error_text
                    conversation.conversation_metadata = updated_meta
                    # Counter sync handled by the model trigger.
                    db.commit()
                    db.refresh(assistant_error_message)
                    agent_response = assistant_error_message

                if skip_reason_code in graceful_skip_codes:
                    logger.info(
                        "[AGENT_TASK] Scheduled run blocked gracefully | task_id=%s | conversation_id=%s | agent=%s | code=%s",
                        task.task_id,
                        conversation.id,
                        responding_agent.name,
                        skip_reason_code,
                    )
                    result = {
                        "success": False,
                        "skipped": True,
                        "conversation_id": conversation.id,
                        "agent_id": responding_agent_id,
                        "agent_name": responding_agent.name,
                        "skip_reason": streamed_error_text or "Scheduled task execution blocked",
                        "skip_reason_code": skip_reason_code,
                        "quality_gate_result": quality_gate_result.to_dict() if quality_gate_result is not None else None,
                    }
                    task.result = json.dumps(result)
                    task.tool_results = {
                        "conversation_id": conversation.id,
                        "agent_response": streamed_error_text,
                        "skip_reason_code": skip_reason_code,
                        "quality_gate": quality_gate_result.to_dict() if quality_gate_result is not None else None,
                    }
                    db.commit()
                    if mcp_task_id:
                        sync_complete_task(mcp_task_id, result)
                    return result

                logger.error(
                    "[AGENT_TASK] EXECUTION FAILURE: No agent response produced | "
                    "task_id=%s | conversation_id=%s | agent=%s | streamed_error=%s | "
                    "This indicates a silent failure in graph_executor.execute_turn()",
                    task.task_id,
                    conversation.id,
                    responding_agent.name,
                    streamed_error_text,
                )
                if task.task_type == "initial_behavioral_interview":
                    from modules.services.behavioral_interview_service import (
                        build_interview_deferral_result,
                        interview_subject_agent_id,
                        record_interview_attempt_metadata,
                    )

                    deferral = build_interview_deferral_result(
                        conversation_id=conversation.id,
                        target_agent_id=interview_subject_agent_id(input_data, task),
                        failure_class="no_durable_reply",
                        streamed_error=streamed_error_text,
                        skip_reason_code=skip_reason_code,
                        system_message_id=system_message.id,
                        retry_after=int(task.retry_delay or 300),
                    )
                    record_interview_attempt_metadata(
                        task,
                        failure_class="no_durable_reply",
                        error_message=streamed_error_text,
                        tool_results=deferral.get("tool_results"),
                    )
                    db.commit()
                    return deferral

                # Mark task as failed, not successful
                raise RuntimeError(
                    f"Agent {responding_agent.name} did not produce a response. "
                    f"Check logs for graph_executor errors. Conversation {conversation.id} created without a durable reply."
                )

            logger.info(f"[AGENT_TASK] {responding_agent.name}'s response completed (message_count={conversation.message_count})")

            # Update MCP progress: processing results
            if mcp_task_id:
                sync_update_progress(mcp_task_id, 0.9, "Processing results...")

            # =============================================================
            # SECTION 12: CONVERSATION ANALYSIS WORKFLOW
            # Trigger post-conversation analysis for eligible conversations
            # =============================================================
            # Trigger conversation analysis for eligible conversations:
            # - Not for self-check-ins (internal operational data)
            # - Not for workflow-created conversations (prevents feedback loops)
            is_workflow_conversation = (
                conversation.workflow_id is not None or
                (conversation.title and (
                    conversation.title.startswith("Workflow agent call:") or
                    conversation.title.startswith("Workflow multi-agent")
                ))
            )
            if task.task_type != "agent_check_in" and conversation.message_count == 2 and not is_workflow_conversation:
                try:
                    executor = ConversationGraphExecutor(db)
                    await executor._trigger_conversation_analysis_workflow(conversation)
                    logger.info(f"[AGENT_TASK] Triggered conversation analysis for conversation {conversation.id}")
                except Exception as e:
                    logger.warning(f"[AGENT_TASK] Failed to trigger analysis for conversation {conversation.id}: {e}")

            # =============================================================
            # SECTION 13: RESULT COMPILATION & COST EXTRACTION
            # Build result dict with execution metrics and tool usage
            # =============================================================
            # Calculate execution time and extract cost information
            end_time = datetime.now(timezone.utc)
            duration_seconds = (end_time - start_time).total_seconds()
            
            # Extract cost from conversation metadata (if available)
            # The graph_executor may have stored cost information
            db.refresh(conversation)
            execution_cost = 0
            if hasattr(conversation, 'execution_cost_today') and conversation.execution_cost_today:
                execution_cost = conversation.execution_cost_today
            
            # Extract tool usage and reasoning from agent response
            tool_usage = []
            reasoning = None
            if agent_response:
                if hasattr(agent_response, 'tool_usage_details') and agent_response.tool_usage_details:
                    tool_usage = agent_response.tool_usage_details
                if hasattr(agent_response, 'reasoning') and agent_response.reasoning:
                    reasoning = agent_response.reasoning

            outcome_verification = None
            if task.task_type in governed_task_types and outcome_baseline is not None:
                try:
                    from modules.services.autonomy_quality_gate import verify_outcome

                    outcome_verification = verify_outcome(
                        db,
                        baseline=outcome_baseline,
                        ecosystem_id=task.ecosystem_id,
                        agent_id=responding_agent_id,
                        quality_gate_result=quality_gate_result.to_dict() if quality_gate_result is not None else None,
                        target_conversation_id=conversation.id if conversation else None,
                    )
                except Exception as verify_err:
                    logger.warning("[AGENT_TASK] Outcome verification failed: %s", verify_err)
            
            # Build comprehensive result
            result = {
                "success": True,
                "conversation_id": conversation.id,
                "agent_id": responding_agent_id,
                "agent_name": responding_agent.name,
                "system_message_id": system_message.id,
                "agent_message_id": agent_response.id if agent_response else None,
                "agent_response": agent_response.content if agent_response else "No response",
                "task_type": task.task_type,
                "conversation_type": conversation_type,
                "executed_at": end_time.isoformat(),
                "duration_seconds": duration_seconds,
                "execution_cost": execution_cost,
                "tool_usage": tool_usage,
                "reasoning": reasoning,
                "quality_gate_result": quality_gate_result.to_dict() if quality_gate_result is not None else None,
                "outcome_verification": outcome_verification.to_dict() if outcome_verification is not None else None,
            }
            
            # =============================================================
            # SECTION 14: TASK COMPLETION LOGGING & EVENTS
            # Persist result, emit events, update timeline
            # =============================================================
            # Store result in task (serialize dict to JSON string for Text column)
            # Note: Task model uses 'result' column, not 'output_data'
            task.result = json.dumps(result) if isinstance(result, dict) else str(result)
            # Store additional execution details in tool_results (JSON column)
            task.tool_results = {
                "conversation_id": conversation.id,
                "agent_response": agent_response.content if agent_response else None,
                "cost": execution_cost,
                "tool_usage": tool_usage if tool_usage else [],
                "quality_gate": quality_gate_result.to_dict() if quality_gate_result is not None else None,
                "outcome_verification": outcome_verification.to_dict() if outcome_verification is not None else None,
            }
            db.commit()

            # Structured logging
            logger.info(
                f"[AGENT_TASK] Execution completed | "
                f"task_id={task.task_id} | conversation_id={conversation.id} | "
                f"agent={responding_agent.name} | duration={duration_seconds:.2f}s | "
                f"cost={execution_cost} | tools_used={len(tool_usage)}"
            )
            
            # Emit task completed event (monitoring)
            source_user_id = (
                task.created_by_user_id
                or getattr(task.source_conversation, "created_by_user_id", None)
                or getattr(conversation, "created_by_user_id", None)
            )
            await emit_task_event(
                MonitoringEventType.TASK_COMPLETED,
                task_id=task.task_id,
                ecosystem_id=task.ecosystem_id,
                agent_id=responding_agent_id,
                conversation_id=conversation.id,
                agent_name=responding_agent.name,
                user_id=source_user_id,
            )
            
            # Emit timeline event
            try:
                from modules.timeline.emitters import emit_task_event as emit_timeline_task_event
                emit_timeline_task_event(db, task, event_type="task_completed", include_snapshot=True)
                db.commit()
                logger.debug(f"[TIMELINE] Emitted timeline event for task {task.task_id}")
            except Exception as e:
                logger.warning(f"[TIMELINE] Failed to emit timeline event for task: {e}", exc_info=True)

            # =============================================================
            # SECTION 14b: TASK → MEMORY BRIDGE
            # Save completed work to agent memory for future recall
            # =============================================================
            # For self-scheduled followups and significant tasks, create a memory entry
            # so the agent can recall what it accomplished
            if task.task_type in ("self_followup", "agent", "workflow") and agent_response:
                try:
                    from modules.conversations.memory_store import LaborForgeMemoryStore

                    memory_store = LaborForgeMemoryStore(db)

                    # Build memory content
                    followup_context = input_data.get("followup_context", {})
                    memory_content = f"Completed task: {task.description}"
                    if followup_context:
                        memory_content += f"\nContext: {json.dumps(followup_context)[:200]}"
                    if agent_response and agent_response.content:
                        # Truncate response for memory
                        response_preview = agent_response.content[:500]
                        if len(agent_response.content) > 500:
                            response_preview += "..."
                        memory_content += f"\nOutcome: {response_preview}"

                    # Save to agent memory
                    memory_store.save_memory(
                        namespace=(
                            task.ecosystem_id,
                            "agent",
                            responding_agent_id,
                            "completed_work"
                        ),
                        content=memory_content,
                        metadata={
                            "task_id": task.task_id,
                            "task_type": task.task_type,
                            "conversation_id": conversation.id,
                            "completed_at": end_time.isoformat(),
                            "source": "task_completion_bridge",
                        },
                        importance=0.6 if task.task_type == "self_followup" else 0.4,
                    )
                    db.commit()
                    logger.debug(
                        "[AGENT_TASK] Created memory entry for completed task | "
                        "task_id=%s | agent=%s",
                        task.task_id, responding_agent.name
                    )
                except Exception as e:
                    logger.warning(
                        "[AGENT_TASK] Failed to create memory entry for completed task: %s",
                        e
                    )

            # =============================================================
            # SECTION 15: COST DEDUCTION & QUOTA FINALIZATION
            # Deduct action points for scheduled task execution
            # =============================================================
            # Charge scheduled-task overhead cost (separate from per-tool MCP costs).
            # This keeps autonomous task loops governed even when they do little/no tool usage.
            if not scheduled_cost_result.exempt and scheduled_task_cost > 0:
                try:
                    quota_manager.deduct_action_points(
                        agent_id=responding_agent_id,
                        action_type="scheduled_task",
                        cost=scheduled_task_cost,
                        action_details={
                            "task_id": task.task_id,
                            "task_type": task.task_type,
                            "conversation_id": conversation.id,
                            "conversation_type": conversation_type,
                        },
                        reasoning="Scheduled agent task execution overhead",
                    )
                    db.commit()
                except Exception as e:
                    logger.debug("[AGENT_TASK] Failed to deduct scheduled_task action points: %s", e)

            # =============================================================
            # SECTION 16: CONCURRENCY CLEANUP
            # Clear in-progress marker on successful completion
            # =============================================================
            # Always clear in-progress marker if we set it.
            if in_progress_marked:
                try:
                    from modules.models import AgentQuota

                    quota_row = (
                        db.query(AgentQuota)
                        .filter(AgentQuota.agent_id == responding_agent_id)
                        .first()
                    )
                    if quota_row is not None:
                        quota_row.actions_in_progress = max(0, int(quota_row.actions_in_progress or 0) - 1)
                        task_metadata = dict(task.task_metadata or {})
                        task_metadata.pop("quota_slot", None)
                        task.task_metadata = task_metadata
                        db.commit()
                except Exception as e:
                    logger.debug("[AGENT_TASK] Failed to clear actions_in_progress: %s", e)

            # Complete MCP task for ecosystem role agents
            if mcp_task_id:
                sync_complete_task(mcp_task_id, result)

            return result

        # =================================================================
        # SECTION 17: ERROR HANDLING & RECOVERY
        # Rollback, cleanup, and admin notification on failure
        # =================================================================
        except Exception as e:
            logger.error(f"Agent task execution failed: {e}", exc_info=True)

            # Fail MCP task for ecosystem role agents
            if 'mcp_task_id' in locals() and mcp_task_id:
                try:
                    sync_fail_task(mcp_task_id, str(e))
                except Exception:
                    pass  # Best effort

            # CRITICAL: Rollback any uncommitted transaction to prevent orphan conversations
            # Since we use flush() for new conversations, a failure before commit() would leave
            # the conversation in an uncommitted state. Rolling back ensures clean state.
            try:
                db.rollback()
                logger.debug("[AGENT_TASK] Rolled back uncommitted transaction after failure")
            except Exception as rollback_err:
                logger.debug("[AGENT_TASK] Rollback failed (may already be rolled back): %s", rollback_err)

            # Best-effort: clear concurrency slot if we marked it.
            try:
                if 'in_progress_marked' in locals() and in_progress_marked and 'responding_agent_id' in locals():
                    from modules.models import AgentQuota
                    quota_row = (
                        db.query(AgentQuota)
                        .filter(AgentQuota.agent_id == responding_agent_id)
                        .first()
                    )
                    if quota_row is not None:
                        quota_row.actions_in_progress = max(0, int(quota_row.actions_in_progress or 0) - 1)
                        task_metadata = dict(task.task_metadata or {})
                        task_metadata.pop("quota_slot", None)
                        task.task_metadata = task_metadata
                        db.commit()
            except Exception as _slot_err:
                logger.debug("[AGENT_TASK] Failed to clear actions_in_progress after failure: %s", _slot_err)
            
            # Emit task failed event
            try:
                await emit_task_event(
                    MonitoringEventType.TASK_FAILED,
                    task_id=task.task_id,
                    ecosystem_id=task.ecosystem_id,
                    agent_id=responding_agent_id if 'responding_agent_id' in locals() else (input_data.get('agent_id') if 'input_data' in locals() else None),
                    error=str(e)
                )
            except Exception as emit_err:
                # Don't fail on event emission failure, but log it
                logger.debug("[AGENT_TASK] Failed to emit TASK_FAILED event: %s", emit_err)

            # Best-effort: notify ecosystem admins that a scheduled agent task failed to produce a reply.
            try:
                from modules.services.notification_service import NotificationService
                notif_service = NotificationService(db, ecosystem_id=task.ecosystem_id)
                admin_user_ids = notif_service.get_ecosystem_admin_user_ids()
                # Get ecosystem slug for frontend URL
                task_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == task.ecosystem_id).first()
                task_ecosystem_slug = task_ecosystem.slug if task_ecosystem else str(task.ecosystem_id)
                notif_data = {
                    "task_id": task.task_id,
                    "task_type": task.task_type,
                    "conversation_id": conversation.id if 'conversation' in locals() and conversation else None,
                    "error": str(e),
                }
                if admin_user_ids:
                    for admin_user_id in sorted(set(admin_user_ids)):
                        await notif_service.create_notification(
                            user_id=admin_user_id,
                            notification_type="task_failed",
                            title="Scheduled agent task failed",
                            message=f"Task '{task.task_type}' failed to execute. See details for error and related conversation.",
                            data={**notif_data, "recipient_user_id": admin_user_id},
                            action_url=(
                                f"/ecosystem/{task_ecosystem_slug}/conversation/{conversation.id}"
                                if 'conversation' in locals() and conversation
                                else None
                            ),
                            # Collapse repeated failures for the same task per recipient.
                            group_key=f"task_failed:{task.task_id}:user:{admin_user_id}",
                            dedupe_key=f"task_failed:{task.task_id}:user:{admin_user_id}:{task.updated_at.isoformat() if getattr(task, 'updated_at', None) else 'unknown'}",
                            collapse_window_s=3600,
                        )
            except Exception as notif_err:
                logger.warning("Failed to create failure notification for task %s: %s", task.task_id, notif_err)
            
            return {"error": str(e), "success": False}
    
    async def _execute_rag_document_processing(self, task: Task, db: Session) -> Dict[str, Any]:
        """Execute RAG document processing in background"""
        try:
            # Extract RAG processing parameters from task
            input_data = task.input_data or {}
            content_id = input_data.get('content_id')
            ecosystem_id = task.ecosystem_id
            
            if not content_id or not ecosystem_id:
                raise ValueError("Missing required parameters: content_id and ecosystem_id")
            
            # Update task status to processing
            task.status = "processing"
            task.rag_progress = 10
            task.rag_metadata = {
                "processing_stage": "processing",
                "progress": 10,
                "stage_details": "Starting document processing"
            }
            db.commit()
            
            # Get content record
            from modules.models import Content
            content = db.query(Content).filter(Content.id == content_id).first()
            if not content:
                raise ValueError(f"Content {content_id} not found")
            
            # Update progress - content validation
            task.rag_progress = 20
            task.rag_metadata = {
                "processing_stage": "validating",
                "progress": 20,
                "stage_details": "Content validated, preparing for vectorization"
            }
            db.commit()
            
            # Get vector service
            from modules.services.content_vector_service import ContentVectorService
            vector_service = ContentVectorService(db, ecosystem_id)
            
            # Update progress - starting vectorization
            task.rag_progress = 30
            task.rag_metadata = {
                "processing_stage": "vectorizing",
                "progress": 30,
                "stage_details": "Starting vectorization process"
            }
            db.commit()
            
            # Process content for vector storage
            processing_options = {}
            if input_data.get('chunking_strategy') is not None:
                processing_options['chunking_strategy'] = input_data.get('chunking_strategy')
            if input_data.get('chunk_size') is not None:
                processing_options['chunk_size'] = input_data.get('chunk_size')
            if input_data.get('chunk_overlap') is not None:
                processing_options['chunk_overlap'] = input_data.get('chunk_overlap')
            if input_data.get('agent_id') is not None:
                processing_options['agent_id'] = input_data.get('agent_id')
            
            # Update progress - chunking
            task.rag_progress = 40
            task.rag_metadata = {
                "processing_stage": "chunking",
                "progress": 40,
                "stage_details": "Chunking document content"
            }
            db.commit()
            
            result = await vector_service.process_content_for_vector(
                content_id=content_id,
                collection_name=input_data.get('collection_name'),
                processing_options=processing_options
            )
            
            # CRITICAL: Check if processing actually succeeded
            if not result.get('success', False):
                error_msg = result.get('error', 'Unknown error during vector processing')
                logger.error(f"Vector processing failed for content {content_id}: {error_msg}")
                raise RuntimeError(f"Vector processing failed: {error_msg}")
            
            # Update progress - embedding
            task.rag_progress = 70
            task.rag_metadata = {
                "processing_stage": "embedding",
                "progress": 70,
                "stage_details": "Generating embeddings for chunks"
            }
            db.commit()
            
            # Commit any database changes made by the ContentVectorService
            db.commit()
            
            # Update progress - finalizing
            task.rag_progress = 90
            task.rag_metadata = {
                "processing_stage": "finalizing",
                "progress": 90,
                "stage_details": "Finalizing vector storage"
            }
            db.commit()
            
            # Update task with results
            task.rag_progress = 100
            task.rag_result_summary = f"Processed {result.get('chunks_created', 0)} chunks"
            task.rag_metadata = {
                'content_id': content_id,
                'collection_name': result.get('collection_name'),
                'chunks_created': result.get('chunks_created', 0),
                'processing_time': result.get('processing_time', 0),
                'processing_stage': 'completed',
                'progress': 100,
                'stage_details': f"Completed: {result.get('chunks_created', 0)} chunks created"
            }
            
            db.commit()
            
            logger.info(f"RAG processing completed for content {content_id}: {result.get('chunks_created', 0)} chunks created")
            
            # AUTO-SUMMARIZE: Trigger document summary generation after successful RAG processing.
            #
            # Dedup gate: reserve summarization work via the shared dedupe service
            # BEFORE invoking the workflow trigger. Without this, an in-flight or
            # recently-failed summarization on the same content could race against
            # this path — observed live as 4 of 4 `document-summarization` workflow
            # duplicates over 24h, each one spending Summarizer tokens on identical
            # work. The Celery `summarize_document` task already calls
            # `begin_summarization_work` (see modules/tasks/summary_tasks.py:185),
            # so this brings the scheduler-driven path onto the same contract.
            #
            # On workflow failure, release the reservation explicitly so a
            # legitimate retry can proceed without waiting out the 2-hour TTL.
            try:
                from modules.conversations.workflow_trigger import WorkflowTrigger
                from modules.services.summary_dedupe_service import (
                    begin_summarization_work,
                    release_summarization_reservation,
                )

                logger.info(f"Triggering auto-summarization for document {content_id}")

                claim = begin_summarization_work(
                    db,
                    subject_type="document",
                    subject_id=content_id,
                    ecosystem_id=ecosystem_id,
                    trigger_source="scheduler.auto_summarize_after_rag",
                    generation_method="workflow",
                    extra={
                        "content_title": getattr(content, "filename", None),
                        "chunk_count": int(result.get("chunks_created", 0) or 0),
                    },
                )
                db.commit()

                if not claim.should_queue:
                    logger.info(
                        "Skipping auto-summarization for content %s: %s (summary_id=%s)",
                        content_id, claim.message, claim.summary_id,
                    )
                else:
                    workflow_trigger = WorkflowTrigger(db, ecosystem_id)
                    summary_result = None
                    try:
                        summary_result = await workflow_trigger.trigger_document_summarization(
                            content_id=content_id,
                            content_title=content.filename,  # Fixed: Content model has filename, not title
                            content_type=getattr(content, 'content_type', 'application/octet-stream'),
                            chunk_count=result.get('chunks_created', 0),
                            collection_name=result.get('collection_name')
                        )
                    except Exception:
                        # Release reservation so a retry can re-acquire instead of
                        # waiting out the TTL. Re-raise to the outer except below
                        # for logging.
                        try:
                            release_summarization_reservation(
                                db,
                                subject_type="document",
                                subject_id=content_id,
                                reason="workflow exception during auto-summarize",
                            )
                            db.commit()
                        except Exception:
                            db.rollback()
                        raise

                    if summary_result and summary_result.get('success'):
                        logger.info(f"Document summarization workflow triggered successfully: {summary_result.get('workflow_execution_id')}")
                    else:
                        err = (summary_result or {}).get('error', 'unknown')
                        logger.warning(f"Document summarization workflow failed to trigger: {err}")
                        # Workflow returned but didn't succeed — release so retry can proceed.
                        try:
                            release_summarization_reservation(
                                db,
                                subject_type="document",
                                subject_id=content_id,
                                reason=f"workflow returned failure: {err}",
                            )
                            db.commit()
                        except Exception:
                            db.rollback()

            except Exception as e:
                # Don't fail RAG processing if summarization fails
                logger.error(f"Failed to trigger document summarization for content {content_id}: {e}")
                logger.exception("Document summarization trigger error:")
            
            return {
                "success": True,
                "content_id": content_id,
                "chunks_created": result.get('chunks_created', 0),
                "collection_name": result.get('collection_name'),
                "processed_at": datetime.now(timezone.utc).isoformat()
            }
            
        except Exception as e:
            # Update task with error information
            task.status = "failed"
            task.error = str(e)
            task.rag_retry_count = (task.rag_retry_count or 0) + 1
            
            # Check if we should retry
            if task.rag_retry_count < (task.rag_max_retries or 3):
                task.status = "retrying"
                task.rag_progress = 0
                logger.info(f"RAG task {task.task_id} will retry (attempt {task.rag_retry_count})")
            else:
                logger.error(f"RAG task {task.task_id} failed permanently after {task.rag_retry_count} attempts")
            
            db.commit()
            logger.error(f"RAG document processing failed: {e}")
            return {"error": str(e)}
    
    async def _execute_file_processing_task(self, task: Task, db: Session) -> Dict[str, Any]:
        """Execute file processing task in background"""
        try:
            # Extract file processing parameters from task
            input_data = task.input_data or {}
            file_id = input_data.get('file_id')
            pipeline_name = input_data.get('pipeline_name')
            job_id = input_data.get('job_id')
            ecosystem_id = task.ecosystem_id
            
            if not file_id or not pipeline_name or not ecosystem_id:
                raise ValueError("Missing required parameters: file_id, pipeline_name, and ecosystem_id")
            
            logger.info(f"Starting file processing task: file_id={file_id}, pipeline={pipeline_name}, job_id={job_id}")
            
            # Import file processing service
            from modules.services.file_processing_service import FileProcessingService
            
            # Create file processing service
            processing_service = FileProcessingService(db, ecosystem_id)
            
            # Execute the file processing
            await processing_service._process_job(job_id, pipeline_name)
            
            # Get the updated job status
            job = processing_service.get_job_status(job_id)
            if not job:
                raise ValueError(f"Job {job_id} not found after processing")
            
            # Return success result
            return {
                "success": True,
                "file_id": file_id,
                "pipeline_name": pipeline_name,
                "job_id": job_id,
                "job_status": job.status,
                "processed_at": datetime.now(timezone.utc).isoformat()
            }
            
        except Exception as e:
            logger.error(f"File processing task failed: {e}")
            return {"error": str(e)}
            
    async def _execute_rag_collection_maintenance(self, task: Task) -> Dict[str, Any]:
        """Execute RAG collection maintenance in background"""
        try:
            input_data = task.input_data or {}
            collection_name = input_data.get('collection_name')
            ecosystem_id = task.ecosystem_id
            
            if not collection_name or not ecosystem_id:
                raise ValueError("Missing required parameters: collection_name and ecosystem_id")
            
            # Update task status
            task.status = "processing"
            task.rag_progress = 20
            db = SessionLocal()
            db.commit()
            
            # Import required modules
            from modules.providers.vector_factory import VectorProviderFactory
            
            # Get vector provider for ecosystem
            vector_provider = VectorProviderFactory.get_provider(ecosystem_id)
            if not vector_provider:
                raise ValueError(f"No vector provider configured for ecosystem {ecosystem_id}")
            
            # Update progress
            task.rag_progress = 50
            db.commit()
            
            # Perform collection maintenance
            maintenance_result = vector_provider.maintain_collection(collection_name)
            
            # Update progress and results
            task.rag_progress = 100
            task.rag_result_summary = f"Maintained collection: {collection_name}"
            task.rag_metadata = {
                'collection_name': collection_name,
                'maintenance_result': maintenance_result
            }
            
            db.commit()
            
            return {
                "success": True,
                "collection_name": collection_name,
                "maintenance_result": maintenance_result,
                "maintained_at": datetime.now(timezone.utc).isoformat()
            }
            
        except Exception as e:
            task.status = "failed"
            task.error = str(e)
            db.commit()
            logger.error(f"RAG collection maintenance failed: {e}")
            return {"error": str(e)}
        finally:
            db.close()

    async def _execute_rag_index_rebuild(self, task: Task) -> Dict[str, Any]:
        """Execute RAG index rebuild in background"""
        try:
            input_data = task.input_data or {}
            collection_name = input_data.get('collection_name')
            ecosystem_id = task.ecosystem_id
            
            if not collection_name or not ecosystem_id:
                raise ValueError("Missing required parameters: collection_name and ecosystem_id")
            
            # Update task status
            task.status = "processing"
            task.rag_progress = 10
            db = SessionLocal()
            db.commit()
            
            # Import required modules
            from modules.providers.vector_factory import VectorProviderFactory
            
            # Get vector provider for ecosystem
            vector_provider = VectorProviderFactory.get_provider(ecosystem_id)
            if not vector_provider:
                raise ValueError(f"No vector provider configured for ecosystem {ecosystem_id}")
            
            # Update progress
            task.rag_progress = 30
            db.commit()
            
            # Rebuild index
            rebuild_result = vector_provider.rebuild_index(collection_name)
            
            # Update progress and results
            task.rag_progress = 100
            task.rag_result_summary = f"Rebuilt index for collection: {collection_name}"
            task.rag_metadata = {
                'collection_name': collection_name,
                'rebuild_result': rebuild_result
            }
            
            db.commit()
            
            return {
                "success": True,
                "collection_name": collection_name,
                "rebuild_result": rebuild_result,
                "rebuilt_at": datetime.now(timezone.utc).isoformat()
            }
            
        except Exception as e:
            task.status = "failed"
            task.error = str(e)
            db.commit()
            logger.error(f"RAG index rebuild failed: {e}")
            return {"error": str(e)}
        finally:
            db.close()

    async def _execute_rag_embedding_update(self, task: Task) -> Dict[str, Any]:
        """Execute RAG embedding update in background"""
        try:
            input_data = task.input_data or {}
            collection_name = input_data.get('collection_name')
            ecosystem_id = task.ecosystem_id
            
            if not collection_name or not ecosystem_id:
                raise ValueError("Missing required parameters: collection_name and ecosystem_id")
            
            # Update task status
            task.status = "processing"
            task.rag_progress = 15
            db = SessionLocal()
            db.commit()
            
            # Import required modules
            from modules.providers.vector_factory import VectorProviderFactory
            
            # Get vector provider for ecosystem
            vector_provider = VectorProviderFactory.get_provider(ecosystem_id)
            if not vector_provider:
                raise ValueError(f"No vector provider configured for ecosystem {ecosystem_id}")
            
            # Update progress
            task.rag_progress = 40
            db.commit()
            
            # Update embeddings
            update_result = vector_provider.update_embeddings(collection_name)
            
            # Update progress and results
            task.rag_progress = 100
            task.rag_result_summary = f"Updated embeddings for collection: {collection_name}"
            task.rag_metadata = {
                'collection_name': collection_name,
                'update_result': update_result
            }
            
            db.commit()
            
            return {
                "success": True,
                "collection_name": collection_name,
                "update_result": update_result,
                "updated_at": datetime.now(timezone.utc).isoformat()
            }
            
        except Exception as e:
            task.status = "failed"
            task.error = str(e)
            db.commit()
            logger.error(f"RAG embedding update failed: {e}")
            return {"error": str(e)}
        finally:
            db.close()
    
    async def schedule_agent_conversation_response(
        self,
        agent_id: int,
        conversation_id: int,
        messages: List[Dict[str, Any]],
        execute_after: int = 0
    ) -> str:
        """
        Schedule an agent to respond to a multi-agent conversation
        when quota becomes available.
        
        This creates a database task that:
        1. Waits for execute_after seconds
        2. Re-checks quota
        3. If available, agent responds to conversation
        4. If still blocked, reschedules with backoff
        
        Args:
            agent_id: ID of the agent that should respond
            conversation_id: ID of the conversation to respond in
            messages: Serialized message history for context
            execute_after: Seconds to wait before attempting execution
            
        Returns:
            task_id: Unique identifier for the scheduled task
        """
        execute_at = datetime.now(timezone.utc) + timedelta(seconds=execute_after)

        # Create task using centralized TaskService
        from modules.services.task_service import TaskService, DedupeStrategy

        db = SessionLocal()
        try:
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            ecosystem_id = agent.ecosystem_id if agent else None

            service = TaskService(db)
            result = service.create_task(
                task_type="agent",
                dedupe_strategy=DedupeStrategy.NONE,
                ecosystem_id=ecosystem_id,
                created_by="system",
                description=f"Deferred response for agent {agent_id} in conversation {conversation_id}",
                target_agent_id=agent_id,
                function_name="execute_deferred_conversation_response",
                task_category="conversation_response",
                scheduled_for=execute_at,
                input_data={
                    "agent_id": agent_id,
                    "conversation_id": conversation_id,
                    "messages": messages,
                    "retry_count": 0,
                    "max_retries": 5
                },
            )

            if result.created and result.task:
                logger.info(
                    f"Scheduled deferred conversation response: {result.task.task_id} "
                    f"for agent {agent_id} in {execute_after}s"
                )
                return result.task.task_id
            else:
                logger.error(f"Failed to create deferred response task: {result.skip_reason}")
                return None
        finally:
            db.close()
    
    async def _execute_deferred_conversation_response(
        self, 
        task: Task, 
        db: Session
    ) -> Dict[str, Any]:
        """
        Execute a deferred conversation response.
        
        Re-checks quota, executes if available, or reschedules with backoff.
        
        This method:
        1. Re-checks agent quota (may have changed since scheduling)
        2. If available: Executes agent turn in conversation
        3. If still blocked: Reschedules with exponential backoff
        4. If max retries reached: Gives up and logs failure
        """
        from modules.resource_management import QuotaManager
        
        agent_id = task.input_data["agent_id"]
        conversation_id = task.input_data["conversation_id"]
        retry_count = task.input_data.get("retry_count", 0)
        max_retries = task.input_data.get("max_retries", 5)
        
        logger.info(
            f"Executing deferred response for agent {agent_id} "
            f"in conversation {conversation_id} (attempt {retry_count + 1})"
        )
        
        # Re-check quota
        quota_manager = QuotaManager(db)
        check = await quota_manager.check_action_allowed(
            agent_id=agent_id,
            action_type="message",
            estimated_cost=1
        )
        
        if check.allowed:
            # QUOTA AVAILABLE - Execute agent response
            logger.info(f"Quota available for agent {agent_id}, executing response")
            
            # Get conversation
            conversation = db.query(Conversation).filter(
                Conversation.id == conversation_id
            ).first()
            
            if not conversation:
                logger.error(f"Conversation {conversation_id} not found")
                return {
                    "success": False,
                    "error": "Conversation not found"
                }
            
    async def _execute_job_schedule_runner(self, task: Task, db: Session) -> Dict[str, Any]:
        """
        Per-ecosystem job schedule runner.

        This task computes due job schedules (from JobRelease.manifest_json.scheduled_tasks merged with
        JobInstall.install_config_overrides.scheduled_tasks) and fans out per-agent Task rows for agents
        assigned to the job (AgentJobAssignment).
        """
        try:
            ecosystem_id = int(task.ecosystem_id) if task.ecosystem_id is not None else None
            if not ecosystem_id:
                return {"success": False, "error": "ecosystem_id required"}

            # Backpressure defaults
            input_data = task.input_data if isinstance(task.input_data, dict) else {}
            max_fanout_tasks = 200
            try:
                max_fanout_tasks = int(input_data.get("max_fanout_tasks") or max_fanout_tasks)
            except Exception:
                max_fanout_tasks = 200

            from modules.jobs.scheduling import run_job_schedule_runner

            results = run_job_schedule_runner(
                db,
                ecosystem_id=ecosystem_id,
                max_fanout_tasks=max_fanout_tasks,
            )
            try:
                logger.info(
                    "Job schedule runner | ecosystem_id=%s | installs=%s | schedules=%s | due=%s | agents=%s | created=%s | skipped_existing=%s | over_limit=%s",
                    ecosystem_id,
                    (results or {}).get("installs_scanned"),
                    (results or {}).get("schedules_scanned"),
                    (results or {}).get("due_schedules"),
                    (results or {}).get("agents_targeted"),
                    (results or {}).get("tasks_created"),
                    (results or {}).get("tasks_skipped_existing"),
                    (results or {}).get("skipped_over_limit"),
                )
            except Exception:
                pass
            return {"success": True, "results": results}
        except Exception as e:
            logger.error("Job schedule runner failed: %s", e, exc_info=True)
            return {"success": False, "error": str(e)}

            # Get agent
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            if not agent:
                logger.error(f"Agent {agent_id} not found")
                return {
                    "success": False,
                    "error": "Agent not found"
                }
            
            try:
                # Import here to avoid circular dependencies
                from modules.conversations.graph_executor import ConversationGraphExecutor
                
                # Execute the agent's turn in the conversation
                executor = ConversationGraphExecutor(db)
                response = await executor.execute_agent_turn(
                    conversation=conversation,
                    agent_id=agent_id,
                    context_messages=task.input_data.get("messages", [])
                )
                
                logger.info(
                    f"Deferred response executed successfully for agent {agent.name} "
                    f"in conversation {conversation_id}"
                )
                
                return {
                    "success": True,
                    "agent_id": agent_id,
                    "agent_name": agent.name,
                    "conversation_id": conversation_id,
                    "response": response,
                    "retry_count": retry_count,
                    "executed_at": datetime.now(timezone.utc).isoformat()
                }
                
            except Exception as e:
                logger.error(f"Failed to execute deferred agent response: {e}")
                import traceback
                logger.error(traceback.format_exc())
                return {
                    "success": False,
                    "error": str(e),
                    "traceback": traceback.format_exc()
                }
        
        else:
            # STILL BLOCKED - Reschedule with backoff
            if retry_count >= max_retries:
                logger.warning(
                    f"Max retries ({max_retries}) reached for agent {agent_id} "
                    f"in conversation {conversation_id}. Giving up. Reason: {check.reason}"
                )
                return {
                    "success": False,
                    "error": f"Max retries reached. Reason: {check.reason}",
                    "retry_count": retry_count,
                    "max_retries": max_retries
                }
            
            # Exponential backoff: 10s, 30s, 60s, 120s, 300s
            backoff_delays = [10, 30, 60, 120, 300]
            delay = backoff_delays[min(retry_count, len(backoff_delays) - 1)]
            
            logger.info(
                f"Agent {agent_id} still blocked ({check.reason}). "
                f"Rescheduling in {delay}s (retry {retry_count + 1}/{max_retries})"
            )
            
            # Update task and reschedule
            task.input_data["retry_count"] = retry_count + 1
            task.scheduled_for = datetime.now(timezone.utc) + timedelta(seconds=delay)
            task.status = "scheduled"
            db.commit()
            
            return {
                "success": False,
                "rescheduled": True,
                "retry_count": retry_count + 1,
                "next_attempt_in": delay,
                "reason": check.reason
            }
    
    async def _execute_custom_task(self, task: Task) -> Dict[str, Any]:
        """
        Execute custom task - fallback executor for unrecognized task types.

        This is a fallback executor for tasks that don't match specialized executors.
        Unrecognized function names will raise an error.

        Note: Legacy debate tools have been removed. Multi-agent conversations
        now use the supervised-group conversation type (see graph_executor).

        Emits monitoring events for visibility.
        """
        try:
            from modules.monitoring import emit_task_event, MonitoringEventType
            
            # Emit TASK_STARTED event
            try:
                await emit_task_event(
                    MonitoringEventType.TASK_STARTED,
                    task_id=task.task_id,
                    ecosystem_id=task.ecosystem_id,
                    agent_id=None,
                    task_type=task.task_type,
                    function_name=task.function_name,
                    description=task.description[:100] if task.description else None
                )
            except Exception as e:
                logger.debug(f"Failed to emit task_started event: {e}")
            
            result = {
                "custom_task_executed": True,
                "task_id": task.task_id,
                "executed_at": datetime.now(timezone.utc).isoformat()
            }

            # NOTE: Legacy debate tools (debate_start_tool, debate_close_tool, etc.) have been removed.
            # Multi-agent debates now use the supervised-group conversation type,
            # executed natively by modules/conversations/graph_executor.py.

            # UNRECOGNIZED FUNCTION NAME - Fail loudly instead of silently succeeding
            error_msg = (
                f"Unrecognized function_name: '{task.function_name}'. "
                f"This task cannot be executed. "
                f"Valid function names include: execute_agent_task, calculate_platform_metrics, calculate_system_health, "
                f"conversation_analysis, agent_outreach, agent_introduction, rag_document_processing, "
                f"or other specialized executors. "
                f"Check modules/scheduler/__init__.py::_execute_task() for full routing list."
            )
            logger.error(error_msg)
            logger.error(f"Task details: type={task.task_type}, category={task.task_category}, target_agent_id={task.target_agent_id}")
            
            # Emit TASK_FAILED for unrecognized tasks
            try:
                await emit_task_event(
                    MonitoringEventType.TASK_FAILED,
                    task_id=task.task_id,
                    ecosystem_id=task.ecosystem_id,
                    agent_id=None,
                    error=error_msg,
                    function_name=task.function_name
                )
            except:
                pass
            
            raise ValueError(error_msg)
            
        except ValueError as e:
            # Re-raise ValueError (unrecognized function_name)
            raise
        except Exception as e:
            logger.error(f"Custom task failed: {e}", exc_info=True)
            
            # Emit TASK_FAILED
            try:
                await emit_task_event(
                    MonitoringEventType.TASK_FAILED,
                    task_id=task.task_id,
                    ecosystem_id=task.ecosystem_id,
                    agent_id=None,
                    error=str(e),
                    function_name=task.function_name
                )
            except:
                pass
            
            return {"error": str(e)}
    
    # Task management methods
    def add_task(self, task: Task) -> str:
        """Add a task to the scheduler"""
        try:
            scheduler = self._get_scheduler()
            if task.schedule:
                schedule_str = task.schedule.strip() if isinstance(task.schedule, str) else str(task.schedule)
                # Backward compatibility: older code stored cron schedules as "cron:<crontab>".
                if schedule_str.lower().startswith("cron:"):
                    schedule_str = schedule_str.split(":", 1)[1].strip()

                # Interval schedules are executed via DB polling (Celery beat / check_and_execute_due_tasks),
                # not APScheduler CronTrigger.
                if schedule_str.lower().startswith("interval:"):
                    # Calculate and store next_run for visibility; execution is handled elsewhere.
                    try:
                        now = datetime.now(timezone.utc)
                        next_run = self._compute_next_run(schedule_str, now, task.last_run)

                        db = SessionLocal()
                        try:
                            db_task = db.query(Task).filter(Task.task_id == task.task_id).first()
                            if db_task:
                                db_task.next_run = next_run
                                if next_run is not None:
                                    db_task.scheduled_for = next_run
                                db_task.status = TaskStatus.SCHEDULED.value
                                db.commit()
                        finally:
                            db.close()
                    except Exception as e:
                        logger.warning("Could not calculate next run for interval task %s: %s", task.task_id, e)

                    logger.info("Added interval task (DB-polled): %s (%s) schedule=%s", task.description, task.task_id, schedule_str)
                    return task.task_id

                # Schedule recurring task with retry logic for connection issues
                # Remove existing job if it exists
                try:
                    existing_job = scheduler.get_job(task.task_id)
                    if existing_job:
                        scheduler.remove_job(task.task_id)
                        logger.debug(f"Removed existing job for task {task.task_id}")
                except:
                    pass  # Job doesn't exist, that's fine
                
                max_retries = 3
                for attempt in range(max_retries):
                    try:
                        scheduler.add_job(
                            execute_task_job,
                            CronTrigger.from_crontab(schedule_str),
                            id=task.task_id,
                            name=task.description,
                            args=[task.task_id]
                        )
                        logger.info(f"Successfully scheduled recurring task {task.task_id} (attempt {attempt + 1})")
                        break
                    except Exception as e:
                        if attempt < max_retries - 1:
                            logger.warning(f"Failed to schedule recurring task {task.task_id} (attempt {attempt + 1}): {e}. Retrying...")
                            import time
                            time.sleep(1)  # Wait 1 second before retry
                        else:
                            logger.error(f"Failed to schedule recurring task {task.task_id} after {max_retries} attempts: {e}")
                            raise
                
                # Calculate and set next run time
                try:
                    now = datetime.now(timezone.utc)
                    next_run = self._compute_next_run(schedule_str, now, task.last_run)
                    
                    # Update the task in database with next_run
                    db = SessionLocal()
                    try:
                        db_task = db.query(Task).filter(Task.task_id == task.task_id).first()
                        if db_task:
                            db_task.next_run = next_run
                            db.commit()
                    finally:
                        db.close()
                except Exception as e:
                    logger.warning(f"Could not calculate next run for task {task.task_id}: {e}")
            else:
                # Schedule one-time task with retry logic for connection issues
                # Remove existing job if it exists
                try:
                    existing_job = scheduler.get_job(task.task_id)
                    if existing_job:
                        scheduler.remove_job(task.task_id)
                        logger.debug(f"Removed existing job for task {task.task_id}")
                except:
                    pass  # Job doesn't exist, that's fine
                
                max_retries = 3
                for attempt in range(max_retries):
                    try:
                        scheduler.add_job(
                            execute_task_job,
                            DateTrigger(run_date=task.scheduled_for),
                            id=task.task_id,
                            name=task.description,
                            args=[task.task_id]
                        )
                        logger.info(f"Successfully scheduled task {task.task_id} (attempt {attempt + 1})")
                        break
                    except Exception as e:
                        if attempt < max_retries - 1:
                            logger.warning(f"Failed to schedule task {task.task_id} (attempt {attempt + 1}): {e}. Retrying...")
                            import time
                            time.sleep(1)  # Wait 1 second before retry
                        else:
                            logger.error(f"Failed to schedule task {task.task_id} after {max_retries} attempts: {e}")
                            raise
                
                # Set next_run to the scheduled time for one-time tasks
                db = SessionLocal()
                try:
                    db_task = db.query(Task).filter(Task.task_id == task.task_id).first()
                    if db_task:
                        db_task.next_run = task.scheduled_for
                        db.commit()
                finally:
                    db.close()
            
            logger.info(f"Added task: {task.description} ({task.task_id})")
            return task.task_id
            
        except Exception as e:
            logger.error(f"Error adding task {task.task_id}: {e}")
            raise
    
    def remove_task(self, task_id: str) -> bool:
        """Remove a task from the scheduler"""
        try:
            scheduler = self._get_scheduler()
            scheduler.remove_job(task_id)
            logger.info(f"Removed task: {task_id}")
            return True
        except Exception as e:
            logger.error(f"Error removing task {task_id}: {e}")
            return False
    
    def pause_task(self, task_id: str) -> bool:
        """Pause a task"""
        try:
            # Pause the job in APScheduler
            scheduler = self._get_scheduler()
            scheduler.pause_job(task_id)
            
            # Update task status in database using a single session
            db = SessionLocal()
            try:
                task = db.query(Task).filter(Task.task_id == task_id).first()
                if not task:
                    logger.error(f"Task not found: {task_id}")
                    return False
                
                logger.info(f"Found task {task_id}, current status: {task.status}")
                
                old_status = task.status
                task.status = TaskStatus.PAUSED.value
                task.updated_at = datetime.now(timezone.utc)
                db.commit()
                logger.info(f"Paused task: {task_id}, status changed from {old_status} to {task.status}")
                return True
            except Exception as e:
                logger.error(f"Error updating database for task {task_id}: {e}", exc_info=True)
                db.rollback()
                return False
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error pausing task {task_id}: {e}")
            return False
    
    def resume_task(self, task_id: str) -> bool:
        """Resume a task"""
        try:
            # Get the task from database first
            db = SessionLocal()
            try:
                task = db.query(Task).filter(Task.task_id == task_id).first()
                if not task:
                    logger.error(f"Task not found: {task_id}")
                    return False
                
                # Resume the job in APScheduler
                scheduler = self._get_scheduler()
                
                # Check if the job exists in APScheduler
                try:
                    scheduler.resume_job(task_id)
                    logger.info(f"Resumed existing job: {task_id}")
                except Exception as e:
                    # Job doesn't exist, need to re-add it
                    logger.info(f"Job {task_id} not found in scheduler, re-adding it")
                    
                    # Remove existing job if it exists (safety check)
                    try:
                        existing_job = scheduler.get_job(task.task_id)
                        if existing_job:
                            scheduler.remove_job(task.task_id)
                            logger.debug(f"Removed existing job for task {task.task_id}")
                    except:
                        pass  # Job doesn't exist, that's fine
                    
                    if task.schedule:
                        # Schedule recurring task
                        schedule_str = task.schedule.strip() if isinstance(task.schedule, str) else str(task.schedule)
                        # Backward compatibility: older code stored cron schedules as "cron:<crontab>".
                        if schedule_str.lower().startswith("cron:"):
                            schedule_str = schedule_str.split(":", 1)[1].strip()
                        if schedule_str.lower().startswith("interval:"):
                            # Interval schedules are executed via DB polling, not APScheduler.
                            logger.info("Task %s uses interval schedule; skipping APScheduler job re-add", task_id)
                        else:
                            scheduler.add_job(
                                execute_task_job,
                                CronTrigger.from_crontab(schedule_str),
                                id=task.task_id,
                                name=task.description,
                                args=[task.task_id]
                            )
                    else:
                        # Schedule one-time task
                        scheduler.add_job(
                            execute_task_job,
                            DateTrigger(run_date=task.scheduled_for),
                            id=task.task_id,
                            name=task.description,
                            args=[task.task_id]
                        )
                    logger.info(f"Re-added job to scheduler: {task_id}")
                
                # Update task status in database
                old_status = task.status
                task.status = TaskStatus.SCHEDULED.value  # Use "scheduled" instead of "pending"
                task.updated_at = datetime.now(timezone.utc)
                
                # Calculate next run time if task has a schedule
                if task.schedule:
                    try:
                        now = datetime.now(timezone.utc)
                        schedule_str = task.schedule.strip() if isinstance(task.schedule, str) else str(task.schedule)
                        if schedule_str.lower().startswith("cron:"):
                            schedule_str = schedule_str.split(":", 1)[1].strip()
                        task.next_run = self._compute_next_run(schedule_str, now, task.last_run)
                    except Exception as e:
                        logger.warning(f"Could not calculate next run for task {task_id}: {e}")
                
                db.commit()
                logger.info(f"Resumed task: {task_id}, status changed from {old_status} to {task.status}")
                return True
            except Exception as e:
                logger.error(f"Error updating database for task {task_id}: {e}", exc_info=True)
                db.rollback()
                return False
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error resuming task {task_id}: {e}")
            return False
    
    def trigger_task(self, task_id: str, force_reset: bool = True) -> bool:
        """
        Trigger a task to run immediately.
        
        APScheduler Best Practices:
        - Reset state for completed/failed tasks to prevent stale state issues
        - Clear old errors and results
        - Track execution count for monitoring
        - Use proper status transitions
        
        Args:
            task_id: Task ID to trigger
            force_reset: If True, reset state for completed/failed tasks (recommended)
        
        Returns:
            bool: True if task was triggered successfully
        """
        try:
            db = SessionLocal()
            try:
                task = db.query(Task).filter(Task.task_id == task_id).first()
                if not task:
                    logger.error(f"Task not found: {task_id}")
                    return False
                
                # Check if task needs state reset (completed or failed)
                needs_reset = task.status in [
                    TaskStatus.COMPLETED.value,
                    TaskStatus.FAILED.value
                ]
                
                if needs_reset and force_reset:
                    logger.info(
                        f"Resetting task {task_id} state from '{task.status}' "
                        f"for fresh execution (APScheduler best practice)"
                    )
                    
                    # Reset task state for fresh execution
                    # This prevents LangGraph state pollution and routing errors
                    task.last_error = None
                    task.error_count = 0
                    
                    # Increment execution count for monitoring
                    if not hasattr(task, 'execution_count'):
                        task.execution_count = 0
                    task.execution_count = (task.execution_count or 0) + 1
                    
                    logger.info(
                        f"Task {task_id} execution count: {task.execution_count}"
                    )
                elif needs_reset and not force_reset:
                    # Warn if trying to re-run without reset
                    logger.warning(
                        f"Task {task_id} is in '{task.status}' state. "
                        f"Re-running without reset may cause state conflicts. "
                        f"Consider using force_reset=True"
                    )
                
                # Update task status to pending for immediate execution
                task.status = TaskStatus.PENDING.value
                task.updated_at = datetime.now(timezone.utc)
                
                db.commit()
                logger.info(
                    f"Triggered task: {task_id} "
                    f"(status: {TaskStatus.PENDING.value}, "
                    f"reset: {needs_reset})"
                )
                return True
                
            except Exception as e:
                logger.error(f"Error updating database for task {task_id}: {e}", exc_info=True)
                db.rollback()
                return False
            finally:
                db.close()
                
        except Exception as e:
            logger.error(f"Error triggering task {task_id}: {e}")
            return False
    
    def retry_task(self, task_id: str) -> bool:
        """
        Retry a failed task.
        
        This is a convenience method that calls trigger_task with force_reset=True,
        which clears error state and resets the task for fresh execution.
        
        Args:
            task_id: Task ID to retry
        
        Returns:
            bool: True if task was retried successfully
        """
        logger.info(f"Retrying task {task_id} (will reset state and trigger)")
        return self.trigger_task(task_id, force_reset=True)

    async def trigger_task_now(self, task_id: str) -> Dict[str, Any]:
        """Async-friendly trigger helper for API callers."""
        success = self.trigger_task(task_id, force_reset=True)
        return {"success": success, "task_id": task_id}

    def enable_task(self, task_id: str) -> bool:
        """Ensure a scheduled task is active."""
        return self.resume_task(task_id)

    def create_agent_to_agent_message(
        self,
        from_agent_id: int,
        to_agent_id: int,
        message_content: str,
        schedule: str,
        ecosystem_id: int,
        priority: str = "normal",
    ) -> str:
        """Create and schedule an agent-to-agent message task."""
        task = Task(
            task_id=str(uuid.uuid4()),
            task_type="agent",
            task_category="communication",
            description=f"Agent message from {from_agent_id} to {to_agent_id}",
            schedule=schedule,
            priority=priority,
            ecosystem_id=ecosystem_id,
            created_by_agent_id=from_agent_id,
            target_agent_id=to_agent_id,
            message_content=message_content,
            status="scheduled",
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        return self.add_task(task)

    def create_agent_task(
        self,
        agent_id: int,
        function_name: str,
        function_params: Dict[str, Any],
        schedule: str,
        ecosystem_id: int,
        priority: str = "normal",
    ) -> str:
        """Create and schedule an agent task."""
        task = Task(
            task_id=str(uuid.uuid4()),
            task_type="agent",
            task_category="workflow",
            description=f"Agent task: {function_name}",
            schedule=schedule,
            priority=priority,
            ecosystem_id=ecosystem_id,
            target_agent_id=agent_id,
            function_name=function_name,
            function_params=function_params,
            status="scheduled",
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        return self.add_task(task)

    def get_metric_result(self, metric_name: str) -> Optional[Dict[str, Any]]:
        """Return a lightweight metric payload for scheduler APIs."""
        now = datetime.now(timezone.utc).isoformat()
        return {
            "metric_name": metric_name,
            "data": {"value": 0, "timestamp": now},
            "cached_at": now,
        }
    
    async def get_task(self, task_id: str) -> Optional[Task]:
        """
        Get a task by ID.
        
        Uses datastore abstraction.
        """
        return await self.datastore.get_task(task_id)
    
    async def get_all_tasks(self) -> List[Task]:
        """
        Get all tasks.
        
        Uses datastore abstraction.
        """
        return await self.datastore.get_all_tasks()
    
    async def get_tasks_by_ecosystem(self, ecosystem_id: int) -> List[Task]:
        """
        Get tasks by ecosystem.
        
        Uses datastore abstraction.
        """
        if hasattr(self.datastore, "get_tasks_by_ecosystem"):
            return await self.datastore.get_tasks_by_ecosystem(ecosystem_id)

        # Compatibility fallback for datastore implementations that only expose
        # generic task listing. This keeps admin/startup task views working
        # without requiring every datastore backend to implement a bespoke helper.
        db = SessionLocal()
        try:
            return db.query(Task).filter(Task.ecosystem_id == ecosystem_id).all()
        finally:
            db.close()
    
    async def get_system_tasks(self) -> List[Task]:
        """
        Get system tasks.
        
        Uses datastore abstraction.
        """
        return await self.datastore.get_system_tasks()
    
    async def get_agent_tasks(self) -> List[Task]:
        """
        Get agent tasks.
        
        Uses datastore abstraction.
        """
        return await self.datastore.get_agent_tasks()
    
    async def get_running_tasks(self) -> List[Task]:
        """
        Get running tasks.
        
        Uses datastore abstraction.
        """
        return await self.datastore.get_tasks_by_status("running")
    
    async def get_task_queue(self) -> List[Task]:
        """
        Get queued tasks.
        
        Uses datastore abstraction.
        """
        return await self.datastore.get_tasks_by_status("scheduled")
    
    async def pause_system_tasks(self):
        """Pause all system tasks"""
        self.system_tasks_paused = True
        system_tasks = await self.get_system_tasks()
        scheduler = self._get_scheduler()
        for task in system_tasks:
            self.pause_task(task.task_id)
        logger.info("All system tasks paused")
    
    async def resume_system_tasks(self):
        """Resume all system tasks"""
        self.system_tasks_paused = False
        system_tasks = await self.get_system_tasks()
        for task in system_tasks:
            self.resume_task(task.task_id)
        logger.info("All system tasks resumed")

# Global unified task scheduler instance
unified_task_scheduler = None

def get_unified_task_scheduler():
    """Get the unified task scheduler instance (lazy initialization)"""
    global unified_task_scheduler
    if unified_task_scheduler is None:
        unified_task_scheduler = UnifiedTaskScheduler()
    return unified_task_scheduler

# NOTE: scheduler_loop() was removed in the Celery migration.
# All scheduling is now handled by Celery Beat. See modules/celery_app.py
