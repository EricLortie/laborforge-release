"""
Centralized Task Creation Service

Provides consistent task creation with:
- Configurable de-duplication strategies
- Time-based cooldowns
- Unified logging
- Atomic creation with proper error handling

This consolidates 23+ scattered task creation locations into a single
service with consistent behavior.
"""

from enum import Enum
from typing import Optional, Dict, Any, List, Callable
from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session
from sqlalchemy import cast, String
import logging
import uuid

from modules.models import Task
from modules.tasks.priority_scores import priority_score_for_task
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


class DedupeStrategy(Enum):
    """De-duplication strategies for task creation."""

    # No de-duplication - always create
    NONE = "none"

    # Check by task_type + target_agent_id (per-agent tasks)
    AGENT_SINGLETON = "agent_singleton"

    # Check by task_type + ecosystem_id (ecosystem-wide singleton)
    ECOSYSTEM_SINGLETON = "ecosystem_singleton"

    # Check by task_type + function_name + category (system tasks)
    FUNCTION_SINGLETON = "function_singleton"

    # Check by task_type + input_data fields (content-specific)
    INPUT_DATA_MATCH = "input_data_match"

    # Check by explicit task_id
    TASK_ID = "task_id"

    # Custom callable for complex de-dupe logic
    CUSTOM = "custom"


# Default active statuses for de-duplication checks
DEFAULT_ACTIVE_STATUSES = ["pending", "scheduled", "running", "queued"]


class TaskCreationResult:
    """Result of a task creation attempt."""

    def __init__(
        self,
        task: Optional[Task],
        created: bool,
        skip_reason: Optional[str] = None,
        existing_task_id: Optional[int] = None,
    ):
        self.task = task
        self.created = created
        self.skip_reason = skip_reason
        self.existing_task_id = existing_task_id

    @property
    def skipped(self) -> bool:
        return not self.created and self.task is not None

    @property
    def failed(self) -> bool:
        return not self.created and self.task is None and self.skip_reason is not None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task.id if self.task else None,
            "task_db_id": self.task.id if self.task else None,
            "created": self.created,
            "skipped": self.skipped,
            "skip_reason": self.skip_reason,
            "existing_task_id": self.existing_task_id,
        }


