# APScheduler Integration Roadmap

## Executive Summary

This roadmap outlines a comprehensive plan to enhance LaborForge's task scheduler with APScheduler best practices and features. The integration builds on the existing `UnifiedTaskScheduler` architecture while adding production-grade capabilities for reliability, monitoring, and distributed execution.

**Timeline**: 6 phases over 12-16 weeks  
**Complexity**: Medium to High  
**Impact**: High - Improves reliability, observability, and scalability  

## Current Architecture Analysis

### What We Have

**Unified Task Scheduler** (`modules/scheduler/__init__.py`):
- Custom Python scheduler with database persistence
- 18+ different task execution methods
- Task types: system, agent, RAG, analytics, custom
- Basic state management (pending, running, completed, failed)
- Cron-style scheduling via `schedule` field
- Integration with FastAPI startup

**Task Model** (`modules/models.py`):
```python
class Task:
    task_id: str
    task_type: str
    task_category: str
    status: str
    schedule: str  # Cron expression
    priority: str
    execution_count: int
    last_run_at: datetime
    next_run_at: datetime
    last_error: str
    error_count: int
    ...
```

**Integration Points**:
- Startup: `runtime/api.py` - Initialize scheduler on app startup
- API: `modules/api/scheduler.py` - REST endpoints for task management
- Database: PostgreSQL with SQLAlchemy ORM
- Background: Scheduled tasks (memory extraction, consolidation, self-tests)

### What's Missing (APScheduler Best Practices)

Based on Context7 APScheduler documentation:

1. **Job Executors**: No configurable execution backends (thread pool, process pool, async)
2. **Datastore Abstraction**: Tightly coupled to PostgreSQL, no datastore swapping
3. **Event System**: Limited observability (no event broker for distributed systems)
4. **Misfire Handling**: No grace time or coalesce policies for missed jobs
5. **Job Result Persistence**: No structured result storage with expiration
6. **Trigger Flexibility**: Only cron expressions, no combining triggers (OR/AND)
7. **Distributed Coordination**: No event broker for multi-instance deployments
8. **Conflict Resolution**: Basic ID checking, no ConflictPolicy patterns
9. **Job Context**: Limited access to job metadata within tasks
10. **Jitter**: No random delay to spread load

---

## Phase 1: Foundation & Architecture (Weeks 1-3)

### Goals
- Design APScheduler integration without breaking existing functionality
- Create adapter layer for backward compatibility
- Implement datastore abstraction

### Tasks

#### 1.1: Datastore Abstraction Layer

**Create**: `modules/scheduler/datastores/base.py`
```python
from abc import ABC, abstractmethod
from typing import List, Optional
from modules.models import Task

class SchedulerDataStore(ABC):
    """
    Abstract base for scheduler datastores.
    Inspired by APScheduler's DataStore interface.
    """
    
    @abstractmethod
    async def add_task(self, task: Task) -> str:
        """Add a task to the datastore"""
        pass
    
    @abstractmethod
    async def get_task(self, task_id: str) -> Optional[Task]:
        """Get a task by ID"""
        pass
    
    @abstractmethod
    async def update_task(self, task: Task) -> bool:
        """Update a task"""
        pass
    
    @abstractmethod
    async def delete_task(self, task_id: str) -> bool:
        """Delete a task"""
        pass
    
    @abstractmethod
    async def get_due_tasks(self, limit: int = 100) -> List[Task]:
        """Get tasks that are due to run"""
        pass
    
    @abstractmethod
    async def get_tasks_by_status(self, status: str) -> List[Task]:
        """Get tasks by status"""
        pass
    
    @abstractmethod
    async def cleanup_completed_tasks(
        self,
        older_than_days: int = 30
    ) -> int:
        """Cleanup old completed tasks"""
        pass
```

**Create**: `modules/scheduler/datastores/sqlalchemy.py`
```python
from sqlalchemy.orm import Session
from modules.database import SessionLocal
from modules.models import Task
from .base import SchedulerDataStore

class SQLAlchemyDataStore(SchedulerDataStore):
    """
    SQLAlchemy-based datastore for task persistence.
    Current default implementation.
    """
    
    def __init__(self, session_factory=SessionLocal):
        self.session_factory = session_factory
    
    async def add_task(self, task: Task) -> str:
        db = self.session_factory()
        try:
            db.add(task)
            db.commit()
            db.refresh(task)
            return task.task_id
        finally:
            db.close()
    
    # ... implement other methods
```

**Why**: Decouples scheduler logic from storage, enabling future datastore swapping (MongoDB, Redis, etc.)

#### 1.2: Job Executor Abstraction

**Create**: `modules/scheduler/executors/base.py`
```python
from abc import ABC, abstractmethod
from typing import Any, Callable
from modules.models import Task

class JobExecutor(ABC):
    """
    Abstract base for job executors.
    Inspired by APScheduler's JobExecutor interface.
    """
    
    @abstractmethod
    async def execute(
        self,
        func: Callable,
        task: Task,
        *args,
        **kwargs
    ) -> Any:
        """Execute a job"""
        pass
    
    @abstractmethod
    async def start(self):
        """Initialize executor resources"""
        pass
    
    @abstractmethod
    async def shutdown(self):
        """Cleanup executor resources"""
        pass
```

**Create**: `modules/scheduler/executors/async_executor.py`
```python
import asyncio
from anyio import CapacityLimiter
from .base import JobExecutor

class AsyncJobExecutor(JobExecutor):
    """
    Async executor for I/O-bound tasks.
    Uses anyio.CapacityLimiter for concurrency control.
    """
    
    def __init__(self, max_concurrent_jobs: int = 10):
        self.max_concurrent_jobs = max_concurrent_jobs
        self._limiter = None
    
    async def start(self):
        self._limiter = CapacityLimiter(self.max_concurrent_jobs)
    
    async def execute(self, func, task, *args, **kwargs):
        async with self._limiter:
            return await func(*args, **kwargs)
    
    async def shutdown(self):
        # Wait for all jobs to complete
        pass
```

**Create**: `modules/scheduler/executors/thread_executor.py`
```python
from anyio import to_thread
from functools import partial
from .base import JobExecutor

class ThreadPoolJobExecutor(JobExecutor):
    """
    Thread pool executor for CPU-bound or blocking tasks.
    """
    
    def __init__(self, max_workers: int = 5):
        self.max_workers = max_workers
        self._limiter = None
    
    async def execute(self, func, task, *args, **kwargs):
        wrapped = partial(func, *args, **kwargs)
        return await to_thread.run_sync(wrapped, limiter=self._limiter)
```

