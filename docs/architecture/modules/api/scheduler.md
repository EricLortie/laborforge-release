# Scheduler API Module

## Overview

The `modules/api/scheduler.py` module provides comprehensive task scheduling functionality for the LaborForge platform. It handles task creation, scheduling, execution, monitoring, and management with support for both system tasks and user-initiated tasks across multiple ecosystems.

## Purpose

This module handles:
- Task creation and scheduling with flexible timing
- System task management and monitoring
- Agent-to-agent messaging and task delegation
- Task execution tracking and status updates
- Ecosystem-specific task operations
- Task priority and category management

## Key Components

### 1. API Router Configuration

```python
router = APIRouter()
```

**Base URL**: `/scheduler`
**Tags**: `["scheduler"]`

### 2. Data Models

#### **TaskCreateRequest Model**
```python
class TaskCreateRequest(BaseModel):
    task_type: str
    name: str
    schedule: str
    priority: str = "normal"
    category: str = "system"
    ecosystem_id: Optional[int] = None
    created_by_user_id: Optional[int] = None
    created_by_agent_id: Optional[int] = None
    target_agent_id: Optional[int] = None
    message_content: Optional[str] = None
    function_name: Optional[str] = None
    function_params: Optional[Dict[str, Any]] = None
    data: Dict[str, Any] = None
```

#### **AgentMessageRequest Model**
```python
class AgentMessageRequest(BaseModel):
    from_agent_id: int
    to_agent_id: int
    message_content: str
    schedule: str
    ecosystem_id: int
    priority: str = "normal"
```

#### **AgentTaskRequest Model**
```python
class AgentTaskRequest(BaseModel):
    from_agent_id: int
    to_agent_id: int
    function_name: str
    function_params: Dict[str, Any]
    schedule: str
    ecosystem_id: int
    priority: str = "normal"
```

### 3. Core API Endpoints

#### **`POST /scheduler/tasks` - Create Task**
**Purpose**: Create a new scheduled task.

**Key Features**:
- **Flexible Scheduling**: Supports cron expressions and interval scheduling
- **Multi-Entity Support**: Tasks can be created by users or agents
- **Ecosystem Isolation**: Tasks are scoped to specific ecosystems
- **Priority Management**: Configurable task priority levels
- **Category Classification**: System vs user task categorization

**Implementation**:
```python
@router.post("/tasks")
async def create_task(
    request: TaskCreateRequest,
    current_user: User = Depends(current_active_user)
):
    """Create a new scheduled task."""
    try:
        # Validate ecosystem access
        if request.ecosystem_id:
            require_ecosystem_membership(current_user, request.ecosystem_id, db)
        
        # Create task
        task = task_scheduler.create_task(
            task_type=request.task_type,
            name=request.name,
            schedule=request.schedule,
            priority=TaskPriority(request.priority),
            category=TaskCategory(request.category),
            ecosystem_id=request.ecosystem_id,
            created_by_user_id=request.created_by_user_id or current_user.id,
            created_by_agent_id=request.created_by_agent_id,
            target_agent_id=request.target_agent_id,
            message_content=request.message_content,
            function_name=request.function_name,
            function_params=request.function_params,
            data=request.data
        )
        
        return {"task_id": task.id, "status": "created"}
```

#### **`POST /scheduler/agent-message` - Schedule Agent Message**
**Purpose**: Schedule a message between agents.

**Key Features**:
- **Agent Communication**: Enables agent-to-agent messaging
- **Scheduled Delivery**: Messages can be scheduled for future delivery
- **Ecosystem Scoping**: Messages are scoped to specific ecosystems
- **Priority Support**: Configurable message priority

**Implementation**:
```python
@router.post("/agent-message")
async def schedule_agent_message(
    request: AgentMessageRequest,
    current_user: User = Depends(current_active_user)
):
    """Schedule a message between agents."""
    # Validate ecosystem access
    require_ecosystem_membership(current_user, request.ecosystem_id, db)
    
    # Create message task
    task = task_scheduler.create_task(
        task_type="agent_message",
        name=f"Message from agent {request.from_agent_id} to {request.to_agent_id}",
        schedule=request.schedule,
        priority=TaskPriority(request.priority),
        category=TaskCategory("agent_communication"),
        ecosystem_id=request.ecosystem_id,
        created_by_user_id=current_user.id,
        from_agent_id=request.from_agent_id,
        to_agent_id=request.to_agent_id,
        message_content=request.message_content
    )
    
    return {"task_id": task.id, "status": "scheduled"}
```