class TaskService:
    """
    Centralized service for task creation with de-duplication.

    Usage:
        service = TaskService(db)
        result = service.create_task(
            task_type="system_integrity_review",
            dedupe_strategy=DedupeStrategy.ECOSYSTEM_SINGLETON,
            cooldown_minutes=60,
            ecosystem_id=1,
            ...
        )
        if result.created:
            logger.info(f"Created task {result.task.id}")
        elif result.skipped:
            logger.info(f"Skipped: {result.skip_reason}")
    """

    def __init__(self, db: Session):
        self.db = db

    def create_task(
        self,
        # Required fields
        task_type: str,
        ecosystem_id: int,
        created_by: str,
        description: str,
        # De-duplication config
        dedupe_strategy: DedupeStrategy = DedupeStrategy.NONE,
        cooldown_minutes: int = 0,
        check_completed_in_window: bool = True,
        active_statuses: Optional[List[str]] = None,
        dedupe_input_fields: Optional[List[str]] = None,
        custom_dedupe_filter: Optional[Callable] = None,
        # Task fields
        task_id: Optional[str] = None,
        task_category: str = "workflow",
        function_name: Optional[str] = None,
        function_params: Optional[Dict[str, Any]] = None,
        target_agent_id: Optional[int] = None,
        source_conversation_id: Optional[int] = None,
        created_by_agent_id: Optional[int] = None,
        created_by_user_id: Optional[int] = None,
        provider: str = "system",
        action_type: str = "scheduled_task",
        input_data: Optional[Dict[str, Any]] = None,
        scheduled_for: Optional[datetime] = None,
        status: str = "scheduled",
        priority: str = "normal",
        max_retries: int = 3,
        retry_delay: int = 300,
        execution_timeout: int = 600,
        # Recurring task fields
        schedule: Optional[str] = None,
        cron_expression: Optional[str] = None,
        next_run: Optional[datetime] = None,
        # Celery integration
        celery_task_id: Optional[str] = None,
        # Additional metadata
        task_metadata: Optional[Dict[str, Any]] = None,
        # Behavior flags
        force: bool = False,
    ) -> TaskCreationResult:
        """
        Create a task with de-duplication.

        Args:
            task_type: Type of task (e.g., "system_integrity_review", "agent", "summarization")
            ecosystem_id: Ecosystem the task belongs to
            created_by: Who/what created the task (e.g., "system", "scheduler", user email)
            description: Human-readable description
            dedupe_strategy: How to check for existing tasks
            cooldown_minutes: Time window to check for recent tasks (0 = no cooldown)
            check_completed_in_window: Whether to include completed tasks in cooldown check
            active_statuses: Statuses considered "active" for de-dupe (default: pending/scheduled/running/queued)
            dedupe_input_fields: For INPUT_DATA_MATCH strategy, which input_data fields to match
            custom_dedupe_filter: For CUSTOM strategy, a callable that modifies the query
            task_id: Explicit task ID (generated if not provided)
            task_category: Category for grouping (e.g., "workflow", "maintenance", "agent_operations")
            function_name: Function to execute (e.g., "execute_agent_task")
            function_params: Parameters for the function
            target_agent_id: Agent that will execute the task
            source_conversation_id: Conversation that spawned this task
            created_by_agent_id: Agent that created the task
            created_by_user_id: User that created the task
            provider: Provider identifier
            action_type: Type of action
            input_data: Task-specific input data
            scheduled_for: When to execute (default: now + 1 minute)
            status: Initial status (default: "scheduled")
            priority: Task priority (low/normal/high/critical)
            max_retries: Maximum retry attempts
            retry_delay: Seconds between retries
            execution_timeout: Timeout in seconds
            schedule: Cron-like schedule string for recurring tasks
            cron_expression: Cron expression for recurring tasks
            next_run: Next scheduled run time (for recurring tasks)
            celery_task_id: Celery task ID (for Celery-linked tasks)
            task_metadata: Additional metadata dict (arbitrary key-value pairs)
            force: Skip de-duplication and always create

        Returns:
            TaskCreationResult with task, created flag, and skip reason
        """
        if active_statuses is None:
            active_statuses = DEFAULT_ACTIVE_STATUSES

        # Generate task_id if not provided
        if not task_id:
            task_id = f"{task_type}_{uuid.uuid4().hex[:12]}"

        # Default scheduled_for to now + 1 minute
        if scheduled_for is None:
            scheduled_for = datetime.now(timezone.utc) + timedelta(minutes=1)

        # Ensure input_data is a dict
        if input_data is None:
            input_data = {}

        log_context = {
            "task_type": task_type,
            "ecosystem_id": ecosystem_id,
            "target_agent_id": target_agent_id,
            "dedupe_strategy": dedupe_strategy.value,
            "cooldown_minutes": cooldown_minutes,
        }

        # Skip de-duplication if forced
        if force:
            logger.debug("Task creation forced (skipping de-dupe): %s", log_context)
            return self._create_task_internal(
                task_id=task_id,
                task_type=task_type,
                task_category=task_category,
                ecosystem_id=ecosystem_id,
                created_by=created_by,
                description=description,
                function_name=function_name,
                function_params=function_params,
                target_agent_id=target_agent_id,
                source_conversation_id=source_conversation_id,
                created_by_agent_id=created_by_agent_id,
                created_by_user_id=created_by_user_id,
                provider=provider,
                action_type=action_type,
                input_data=input_data,
                scheduled_for=scheduled_for,
                status=status,
                priority=priority,
                max_retries=max_retries,
                retry_delay=retry_delay,
                execution_timeout=execution_timeout,
                schedule=schedule,
                cron_expression=cron_expression,
                next_run=next_run,
                celery_task_id=celery_task_id,
                task_metadata=task_metadata,
            )

        # Step 1: Check for active (in-flight) tasks
        existing_active = self._find_existing_task(
            task_type=task_type,
            dedupe_strategy=dedupe_strategy,
            ecosystem_id=ecosystem_id,
            target_agent_id=target_agent_id,
            function_name=function_name,
            task_category=task_category,
            input_data=input_data,
            dedupe_input_fields=dedupe_input_fields,
            custom_dedupe_filter=custom_dedupe_filter,
            explicit_task_id=task_id if dedupe_strategy == DedupeStrategy.TASK_ID else None,
            statuses=active_statuses,
            time_window_minutes=None,
        )

        if existing_active:
            logger.info(
                "Task creation skipped (active task exists): type=%s existing_id=%s status=%s target_agent=%s",
                task_type,
                existing_active.id,
                existing_active.status,
                target_agent_id,
            )
            return TaskCreationResult(
                task=existing_active,
                created=False,
                skip_reason="active_task_exists",
                existing_task_id=existing_active.id,
            )

        # Step 2: Check cooldown window (includes completed tasks if enabled)
        if cooldown_minutes > 0 and check_completed_in_window:
            existing_recent = self._find_existing_task(
                task_type=task_type,
                dedupe_strategy=dedupe_strategy,
                ecosystem_id=ecosystem_id,
                target_agent_id=target_agent_id,
                function_name=function_name,
                task_category=task_category,
                input_data=input_data,
                dedupe_input_fields=dedupe_input_fields,
                custom_dedupe_filter=custom_dedupe_filter,
                explicit_task_id=task_id if dedupe_strategy == DedupeStrategy.TASK_ID else None,
                statuses=None,  # Any status
                time_window_minutes=cooldown_minutes,
            )

            if existing_recent:
                logger.info(
                    "Task creation skipped (cooldown): type=%s existing_id=%s created=%s cooldown=%dm target_agent=%s",
                    task_type,
                    existing_recent.id,
                    existing_recent.created_at,
                    cooldown_minutes,
                    target_agent_id,
                )
                return TaskCreationResult(
                    task=existing_recent,
                    created=False,
                    skip_reason=f"cooldown_{cooldown_minutes}m",
                    existing_task_id=existing_recent.id,
                )

        # Step 3: Create the task
        return self._create_task_internal(
            task_id=task_id,
            task_type=task_type,
            task_category=task_category,
            ecosystem_id=ecosystem_id,
            created_by=created_by,
            description=description,
            function_name=function_name,
            function_params=function_params,
            target_agent_id=target_agent_id,
            source_conversation_id=source_conversation_id,
            created_by_agent_id=created_by_agent_id,
            created_by_user_id=created_by_user_id,
            provider=provider,
            action_type=action_type,
            input_data=input_data,
            scheduled_for=scheduled_for,
            status=status,
            priority=priority,
            max_retries=max_retries,
            retry_delay=retry_delay,
            execution_timeout=execution_timeout,
            schedule=schedule,
            cron_expression=cron_expression,
            next_run=next_run,
            celery_task_id=celery_task_id,
            task_metadata=task_metadata,
        )

    def _find_existing_task(
        self,
        task_type: str,
        dedupe_strategy: DedupeStrategy,
        ecosystem_id: Optional[int] = None,
        target_agent_id: Optional[int] = None,
        function_name: Optional[str] = None,
        task_category: Optional[str] = None,
        input_data: Optional[Dict[str, Any]] = None,
        dedupe_input_fields: Optional[List[str]] = None,
        custom_dedupe_filter: Optional[Callable] = None,
        explicit_task_id: Optional[str] = None,
        statuses: Optional[List[str]] = None,
        time_window_minutes: Optional[int] = None,
    ) -> Optional[Task]:
        """Find existing task based on de-duplication strategy."""

        if dedupe_strategy == DedupeStrategy.NONE:
            return None

        # TASK_ID is globally unique, so dedupe must ignore task_type/status windows.
        if dedupe_strategy == DedupeStrategy.TASK_ID and explicit_task_id:
            return self.db.query(Task).filter(Task.task_id == explicit_task_id).first()

        query = self.db.query(Task).filter(Task.task_type == task_type)

        # Apply status filter
        if statuses:
            query = query.filter(Task.status.in_(statuses))

        # Apply time window
        if time_window_minutes:
            cutoff = datetime.now(timezone.utc) - timedelta(minutes=time_window_minutes)
            query = query.filter(Task.created_at >= cutoff)

        # Apply strategy-specific filters
        if dedupe_strategy == DedupeStrategy.AGENT_SINGLETON:
            if target_agent_id:
                query = query.filter(Task.target_agent_id == target_agent_id)
            if ecosystem_id:
                query = query.filter(Task.ecosystem_id == ecosystem_id)

        elif dedupe_strategy == DedupeStrategy.ECOSYSTEM_SINGLETON:
            if ecosystem_id:
                query = query.filter(Task.ecosystem_id == ecosystem_id)

        elif dedupe_strategy == DedupeStrategy.FUNCTION_SINGLETON:
            if function_name:
                query = query.filter(Task.function_name == function_name)
            if task_category:
                query = query.filter(Task.task_category == task_category)
            if ecosystem_id:
                query = query.filter(Task.ecosystem_id == ecosystem_id)

        elif dedupe_strategy == DedupeStrategy.INPUT_DATA_MATCH:
            if ecosystem_id:
                query = query.filter(Task.ecosystem_id == ecosystem_id)
            if input_data and dedupe_input_fields:
                for field in dedupe_input_fields:
                    if field in input_data:
                        value = input_data[field]
                        # Handle different value types - use field variable, not "field" literal
                        if isinstance(value, (int, float)):
                            query = query.filter(
                                cast(Task.input_data.op("->>")(field), String) == str(value)
                            )
                        else:
                            query = query.filter(
                                Task.input_data.op("->>")(field) == str(value)
                            )

        elif dedupe_strategy == DedupeStrategy.CUSTOM:
            if custom_dedupe_filter:
                query = custom_dedupe_filter(query)

        # Order by most recent first
        query = query.order_by(Task.created_at.desc())

        return query.first()

    def _create_task_internal(
        self,
        task_id: str,
        task_type: str,
        task_category: str,
        ecosystem_id: int,
        created_by: str,
        description: str,
        function_name: Optional[str],
        function_params: Optional[Dict[str, Any]],
        target_agent_id: Optional[int],
        source_conversation_id: Optional[int],
        created_by_agent_id: Optional[int],
        created_by_user_id: Optional[int],
        provider: str,
        action_type: str,
        input_data: Dict[str, Any],
        scheduled_for: datetime,
        status: str,
        priority: str,
        max_retries: int,
        retry_delay: int,
        execution_timeout: int,
        schedule: Optional[str] = None,
        cron_expression: Optional[str] = None,
        next_run: Optional[datetime] = None,
        celery_task_id: Optional[str] = None,
        task_metadata: Optional[Dict[str, Any]] = None,
    ) -> TaskCreationResult:
        """Internal task creation (no de-dupe checks)."""
        try:
            task = Task(
                task_id=task_id,
                task_type=task_type,
                task_category=task_category,
                ecosystem_id=ecosystem_id,
                created_by=created_by,
                description=description,
                function_name=function_name,
                function_params=function_params,
                target_agent_id=target_agent_id,
                source_conversation_id=source_conversation_id,
                created_by_agent_id=created_by_agent_id,
                created_by_user_id=created_by_user_id,
                provider=provider,
                action_type=action_type,
                input_data=input_data,
                scheduled_for=scheduled_for,
                status=status,
                priority=priority,
                priority_score=priority_score_for_task(priority, task_type),
                max_retries=max_retries,
                retry_delay=retry_delay,
                execution_timeout=execution_timeout,
                schedule=schedule,
                cron_expression=cron_expression,
                next_run=next_run,
                celery_task_id=celery_task_id,
                task_metadata=task_metadata,
            )
            self.db.add(task)
            self.db.commit()
            self.db.refresh(task)

            logger.info(
                "Task created: id=%s type=%s target_agent=%s scheduled=%s ecosystem=%s",
                task.id,
                task.task_type,
                task.target_agent_id,
                task.scheduled_for,
                task.ecosystem_id,
            )

            return TaskCreationResult(task=task, created=True)

        except Exception as e:
            self.db.rollback()
            logger.error("Task creation failed: type=%s error=%s", task_type, e, exc_info=True)
            return TaskCreationResult(task=None, created=False, skip_reason=f"error:{str(e)}")


