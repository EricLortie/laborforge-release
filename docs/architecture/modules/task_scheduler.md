# Task Scheduler

## Overview

The Task Scheduler module provides a task scheduling system that can run seeding tasks after the application launches, ensuring proper database initialization. This module is specifically designed to handle system startup tasks and initial data seeding.

## Key Features

- **Startup Task Management**: Handle tasks that need to run after application launch
- **Seeding Task Integration**: Integrate with the seeding tasks system
- **Database Initialization**: Ensure proper database setup and data seeding
- **Task Queue Management**: Manage a queue of tasks to be executed
- **Running Task Tracking**: Track currently executing tasks
- **Error Handling**: Robust error handling for task execution

## Core Classes

### TaskScheduler

Main class for managing and executing scheduled tasks.

#### Initialization

```python
def __init__(self):
    self.db = SessionLocal()
    self.running_tasks = {}
    self.task_queue = []
```

**Dependencies:**
- `SessionLocal`: Database session for data access
- `Task`: Database model for task storage
- `seeding_tasks`: Seeding task creation and execution

#### Core Methods

##### `initialize_seeding_tasks() -> List[Task]`
Initialize seeding tasks for the system.

**Returns:**
- `List[Task]`: List of created or existing seeding tasks

**Example:**
```python
from modules.task_scheduler import TaskScheduler

scheduler = TaskScheduler()

# Initialize seeding tasks
tasks = scheduler.initialize_seeding_tasks()
print(f"Initialized {len(tasks)} seeding tasks")

# Check if tasks were created or already existed
for task in tasks:
    print(f"Task: {task.name} - Status: {task.status}")
```

**Seeding Tasks Created:**
- **Ecosystem Seeding**: Create default ecosystems
- **User Seeding**: Create default users
- **Agent Seeding**: Create default agents
- **Settings Seeding**: Initialize system settings
- **Provider Seeding**: Set up default providers

##### `execute_seeding_tasks() -> Dict[str, Any]`
Execute all seeding tasks in the correct order.

**Returns:**
- `Dict[str, Any]`: Execution results and statistics

**Example:**
```python
# Execute seeding tasks
results = scheduler.execute_seeding_tasks()

print(f"Seeding execution results:")
print(f"  Total tasks: {results['total_tasks']}")
print(f"  Successful: {results['successful_tasks']}")
print(f"  Failed: {results['failed_tasks']}")
print(f"  Duration: {results['execution_time']} seconds")

# Check for errors
if results['errors']:
    print("Errors encountered:")
    for error in results['errors']:
        print(f"  - {error}")
```

**Execution Results Format:**
```python
{
    "total_tasks": 5,
    "successful_tasks": 4,
    "failed_tasks": 1,
    "execution_time": 45.2,
    "errors": ["Failed to seed user data: Database connection error"],
    "task_results": {
        "ecosystem_seeding": "success",
        "user_seeding": "failed",
        "agent_seeding": "success",
        "settings_seeding": "success",
        "provider_seeding": "success"
    }
}
```

##### `add_task_to_queue(task: Task) -> None`
Add a task to the execution queue.

**Parameters:**
- `task` (Task): Task to add to the queue

**Example:**
```python
# Create a custom task
from modules.models import Task

custom_task = Task(
    name="custom_initialization",
    task_type="system",
    status="pending",
    parameters={"custom_param": "value"}
)

# Add to queue
scheduler.add_task_to_queue(custom_task)
print("Task added to queue")
```

##### `execute_task_queue() -> Dict[str, Any]`
Execute all tasks in the queue.

**Returns:**
- `Dict[str, Any]`: Queue execution results

**Example:**
```python
# Execute all queued tasks
queue_results = scheduler.execute_task_queue()

print(f"Queue execution results:")
print(f"  Tasks executed: {queue_results['tasks_executed']}")
print(f"  Success rate: {queue_results['success_rate']:.2%}")
```

##### `get_running_tasks() -> Dict[str, Any]`
Get information about currently running tasks.

**Returns:**
- `Dict[str, Any]`: Running task information

**Example:**
```python
# Get running tasks
running_tasks = scheduler.get_running_tasks()

print(f"Currently running tasks: {len(running_tasks)}")
for task_id, task_info in running_tasks.items():
    print(f"  {task_id}: {task_info['name']} - Started: {task_info['started_at']}")
```

## Usage Examples

### Basic Task Scheduler Usage
```python
from modules.task_scheduler import TaskScheduler

# Initialize scheduler
scheduler = TaskScheduler()

# Initialize seeding tasks
tasks = scheduler.initialize_seeding_tasks()
print(f"Initialized {len(tasks)} seeding tasks")

# Execute seeding tasks
results = scheduler.execute_seeding_tasks()
print(f"Seeding completed: {results['successful_tasks']}/{results['total_tasks']} successful")
```