#### **`POST /scheduler/agent-task` - Schedule Agent Task**
**Purpose**: Schedule a function execution task for an agent.

**Key Features**:
- **Function Execution**: Schedules function calls for agents
- **Parameter Passing**: Supports complex parameter structures
- **Agent Delegation**: Enables agent-to-agent task delegation
- **Scheduled Execution**: Tasks can be scheduled for future execution

**Implementation**:
```python
@router.post("/agent-task")
async def schedule_agent_task(
    request: AgentTaskRequest,
    current_user: User = Depends(current_active_user)
):
    """Schedule a function execution task for an agent."""
    # Validate ecosystem access
    require_ecosystem_membership(current_user, request.ecosystem_id, db)
    
    # Create function task
    task = task_scheduler.create_task(
        task_type="agent_function",
        name=f"Function {request.function_name} for agent {request.to_agent_id}",
        schedule=request.schedule,
        priority=TaskPriority(request.priority),
        category=TaskCategory("agent_execution"),
        ecosystem_id=request.ecosystem_id,
        created_by_user_id=current_user.id,
        from_agent_id=request.from_agent_id,
        to_agent_id=request.to_agent_id,
        function_name=request.function_name,
        function_params=request.function_params
    )
    
    return {"task_id": task.id, "status": "scheduled"}
```

#### **`GET /scheduler/tasks` - List Tasks**
**Purpose**: List scheduled tasks with filtering options.

**Key Features**:
- **Ecosystem Filtering**: Filter tasks by ecosystem
- **Status Filtering**: Filter by task status
- **User Filtering**: Filter by task creator
- **Pagination Support**: Efficient pagination for large task lists

**Implementation**:
```python
@router.get("/tasks")
async def list_tasks(
    ecosystem_id: Optional[int] = None,
    status: Optional[str] = None,
    created_by: Optional[int] = None,
    limit: int = 100,
    offset: int = 0,
    current_user: User = Depends(current_active_user)
):
    """List scheduled tasks with filtering options."""
    # Build query filters
    filters = {}
    if ecosystem_id:
        require_ecosystem_membership(current_user, ecosystem_id, db)
        filters["ecosystem_id"] = ecosystem_id
    if status:
        filters["status"] = TaskStatus(status)
    if created_by:
        filters["created_by_user_id"] = created_by
    
    # Get tasks
    tasks = task_scheduler.list_tasks(
        filters=filters,
        limit=limit,
        offset=offset
    )
    
    return {"tasks": tasks, "total": len(tasks)}
```

#### **`GET /scheduler/tasks/{task_id}` - Get Task Details**
**Purpose**: Get detailed information about a specific task.

**Key Features**:
- **Task Details**: Complete task information including execution history
- **Status Tracking**: Current task status and progress
- **Execution Logs**: Task execution history and results
- **Access Control**: Ecosystem-based access control

**Implementation**:
```python
@router.get("/tasks/{task_id}")
async def get_task(
    task_id: str,
    current_user: User = Depends(current_active_user)
):
    """Get detailed information about a specific task."""
    task = task_scheduler.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    
    # Check ecosystem access
    if task.ecosystem_id:
        require_ecosystem_membership(current_user, task.ecosystem_id, db)
    
    return {
        "task": task,
        "execution_history": task_scheduler.get_task_execution_history(task_id),
        "next_run": task_scheduler.get_next_run_time(task_id)
    }
```

#### **`POST /scheduler/tasks/{task_id}/pause` - Pause Task**
**Purpose**: Pause a scheduled task.

**Key Features**:
- **Task Control**: Pause task execution
- **Status Updates**: Update task status to paused
- **Access Control**: Ecosystem-based access control

#### **`POST /scheduler/tasks/{task_id}/resume` - Resume Task**
**Purpose**: Resume a paused task.

**Key Features**:
- **Task Control**: Resume paused task execution
- **Status Updates**: Update task status to active
- **Schedule Validation**: Validate task schedule before resuming

#### **`DELETE /scheduler/tasks/{task_id}` - Delete Task**
**Purpose**: Delete a scheduled task.

**Key Features**:
- **Task Removal**: Permanently delete task
- **Cleanup**: Clean up associated data and logs
- **Access Control**: Ecosystem-based access control

### 4. System Task Management

#### **`POST /scheduler/tasks/system/pause` - Pause System Tasks**
**Purpose**: Pause all system tasks.