# =============================================================================
# CONVENIENCE FUNCTIONS FOR COMMON TASK TYPES
# =============================================================================


def create_integrity_review_task(
    db: Session,
    report_id: int,
    admin_agent_id: int,
    message: str,
    ecosystem_id: int = ADMIN_ECOSYSTEM_ID,
    cooldown_minutes: int = 60,
    report_status: str = "fail",
) -> TaskCreationResult:
    """
    Create an integrity review task with 60-minute cooldown.

    This is the canonical way to create integrity review tasks,
    replacing the duplicated logic in scheduler/__init__.py and api/integrity.py.
    """
    service = TaskService(db)
    return service.create_task(
        task_type="system_integrity_review",
        dedupe_strategy=DedupeStrategy.ECOSYSTEM_SINGLETON,
        cooldown_minutes=cooldown_minutes,
        check_completed_in_window=True,
        ecosystem_id=ecosystem_id,
        created_by="system",
        description=f"Review system integrity report {report_id} (status={report_status})",
        target_agent_id=admin_agent_id,
        function_name="execute_agent_task",
        function_params={
            "target_agent_id": admin_agent_id,
            "task_type": "system_integrity_review",
        },
        input_data={
            "agent_id": admin_agent_id,
            "target_agent_id": admin_agent_id,
            "message": message,
            "conversation_type": "agent-task",
            "integrity_report_id": report_id,
            "integrity_scope": "platform",
            "task_type": "system_integrity_review",
        },
        task_category="system_operations",
        priority="high" if report_status == "fail" else "normal",
        max_retries=2,
        retry_delay=120,
        execution_timeout=600,
    )