**Why**: Different tasks have different execution requirements (I/O vs CPU, sync vs async)

#### 1.3: Configuration System

**Create**: `modules/scheduler/config.py`
```python
from dataclasses import dataclass
from datetime import timedelta
from typing import Optional

@dataclass
class SchedulerConfig:
    """
    Scheduler configuration following APScheduler patterns.
    """
    # Execution
    max_concurrent_jobs: int = 10
    default_job_executor: str = "async"  # "async", "thread", "process"
    
    # Misfire handling
    misfire_grace_time: Optional[timedelta] = timedelta(minutes=5)
    coalesce_policy: str = "latest"  # "latest", "all", "earliest"
    
    # Job limits
    max_running_jobs_per_task: int = 1
    
    # Cleanup
    job_result_expiration: timedelta = timedelta(days=7)
    cleanup_interval: timedelta = timedelta(hours=24)
    
    # Performance
    task_poll_interval: int = 1  # seconds
    batch_size: int = 100
    
    # Retry
    default_max_retries: int = 3
    default_retry_delay: timedelta = timedelta(minutes=5)
    
    # Jitter
    enable_jitter: bool = True
    max_jitter: timedelta = timedelta(seconds=5)
    
    @classmethod
    def from_env(cls):
        """Load configuration from environment variables"""
        import os
        return cls(
            max_concurrent_jobs=int(os.getenv('SCHEDULER_MAX_JOBS', 10)),
            misfire_grace_time=timedelta(
                minutes=int(os.getenv('SCHEDULER_MISFIRE_MINUTES', 5))
            ),
            # ... load other settings
        )
```

**Update**: `modules/scheduler/__init__.py`
```python
from .config import SchedulerConfig
from .datastores.sqlalchemy import SQLAlchemyDataStore
from .executors.async_executor import AsyncJobExecutor

class UnifiedTaskScheduler:
    def __init__(
        self,
        config: Optional[SchedulerConfig] = None,
        datastore: Optional[SchedulerDataStore] = None,
        executor: Optional[JobExecutor] = None
    ):
        self.config = config or SchedulerConfig()
        self.datastore = datastore or SQLAlchemyDataStore()
        self.executor = executor or AsyncJobExecutor(
            max_concurrent_jobs=self.config.max_concurrent_jobs
        )
        # ... rest of init
```

**Why**: Centralized configuration makes scheduler behavior tunable without code changes

#### 1.4: Backward Compatibility Adapter

**Create**: `modules/scheduler/compat.py`
```python
"""
Backward compatibility layer for existing code.
Ensures no breaking changes during migration.
"""

class LegacySchedulerAdapter:
    """Adapter that wraps new scheduler with old interface"""
    
    def __init__(self, scheduler):
        self._scheduler = scheduler
    
    def add_task(self, task):
        """Old interface"""
        return self._scheduler.datastore.add_task(task)
    
    def trigger_task(self, task_id):
        """Old interface with new implementation"""
        return self._scheduler.trigger_task(task_id, force_reset=True)
    
    # ... wrap all existing methods
```

**Why**: Allows incremental migration without breaking existing code

### Deliverables

- [ ] Datastore abstraction with SQLAlchemy implementation
- [ ] Job executor abstraction with async and thread implementations
- [ ] Configuration system with env var support
- [ ] Backward compatibility layer
- [ ] Unit tests for new abstractions
- [ ] Documentation for architecture changes

### Testing Strategy

1. **Unit Tests**: Test each abstraction in isolation
2. **Integration Tests**: Verify existing tasks still work
3. **Performance Tests**: Baseline current performance
4. **Compatibility Tests**: Ensure no API breaking changes

---

## Phase 2: Misfire Handling & Job Results (Weeks 4-6)

### Goals
- Implement robust misfire handling
- Add structured job result storage
- Improve error recovery

### Tasks

#### 2.1: Misfire Grace Time

**Update**: `modules/scheduler/__init__.py`
```python
async def _should_run_task(self, task: Task) -> tuple[bool, str]:
    """
    Determine if a task should run considering misfire grace time.
    
    APScheduler Pattern: If a task is late by more than grace time, skip it.
    """
    if not task.next_run_at:
        return True, "scheduled"
    
    now = datetime.utcnow()
    if task.next_run_at > now:
        return False, "not_due_yet"
    
    # Check misfire grace time
    grace_time = self.config.misfire_grace_time
    if grace_time is not None:
        time_late = now - task.next_run_at
        if time_late > grace_time:
            logger.warning(
                f"Task {task.task_id} is {time_late} late, "
                f"exceeds grace time {grace_time}, skipping (misfire)"
            )
            # Update next_run_at for next schedule
            task.next_run_at = self._calculate_next_run(task)
            task.status = "skipped_misfire"
            await self.datastore.update_task(task)
            return False, "misfire_skipped"
    
    return True, "due"
```

**Add**: Misfire tracking to Task model
```python
# In migration
ALTER TABLE tasks ADD COLUMN misfire_count INTEGER DEFAULT 0;
ALTER TABLE tasks ADD COLUMN last_misfire_at TIMESTAMP;
```

**Why**: Prevents runaway task execution and cascading delays

#### 2.2: Coalesce Policy

**Create**: `modules/scheduler/policies.py`
```python
from enum import Enum

class CoalescePolicy(Enum):
    """
    How to handle multiple missed executions.
    APScheduler pattern.
    """
    LATEST = "latest"  # Run only the most recent missed
    ALL = "all"  # Run all missed executions
    EARLIEST = "earliest"  # Run only the oldest missed
    NONE = "none"  # Don't coalesce, run all individually

async def coalesce_missed_executions(
    task: Task,
    missed_times: List[datetime],
    policy: CoalescePolicy
) -> List[datetime]:
    """
    Apply coalesce policy to missed execution times.
    """
    if policy == CoalescePolicy.LATEST:
        return [max(missed_times)]
    elif policy == CoalescePolicy.EARLIEST:
        return [min(missed_times)]
    elif policy == CoalescePolicy.ALL:
        return missed_times
    else:  # NONE
        return missed_times
```

**Update**: Task model
```python
# Add to Task
coalesce_policy: str = Column(String, default="latest")
```

**Why**: Handles scheduler downtime gracefully - catch up intelligently on restart

#### 2.3: Job Result Storage