**Key Features**:
- **System Control**: Pause all system-level tasks
- **Admin Access**: Requires superuser privileges
- **Bulk Operations**: Efficient bulk task management

#### **`POST /scheduler/tasks/system/resume` - Resume System Tasks**
**Purpose**: Resume all system tasks.

**Key Features**:
- **System Control**: Resume all system-level tasks
- **Admin Access**: Requires superuser privileges
- **Bulk Operations**: Efficient bulk task management

## Integration Patterns

### 1. Task Scheduler Integration
```python
from modules.scheduler import task_scheduler, TaskStatus, TaskPriority, TaskType, TaskCategory

# Create task
task = task_scheduler.create_task(
    task_type=TaskType.SYSTEM,
    name="Data cleanup",
    schedule="0 2 * * *",  # Daily at 2 AM
    priority=TaskPriority.NORMAL,
    category=TaskCategory.MAINTENANCE
)
```

### 2. Ecosystem Integration
```python
from modules.api.utils import require_ecosystem_membership

# Validate ecosystem access
require_ecosystem_membership(user, ecosystem_id, db)
```

### 3. Authentication Integration
```python
from modules.api.auth import current_active_user

# Get current user
user = Depends(current_active_user)
```

## Usage Examples

### 1. Create System Task
```python
import requests

# Create a system maintenance task
task_data = {
    "task_type": "system",
    "name": "Database cleanup",
    "schedule": "0 2 * * *",  # Daily at 2 AM
    "priority": "normal",
    "category": "maintenance",
    "ecosystem_id": 1,
    "function_name": "cleanup_database",
    "function_params": {"retention_days": 30}
}

response = requests.post(
    "/scheduler/tasks",
    json=task_data,
    headers={"Authorization": "Bearer token"}
)
```

### 2. Schedule Agent Message
```python
# Schedule a message between agents
message_data = {
    "from_agent_id": 1,
    "to_agent_id": 2,
    "message_content": "Please process the uploaded documents",
    "schedule": "0 9 * * *",  # Daily at 9 AM
    "ecosystem_id": 1,
    "priority": "normal"
}

response = requests.post(
    "/scheduler/agent-message",
    json=message_data,
    headers={"Authorization": "Bearer token"}
)
```

### 3. List Tasks
```python
# List tasks for an ecosystem
response = requests.get(
    "/scheduler/tasks?ecosystem_id=1&status=active",
    headers={"Authorization": "Bearer token"}
)

tasks = response.json()
print(f"Found {len(tasks['tasks'])} active tasks")
```

### 4. Manage Task
```python
# Pause a task
response = requests.post(
    "/scheduler/tasks/task_123/pause",
    headers={"Authorization": "Bearer token"}
)

# Resume a task
response = requests.post(
    "/scheduler/tasks/task_123/resume",
    headers={"Authorization": "Bearer token"}
)

# Delete a task
response = requests.delete(
    "/scheduler/tasks/task_123",
    headers={"Authorization": "Bearer token"}
)
```

## Configuration

### Task Types
- **system**: System-level tasks (maintenance, cleanup)
- **user**: User-initiated tasks
- **agent_message**: Agent-to-agent messaging
- **agent_function**: Agent function execution

### Task Priorities
- **low**: Low priority tasks
- **normal**: Normal priority tasks (default)
- **high**: High priority tasks
- **urgent**: Urgent priority tasks

### Task Categories
- **system**: System tasks
- **maintenance**: Maintenance tasks
- **agent_communication**: Agent messaging
- **agent_execution**: Agent function execution
- **user**: User-initiated tasks

## Dependencies

- `modules.scheduler`: Core task scheduling functionality
- `modules.api.auth`: Authentication and authorization
- `modules.models`: Database models
- `fastapi`: Web framework
- `pydantic`: Data validation

## Error Handling

The module implements comprehensive error handling for:
- **Task Creation**: Validation errors, scheduling conflicts
- **Access Control**: Ecosystem membership validation
- **Task Management**: Task not found, invalid operations
- **Scheduling**: Invalid cron expressions, scheduling conflicts
- **System Operations**: System task management errors

## Performance Considerations

- **Task Filtering**: Efficient database queries with proper indexing
- **Pagination**: Large task list handling with pagination
- **Bulk Operations**: Efficient system task management
- **Caching**: Task status and execution history caching
- **Async Operations**: Non-blocking task operations