def create_agent_task(
    db: Session,
    agent_id: int,
    ecosystem_id: int,
    message: str,
    description: str,
    created_by: str = "system",
    task_type: str = "agent",
    task_category: str = "agent_operations",
    cooldown_minutes: int = 0,
    dedupe_strategy: DedupeStrategy = DedupeStrategy.AGENT_SINGLETON,
    priority: str = "normal",
    input_data: Optional[Dict[str, Any]] = None,
    **kwargs,
) -> TaskCreationResult:
    """
    Create an agent execution task.

    Default de-duplication: One active task per agent (AGENT_SINGLETON).
    """
    service = TaskService(db)

    merged_input = {
        "agent_id": agent_id,
        "target_agent_id": agent_id,
        "message": message,
        "conversation_type": "agent-task",
    }
    if input_data:
        merged_input.update(input_data)

    return service.create_task(
        task_type=task_type,
        dedupe_strategy=dedupe_strategy,
        cooldown_minutes=cooldown_minutes,
        ecosystem_id=ecosystem_id,
        created_by=created_by,
        description=description,
        target_agent_id=agent_id,
        function_name="execute_agent_task",
        function_params={"target_agent_id": agent_id, "task_type": task_type},
        input_data=merged_input,
        task_category=task_category,
        priority=priority,
        **kwargs,
    )


