# Unified Task Scheduler

## Overview

The Unified Task Scheduler module provides comprehensive task scheduling capabilities for LaborForge using APScheduler. This module handles scheduled jobs, task queuing, metric calculations, and is optimized for the Dockerized environment.

## Key Features

- **APScheduler Integration**: Uses AsyncIOScheduler for async task execution
- **Database Persistence**: SQLAlchemy job store for persistent task storage
- **Multiple Task Types**: System, agent, ecosystem, and business tasks
- **Priority Management**: Task prioritization with multiple priority levels
- **Status Tracking**: Comprehensive task status management
- **Docker Optimization**: Designed for containerized environments
- **Async Execution**: Full async/await support for non-blocking operations

## Core Classes

### TaskStatus Enum

Task status enumeration for tracking task states.

**Values:**
- `PENDING`: Task is waiting to be executed
- `RUNNING`: Task is currently executing
- `COMPLETED`: Task has finished successfully
- `FAILED`: Task execution failed
- `CANCELLED`: Task was cancelled before completion
- `PAUSED`: Task execution is paused
- `SCHEDULED`: Task is scheduled for future execution

### TaskPriority Enum

Task priority levels for execution ordering.

**Values:**
- `LOW`: Low priority tasks
- `NORMAL`: Normal priority tasks (default)
- `HIGH`: High priority tasks
- `CRITICAL`: Critical priority tasks

### TaskType Enum

Task type categorization for different task categories.

**Values:**
- `SYSTEM`: System-level tasks
- `AGENT`: Agent-related tasks
- `ECOSYSTEM`: Ecosystem-specific tasks
- `BUSINESS`: Business logic tasks

### UnifiedScheduler

Main scheduler class for managing all scheduled tasks.

#### Initialization

```python
def __init__(self):
    self.scheduler = AsyncIOScheduler()
    self.db = SessionLocal()
    self.job_stores = {
        'default': SQLAlchemyJobStore(url='sqlite:///jobs.sqlite')
    }
    self.executors = {
        'default': AsyncIOExecutor()
    }
    self.job_defaults = {
        'coalesce': False,
        'max_instances': 3
    }
```

**Dependencies:**
- `AsyncIOScheduler`: APScheduler async scheduler
- `SQLAlchemyJobStore`: Database job storage
- `AsyncIOExecutor`: Async task execution
- `SessionLocal`: Database session management

#### Core Methods

##### `start_scheduler() -> None`
Start the scheduler and initialize all scheduled tasks.

**Example:**
```python
from modules.scheduler import UnifiedScheduler

scheduler = UnifiedScheduler()
await scheduler.start_scheduler()
print("Scheduler started successfully")
```

##### `schedule_task(task_id: str, func: callable, trigger: Union[CronTrigger, DateTrigger], **kwargs) -> str`
Schedule a new task for execution.

**Parameters:**
- `task_id` (str): Unique task identifier
- `func` (callable): Function to execute
- `trigger` (Union[CronTrigger, DateTrigger]): Task trigger
- `**kwargs`: Additional task parameters

**Returns:**
- `str`: Job ID for the scheduled task

**Example:**
```python
from apscheduler.triggers.cron import CronTrigger

# Schedule a daily task
job_id = scheduler.schedule_task(
    task_id="daily_cleanup",
    func=cleanup_old_data,
    trigger=CronTrigger(hour=2, minute=0),  # 2:00 AM daily
    priority=TaskPriority.NORMAL,
    task_type=TaskType.SYSTEM
)

print(f"Scheduled task with ID: {job_id}")
```

##### `schedule_agent_task(agent_id: int, task_data: Dict[str, Any], trigger: Union[CronTrigger, DateTrigger]) -> str`
Schedule a task for a specific agent.

**Parameters:**
- `agent_id` (int): Agent identifier
- `task_data` (Dict[str, Any]): Task data and parameters
- `trigger` (Union[CronTrigger, DateTrigger]): Task trigger

**Returns:**
- `str`: Job ID for the scheduled task

**Example:**
```python
# Schedule agent task
task_data = {
    "prompt": "Analyze user conversations",
    "context": "daily_analysis",
    "parameters": {"max_conversations": 100}
}

job_id = scheduler.schedule_agent_task(
    agent_id=123,
    task_data=task_data,
    trigger=CronTrigger(hour=9, minute=0)  # 9:00 AM daily
)

print(f"Scheduled agent task with ID: {job_id}")
```

##### `schedule_ecosystem_task(ecosystem_id: int, task_data: Dict[str, Any], trigger: Union[CronTrigger, DateTrigger]) -> str`
Schedule a task for a specific ecosystem.

**Parameters:**
- `ecosystem_id` (int): Ecosystem identifier
- `task_data` (Dict[str, Any]): Task data and parameters
- `trigger` (Union[CronTrigger, DateTrigger]): Task trigger

