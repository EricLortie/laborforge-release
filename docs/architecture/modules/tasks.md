# Tasks Module

## Overview

The `modules/tasks.py` module provides task scheduling and execution functionality for the LaborForge platform. It handles retrieving scheduled tasks, managing task approval workflows, and updating task status throughout the task lifecycle.

## Purpose

This module handles:
- Scheduled task retrieval and management
- Task approval workflow management
- Task status updates and lifecycle management
- Task result recording and completion tracking
- Database operations for task management

## Key Components

### 1. Scheduled Task Retrieval

#### **`get_scheduled_tasks()`**
**Purpose**: Retrieve tasks that are scheduled and ready for execution.

**Implementation**:
```python
def get_scheduled_tasks():
    db = SessionLocal()
    try:
        return (
            db.query(TaskModel)
            .filter(
                TaskModel.status == "scheduled",
                TaskModel.scheduled_for <= datetime.utcnow(),
            )
            .order_by(TaskModel.id)
            .all()
        )
    finally:
        db.close()
```

**Key Features**:
- **Status Filtering**: Only retrieves tasks with "scheduled" status
- **Time Filtering**: Only retrieves tasks scheduled for current time or earlier
- **Ordered Results**: Orders tasks by ID for consistent processing
- **Database Safety**: Properly closes database connection
- **UTC Time**: Uses UTC time for consistent scheduling

**Filter Criteria**:
- `status == "scheduled"`: Only scheduled tasks
- `scheduled_for <= datetime.utcnow()`: Tasks ready for execution
- Ordered by `id`: Consistent processing order

### 2. Approval Workflow Management

#### **`get_pending_approval_tasks()`**
**Purpose**: Retrieve tasks that require approval before execution.

**Implementation**:
```python
def get_pending_approval_tasks():
    db = SessionLocal()
    try:
        return (
            db.query(TaskModel)
            .filter(
                TaskModel.requires_approval == True,
                TaskModel.status == "scheduled",
            )
            .order_by(TaskModel.id)
            .all()
        )
    finally:
        db.close()
```

**Key Features**:
- **Approval Filtering**: Only retrieves tasks requiring approval
- **Status Filtering**: Only retrieves scheduled tasks
- **Ordered Results**: Orders tasks by ID for consistent processing
- **Database Safety**: Properly closes database connection
- **Workflow Management**: Supports approval workflow processes

**Filter Criteria**:
- `requires_approval == True`: Tasks requiring approval
- `status == "scheduled"`: Only scheduled tasks
- Ordered by `id`: Consistent processing order

### 3. Task Status Management

#### **`mark_in_progress(task_id: str)`**
**Purpose**: Mark a task as in progress when execution begins.

**Implementation**:
```python
def mark_in_progress(task_id: str):
    db = SessionLocal()
    try:
        task = (
            db.query(TaskModel)
            .filter(TaskModel.task_id == task_id)
            .one_or_none()
        )
        if task:
            task.status = "in_progress"
            db.commit()
        return task
    finally:
        db.close()
```

**Key Features**:
- **Status Update**: Changes task status to "in_progress"
- **Task Lookup**: Finds task by task_id
- **Database Transaction**: Commits changes to database
- **Error Handling**: Returns None if task not found
- **Database Safety**: Properly closes database connection

**Parameters**:
- `task_id`: Unique identifier for the task

**Returns**:
- `TaskModel`: The updated task object, or None if not found

#### **`mark_completed(task_id: str, result: str | None = None)`**
**Purpose**: Mark a task as completed and optionally record its result.

**Implementation**:
```python
def mark_completed(task_id: str, result: str | None = None):
    """
    Mark a task as completed. Optionally record its result / output.
    """
    db = SessionLocal()
    try:
        task = (
            db.query(TaskModel)
            .filter(TaskModel.task_id == task_id)
            .one_or_none()
        )
        if task:
            task.status = "completed"
            if result is not None:
                task.result = result
            db.commit()
        return task
    finally:
        db.close()
```

**Key Features**:
- **Status Update**: Changes task status to "completed"
- **Result Recording**: Optionally records task result/output
- **Task Lookup**: Finds task by task_id
- **Database Transaction**: Commits changes to database
- **Error Handling**: Returns None if task not found
- **Database Safety**: Properly closes database connection

**Parameters**:
- `task_id`: Unique identifier for the task
- `result`: Optional result/output to record with the task

**Returns**:
- `TaskModel`: The updated task object, or None if not found

## Usage Examples