**Create**: `modules/models.py` - Add JobResult model
```python
class JobResult(Base):
    """
    Structured storage for job execution results.
    Inspired by APScheduler's job result pattern.
    """
    __tablename__ = "job_results"
    
    id = Column(Integer, primary_key=True)
    job_id = Column(String, unique=True, nullable=False, index=True)
    task_id = Column(String, ForeignKey("tasks.task_id"), nullable=False)
    
    # Execution info
    started_at = Column(TIMESTAMP(timezone=True), nullable=False)
    finished_at = Column(TIMESTAMP(timezone=True), nullable=False)
    duration_ms = Column(Integer, nullable=False)
    
    # Result
    outcome = Column(String, nullable=False)  # "success", "error", "cancelled"
    return_value = Column(JSON, nullable=True)
    exception = Column(Text, nullable=True)
    exception_traceback = Column(Text, nullable=True)
    
    # Metadata
    executor_type = Column(String, nullable=False)
    worker_id = Column(String, nullable=True)  # For distributed workers
    metadata = Column(JSON, default={}, nullable=True)
    
    # Expiration
    expires_at = Column(TIMESTAMP(timezone=True), nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
```

**Create**: Migration
```bash
alembic revision -m "add_job_results_table"
```

**Update**: Scheduler to save results
```python
async def _execute_task_with_result(self, task: Task):
    """Execute task and save structured result"""
    job_id = str(uuid.uuid4())
    started_at = datetime.utcnow()
    
    try:
        result = await self._execute_task(task)
        finished_at = datetime.utcnow()
        
        # Save result
        job_result = JobResult(
            job_id=job_id,
            task_id=task.task_id,
            started_at=started_at,
            finished_at=finished_at,
            duration_ms=(finished_at - started_at).total_seconds() * 1000,
            outcome="success",
            return_value=result,
            executor_type=self.executor.__class__.__name__,
            expires_at=finished_at + self.config.job_result_expiration
        )
        await self._save_job_result(job_result)
        
    except Exception as e:
        finished_at = datetime.utcnow()
        job_result = JobResult(
            job_id=job_id,
            task_id=task.task_id,
            started_at=started_at,
            finished_at=finished_at,
            duration_ms=(finished_at - started_at).total_seconds() * 1000,
            outcome="error",
            exception=str(e),
            exception_traceback=traceback.format_exc(),
            executor_type=self.executor.__class__.__name__,
            expires_at=finished_at + self.config.job_result_expiration
        )
        await self._save_job_result(job_result)
        raise
```

**Add**: API endpoint to retrieve results
```python
# In modules/api/scheduler.py

@router.get("/tasks/{task_id}/results")
async def get_task_results(
    task_id: str,
    limit: int = 10,
    access: bool = Depends(scheduler_access)
):
    """Get execution results for a task"""
    db = SessionLocal()
    try:
        results = db.query(JobResult)\
            .filter(JobResult.task_id == task_id)\
            .order_by(JobResult.finished_at.desc())\
            .limit(limit)\
            .all()
        
        return [
            {
                "job_id": r.job_id,
                "started_at": r.started_at.isoformat(),
                "finished_at": r.finished_at.isoformat(),
                "duration_ms": r.duration_ms,
                "outcome": r.outcome,
                "return_value": r.return_value,
                "exception": r.exception
            }
            for r in results
        ]
    finally:
        db.close()
```

**Why**: Enables debugging, auditing, and monitoring of job execution

#### 2.4: Automatic Cleanup

**Update**: Scheduler with cleanup task
```python
async def _cleanup_expired_results(self):
    """
    Cleanup expired job results.
    APScheduler pattern: Regular cleanup of old data.
    """
    db = SessionLocal()
    try:
        now = datetime.utcnow()
        deleted = db.query(JobResult)\
            .filter(JobResult.expires_at < now)\
            .delete()
        
        db.commit()
        logger.info(f"Cleaned up {deleted} expired job results")
        return deleted
    finally:
        db.close()

async def start(self):
    """Start scheduler with cleanup task"""
    # ... existing startup
    
    # Register cleanup task
    cleanup_task = Task(
        task_id="system_job_result_cleanup",
        task_type="system",
        task_category="maintenance",
        description="Cleanup expired job results",
        schedule=f"0 */{self.config.cleanup_interval.hours} * * *",
        priority="low",
        status="scheduled"
    )
    await self.datastore.add_task(cleanup_task)
```

**Why**: Prevents database bloat from old execution results

### Deliverables

- [ ] Misfire grace time implementation
- [ ] Coalesce policy support
- [ ] JobResult model and migration
- [ ] Result storage in task execution
- [ ] API endpoint for result retrieval
- [ ] Automatic cleanup task
- [ ] Tests for misfire and coalesce logic
- [ ] Documentation for new features

---

## Phase 3: Advanced Triggers & Scheduling (Weeks 7-9)

### Goals
- Add flexible trigger composition (OR/AND)
- Implement jitter for load spreading
- Support one-time date triggers

### Tasks

#### 3.1: Trigger Abstraction

**Create**: `modules/scheduler/triggers/base.py`
```python
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Optional

class Trigger(ABC):
    """
    Abstract base for schedule triggers.
    APScheduler pattern.
    """
    
    @abstractmethod
    def next_fire_time(
        self,
        previous_fire_time: Optional[datetime],
        now: datetime
    ) -> Optional[datetime]:
        """Calculate next fire time"""
        pass
    
    @abstractmethod
    def __getstate__(self):
        """Serialize trigger state"""
        pass
    
    @abstractmethod
    def __setstate__(self, state):
        """Deserialize trigger state"""
        pass
```

**Create**: `modules/scheduler/triggers/cron.py`
```python
from croniter import croniter
from .base import Trigger

class CronTrigger(Trigger):
    """Cron-style scheduling (current implementation)"""
    
    def __init__(self, cron_expression: str):
        self.cron_expression = cron_expression
        self._validate()
    
    def next_fire_time(self, previous_fire_time, now):
        cron = croniter(self.cron_expression, now)
        return cron.get_next(datetime)
```

**Create**: `modules/scheduler/triggers/date.py`
```python
from .base import Trigger

class DateTrigger(Trigger):
    """One-time execution at specific date/time"""
    
    def __init__(self, run_time: datetime):
        self.run_time = run_time
        self._has_fired = False
    
    def next_fire_time(self, previous_fire_time, now):
        if self._has_fired or now > self.run_time:
            return None  # Don't fire again
        return self.run_time
```

**Create**: `modules/scheduler/triggers/interval.py`
```python
from datetime import timedelta
from .base import Trigger

class IntervalTrigger(Trigger):
    """Fixed interval scheduling"""
    
    def __init__(self, interval: timedelta, start_time: datetime = None):
        self.interval = interval
        self.start_time = start_time
    
    def next_fire_time(self, previous_fire_time, now):
        if previous_fire_time is None:
            return self.start_time or now
        return previous_fire_time + self.interval
```