**Returns:**
- `str`: Job ID for the scheduled task

**Example:**
```python
# Schedule ecosystem task
task_data = {
    "task_type": "analytics_collection",
    "parameters": {
        "time_period": "daily",
        "metrics": ["conversations", "messages", "users"]
    }
}

job_id = scheduler.schedule_ecosystem_task(
    ecosystem_id=1,
    task_data=task_data,
    trigger=CronTrigger(hour=1, minute=0)  # 1:00 AM daily
)

print(f"Scheduled ecosystem task with ID: {job_id}")
```

##### `get_task_status(task_id: str) -> Optional[Dict[str, Any]]`
Get the current status of a scheduled task.

**Parameters:**
- `task_id` (str): Task identifier

**Returns:**
- `Optional[Dict[str, Any]]`: Task status information or None if not found

**Example:**
```python
# Get task status
status = scheduler.get_task_status("daily_cleanup")

if status:
    print(f"Task status: {status['status']}")
    print(f"Next run: {status['next_run_time']}")
    print(f"Last run: {status['last_run_time']}")
else:
    print("Task not found")
```

##### `cancel_task(task_id: str) -> bool`
Cancel a scheduled task.

**Parameters:**
- `task_id` (str): Task identifier

**Returns:**
- `bool`: True if cancelled successfully, False otherwise

**Example:**
```python
# Cancel task
success = scheduler.cancel_task("daily_cleanup")

if success:
    print("Task cancelled successfully")
else:
    print("Failed to cancel task")
```

##### `pause_task(task_id: str) -> bool`
Pause a scheduled task.

**Parameters:**
- `task_id` (str): Task identifier

**Returns:**
- `bool`: True if paused successfully, False otherwise

**Example:**
```python
# Pause task
success = scheduler.pause_task("daily_cleanup")

if success:
    print("Task paused successfully")
else:
    print("Failed to pause task")
```

##### `resume_task(task_id: str) -> bool`
Resume a paused task.

**Parameters:**
- `task_id` (str): Task identifier

**Returns:**
- `bool`: True if resumed successfully, False otherwise

**Example:**
```python
# Resume task
success = scheduler.resume_task("daily_cleanup")

if success:
    print("Task resumed successfully")
else:
    print("Failed to resume task")
```

## Usage Examples

### Basic Task Scheduling
```python
from modules.scheduler import UnifiedScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger

# Initialize scheduler
scheduler = UnifiedScheduler()
await scheduler.start_scheduler()

# Schedule a daily cleanup task
cleanup_job_id = scheduler.schedule_task(
    task_id="daily_cleanup",
    func=cleanup_old_data,
    trigger=CronTrigger(hour=2, minute=0),
    priority=TaskPriority.NORMAL,
    task_type=TaskType.SYSTEM
)

# Schedule a one-time task
one_time_job_id = scheduler.schedule_task(
    task_id="initial_setup",
    func=run_initial_setup,
    trigger=DateTrigger(run_date=datetime.now() + timedelta(minutes=5)),
    priority=TaskPriority.HIGH,
    task_type=TaskType.SYSTEM
)

print(f"Scheduled cleanup: {cleanup_job_id}")
print(f"Scheduled setup: {one_time_job_id}")
```

### Agent Task Scheduling
```python
# Schedule agent tasks
agent_tasks = [
    {
        "agent_id": 123,
        "task_data": {
            "prompt": "Analyze user sentiment",
            "context": "daily_sentiment_analysis",
            "parameters": {"conversation_limit": 100}
        },
        "trigger": CronTrigger(hour=9, minute=0)
    },
    {
        "agent_id": 124,
        "task_data": {
            "prompt": "Generate daily report",
            "context": "daily_report_generation",
            "parameters": {"include_metrics": True}
        },
        "trigger": CronTrigger(hour=17, minute=0)
    }
]

for task in agent_tasks:
    job_id = scheduler.schedule_agent_task(
        agent_id=task["agent_id"],
        task_data=task["task_data"],
        trigger=task["trigger"]
    )
    print(f"Scheduled agent task: {job_id}")
```

### Ecosystem Task Management
```python
# Schedule ecosystem-specific tasks
ecosystem_tasks = [
    {
        "ecosystem_id": 1,
        "task_data": {
            "task_type": "analytics_collection",
            "parameters": {"time_period": "daily"}
        },
        "trigger": CronTrigger(hour=1, minute=0)
    },
    {
        "ecosystem_id": 2,
        "task_data": {
            "task_type": "data_export",
            "parameters": {"format": "json", "include_metadata": True}
        },
        "trigger": CronTrigger(hour=3, minute=0)
    }
]

for task in ecosystem_tasks:
    job_id = scheduler.schedule_ecosystem_task(
        ecosystem_id=task["ecosystem_id"],
        task_data=task["task_data"],
        trigger=task["trigger"]
    )
    print(f"Scheduled ecosystem task: {job_id}")
```

