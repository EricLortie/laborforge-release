# modules/services/task_scheduling_service.py
"""
Tenant-Configurable Task Scheduling Service.

Manages platform task configurations, ecosystem overrides, and agent-created
scheduled tasks with cascading configuration resolution.

Configuration cascade order:
1. EcosystemTaskConfig override (if exists and enabled)
2. Admin ecosystem default (id=1) fallback
3. PlatformTaskDefinition default

See Phase 7 of the Pre-Launch Code Refactoring Plan for architecture details.
"""

from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, Any, Tuple
import logging

from sqlalchemy.orm import Session
from sqlalchemy import and_, or_
from croniter import croniter

from modules.models import (
    PlatformTaskDefinition,
    EcosystemTaskConfig,
    EcosystemTaskPolicy,
    TaskScheduleAuditLog,
    Ecosystem,
    Agent,
    User,
)
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


@dataclass
class EffectiveSchedule:
    """Resolved schedule configuration after cascade."""
    schedule: str
    queue: str
    priority: int
    enabled: bool
    config: Dict[str, Any]
    source: str  # "ecosystem", "admin", "default"
    task_name: str
    celery_task_path: str


@dataclass
class ValidationResult:
    """Result of schedule validation."""
    valid: bool
    error: Optional[str] = None
    normalized_schedule: Optional[str] = None