**Why**: Enables flexible scheduling beyond cron expressions

#### 3.2: Combining Triggers

**Create**: `modules/scheduler/triggers/combining.py`
```python
from typing import List
from .base import Trigger

class OrTrigger(Trigger):
    """Fire if ANY of the triggers fire"""
    
    def __init__(self, triggers: List[Trigger]):
        self.triggers = triggers
    
    def next_fire_time(self, previous_fire_time, now):
        next_times = [
            t.next_fire_time(previous_fire_time, now)
            for t in self.triggers
        ]
        next_times = [t for t in next_times if t is not None]
        return min(next_times) if next_times else None


class AndTrigger(Trigger):
    """Fire only if ALL triggers agree on the time"""
    
    def __init__(self, triggers: List[Trigger]):
        self.triggers = triggers
    
    def next_fire_time(self, previous_fire_time, now):
        # Get next time from first trigger
        base_time = self.triggers[0].next_fire_time(previous_fire_time, now)
        if base_time is None:
            return None
        
        # Check if all other triggers agree
        for trigger in self.triggers[1:]:
            trigger_time = trigger.next_fire_time(previous_fire_time, now)
            if trigger_time != base_time:
                # Advance to next possible match
                return self.next_fire_time(base_time, base_time)
        
        return base_time
```

**Example usage**:
```python
# Run at 9 AM on weekdays OR every 4 hours on weekends
trigger = OrTrigger([
    CronTrigger("0 9 * * 1-5"),  # Weekdays 9 AM
    AndTrigger([
        CronTrigger("0 */4 * * 0,6"),  # Every 4 hours
        CronTrigger("* * * * 0,6")  # On weekends
    ])
])
```

**Why**: Enables complex scheduling scenarios without code changes

#### 3.3: Jitter Implementation

**Create**: `modules/scheduler/jitter.py`
```python
import random
from datetime import datetime, timedelta

def apply_jitter(
    fire_time: datetime,
    max_jitter: timedelta
) -> datetime:
    """
    Add random jitter to fire time.
    APScheduler pattern: Spread load when many jobs scheduled together.
    """
    if max_jitter <= timedelta(0):
        return fire_time
    
    jitter_seconds = random.uniform(0, max_jitter.total_seconds())
    return fire_time + timedelta(seconds=jitter_seconds)
```

**Update**: Task execution to use jitter
```python
async def _calculate_next_run_with_jitter(self, task: Task) -> datetime:
    """Calculate next run time with jitter applied"""
    base_time = self._calculate_next_run(task)
    
    if self.config.enable_jitter:
        # Apply jitter based on task priority
        if task.priority == "low":
            max_jitter = self.config.max_jitter
        elif task.priority == "normal":
            max_jitter = self.config.max_jitter / 2
        else:  # high, critical
            max_jitter = timedelta(0)  # No jitter for critical tasks
        
        return apply_jitter(base_time, max_jitter)
    
    return base_time
```

**Why**: Prevents thundering herd problem when many tasks scheduled at same time

#### 3.4: Task Model Updates

**Update**: Task model to support new triggers
```python
# Migration
ALTER TABLE tasks ADD COLUMN trigger_type VARCHAR(50) DEFAULT 'cron';
ALTER TABLE tasks ADD COLUMN trigger_config JSON;

# Model
class Task(Base):
    # ... existing fields
    trigger_type = Column(String(50), default="cron")
    trigger_config = Column(JSON, nullable=True)
```

**Create**: Trigger serialization
```python
def serialize_trigger(trigger: Trigger) -> dict:
    """Serialize trigger to JSON"""
    return {
        "type": trigger.__class__.__name__,
        "state": trigger.__getstate__()
    }

def deserialize_trigger(data: dict) -> Trigger:
    """Deserialize trigger from JSON"""
    trigger_class = TRIGGER_REGISTRY[data["type"]]
    trigger = trigger_class.__new__(trigger_class)
    trigger.__setstate__(data["state"])
    return trigger
```

**Why**: Enables storage and retrieval of complex trigger configurations

### Deliverables

- [ ] Trigger abstraction with Cron, Date, Interval implementations
- [ ] OrTrigger and AndTrigger for composition
- [ ] Jitter implementation
- [ ] Task model migration for trigger storage
- [ ] Trigger serialization/deserialization
- [ ] API endpoints for trigger configuration
- [ ] Examples and documentation
- [ ] Tests for all trigger types

---

## Phase 4: Observability & Monitoring (Weeks 10-12)

### Goals
- Implement comprehensive event system
- Add Prometheus metrics
- Create monitoring dashboard

### Tasks

#### 4.1: Event System

**Create**: `modules/scheduler/events.py`
```python
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional
from enum import Enum

class EventType(Enum):
    """APScheduler-style event types"""
    SCHEDULER_STARTED = "scheduler.started"
    SCHEDULER_STOPPED = "scheduler.stopped"
    TASK_ADDED = "task.added"
    TASK_UPDATED = "task.updated"
    TASK_REMOVED = "task.removed"
    JOB_SUBMITTED = "job.submitted"
    JOB_STARTED = "job.started"
    JOB_SUCCESS = "job.success"
    JOB_ERROR = "job.error"
    JOB_MISSED = "job.missed"
    JOB_MAX_INSTANCES_REACHED = "job.max_instances"

@dataclass
class SchedulerEvent:
    """Base event class"""
    event_type: EventType
    timestamp: datetime
    scheduler_id: str
    metadata: dict

@dataclass
class JobEvent(SchedulerEvent):
    """Job-specific event"""
    task_id: str
    job_id: str
    task_type: str
    
@dataclass
class JobSuccessEvent(JobEvent):
    """Job completed successfully"""
    return_value: Any
    duration_ms: int

@dataclass
class JobErrorEvent(JobEvent):
    """Job failed with error"""
    exception: str
    traceback: str
```

**Create**: Event bus
```python
from typing import Callable, List
import asyncio

class EventBus:
    """
    Simple in-process event bus.
    Can be extended with Redis/RabbitMQ for distributed systems.
    """
    
    def __init__(self):
        self._subscribers: dict[EventType, List[Callable]] = {}
    
    def subscribe(self, event_type: EventType, callback: Callable):
        """Subscribe to an event type"""
        if event_type not in self._subscribers:
            self._subscribers[event_type] = []
        self._subscribers[event_type].append(callback)
    
    async def publish(self, event: SchedulerEvent):
        """Publish an event to all subscribers"""
        callbacks = self._subscribers.get(event.event_type, [])
        await asyncio.gather(*[cb(event) for cb in callbacks])
```