### Task Monitoring and Management
```python
# Monitor task status
def monitor_tasks():
    """Monitor all scheduled tasks."""
    tasks = scheduler.list_tasks()
    
    print(f"Total scheduled tasks: {len(tasks)}")
    
    for task in tasks:
        status = scheduler.get_task_status(task['task_id'])
        if status:
            print(f"Task {task['task_id']}: {status['status']}")
            if status['next_run_time']:
                print(f"  Next run: {status['next_run_time']}")
            if status['last_run_time']:
                print(f"  Last run: {status['last_run_time']}")

# Monitor tasks
monitor_tasks()

# Pause a task
scheduler.pause_task("daily_cleanup")

# Resume a task
scheduler.resume_task("daily_cleanup")

# Cancel a task
scheduler.cancel_task("one_time_task")
```

## Integration with LaborForge

### Database Integration
```python
# The scheduler integrates with LaborForge's database models
from modules.models import Task, Conversation, Message, User, Agent, Ecosystem

# Tasks are stored in the database
def get_scheduled_tasks():
    """Get all scheduled tasks from database."""
    db = SessionLocal()
    try:
        tasks = db.query(Task).filter(Task.status == TaskStatus.SCHEDULED).all()
        return tasks
    finally:
        db.close()
```

### Agent Integration
```python
# The scheduler integrates with the agent system
from modules.agents.unified_agent import UnifiedAgent

# Schedule agent tasks
def schedule_agent_workflow(agent_id: int, workflow_data: Dict):
    """Schedule an agent workflow task."""
    agent = UnifiedAgent(agent_id=agent_id)
    
    job_id = scheduler.schedule_agent_task(
        agent_id=agent_id,
        task_data=workflow_data,
        trigger=CronTrigger(hour=0, minute=0)  # Daily at midnight
    )
    
    return job_id
```

### Ecosystem Integration
```python
# The scheduler supports multi-tenant ecosystems
def schedule_ecosystem_workflow(ecosystem_id: int, workflow_data: Dict):
    """Schedule an ecosystem-specific workflow."""
    job_id = scheduler.schedule_ecosystem_task(
        ecosystem_id=ecosystem_id,
        task_data=workflow_data,
        trigger=CronTrigger(hour=1, minute=0)  # Daily at 1 AM
    )
    
    return job_id
```

## Performance Considerations

### Async Execution
- **Non-blocking**: All task execution is async to avoid blocking
- **Concurrent Tasks**: Multiple tasks can run simultaneously
- **Resource Management**: Proper resource cleanup after task completion

### Database Optimization
- **Connection Pooling**: Efficient database connection management
- **Query Optimization**: Optimized queries for task management
- **Indexing**: Proper database indexing for task lookups

### Memory Management
- **Task Cleanup**: Automatic cleanup of completed tasks
- **Resource Monitoring**: Monitor memory usage during task execution
- **Error Handling**: Robust error handling to prevent memory leaks

## Error Handling

### Task Execution Errors
```python
try:
    await scheduler.start_scheduler()
except Exception as e:
    logger.error(f"Failed to start scheduler: {e}")
    # Handle startup error
```

### Task Scheduling Errors
```python
try:
    job_id = scheduler.schedule_task(
        task_id="test_task",
        func=test_function,
        trigger=CronTrigger(hour=0, minute=0)
    )
except Exception as e:
    logger.error(f"Failed to schedule task: {e}")
    # Handle scheduling error
```

## Security Considerations

### Task Security
- **Access Control**: Implement proper access controls for task scheduling
- **Input Validation**: Validate task parameters and data
- **Resource Limits**: Set limits on task resource usage

### Data Privacy
- **Ecosystem Isolation**: Ensure proper data isolation between ecosystems
- **Audit Logging**: Log all task scheduling and execution activities
- **Sensitive Data**: Handle sensitive data appropriately in tasks

## Dependencies

- `asyncio`: Async programming support
- `logging`: Logging functionality
- `datetime`: Date and time operations
- `typing`: Type hints and annotations
- `sqlalchemy.orm.Session`: Database session management
- `sqlalchemy`: Database query functions
- `json`: JSON data handling
- `uuid`: UUID generation
- `enum.Enum`: Enumeration support
- `apscheduler.schedulers.asyncio.AsyncIOScheduler`: Async scheduler
- `apscheduler.jobstores.sqlalchemy.SQLAlchemyJobStore`: Database job storage
- `apscheduler.executors.asyncio.AsyncIOExecutor`: Async executor
- `apscheduler.triggers.cron.CronTrigger`: Cron trigger
- `apscheduler.triggers.date.DateTrigger`: Date trigger
- `modules.database`: Database access
- `modules.models`: Database models