class TaskSchedulingService:
    """
    Manages tenant-configurable task scheduling.

    Provides:
    - Cascading configuration resolution (ecosystem -> admin -> default)
    - Schedule validation against task constraints
    - Agent scheduled task lifecycle management
    - Rate limiting for agent task creation
    - Audit logging for configuration changes
    """

    def __init__(self, db: Session, ecosystem_id: Optional[int] = None, user_id: Optional[int] = None):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.user_id = user_id

    # =========================================================================
    # PLATFORM TASK CONFIGURATION
    # =========================================================================

    def get_platform_task(self, task_name: str) -> Optional[PlatformTaskDefinition]:
        """Get platform task definition by name."""
        return self.db.query(PlatformTaskDefinition).filter(
            PlatformTaskDefinition.task_name == task_name
        ).first()

    def list_platform_tasks(
        self,
        category: Optional[str] = None,
        include_disabled: bool = False,
    ) -> List[PlatformTaskDefinition]:
        """List all platform task definitions."""
        query = self.db.query(PlatformTaskDefinition)
        if category:
            query = query.filter(PlatformTaskDefinition.category == category)
        return query.order_by(PlatformTaskDefinition.category, PlatformTaskDefinition.display_name).all()

    def get_effective_schedule(
        self,
        task_name: str,
        ecosystem_id: Optional[int] = None,
    ) -> Optional[EffectiveSchedule]:
        """
        Resolve effective schedule with cascade:
        1. EcosystemTaskConfig override (if exists and enabled)
        2. Admin ecosystem default (id=1) fallback
        3. PlatformTaskDefinition default
        """
        ecosystem_id = ecosystem_id or self.ecosystem_id

        platform_task = self.get_platform_task(task_name)
        if not platform_task:
            return None

        # Check ecosystem-specific config
        eco_config = None
        if ecosystem_id:
            eco_config = self.db.query(EcosystemTaskConfig).filter(
                EcosystemTaskConfig.ecosystem_id == ecosystem_id,
                EcosystemTaskConfig.platform_task_id == platform_task.id,
            ).first()

        # Check admin ecosystem config as fallback
        admin_config = None
        if ecosystem_id != ADMIN_ECOSYSTEM_ID:
            admin_config = self.db.query(EcosystemTaskConfig).filter(
                EcosystemTaskConfig.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                EcosystemTaskConfig.platform_task_id == platform_task.id,
            ).first()

        # Resolve cascade
        if eco_config and eco_config.enabled:
            return EffectiveSchedule(
                schedule=eco_config.schedule_override or platform_task.default_schedule,
                queue=eco_config.queue_override or platform_task.default_queue,
                priority=eco_config.priority_override or platform_task.default_priority,
                enabled=True,
                config={**platform_task.default_config, **(eco_config.config_json or {})},
                source="ecosystem",
                task_name=platform_task.task_name,
                celery_task_path=platform_task.celery_task_path,
            )
        elif eco_config and not eco_config.enabled:
            return EffectiveSchedule(
                schedule=platform_task.default_schedule,
                queue=platform_task.default_queue,
                priority=platform_task.default_priority,
                enabled=False,
                config=platform_task.default_config or {},
                source="ecosystem",
                task_name=platform_task.task_name,
                celery_task_path=platform_task.celery_task_path,
            )
        elif admin_config:
            return EffectiveSchedule(
                schedule=admin_config.schedule_override or platform_task.default_schedule,
                queue=admin_config.queue_override or platform_task.default_queue,
                priority=admin_config.priority_override or platform_task.default_priority,
                enabled=admin_config.enabled,
                config={**platform_task.default_config, **(admin_config.config_json or {})},
                source="admin",
                task_name=platform_task.task_name,
                celery_task_path=platform_task.celery_task_path,
            )
        else:
            return EffectiveSchedule(
                schedule=platform_task.default_schedule,
                queue=platform_task.default_queue,
                priority=platform_task.default_priority,
                enabled=True,
                config=platform_task.default_config or {},
                source="default",
                task_name=platform_task.task_name,
                celery_task_path=platform_task.celery_task_path,
            )

    def validate_schedule_override(
        self,
        platform_task: PlatformTaskDefinition,
        new_schedule: str,
    ) -> ValidationResult:
        """Validate schedule is within min/max bounds."""
        if not new_schedule:
            return ValidationResult(valid=True)

        # Validate cron syntax
        try:
            now = datetime.now(timezone.utc)
            cron = croniter(new_schedule, now)
            next_run = cron.get_next(datetime)
            interval_seconds = (next_run - now).total_seconds()
        except Exception as e:
            return ValidationResult(valid=False, error=f"Invalid cron expression: {e}")

        # Check minimum interval
        if platform_task.min_interval_seconds and interval_seconds < platform_task.min_interval_seconds:
            return ValidationResult(
                valid=False,
                error=f"Schedule interval ({interval_seconds}s) is below minimum ({platform_task.min_interval_seconds}s)"
            )

        # Check maximum interval
        if platform_task.max_interval_seconds and interval_seconds > platform_task.max_interval_seconds:
            return ValidationResult(
                valid=False,
                error=f"Schedule interval ({interval_seconds}s) exceeds maximum ({platform_task.max_interval_seconds}s)"
            )

        return ValidationResult(valid=True, normalized_schedule=new_schedule)

    def update_ecosystem_task_config(
        self,
        task_name: str,
        enabled: Optional[bool] = None,
        schedule_override: Optional[str] = None,
        priority_override: Optional[int] = None,
        config_json: Optional[Dict[str, Any]] = None,
    ) -> Tuple[EcosystemTaskConfig, Optional[str]]:
        """
        Update or create ecosystem task configuration.
        Returns (config, error) tuple.
        """
        if not self.ecosystem_id:
            raise ValueError("ecosystem_id required")

        platform_task = self.get_platform_task(task_name)
        if not platform_task:
            return None, f"Platform task '{task_name}' not found"

        # Validate override permissions
        if enabled is False and not platform_task.is_disableable:
            return None, f"Task '{task_name}' cannot be disabled"

        if enabled is False and platform_task.is_critical:
            return None, f"Critical task '{task_name}' cannot be disabled"

        if schedule_override and not platform_task.is_overridable:
            return None, f"Task '{task_name}' schedule cannot be overridden"

        # Validate schedule
        if schedule_override:
            validation = self.validate_schedule_override(platform_task, schedule_override)
            if not validation.valid:
                return None, validation.error

        # Get or create config
        config = self.db.query(EcosystemTaskConfig).filter(
            EcosystemTaskConfig.ecosystem_id == self.ecosystem_id,
            EcosystemTaskConfig.platform_task_id == platform_task.id,
        ).first()

        old_value = config.to_dict() if config else None

        if not config:
            config = EcosystemTaskConfig(
                ecosystem_id=self.ecosystem_id,
                platform_task_id=platform_task.id,
            )
            self.db.add(config)

        # Apply updates
        if enabled is not None:
            config.enabled = enabled
        if schedule_override is not None:
            config.schedule_override = schedule_override
        if priority_override is not None:
            config.priority_override = priority_override
        if config_json is not None:
            config.config_json = config_json

        config.updated_by_user_id = self.user_id

        self.db.commit()
        self.db.refresh(config)

        # Audit log
        self._log_audit(
            entity_type="ecosystem_config",
            entity_id=config.id,
            action="updated" if old_value else "created",
            old_value=old_value,
            new_value=config.to_dict(),
            change_summary=f"Updated task config for '{task_name}'",
        )

        return config, None

    # =========================================================================
    # ECOSYSTEM TASK POLICY
    # =========================================================================

    def get_ecosystem_policy(self, ecosystem_id: Optional[int] = None) -> Optional[EcosystemTaskPolicy]:
        """Get ecosystem task policy, creating default if not exists."""
        ecosystem_id = ecosystem_id or self.ecosystem_id
        if not ecosystem_id:
            return None

        policy = self.db.query(EcosystemTaskPolicy).filter(
            EcosystemTaskPolicy.ecosystem_id == ecosystem_id
        ).first()

        return policy

    def update_ecosystem_policy(
        self,
        max_concurrent_tasks: Optional[int] = None,
        max_tasks_per_hour: Optional[int] = None,
        agent_can_create_tasks: Optional[bool] = None,
        agent_max_tasks_per_day: Optional[int] = None,
        agent_max_pending_tasks: Optional[int] = None,
        require_approval_for_cross_agent: Optional[bool] = None,
        allowed_windows: Optional[List[Dict]] = None,
        blackout_windows: Optional[List[Dict]] = None,
    ) -> EcosystemTaskPolicy:
        """Update or create ecosystem task policy."""
        if not self.ecosystem_id:
            raise ValueError("ecosystem_id required")

        policy = self.get_ecosystem_policy()
        old_value = policy.to_dict() if policy else None

        if not policy:
            policy = EcosystemTaskPolicy(ecosystem_id=self.ecosystem_id)
            self.db.add(policy)

        # Apply updates
        if max_concurrent_tasks is not None:
            policy.max_concurrent_tasks = max_concurrent_tasks
        if max_tasks_per_hour is not None:
            policy.max_tasks_per_hour = max_tasks_per_hour
        if agent_can_create_tasks is not None:
            policy.agent_can_create_tasks = agent_can_create_tasks
        if agent_max_tasks_per_day is not None:
            policy.agent_max_tasks_per_day = agent_max_tasks_per_day
        if agent_max_pending_tasks is not None:
            policy.agent_max_pending_tasks = agent_max_pending_tasks
        if require_approval_for_cross_agent is not None:
            policy.require_approval_for_cross_agent = require_approval_for_cross_agent
        if allowed_windows is not None:
            policy.allowed_windows = allowed_windows
        if blackout_windows is not None:
            policy.blackout_windows = blackout_windows

        self.db.commit()
        self.db.refresh(policy)

        # Audit log
        self._log_audit(
            entity_type="ecosystem_policy",
            entity_id=policy.id,
            action="updated" if old_value else "created",
            old_value=old_value,
            new_value=policy.to_dict(),
            change_summary="Updated ecosystem task policy",
        )

        return policy

    # AUDIT LOGGING
    # =========================================================================

    def _log_audit(
        self,
        entity_type: str,
        entity_id: int,
        action: str,
        old_value: Optional[Dict] = None,
        new_value: Optional[Dict] = None,
        change_summary: Optional[str] = None,
        actor_agent_id: Optional[int] = None,
    ) -> None:
        """Create audit log entry."""
        log = TaskScheduleAuditLog(
            ecosystem_id=self.ecosystem_id,
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            old_value=old_value,
            new_value=new_value,
            change_summary=change_summary,
            actor_type="agent" if actor_agent_id else ("user" if self.user_id else "system"),
            actor_user_id=self.user_id if not actor_agent_id else None,
            actor_agent_id=actor_agent_id,
        )
        self.db.add(log)
        # Don't commit here - let the calling code handle it