**Update**: Scheduler to emit events
```python
class UnifiedTaskScheduler:
    def __init__(self, ...):
        # ... existing init
        self.event_bus = EventBus()
        self.scheduler_id = str(uuid.uuid4())
    
    async def start(self):
        # ... existing start logic
        await self.event_bus.publish(SchedulerEvent(
            event_type=EventType.SCHEDULER_STARTED,
            timestamp=datetime.utcnow(),
            scheduler_id=self.scheduler_id,
            metadata={"version": "0.9.9"}
        ))
    
    async def _execute_task(self, task: Task):
        job_id = str(uuid.uuid4())
        
        # Emit job submitted
        await self.event_bus.publish(JobEvent(
            event_type=EventType.JOB_SUBMITTED,
            timestamp=datetime.utcnow(),
            scheduler_id=self.scheduler_id,
            task_id=task.task_id,
            job_id=job_id,
            task_type=task.task_type,
            metadata={}
        ))
        
        try:
            # Emit job started
            await self.event_bus.publish(JobEvent(
                event_type=EventType.JOB_STARTED,
                ...
            ))
            
            result = await self._do_execute(task)
            
            # Emit success
            await self.event_bus.publish(JobSuccessEvent(
                ...
                return_value=result,
                duration_ms=...
            ))
            
        except Exception as e:
            # Emit error
            await self.event_bus.publish(JobErrorEvent(
                ...
                exception=str(e),
                traceback=traceback.format_exc()
            ))
```

**Why**: Enables observability, debugging, and integration with monitoring systems

#### 4.2: Prometheus Metrics

**Create**: `modules/scheduler/metrics.py`
```python
from prometheus_client import Counter, Histogram, Gauge, Info

# Scheduler info
scheduler_info = Info(
    'scheduler',
    'Scheduler information'
)

# Task metrics
tasks_added_total = Counter(
    'scheduler_tasks_added_total',
    'Total number of tasks added',
    ['task_type', 'task_category']
)

tasks_removed_total = Counter(
    'scheduler_tasks_removed_total',
    'Total number of tasks removed',
    ['task_type']
)

# Job metrics
jobs_submitted_total = Counter(
    'scheduler_jobs_submitted_total',
    'Total number of jobs submitted',
    ['task_type', 'task_category']
)

jobs_started_total = Counter(
    'scheduler_jobs_started_total',
    'Total number of jobs started',
    ['task_type']
)

jobs_completed_total = Counter(
    'scheduler_jobs_completed_total',
    'Total number of jobs completed',
    ['task_type', 'outcome']  # outcome: success, error
)

job_duration_seconds = Histogram(
    'scheduler_job_duration_seconds',
    'Job execution duration',
    ['task_type'],
    buckets=[0.1, 0.5, 1.0, 5.0, 10.0, 30.0, 60.0, 300.0, 600.0]
)

jobs_missed_total = Counter(
    'scheduler_jobs_missed_total',
    'Total number of jobs missed (misfire)',
    ['task_type']
)

# State metrics
tasks_by_status = Gauge(
    'scheduler_tasks_by_status',
    'Number of tasks by status',
    ['status']
)

running_jobs = Gauge(
    'scheduler_running_jobs',
    'Number of currently running jobs',
    ['task_type']
)

# Error metrics
job_errors_total = Counter(
    'scheduler_job_errors_total',
    'Total number of job errors',
    ['task_type', 'error_type']
)
```

**Update**: Event subscribers to update metrics
```python
def setup_metrics_subscribers(scheduler: UnifiedTaskScheduler):
    """Subscribe to events and update Prometheus metrics"""
    
    async def on_job_submitted(event: JobEvent):
        jobs_submitted_total.labels(
            task_type=event.task_type,
            task_category=event.metadata.get('task_category', 'unknown')
        ).inc()
    
    async def on_job_started(event: JobEvent):
        jobs_started_total.labels(task_type=event.task_type).inc()
        running_jobs.labels(task_type=event.task_type).inc()
    
    async def on_job_success(event: JobSuccessEvent):
        jobs_completed_total.labels(
            task_type=event.task_type,
            outcome='success'
        ).inc()
        
        job_duration_seconds.labels(
            task_type=event.task_type
        ).observe(event.duration_ms / 1000.0)
        
        running_jobs.labels(task_type=event.task_type).dec()
    
    async def on_job_error(event: JobErrorEvent):
        jobs_completed_total.labels(
            task_type=event.task_type,
            outcome='error'
        ).inc()
        
        job_errors_total.labels(
            task_type=event.task_type,
            error_type=type(event.exception).__name__
        ).inc()
        
        running_jobs.labels(task_type=event.task_type).dec()
    
    # Subscribe
    scheduler.event_bus.subscribe(EventType.JOB_SUBMITTED, on_job_submitted)
    scheduler.event_bus.subscribe(EventType.JOB_STARTED, on_job_started)
    scheduler.event_bus.subscribe(EventType.JOB_SUCCESS, on_job_success)
    scheduler.event_bus.subscribe(EventType.JOB_ERROR, on_job_error)
```

**Add**: Metrics endpoint
```python
# In runtime/api.py
from prometheus_client import make_asgi_app

# Mount metrics endpoint
metrics_app = make_asgi_app()
app.mount("/metrics", metrics_app)
```

**Why**: Enables monitoring with Prometheus/Grafana for production observability

#### 4.3: Monitoring Dashboard

**Create**: `config/grafana/scheduler_dashboard.json`
```json
{
  "dashboard": {
    "title": "LaborForge Task Scheduler",
    "panels": [
      {
        "title": "Job Execution Rate",
        "targets": [{
          "expr": "rate(scheduler_jobs_started_total[5m])"
        }]
      },
      {
        "title": "Job Success Rate",
        "targets": [{
          "expr": "rate(scheduler_jobs_completed_total{outcome='success'}[5m]) / rate(scheduler_jobs_started_total[5m])"
        }]
      },
      {
        "title": "Job Duration (p95)",
        "targets": [{
          "expr": "histogram_quantile(0.95, rate(scheduler_job_duration_seconds_bucket[5m]))"
        }]
      },
      {
        "title": "Running Jobs",
        "targets": [{
          "expr": "scheduler_running_jobs"
        }]
      },
      {
        "title": "Misfired Jobs",
        "targets": [{
          "expr": "rate(scheduler_jobs_missed_total[5m])"
        }]
      }
    ]
  }
}
```

