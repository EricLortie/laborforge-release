# Tasks API Module

## Overview

The `modules/api/tasks.py` module provides comprehensive task management functionality for the LaborForge platform. It handles task creation, approval workflows, scheduling, execution tracking, and ecosystem-specific task operations with full access control and approval system integration.

## Purpose

This module handles:
- Task creation and management
- Task approval workflows and rules
- Task scheduling and execution
- Ecosystem-specific task operations
- Task approval service integration
- Comprehensive task tracking and analytics
- Task-related data enrichment

## Key Components

### 1. API Router Configuration

```python
router = APIRouter(prefix="/tasks", tags=["tasks"])
```

### 2. Data Models

#### **TaskCreate Model**
```python
class TaskCreate(BaseModel):
    created_by: str
    provider: str
    action_type: str
    description: str
    input_data: Mapping[str, Any] = Field(default_factory=dict)
    scheduled_for: Optional[datetime] = None
    requires_approval: bool = False
    dependencies: Optional[str] = ""
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
```

#### **TaskDetailDTO Model**
```python
class TaskDetailDTO(BaseModel):
    # Core task information
    id: int
    task_id: str
    created_by: str
    provider: str
    action_type: str
    description: str
    input_data: Dict[str, Any]
    result: Optional[str] = None
    
    # Status and scheduling
    status: str
    priority: str
    task_type: str
    task_category: str
    scheduled_for: datetime
    last_run: Optional[datetime] = None
    next_run: Optional[datetime] = None
    
    # Approval and dependencies
    requires_approval: bool
    approval_status: str
    dependencies: str
    confidence: float
    
    # Execution tracking
    retry_count: int
    max_retries: int
    retry_delay: int
    execution_timeout: int
    error: Optional[str] = None
    last_error: Optional[str] = None
    
    # Related data
    related_data: TaskRelatedData = Field(default_factory=TaskRelatedData)
    execution_history: List[TaskExecutionHistory] = Field(default_factory=list)
```

### 3. Core API Endpoints

#### **`GET /tasks` - List Tasks**
**Purpose**: List tasks with optional approval filtering.

**Key Features**:
- Ecosystem isolation
- Approval status filtering
- User access control
- Scheduled task filtering

#### **`POST /tasks` - Create Task**
**Purpose**: Create a new task with validation.

**Key Features**:
- Task validation and creation
- Ecosystem assignment
- Approval requirement handling
- Dependency management

#### **`POST /tasks/{task_id}/approve` - Approve Task**
**Purpose**: Approve a pending task.

**Key Features**:
- Task approval workflow
- Status updates
- Access control validation

#### **`POST /tasks/{task_id}/reject` - Reject Task**
**Purpose**: Reject a pending task.

**Key Features**:
- Task rejection workflow
- Status updates
- Access control validation

### 4. Task Approval System

#### **`GET /tasks/ecosystem/{ecosystem_id}/approval-rules` - Get Approval Rules**
**Purpose**: Get task approval rules for an ecosystem.

#### **`POST /tasks/ecosystem/{ecosystem_id}/approval-rules` - Create Approval Rule**
**Purpose**: Create a new task approval rule for an ecosystem.

#### **`PUT /tasks/ecosystem/{ecosystem_id}/approval-rules/{rule_id}` - Update Approval Rule**
**Purpose**: Update a task approval rule for an ecosystem.

#### **`DELETE /tasks/ecosystem/{ecosystem_id}/approval-rules/{rule_id}` - Delete Approval Rule**
**Purpose**: Delete a task approval rule for an ecosystem.

### 5. Task Approval Management

#### **`GET /tasks/approvals/pending` - Get Pending Approvals**
**Purpose**: Get pending task approvals for the current user's ecosystems.

#### **`POST /tasks/approvals/{task_id}/approve` - Approve Task**
**Purpose**: Approve a pending task with approval message.

#### **`POST /tasks/approvals/{task_id}/reject` - Reject Task**
**Purpose**: Reject a pending task with rejection message.

### 6. Task Detail and Analytics

#### **`GET /tasks/{task_id}/detail` - Get Task Detail**
**Purpose**: Get comprehensive task details with related data.

**Key Features**:
- Comprehensive task information
- Related data enrichment
- Execution history
- Ecosystem context

## Integration with Other Modules

### 1. Database Models
```python
from modules.models import (
    Task as ORMTask, User, UserEcosystemMembership, Ecosystem, Agent, 
    EcosystemTaskApprovalRule, TaskApproval
)
```

### 2. Task Scheduling
```python
from modules.scheduler import task_scheduler
```

### 3. Task Approval Service
```python
from modules.task_approval_service import task_approval_service
```

### 4. Authentication
```python
from modules.api.auth import current_active_user
```

### 5. Utilities
```python
from .utils import get_current_ecosystem_id_dependency, require_ecosystem_membership
```

## Usage Examples

### 1. Create Task
```python
import requests

task_data = {
    "created_by": "user123",
    "provider": "openai",
    "action_type": "content_processing",
    "description": "Process uploaded document",
    "input_data": {"file_id": "file123"},
    "requires_approval": True,
    "confidence": 0.8
}
response = requests.post("/tasks", json=task_data)
task = response.json()
```

### 2. Get Task Detail
```python
import requests

response = requests.get("/tasks/task123/detail")
task_detail = response.json()

print(f"Task: {task_detail['description']}")
print(f"Status: {task_detail['status']}")
print(f"Approval Status: {task_detail['approval_status']}")
print(f"Related Data: {task_detail['related_data']}")
```

### 3. Approve Task
```python
import requests

response = requests.post("/tasks/task123/approve")
result = response.json()
print(f"Approval Result: {result}")
```

### 4. Get Pending Approvals
```python
import requests

response = requests.get("/tasks/approvals/pending")
approvals = response.json()

for approval in approvals:
    print(f"Task {approval['task_id']}: {approval['approval_status']}")
```

## Performance Considerations

### 1. Database Optimization
- Efficient queries with proper indexing
- Connection management
- Transaction handling

### 2. Task Processing
- Asynchronous task execution
- Retry mechanisms
- Timeout handling

### 3. Approval Workflow
- Efficient approval rule evaluation
- Caching of approval rules
- Batch approval processing

## Security Considerations

### 1. Access Control
- Ecosystem isolation
- User permission validation
- Admin access requirements

### 2. Task Security
- Input validation
- Approval workflow enforcement
- Audit logging

### 3. Data Protection
- Sensitive data handling
- API key protection
- Error information sanitization

## Dependencies

### External Libraries
- **`fastapi`**: Web framework and API routing
- **`sqlalchemy`**: Database ORM
- **`pydantic`**: Data validation
- **`uuid`**: Unique identifier generation

### Internal Modules
- **`modules.scheduler`**: Task scheduling
- **`modules.task_approval_service`**: Task approval
- **`modules.api.auth`**: Authentication
- **`modules.models`**: Database models

## Future Enhancements

### Planned Features
- **Advanced Scheduling**: More sophisticated scheduling options
- **Task Dependencies**: Complex task dependency management
- **Real-time Updates**: Real-time task status updates
- **Task Templates**: Predefined task templates
- **Advanced Analytics**: Enhanced task analytics and reporting