# =============================================================================
# HELPER FUNCTIONS FOR CELERY TASKS
# =============================================================================

def is_task_enabled_for_ecosystem(
    db: Session,
    task_name: str,
    ecosystem_id: int,
) -> bool:
    """
    Check if a platform task is enabled for a specific ecosystem.

    Use this in scheduled tasks to skip processing for ecosystems
    that have disabled the task.

    Example:
        from modules.services.task_scheduling_service import is_task_enabled_for_ecosystem

        @celery_app.task
        def my_scheduled_task():
            db = SessionLocal()
            for eco in db.query(Ecosystem).filter(Ecosystem.is_active == True).all():
                if not is_task_enabled_for_ecosystem(db, "my-task-name", eco.id):
                    continue
                # Process ecosystem...
    """
    platform_task = db.query(PlatformTaskDefinition).filter(
        PlatformTaskDefinition.task_name == task_name
    ).first()

    if not platform_task:
        return True  # Unknown tasks run by default

    if platform_task.is_critical:
        return True  # Critical tasks always run

    override = db.query(EcosystemTaskConfig).filter(
        EcosystemTaskConfig.ecosystem_id == ecosystem_id,
        EcosystemTaskConfig.platform_task_id == platform_task.id,
    ).first()

    if override:
        return override.enabled

    return True  # Default enabled