**Create**: `docs/monitoring/SCHEDULER_METRICS.md`
```markdown
# Scheduler Monitoring Guide

## Key Metrics

### Throughput
- `scheduler_jobs_started_total` - Jobs started per second
- `scheduler_jobs_completed_total` - Jobs completed per second

### Latency
- `scheduler_job_duration_seconds` - Job execution time (p50, p95, p99)

### Errors
- `scheduler_job_errors_total` - Error rate by type
- `scheduler_jobs_missed_total` - Misfire rate

### Capacity
- `scheduler_running_jobs` - Current load
- `scheduler_tasks_by_status` - Task queue depth

## Alerts

### High Error Rate
Alert when error rate > 5% for 5 minutes

### High Misfire Rate
Alert when misfire rate > 1% for 10 minutes

### Queue Depth
Alert when pending tasks > 1000 for 15 minutes
```

**Why**: Provides visibility into scheduler health and performance in production

### Deliverables

- [ ] Event system with EventBus
- [ ] Event emission throughout scheduler
- [ ] Prometheus metrics definitions
- [ ] Metrics subscribers
- [ ] /metrics endpoint
- [ ] Grafana dashboard JSON
- [ ] Monitoring documentation
- [ ] Alerting guidelines

---

## Phase 5: Distributed Execution (Weeks 13-15)

### Goals
- Enable multi-instance deployment
- Add Redis event broker
- Implement leader election

### Tasks

#### 5.1: Event Broker Abstraction

**Create**: `modules/scheduler/brokers/base.py`
```python
from abc import ABC, abstractmethod
from modules.scheduler.events import SchedulerEvent

class EventBroker(ABC):
    """
    Abstract event broker for distributed coordination.
    APScheduler pattern.
    """
    
    @abstractmethod
    async def publish(self, event: SchedulerEvent):
        """Publish event to all scheduler instances"""
        pass
    
    @abstractmethod
    async def subscribe(self, callback: Callable):
        """Subscribe to events from other instances"""
        pass
    
    @abstractmethod
    async def start(self):
        """Initialize broker connection"""
        pass
    
    @abstractmethod
    async def stop(self):
        """Cleanup broker connection"""
        pass
```

**Create**: `modules/scheduler/brokers/local.py`
```python
class LocalEventBroker(EventBroker):
    """
    In-process event broker (current behavior).
    For single-instance deployments.
    """
    
    def __init__(self, event_bus: EventBus):
        self._event_bus = event_bus
    
    async def publish(self, event):
        await self._event_bus.publish(event)
    
    # ... simple pass-through implementation
```

**Create**: `modules/scheduler/brokers/redis.py`
```python
import redis.asyncio as redis
import json
from modules.scheduler.events import deserialize_event

class RedisEventBroker(EventBroker):
    """
    Redis-based event broker for distributed deployments.
    APScheduler pattern.
    """
    
    def __init__(self, redis_url: str, channel: str = "laborforge:scheduler"):
        self.redis_url = redis_url
        self.channel = channel
        self._redis = None
        self._pubsub = None
    
    async def start(self):
        self._redis = redis.from_url(self.redis_url)
        self._pubsub = self._redis.pubsub()
        await self._pubsub.subscribe(self.channel)
        
        # Start listener task
        asyncio.create_task(self._listen())
    
    async def publish(self, event: SchedulerEvent):
        """Publish event to Redis channel"""
        data = json.dumps(serialize_event(event))
        await self._redis.publish(self.channel, data)
    
    async def _listen(self):
        """Listen for events from Redis"""
        async for message in self._pubsub.listen():
            if message['type'] == 'message':
                event = deserialize_event(json.loads(message['data']))
                await self._handle_remote_event(event)
    
    async def _handle_remote_event(self, event: SchedulerEvent):
        """Handle event from another scheduler instance"""
        # Trigger local event subscribers
        await self._event_bus.publish(event)
```

**Why**: Enables multiple scheduler instances to coordinate via Redis pub/sub

#### 5.2: Scheduler Roles

**Create**: `modules/scheduler/roles.py`
```python
from enum import Enum

class SchedulerRole(Enum):
    """
    Scheduler instance role.
    APScheduler pattern for distributed systems.
    """
    BOTH = "both"  # Schedule AND execute (default, single-instance)
    SCHEDULER = "scheduler"  # Only schedule, don't execute
    WORKER = "worker"  # Only execute, don't schedule

class SchedulerConfig:
    # ... existing config
    
    # Distributed
    role: SchedulerRole = SchedulerRole.BOTH
    redis_url: Optional[str] = None
    worker_id: Optional[str] = None
```

**Update**: Scheduler initialization
```python
class UnifiedTaskScheduler:
    def __init__(self, config: SchedulerConfig):
        self.config = config
        self.role = config.role
        self.worker_id = config.worker_id or f"worker-{uuid.uuid4()}"
        
        # Choose event broker
        if config.redis_url:
            self.event_broker = RedisEventBroker(config.redis_url)
        else:
            self.event_broker = LocalEventBroker(self.event_bus)
    
    async def start(self):
        await self.event_broker.start()
        
        if self.role in [SchedulerRole.BOTH, SchedulerRole.SCHEDULER]:
            # Start scheduling loop
            asyncio.create_task(self._scheduling_loop())
        
        if self.role in [SchedulerRole.BOTH, SchedulerRole.WORKER]:
            # Start execution loop
            asyncio.create_task(self._execution_loop())
```

**Why**: Allows separation of scheduling and execution for horizontal scaling

#### 5.3: Distributed Task Assignment

**Update**: Task execution with worker assignment
```python
async def _claim_task(self, task: Task) -> bool:
    """
    Attempt to claim a task for execution (distributed coordination).
    Uses database row-level locking.
    """
    db = SessionLocal()
    try:
        # Use SELECT FOR UPDATE to lock row
        task_row = db.query(Task)\
            .filter(Task.task_id == task.task_id)\
            .filter(Task.status == "pending")\
            .with_for_update(skip_locked=True)\
            .first()
        
        if not task_row:
            return False  # Another worker claimed it
        
        # Claim task
        task_row.status = "running"
        task_row.worker_id = self.worker_id
        task_row.started_at = datetime.utcnow()
        db.commit()
        
        return True
    finally:
        db.close()

async def _execution_loop(self):
    """
    Worker execution loop.
    Only executes tasks, doesn't schedule them.
    """
    while self._running:
        # Get pending tasks
        tasks = await self.datastore.get_tasks_by_status("pending")
        
        for task in tasks:
            # Try to claim task
            if await self._claim_task(task):
                # We got it! Execute
                asyncio.create_task(self._execute_task(task))
        
        await asyncio.sleep(self.config.task_poll_interval)
```