def create_system_task(
    db: Session,
    function_name: str,
    task_category: str,
    ecosystem_id: int,
    description: str,
    cooldown_minutes: int = 60,
    input_data: Optional[Dict[str, Any]] = None,
    **kwargs,
) -> TaskCreationResult:
    """
    Create a system task with function-singleton de-duplication.

    Default de-duplication: One active task per function_name + category.
    """
    service = TaskService(db)
    return service.create_task(
        task_type="system",
        dedupe_strategy=DedupeStrategy.FUNCTION_SINGLETON,
        cooldown_minutes=cooldown_minutes,
        ecosystem_id=ecosystem_id,
        created_by="system",
        description=description,
        function_name=function_name,
        task_category=task_category,
        input_data=input_data or {},
        **kwargs,
    )


def create_summarization_task(
    db: Session,
    subject_type: str,
    subject_id: int,
    agent_id: int,
    ecosystem_id: int,
    message: str,
    cooldown_minutes: int = 30,
    force_refresh: bool = False,
    task_type: str = "summarization",
    **kwargs,
) -> TaskCreationResult:
    """
    Create a summarization task with input-data de-duplication.

    Default de-duplication: One task per subject_type + subject_id within cooldown.
    """
    service = TaskService(db)
    return service.create_task(
        task_type=task_type,
        dedupe_strategy=DedupeStrategy.INPUT_DATA_MATCH,
        dedupe_input_fields=["subject_type", "subject_id"],
        cooldown_minutes=cooldown_minutes,
        ecosystem_id=ecosystem_id,
        created_by="system",
        description=f"Summarize {subject_type} {subject_id}",
        target_agent_id=agent_id,
        function_name="conversation_analysis",
        input_data={
            "subject_type": subject_type,
            "subject_id": subject_id,
            "agent_id": agent_id,
            "message": message,
            "force_refresh": force_refresh,
        },
        force=force_refresh,
        **kwargs,
    )


def create_checkin_task(
    db: Session,
    agent_id: int,
    ecosystem_id: int,
    message: str,
    interval_hours: int = 24,
    cooldown_minutes: int = 0,
    **kwargs,
) -> TaskCreationResult:
    """
    Create an agent check-in task.

    Default de-duplication: One active task per agent.
    """
    return create_agent_task(
        db=db,
        agent_id=agent_id,
        ecosystem_id=ecosystem_id,
        message=message,
        description=f"Agent check-in for agent {agent_id}",
        task_type="agent_check_in",
        task_category="agent_operations",
        cooldown_minutes=cooldown_minutes,
        dedupe_strategy=DedupeStrategy.AGENT_SINGLETON,
        priority="low",
        input_data={"interval_hours": interval_hours},
        **kwargs,
    )


def create_autonomy_task(
    db: Session,
    agent_id: int,
    ecosystem_id: int,
    message: str,
    interval_hours: int = 8,
    cooldown_minutes: int = 0,
    **kwargs,
) -> TaskCreationResult:
    """
    Create an agent autonomy moment task.

    Default de-duplication: One active task per agent.
    """
    return create_agent_task(
        db=db,
        agent_id=agent_id,
        ecosystem_id=ecosystem_id,
        message=message,
        description=f"Agent autonomy moment for agent {agent_id}",
        task_type="agent_autonomy_moment",
        task_category="agent_operations",
        cooldown_minutes=cooldown_minutes,
        dedupe_strategy=DedupeStrategy.AGENT_SINGLETON,
        priority="low",
        input_data={"interval_hours": interval_hours},
        **kwargs,
    )


# =============================================================================
# ANALYSIS & CONVERSATION TASKS
# =============================================================================


def create_analysis_task(
    db: Session,
    conversation_id: int,
    agent_id: int,
    ecosystem_id: int,
    analysis_type: str = "conversation_analysis",
    message: str = "",
    cooldown_minutes: int = 0,
    priority: str = "normal",
    **kwargs,
) -> TaskCreationResult:
    """
    Create a conversation analysis task.

    Default de-duplication: None (allow multiple analyses).
    """
    service = TaskService(db)
    return service.create_task(
        task_type=analysis_type,
        dedupe_strategy=DedupeStrategy.NONE,
        cooldown_minutes=cooldown_minutes,
        ecosystem_id=ecosystem_id,
        created_by="system",
        description=f"Analyze conversation {conversation_id}",
        target_agent_id=agent_id,
        source_conversation_id=conversation_id,
        function_name="conversation_analysis",
        input_data={
            "conversation_id": conversation_id,
            "agent_id": agent_id,
            "analysis_type": analysis_type,
            "message": message,
        },
        task_category="analysis",
        priority=priority,
        **kwargs,
    )