### 1. Basic Task Retrieval
```python
from modules.tasks import get_scheduled_tasks, get_pending_approval_tasks

# Get tasks ready for execution
scheduled_tasks = get_scheduled_tasks()
print(f"Found {len(scheduled_tasks)} scheduled tasks")

for task in scheduled_tasks:
    print(f"Task {task.task_id}: {task.task_type} - {task.status}")

# Get tasks requiring approval
approval_tasks = get_pending_approval_tasks()
print(f"Found {len(approval_tasks)} tasks requiring approval")

for task in approval_tasks:
    print(f"Task {task.task_id}: {task.task_type} - requires approval")
```

### 2. Task Execution Workflow
```python
from modules.tasks import get_scheduled_tasks, mark_in_progress, mark_completed

def execute_scheduled_tasks():
    """Execute all scheduled tasks."""
    # Get tasks ready for execution
    tasks = get_scheduled_tasks()
    
    for task in tasks:
        try:
            # Mark task as in progress
            updated_task = mark_in_progress(task.task_id)
            if not updated_task:
                print(f"Failed to mark task {task.task_id} as in progress")
                continue
            
            # Execute the task
            result = execute_task(task)
            
            # Mark task as completed with result
            mark_completed(task.task_id, result)
            print(f"Task {task.task_id} completed successfully")
            
        except Exception as e:
            # Mark task as failed
            mark_completed(task.task_id, f"Error: {str(e)}")
            print(f"Task {task.task_id} failed: {e}")

def execute_task(task):
    """Execute a specific task."""
    # Task execution logic here
    return f"Task {task.task_id} executed successfully"
```

### 3. Approval Workflow
```python
from modules.tasks import get_pending_approval_tasks, mark_in_progress, mark_completed

def process_approval_workflow():
    """Process tasks requiring approval."""
    # Get tasks requiring approval
    approval_tasks = get_pending_approval_tasks()
    
    for task in approval_tasks:
        # Check if task is approved
        if is_task_approved(task):
            # Mark as in progress and execute
            mark_in_progress(task.task_id)
            result = execute_task(task)
            mark_completed(task.task_id, result)
            print(f"Approved task {task.task_id} executed")
        else:
            print(f"Task {task.task_id} not approved, skipping")

def is_task_approved(task):
    """Check if a task is approved."""
    # Approval logic here
    return True  # Simplified for example
```

### 4. Task Status Monitoring
```python
from modules.tasks import get_scheduled_tasks, get_pending_approval_tasks

def monitor_task_status():
    """Monitor task status and provide summary."""
    scheduled_tasks = get_scheduled_tasks()
    approval_tasks = get_pending_approval_tasks()
    
    print("Task Status Summary:")
    print(f"  Scheduled tasks ready for execution: {len(scheduled_tasks)}")
    print(f"  Tasks requiring approval: {len(approval_tasks)}")
    
    # Group tasks by type
    task_types = {}
    for task in scheduled_tasks + approval_tasks:
        task_type = task.task_type
        if task_type not in task_types:
            task_types[task_type] = 0
        task_types[task_type] += 1
    
    print("  Tasks by type:")
    for task_type, count in task_types.items():
        print(f"    {task_type}: {count}")
```

### 5. Error Handling and Recovery
```python
from modules.tasks import get_scheduled_tasks, mark_in_progress, mark_completed

def execute_tasks_with_recovery():
    """Execute tasks with error handling and recovery."""
    tasks = get_scheduled_tasks()
    
    for task in tasks:
        try:
            # Mark as in progress
            updated_task = mark_in_progress(task.task_id)
            if not updated_task:
                print(f"Warning: Could not mark task {task.task_id} as in progress")
                continue
            
            # Execute with timeout
            result = execute_task_with_timeout(task, timeout=300)
            
            # Mark as completed
            mark_completed(task.task_id, result)
            
        except TimeoutError:
            # Handle timeout
            mark_completed(task.task_id, "Error: Task timed out")
            print(f"Task {task.task_id} timed out")
            
        except Exception as e:
            # Handle other errors
            mark_completed(task.task_id, f"Error: {str(e)}")
            print(f"Task {task.task_id} failed: {e}")

def execute_task_with_timeout(task, timeout=300):
    """Execute task with timeout."""
    import signal
    
    def timeout_handler(signum, frame):
        raise TimeoutError("Task execution timed out")
    
    signal.signal(signal.SIGALRM, timeout_handler)
    signal.alarm(timeout)
    
    try:
        result = execute_task(task)
        signal.alarm(0)  # Cancel timeout
        return result
    except Exception as e:
        signal.alarm(0)  # Cancel timeout
        raise e
```