**Why**: Prevents duplicate execution in multi-worker deployments

#### 5.4: Leader Election (Optional)

**Create**: `modules/scheduler/leader.py`
```python
import redis.asyncio as redis
import asyncio

class RedisLeaderElection:
    """
    Simple leader election using Redis.
    Only leader schedules tasks, all workers can execute.
    """
    
    def __init__(self, redis_url: str, ttl: int = 30):
        self.redis_url = redis_url
        self.ttl = ttl
        self.key = "laborforge:scheduler:leader"
        self._redis = None
        self._is_leader = False
    
    async def start(self):
        self._redis = redis.from_url(self.redis_url)
        asyncio.create_task(self._maintain_leadership())
    
    async def _maintain_leadership(self):
        """Continuously try to become/maintain leader"""
        while True:
            try:
                # Try to set leader key with TTL
                result = await self._redis.set(
                    self.key,
                    self.worker_id,
                    nx=True,  # Only set if not exists
                    ex=self.ttl
                )
                
                if result:
                    self._is_leader = True
                    logger.info(f"Worker {self.worker_id} became leader")
                else:
                    # Check if we're still leader (renew)
                    current_leader = await self._redis.get(self.key)
                    if current_leader == self.worker_id:
                        await self._redis.expire(self.key, self.ttl)
                        self._is_leader = True
                    else:
                        self._is_leader = False
                
            except Exception as e:
                logger.error(f"Leader election error: {e}")
                self._is_leader = False
            
            await asyncio.sleep(self.ttl / 2)
    
    def is_leader(self) -> bool:
        return self._is_leader
```

**Update**: Scheduler to use leader election
```python
class UnifiedTaskScheduler:
    def __init__(self, config):
        # ... existing
        
        if config.redis_url and config.role == SchedulerRole.BOTH:
            self.leader_election = RedisLeaderElection(config.redis_url)
        else:
            self.leader_election = None
    
    async def _scheduling_loop(self):
        """Only run if we're the leader"""
        while self._running:
            if self.leader_election:
                if not self.leader_election.is_leader():
                    await asyncio.sleep(5)
                    continue
            
            # Schedule tasks
            await self._schedule_due_tasks()
            await asyncio.sleep(self.config.task_poll_interval)
```

**Why**: Ensures only one instance schedules tasks, preventing duplicate scheduling

### Deliverables

- [ ] Event broker abstraction
- [ ] Redis event broker implementation
- [ ] Scheduler role support (scheduler/worker/both)
- [ ] Distributed task claiming with row-level locking
- [ ] Leader election (optional)
- [ ] Configuration for distributed deployment
- [ ] Documentation for distributed setup
- [ ] Tests for distributed coordination

---

## Phase 6: Production Hardening (Week 16+)

### Goals
- Add comprehensive error recovery
- Implement graceful shutdown
- Create migration tools

### Tasks

#### 6.1: Graceful Shutdown

**Update**: Scheduler with proper shutdown
```python
class UnifiedTaskScheduler:
    async def shutdown(self, timeout: int = 30):
        """
        Graceful shutdown.
        APScheduler pattern: Wait for running jobs to complete.
        """
        logger.info("Scheduler shutdown initiated...")
        self._running = False
        
        # Stop accepting new jobs
        logger.info("Stopping job submission...")
        
        # Wait for running jobs (with timeout)
        start = datetime.utcnow()
        while self._active_jobs and (datetime.utcnow() - start).seconds < timeout:
            logger.info(f"Waiting for {len(self._active_jobs)} jobs to complete...")
            await asyncio.sleep(1)
        
        if self._active_jobs:
            logger.warning(
                f"Shutdown timeout reached, "
                f"{len(self._active_jobs)} jobs still running"
            )
        
        # Shutdown components
        await self.executor.shutdown()
        await self.event_broker.stop()
        
        logger.info("Scheduler shutdown complete")
```

**Update**: FastAPI integration
```python
# In runtime/api.py

@app.on_event("shutdown")
async def on_shutdown():
    """Graceful shutdown"""
    scheduler = get_unified_task_scheduler()
    await scheduler.shutdown(timeout=30)
```

**Why**: Prevents job interruption during deployments

#### 6.2: Error Recovery

**Create**: `modules/scheduler/recovery.py`
```python
async def recover_orphaned_jobs(scheduler: UnifiedTaskScheduler):
    """
    Recover jobs that were running when scheduler crashed.
    APScheduler pattern: Cleanup stale state on startup.
    """
    db = SessionLocal()
    try:
        # Find tasks stuck in "running" state
        orphaned = db.query(Task)\
            .filter(Task.status == "running")\
            .filter(
                Task.started_at < datetime.utcnow() - timedelta(hours=1)
            )\
            .all()
        
        for task in orphaned:
            logger.warning(
                f"Recovering orphaned task {task.task_id}, "
                f"was running for {datetime.utcnow() - task.started_at}"
            )
            
            # Reset to pending for retry
            task.status = "pending"
            task.worker_id = None
            task.error_count += 1
            task.last_error = "Orphaned job recovered on scheduler startup"
        
        db.commit()
        logger.info(f"Recovered {len(orphaned)} orphaned jobs")
        
    finally:
        db.close()
```

**Update**: Startup to run recovery
```python
async def start(self):
    # Recover orphaned jobs
    await recover_orphaned_jobs(self)
    
    # ... rest of startup
```

**Why**: Handles ungraceful shutdowns and crashes

#### 6.3: Migration Tools

**Create**: `scripts/migrate_to_apscheduler.py`
```python
"""
Migration script to upgrade existing tasks to new APScheduler-enhanced system.
"""

async def migrate_tasks():
    """Migrate existing tasks to new format"""
    db = SessionLocal()
    try:
        tasks = db.query(Task).all()
        
        for task in tasks:
            # Add new fields
            if not task.trigger_type:
                task.trigger_type = "cron"
            
            if not task.trigger_config and task.schedule:
                task.trigger_config = {
                    "cron_expression": task.schedule
                }
            
            if not task.coalesce_policy:
                task.coalesce_policy = "latest"
            
            # Set execution count if not set
            if task.execution_count is None:
                task.execution_count = 0
        
        db.commit()
        print(f"Migrated {len(tasks)} tasks")
        
    finally:
        db.close()

if __name__ == "__main__":
    asyncio.run(migrate_tasks())
```

**Why**: Enables smooth upgrade from current system

#### 6.4: Documentation

**Create**: `docs/deployment/SCHEDULER_DEPLOYMENT.md`
```markdown
# Scheduler Deployment Guide

## Single-Instance Deployment (Default)

```yaml
# docker-compose.yml
environment:
  SCHEDULER_ROLE: both
  SCHEDULER_MAX_JOBS: 10