def create_escalation_task(
    db: Session,
    conversation_id: int,
    agent_id: int,
    ecosystem_id: int,
    escalation_reason: str = "",
    priority: str = "high",
    **kwargs,
) -> TaskCreationResult:
    """
    Create an escalation task for conversations requiring attention.

    Default de-duplication: INPUT_DATA_MATCH on conversation_id.
    """
    service = TaskService(db)
    return service.create_task(
        task_type="escalation",
        dedupe_strategy=DedupeStrategy.INPUT_DATA_MATCH,
        dedupe_input_fields=["conversation_id"],
        cooldown_minutes=30,
        ecosystem_id=ecosystem_id,
        created_by="system",
        description=f"Escalation for conversation {conversation_id}",
        target_agent_id=agent_id,
        source_conversation_id=conversation_id,
        function_name="execute_agent_task",
        input_data={
            "conversation_id": conversation_id,
            "agent_id": agent_id,
            "escalation_reason": escalation_reason,
        },
        task_category="escalation",
        priority=priority,
        **kwargs,
    )


# =============================================================================
# RAG & CONTENT TASKS
# =============================================================================


def create_rag_document_task(
    db: Session,
    document_id: int,
    ecosystem_id: int,
    operation: str = "vectorize",
    cooldown_minutes: int = 60,
    priority: str = "normal",
    **kwargs,
) -> TaskCreationResult:
    """
    Create a RAG document processing task.

    Default de-duplication: INPUT_DATA_MATCH on document_id.
    """
    service = TaskService(db)
    return service.create_task(
        task_type="rag_document",
        dedupe_strategy=DedupeStrategy.INPUT_DATA_MATCH,
        dedupe_input_fields=["document_id"],
        cooldown_minutes=cooldown_minutes,
        ecosystem_id=ecosystem_id,
        created_by="system",
        description=f"RAG {operation} for document {document_id}",
        function_name="process_rag_document",
        input_data={
            "document_id": document_id,
            "operation": operation,
        },
        task_category="rag",
        priority=priority,
        **kwargs,
    )


def create_rag_maintenance_task(
    db: Session,
    ecosystem_id: int,
    collection_name: str,
    operation: str = "maintenance",
    cooldown_minutes: int = 1440,  # 24 hours
    **kwargs,
) -> TaskCreationResult:
    """
    Create a RAG collection maintenance task.

    Default de-duplication: FUNCTION_SINGLETON per collection.
    """
    service = TaskService(db)
    return service.create_task(
        task_type="rag_maintenance",
        dedupe_strategy=DedupeStrategy.FUNCTION_SINGLETON,
        cooldown_minutes=cooldown_minutes,
        ecosystem_id=ecosystem_id,
        created_by="system",
        description=f"RAG {operation} for collection {collection_name}",
        function_name=f"rag_{operation}",
        input_data={
            "collection_name": collection_name,
            "operation": operation,
        },
        task_category="rag",
        priority="low",
        **kwargs,
    )


def create_file_processing_task(
    db: Session,
    file_id: int,
    ecosystem_id: int,
    pipeline_name: str = "default",
    cooldown_minutes: int = 30,
    **kwargs,
) -> TaskCreationResult:
    """
    Create a file processing pipeline task.

    Default de-duplication: INPUT_DATA_MATCH on file_id + pipeline.
    """
    service = TaskService(db)
    return service.create_task(
        task_type="file_processing",
        dedupe_strategy=DedupeStrategy.INPUT_DATA_MATCH,
        dedupe_input_fields=["file_id", "pipeline_name"],
        cooldown_minutes=cooldown_minutes,
        ecosystem_id=ecosystem_id,
        created_by="system",
        description=f"Process file {file_id} with pipeline {pipeline_name}",
        function_name="process_file",
        input_data={
            "file_id": file_id,
            "pipeline_name": pipeline_name,
        },
        task_category="content",
        priority="normal",
        **kwargs,
    )


# =============================================================================
# SEO & CURATOR TASKS
# =============================================================================


def create_seo_task(
    db: Session,
    subject_type: str,
    subject_id: int,
    ecosystem_id: int,
    agent_id: Optional[int] = None,
    cooldown_minutes: int = 60,
    **kwargs,
) -> TaskCreationResult:
    """
    Create an SEO metadata generation task.

    Default de-duplication: INPUT_DATA_MATCH on subject_type + subject_id.
    """
    service = TaskService(db)
    return service.create_task(
        task_type="seo_generation",
        dedupe_strategy=DedupeStrategy.INPUT_DATA_MATCH,
        dedupe_input_fields=["seo_subject_type", "seo_subject_id"],
        cooldown_minutes=cooldown_minutes,
        ecosystem_id=ecosystem_id,
        created_by="system",
        description=f"Generate SEO for {subject_type} {subject_id}",
        target_agent_id=agent_id,
        function_name="generate_seo",
        input_data={
            "seo_subject_type": subject_type,
            "seo_subject_id": subject_id,
        },
        task_category="seo",
        priority="low",
        **kwargs,
    )