## Integration with Other Modules

### 1. Database Models
```python
# modules/models.py
class Task(Base):
    __tablename__ = "tasks"
    
    id = Column(Integer, primary_key=True)
    task_id = Column(String, unique=True, nullable=False)
    task_type = Column(String, nullable=False)
    status = Column(String, default="scheduled")
    scheduled_for = Column(TIMESTAMP, nullable=False)
    requires_approval = Column(Boolean, default=False)
    result = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP, default=func.now())
    updated_at = Column(TIMESTAMP, default=func.now(), onupdate=func.now())
    # ... other fields
```

### 2. Database Module
```python
# modules/database.py
from sqlalchemy.orm import sessionmaker

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# modules/tasks.py
from modules.database import SessionLocal
```

### 3. Task Scheduler
```python
# Task scheduler integration
class TaskScheduler:
    def __init__(self):
        self.running = False
    
    def start(self):
        """Start the task scheduler."""
        self.running = True
        while self.running:
            self.process_scheduled_tasks()
            time.sleep(60)  # Check every minute
    
    def process_scheduled_tasks(self):
        """Process scheduled tasks."""
        from modules.tasks import get_scheduled_tasks, mark_in_progress, mark_completed
        
        tasks = get_scheduled_tasks()
        for task in tasks:
            try:
                mark_in_progress(task.task_id)
                result = self.execute_task(task)
                mark_completed(task.task_id, result)
            except Exception as e:
                mark_completed(task.task_id, f"Error: {str(e)}")
    
    def execute_task(self, task):
        """Execute a specific task."""
        # Task execution logic
        return f"Task {task.task_id} completed"
```

## Performance Considerations

### 1. Database Queries
- **Efficient Filtering**: Uses indexed queries on status and scheduled_for
- **Limited Results**: Queries return only necessary tasks
- **Ordered Queries**: Uses ordered queries for consistent processing
- **Connection Management**: Properly manages database connections

### 2. Task Processing
- **Batch Processing**: Processes multiple tasks efficiently
- **Status Updates**: Efficient status updates with minimal queries
- **Error Handling**: Graceful error handling without blocking other tasks

### 3. Memory Usage
- **Connection Pooling**: Uses database connection pooling
- **Resource Cleanup**: Properly closes database connections
- **Minimal Memory**: Minimal memory usage for task operations

## Error Handling

### 1. Database Errors
```python
def safe_get_scheduled_tasks():
    """Get scheduled tasks with error handling."""
    try:
        return get_scheduled_tasks()
    except Exception as e:
        print(f"Error retrieving scheduled tasks: {e}")
        return []
```

### 2. Task Execution Errors
```python
def safe_execute_task(task):
    """Execute task with error handling."""
    try:
        mark_in_progress(task.task_id)
        result = execute_task(task)
        mark_completed(task.task_id, result)
        return True
    except Exception as e:
        mark_completed(task.task_id, f"Error: {str(e)}")
        return False
```

### 3. Status Update Errors
```python
def safe_mark_completed(task_id, result=None):
    """Mark task as completed with error handling."""
    try:
        return mark_completed(task_id, result)
    except Exception as e:
        print(f"Error marking task {task_id} as completed: {e}")
        return None
```

## Dependencies

### External Libraries
- **`datetime`**: Date and time handling for scheduling

### Internal Modules
- **`modules.database`**: Database session management
- **`modules.models`**: Task database model

## Testing

### Unit Tests
- Test scheduled task retrieval
- Test approval task retrieval
- Test task status updates
- Test task completion with results
- Test error handling
- Test database connection management

### Integration Tests
- Test with database models
- Test with task scheduler
- Test end-to-end task workflow
- Test approval workflow

## Maintenance

### Regular Tasks
- Monitor task execution performance
- Review task status updates
- Monitor database query performance
- Review error handling and recovery

### Monitoring
- Track task execution success rates
- Monitor task processing performance
- Alert on task execution failures
- Monitor database connection usage

## Future Enhancements

### Planned Features
- **Task Prioritization**: Priority-based task execution
- **Task Dependencies**: Task dependency management
- **Retry Logic**: Automatic retry for failed tasks
- **Task Queues**: Task queue management
- **Distributed Execution**: Distributed task execution

### Performance Improvements
- **Batch Processing**: Batch task processing
- **Connection Pooling**: Enhanced connection pooling
- **Caching**: Task result caching
- **Optimization**: Query optimization