```

## Multi-Instance Deployment

### Scheduler + Worker Pattern

**Scheduler Node** (1 instance):
```yaml
environment:
  SCHEDULER_ROLE: scheduler
  REDIS_URL: redis://redis:6379
```

**Worker Nodes** (N instances):
```yaml
environment:
  SCHEDULER_ROLE: worker
  REDIS_URL: redis://redis:6379
  SCHEDULER_MAX_JOBS: 20
```

### Configuration Options

See full configuration reference in `modules/scheduler/config.py`

## Monitoring

1. Deploy Prometheus + Grafana
2. Import dashboard from `config/grafana/scheduler_dashboard.json`
3. Access metrics at `/metrics` endpoint

## Troubleshooting

See troubleshooting guide...
```

**Why**: Provides clear deployment and operations guidance

### Deliverables

- [ ] Graceful shutdown implementation
- [ ] Error recovery on startup
- [ ] Migration script
- [ ] Deployment documentation
- [ ] Operations runbook
- [ ] Performance tuning guide

---

## Integration Points

### Existing Code Changes Required

#### 1. Task Seeding (Low Impact)
**File**: `modules/seed_complete_database.py`

```python
# Update self-test task creation to use new config
health_check_task = Task(
    # ... existing fields
    trigger_type="cron",
    trigger_config={"cron_expression": "0 3 * * *"},
    coalesce_policy="latest",
    misfire_grace_time_minutes=15,
    max_running_jobs=1
)
```

#### 2. API Endpoints (Low Impact)
**File**: `modules/api/scheduler.py`

```python
# Add new endpoints for APScheduler features

@router.get("/tasks/{task_id}/results")
async def get_task_results(...):
    """Get execution results"""

@router.post("/tasks/{task_id}/pause")
async def pause_task(...):
    """Pause a schedule"""

@router.post("/tasks/{task_id}/resume")
async def resume_task(...):
    """Resume a paused schedule"""
```

#### 3. Startup (Medium Impact)
**File**: `runtime/api.py`

```python
from modules.scheduler.config import SchedulerConfig

# Load config from environment
config = SchedulerConfig.from_env()

# Initialize with config
scheduler = UnifiedTaskScheduler(config=config)

# Setup metrics
setup_metrics_subscribers(scheduler)

# Start scheduler
await scheduler.start()
```

#### 4. Task Execution (No Change Required)
**Files**: `modules/scheduler/__init__.py` - All `_execute_*` methods

- Existing execution logic works as-is
- Wrapped by new executor abstraction
- No changes needed to task-specific logic

---

## Migration Strategy

### Phase-by-Phase Rollout

1. **Phase 1**: Deploy foundation, no visible changes
2. **Phase 2**: Enable misfire handling, job results appear in UI
3. **Phase 3**: Users can create tasks with new trigger types
4. **Phase 4**: Metrics visible in Grafana
5. **Phase 5**: Scale to multiple workers
6. **Phase 6**: Production hardening

### Feature Flags

```python
# In config
ENABLE_APSCHEDULER_MISFIRE = os.getenv('ENABLE_APSCHEDULER_MISFIRE', 'true')
ENABLE_APSCHEDULER_JITTER = os.getenv('ENABLE_APSCHEDULER_JITTER', 'true')
ENABLE_APSCHEDULER_METRICS = os.getenv('ENABLE_APSCHEDULER_METRICS', 'true')
```

Gradually enable features in production.

---

## Success Metrics

### Performance
- Task execution latency < 100ms (p95)
- Misfire rate < 1%
- Job success rate > 99%

### Reliability
- Zero duplicate task executions
- Graceful recovery from crashes
- No data loss during deployments

### Scalability
- Support 1000+ concurrent tasks
- Linear scaling with worker nodes
- Sub-second scheduler loop time

---

## Timeline & Resources

| Phase | Duration | Developer Weeks | Complexity |
|-------|----------|-----------------|------------|
| Phase 1 | 3 weeks | 2.5 | Medium |
| Phase 2 | 3 weeks | 2.0 | Medium |
| Phase 3 | 3 weeks | 2.5 | Medium |
| Phase 4 | 3 weeks | 2.0 | Medium |
| Phase 5 | 3 weeks | 3.0 | High |
| Phase 6 | 1+ weeks | 2.0 | Medium |
| **Total** | **16 weeks** | **14 dev-weeks** | **Medium-High** |

**Team**: 1-2 developers
**Dependencies**: Redis (Phase 5), Prometheus/Grafana (Phase 4)

---

## References

- [APScheduler Documentation](https://apscheduler.readthedocs.io/)
- [Context7 APScheduler Examples](https://github.com/agronholm/apscheduler)
- [Distributed Task Queues Best Practices](https://eng.uber.com/cherami-message-queue-system/)
- [Prometheus Monitoring Guidelines](https://prometheus.io/docs/practices/)

---

## Appendix: Code Examples

### Example: Creating a Task with New Features

```python
from modules.scheduler.triggers import OrTrigger, CronTrigger, DateTrigger
from datetime import datetime, timedelta

# Complex trigger: Run at 9 AM weekdays OR at 2 PM on first of month
trigger = OrTrigger([
    CronTrigger("0 9 * * 1-5"),
    CronTrigger("0 14 1 * *")
])

task = Task(
    task_id="complex_scheduled_task",
    task_type="agent",
    trigger_type="or",
    trigger_config=serialize_trigger(trigger),
    coalesce_policy="latest",
    misfire_grace_time_minutes=30,
    max_running_jobs=1,
    jitter_seconds=10
)

await scheduler.add_task(task)
```

### Example: Monitoring Task Execution

```python
# Subscribe to events
async def on_job_error(event: JobErrorEvent):
    logger.error(f"Task {event.task_id} failed: {event.exception}")
    
    # Send alert
    await send_alert(
        title="Task Failed",
        message=f"Task {event.task_id} failed with: {event.exception}"
    )

scheduler.event_bus.subscribe(EventType.JOB_ERROR, on_job_error)
```

### Example: Distributed Deployment

```yaml
# docker-compose.yml
services:
  scheduler:
    environment:
      SCHEDULER_ROLE: scheduler
      REDIS_URL: redis://redis:6379
    deploy:
      replicas: 1  # Only one scheduler
  
  worker:
    environment:
      SCHEDULER_ROLE: worker
      REDIS_URL: redis://redis:6379
    deploy:
      replicas: 5  # Scale workers
```

---

**End of Roadmap**