def create_curator_task(
    db: Session,
    conversation_id: int,
    ecosystem_id: int,
    agent_id: Optional[int] = None,
    cooldown_minutes: int = 30,
    **kwargs,
) -> TaskCreationResult:
    """
    Create a curator artifact task.

    Default de-duplication: INPUT_DATA_MATCH on conversation_id.
    """
    service = TaskService(db)
    return service.create_task(
        task_type="curator",
        dedupe_strategy=DedupeStrategy.INPUT_DATA_MATCH,
        dedupe_input_fields=["conversation_id"],
        cooldown_minutes=cooldown_minutes,
        ecosystem_id=ecosystem_id,
        created_by="system",
        description=f"Curate conversation {conversation_id}",
        target_agent_id=agent_id,
        source_conversation_id=conversation_id,
        function_name="curate_artifact",
        input_data={
            "conversation_id": conversation_id,
        },
        task_category="curator",
        priority="low",
        **kwargs,
    )


# =============================================================================
# SEEDING & BOOTSTRAP TASKS
# =============================================================================


def create_seeding_task(
    db: Session,
    seeding_phase: str,
    ecosystem_id: int,
    deterministic_id: Optional[str] = None,
    **kwargs,
) -> TaskCreationResult:
    """
    Create a seeding task with deterministic ID for idempotency.

    Default de-duplication: TASK_ID (run once per deterministic ID).
    """
    service = TaskService(db)
    task_id = deterministic_id or f"seeding_{seeding_phase}_{int(datetime.now(timezone.utc).timestamp())}"
    return service.create_task(
        task_id=task_id,
        task_type="seeding",
        dedupe_strategy=DedupeStrategy.TASK_ID,
        ecosystem_id=ecosystem_id,
        created_by="system",
        description=f"Seeding phase: {seeding_phase}",
        function_name=f"seed_{seeding_phase}",
        input_data={
            "seeding_phase": seeding_phase,
        },
        task_category="seeding",
        priority="high",
        **kwargs,
    )


def create_bootstrap_task(
    db: Session,
    agent_id: int,
    ecosystem_id: int,
    bootstrap_type: str = "ecosystem_startup",
    message: str = "",
    deterministic_id: Optional[str] = None,
    **kwargs,
) -> TaskCreationResult:
    """
    Create a bootstrap task for agent initialization.

    Default de-duplication: TASK_ID (run once per deterministic ID).
    """
    task_id = deterministic_id or f"bootstrap_{bootstrap_type}_{agent_id}_{ecosystem_id}"
    return create_agent_task(
        db=db,
        agent_id=agent_id,
        ecosystem_id=ecosystem_id,
        message=message,
        description=f"Bootstrap {bootstrap_type} for agent {agent_id}",
        task_type=bootstrap_type,
        task_category="bootstrap",
        task_id=task_id,
        dedupe_strategy=DedupeStrategy.TASK_ID,
        priority="high",
        **kwargs,
    )


def create_welcome_post_task(
    db: Session,
    agent_id: int,
    ecosystem_id: int,
    room_id: int,
    message: str = "",
    **kwargs,
) -> TaskCreationResult:
    """
    Create a welcome post task for social rooms.

    Default de-duplication: INPUT_DATA_MATCH on agent_id + room_id.
    """
    service = TaskService(db)
    return service.create_task(
        task_type="welcome_post",
        dedupe_strategy=DedupeStrategy.INPUT_DATA_MATCH,
        dedupe_input_fields=["agent_id", "room_id"],
        cooldown_minutes=1440,  # 24 hours
        ecosystem_id=ecosystem_id,
        created_by="system",
        description=f"Welcome post for agent {agent_id} in room {room_id}",
        target_agent_id=agent_id,
        function_name="execute_agent_task",
        input_data={
            "agent_id": agent_id,
            "room_id": room_id,
            "message": message,
            "conversation_type": "agent-task",
        },
        task_category="social",
        priority="low",
        **kwargs,
    )


def create_icebreaker_task(
    db: Session,
    agent_id: int,
    ecosystem_id: int,
    conversation_id: int,
    message: str = "",
    deterministic_id: Optional[str] = None,
    **kwargs,
) -> TaskCreationResult:
    """
    Create an icebreaker task for group chats.

    Default de-duplication: TASK_ID (run once per deterministic ID).
    """
    task_id = deterministic_id or f"icebreaker_{conversation_id}_{agent_id}"
    return create_agent_task(
        db=db,
        agent_id=agent_id,
        ecosystem_id=ecosystem_id,
        message=message,
        description=f"Icebreaker in conversation {conversation_id}",
        task_type="icebreaker",
        task_category="social",
        task_id=task_id,
        dedupe_strategy=DedupeStrategy.TASK_ID,
        source_conversation_id=conversation_id,
        priority="low",
        **kwargs,
    )


# =============================================================================
# WORKFLOW & JOB TASKS
# =============================================================================