### Custom Task Management
```python
# Create and manage custom tasks
from modules.models import Task

# Create custom tasks
custom_tasks = [
    Task(
        name="custom_setup_1",
        task_type="system",
        status="pending",
        parameters={"step": 1, "description": "Custom setup step 1"}
    ),
    Task(
        name="custom_setup_2",
        task_type="system",
        status="pending",
        parameters={"step": 2, "description": "Custom setup step 2"}
    )
]

# Add tasks to queue
for task in custom_tasks:
    scheduler.add_task_to_queue(task)

# Execute queue
results = scheduler.execute_task_queue()
print(f"Custom tasks executed: {results['tasks_executed']}")
```

### Error Handling and Recovery
```python
def safe_execute_seeding():
    """Safely execute seeding tasks with error handling."""
    try:
        # Initialize seeding tasks
        tasks = scheduler.initialize_seeding_tasks()
        print(f"Initialized {len(tasks)} seeding tasks")
        
        # Execute seeding tasks
        results = scheduler.execute_seeding_tasks()
        
        if results['failed_tasks'] > 0:
            print(f"⚠️ {results['failed_tasks']} tasks failed")
            for error in results['errors']:
                print(f"  Error: {error}")
        else:
            print("✅ All seeding tasks completed successfully")
        
        return results
        
    except Exception as e:
        print(f"❌ Seeding execution failed: {e}")
        return None

# Safe execution
results = safe_execute_seeding()
```

### Task Monitoring
```python
def monitor_task_execution():
    """Monitor task execution progress."""
    # Get running tasks
    running_tasks = scheduler.get_running_tasks()
    
    if running_tasks:
        print("Currently running tasks:")
        for task_id, task_info in running_tasks.items():
            print(f"  {task_id}: {task_info['name']}")
            print(f"    Started: {task_info['started_at']}")
            print(f"    Status: {task_info['status']}")
    else:
        print("No tasks currently running")
    
    # Check queue status
    queue_size = len(scheduler.task_queue)
    print(f"Tasks in queue: {queue_size}")

# Monitor tasks
monitor_task_execution()
```

## Integration with LaborForge

### Seeding Tasks Integration
```python
# The task scheduler integrates with the seeding tasks system
from modules.tasks.seeding_tasks import create_seeding_tasks, execute_seeding_task

# Use seeding tasks
def run_system_initialization():
    """Run complete system initialization."""
    scheduler = TaskScheduler()
    
    # Initialize seeding tasks
    tasks = scheduler.initialize_seeding_tasks()
    
    # Execute seeding tasks
    results = scheduler.execute_seeding_tasks()
    
    return results
```

### Database Integration
```python
# The task scheduler integrates with LaborForge's database
from modules.database import SessionLocal
from modules.models import Task

# Access task data
def get_task_history():
    """Get task execution history."""
    db = SessionLocal()
    try:
        tasks = db.query(Task).filter(
            Task.task_type == "seeding"
        ).order_by(Task.created_at.desc()).all()
        
        return tasks
    finally:
        db.close()

# Get task history
task_history = get_task_history()
print(f"Found {len(task_history)} historical tasks")
```

### Application Startup Integration
```python
# The task scheduler is designed for application startup
async def application_startup():
    """Application startup sequence."""
    # Initialize task scheduler
    scheduler = TaskScheduler()
    
    # Run seeding tasks
    results = scheduler.execute_seeding_tasks()
    
    if results['failed_tasks'] > 0:
        print("⚠️ Some seeding tasks failed - check logs")
        return False
    else:
        print("✅ Application startup completed successfully")
        return True

# Use in application startup
startup_success = await application_startup()
```

## Performance Considerations

### Task Execution Efficiency
- **Sequential Execution**: Tasks are executed in order to avoid conflicts
- **Error Handling**: Robust error handling prevents task failures from stopping execution
- **Resource Management**: Proper cleanup after task completion
- **Database Optimization**: Efficient database operations for task management

### Startup Performance
- **Fast Initialization**: Quick task initialization and execution
- **Minimal Dependencies**: Reduce startup dependencies
- **Error Recovery**: Graceful handling of startup errors

## Error Handling

### Task Execution Errors
```python
try:
    results = scheduler.execute_seeding_tasks()
except Exception as e:
    logger.error(f"Seeding execution failed: {e}")
    # Handle execution error
```

### Database Errors
```python
try:
    tasks = scheduler.initialize_seeding_tasks()
except Exception as e:
    logger.error(f"Failed to initialize seeding tasks: {e}")
    # Handle database error
```

## Security Considerations

### Task Security
- **Input Validation**: Validate task parameters and data
- **Access Control**: Implement proper access controls for task execution
- **Resource Limits**: Set limits on task resource usage

### Data Privacy
- **Ecosystem Isolation**: Ensure proper data isolation between ecosystems
- **Audit Logging**: Log all task execution activities
- **Sensitive Data**: Handle sensitive data appropriately in tasks

## Dependencies

- `logging`: Logging functionality
- `asyncio`: Async programming support
- `datetime`: Date and time operations
- `typing`: Type hints and annotations
- `sqlalchemy.orm.Session`: Database session management
- `modules.database.SessionLocal`: Database access
- `modules.models.Task`: Database model
- `modules.tasks.seeding_tasks`: Seeding task functionality