def get_enabled_ecosystems_for_task(
    db: Session,
    task_name: str,
    base_query=None,
) -> List[Ecosystem]:
    """
    Get all active ecosystems where a task is enabled.

    Use this to get the filtered list of ecosystems a task should run for.

    Example:
        from modules.services.task_scheduling_service import get_enabled_ecosystems_for_task

        @celery_app.task
        def memory_extraction_task():
            db = SessionLocal()
            for eco in get_enabled_ecosystems_for_task(db, "memory-extraction-every-15-minutes"):
                # Process ecosystem...
    """
    platform_task = db.query(PlatformTaskDefinition).filter(
        PlatformTaskDefinition.task_name == task_name
    ).first()

    # Get base ecosystems (active only)
    if base_query is None:
        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()  # noqa: E712
    else:
        ecosystems = base_query.all()

    if not platform_task:
        # Task not registered, return all
        return ecosystems

    if platform_task.is_critical:
        # Critical tasks run everywhere
        return ecosystems

    # Filter out disabled ecosystems
    enabled = []
    for eco in ecosystems:
        override = db.query(EcosystemTaskConfig).filter(
            EcosystemTaskConfig.ecosystem_id == eco.id,
            EcosystemTaskConfig.platform_task_id == platform_task.id,
        ).first()

        if override is None or override.enabled:
            enabled.append(eco)

    return enabled


def get_task_schedule_for_ecosystem(
    db: Session,
    task_name: str,
    ecosystem_id: int,
) -> Optional[str]:
    """
    Get the effective schedule (cron expression) for a task in an ecosystem.

    Returns None if the task is disabled, otherwise returns the override
    schedule or default schedule.

    Example:
        schedule = get_task_schedule_for_ecosystem(db, "daily-report", eco.id)
        if schedule and should_run_now(schedule):
            generate_report(eco.id)
    """
    platform_task = db.query(PlatformTaskDefinition).filter(
        PlatformTaskDefinition.task_name == task_name
    ).first()

    if not platform_task:
        return None

    override = db.query(EcosystemTaskConfig).filter(
        EcosystemTaskConfig.ecosystem_id == ecosystem_id,
        EcosystemTaskConfig.platform_task_id == platform_task.id,
    ).first()

    if override:
        if not override.enabled:
            return None
        return override.schedule_override or platform_task.default_schedule

    return platform_task.default_schedule