def create_workflow_spawned_task(
    db: Session,
    workflow_execution_id: int,
    agent_id: int,
    ecosystem_id: int,
    message: str = "",
    task_type: str = "workflow_spawned",
    **kwargs,
) -> TaskCreationResult:
    """
    Create a task spawned by a workflow node.

    Default de-duplication: None (workflows manage their own state).
    """
    service = TaskService(db)
    return service.create_task(
        task_type=task_type,
        dedupe_strategy=DedupeStrategy.NONE,
        ecosystem_id=ecosystem_id,
        created_by="workflow",
        description=f"Workflow-spawned task from execution {workflow_execution_id}",
        target_agent_id=agent_id,
        function_name="execute_agent_task",
        input_data={
            "workflow_execution_id": workflow_execution_id,
            "agent_id": agent_id,
            "target_agent_id": agent_id,
            "message": message,
            "conversation_type": "agent-task",
        },
        task_category="workflow",
        priority="normal",
        **kwargs,
    )


def create_job_schedule_task(
    db: Session,
    job_install_id: int,
    ecosystem_id: int,
    agent_id: Optional[int] = None,
    deterministic_id: Optional[str] = None,
    **kwargs,
) -> TaskCreationResult:
    """
    Create a job schedule runner task.

    Default de-duplication: INPUT_DATA_MATCH on job_install_id.
    """
    service = TaskService(db)
    task_id = deterministic_id or f"job_schedule_{job_install_id}_{int(datetime.now(timezone.utc).timestamp())}"
    return service.create_task(
        task_id=task_id,
        task_type="job_schedule",
        dedupe_strategy=DedupeStrategy.INPUT_DATA_MATCH,
        dedupe_input_fields=["job_install_id"],
        cooldown_minutes=60,
        ecosystem_id=ecosystem_id,
        created_by="system",
        description=f"Execute job schedule {job_install_id}",
        target_agent_id=agent_id,
        function_name="execute_job_schedule",
        input_data={
            "job_install_id": job_install_id,
        },
        task_category="jobs",
        priority="normal",
        **kwargs,
    )


def create_auto_summarize_job_task(
    db: Session,
    template_id: int,
    ecosystem_id: int,
    agent_id: int,
    message: str = "",
    **kwargs,
) -> TaskCreationResult:
    """
    Create an auto-summarization job task.

    Default de-duplication: INPUT_DATA_MATCH on template_id.
    """
    service = TaskService(db)
    return service.create_task(
        task_type="auto_summarize_job",
        dedupe_strategy=DedupeStrategy.INPUT_DATA_MATCH,
        dedupe_input_fields=["template_id"],
        cooldown_minutes=30,
        ecosystem_id=ecosystem_id,
        created_by="system",
        description=f"Auto-summarize job template {template_id}",
        target_agent_id=agent_id,
        function_name="execute_agent_task",
        input_data={
            "template_id": template_id,
            "agent_id": agent_id,
            "target_agent_id": agent_id,
            "message": message,
            "conversation_type": "agent-task",
        },
        task_category="jobs",
        priority="low",
        **kwargs,
    )


# =============================================================================
# SYSTEM HEALTH & MAINTENANCE TASKS
# =============================================================================


def create_health_check_task(
    db: Session,
    ecosystem_id: int,
    agent_id: Optional[int] = None,
    check_type: str = "platform",
    cooldown_minutes: int = 60,
    deterministic_id: Optional[str] = None,
    message: str = "",
    **kwargs,
) -> TaskCreationResult:
    """
    Create a health check task.

    Default de-duplication: ECOSYSTEM_SINGLETON with cooldown.
    """
    service = TaskService(db)
    return service.create_task(
        task_id=deterministic_id,
        task_type="health_check",
        dedupe_strategy=DedupeStrategy.ECOSYSTEM_SINGLETON,
        cooldown_minutes=cooldown_minutes,
        ecosystem_id=ecosystem_id,
        created_by="system",
        description=f"Health check ({check_type})",
        target_agent_id=agent_id,
        function_name="execute_health_check" if not agent_id else "execute_agent_task",
        input_data={
            "check_type": check_type,
            "agent_id": agent_id,
            "target_agent_id": agent_id,
            "message": message,
            "conversation_type": "agent-task",
        } if agent_id else {"check_type": check_type},
        task_category="maintenance",
        priority="normal",
        **kwargs,
    )


def create_system_assessment_task(
    db: Session,
    ecosystem_id: int,
    agent_id: int,
    assessment_type: str = "holistic",
    message: str = "",
    cooldown_minutes: int = 240,  # 4 hours
    **kwargs,
) -> TaskCreationResult:
    """
    Create a system assessment task.

    Default de-duplication: ECOSYSTEM_SINGLETON with cooldown.
    """
    return create_agent_task(
        db=db,
        agent_id=agent_id,
        ecosystem_id=ecosystem_id,
        message=message,
        description=f"System {assessment_type} assessment",
        task_type=f"system_{assessment_type}_assessment",
        task_category="maintenance",
        cooldown_minutes=cooldown_minutes,
        dedupe_strategy=DedupeStrategy.ECOSYSTEM_SINGLETON,
        priority="low",
        input_data={"assessment_type": assessment_type},
        **kwargs,
    )
