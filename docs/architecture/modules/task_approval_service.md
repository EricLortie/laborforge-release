# Task Approval Service

## Overview

The Task Approval Service handles task approval workflows including auto-approval for low-risk tasks, agent approval using Judge Agent or Ethicist Agent, and manual approval for high-risk tasks. This module integrates ethical review and provides comprehensive approval management.

## Key Features

- **Multi-level Approval**: Auto-approval, agent approval, and manual approval workflows
- **Agent Integration**: Use Judge Agent or Ethicist Agent for intelligent approval decisions
- **Risk Assessment**: Automatic risk assessment for task approval routing
- **Ecosystem Rules**: Configurable approval rules per ecosystem
- **Ethical Review**: Integration with ethical review processes
- **Audit Trail**: Comprehensive logging of approval decisions

## Core Classes

### TaskApprovalService

Main service class for handling task approval workflows.

#### Initialization

```python
def __init__(self):
    self.logger = get_logger(__name__)
```

**Dependencies:**
- `get_logger`: Logging functionality
- `get_db`: Database session management
- `Task`, `TaskApproval`, `EcosystemTaskApprovalRule`: Database models
- `Agent`, `User`, `Ecosystem`: Related database models

#### Core Methods

##### `process_task_approval(task_id: str, task_type: str, action_type: str, ecosystem_id: int, db: Session) -> Dict[str, Any]`
Process task approval based on ecosystem rules.

**Parameters:**
- `task_id` (str): Task identifier
- `task_type` (str): Type of task (system, agent, ecosystem, business)
- `action_type` (str): Action type (create, update, delete, execute)
- `ecosystem_id` (int): Ecosystem identifier
- `db` (Session): Database session

**Returns:**
- `Dict[str, Any]`: Approval result with status and details

**Example:**
```python
from modules.task_approval_service import TaskApprovalService
from modules.database import get_db

service = TaskApprovalService()

# Process task approval
approval_result = await service.process_task_approval(
    task_id="task_123",
    task_type="agent",
    action_type="execute",
    ecosystem_id=1,
    db=next(get_db())
)

print(f"Approval status: {approval_result['status']}")
print(f"Approval method: {approval_result['approval_method']}")
print(f"Approval reason: {approval_result['reason']}")
```

**Approval Result Format:**
```python
{
    "status": "approved",  # approved, rejected, pending
    "approval_method": "auto",  # auto, agent, manual
    "reason": "Low risk task - auto approved",
    "approved_by": "system",
    "approved_at": "2024-01-01T10:00:00Z",
    "risk_level": "low",
    "approval_rule_id": "rule_123"
}
```

##### `auto_approve_task(task_id: str, task_type: str, action_type: str, ecosystem_id: int, db: Session) -> Dict[str, Any]`
Auto-approve a task based on risk assessment.

**Parameters:**
- `task_id` (str): Task identifier
- `task_type` (str): Type of task
- `action_type` (str): Action type
- `ecosystem_id` (int): Ecosystem identifier
- `db` (Session): Database session

**Returns:**
- `Dict[str, Any]`: Auto-approval result

**Example:**
```python
# Auto-approve task
auto_approval = await service.auto_approve_task(
    task_id="task_123",
    task_type="system",
    action_type="create",
    ecosystem_id=1,
    db=next(get_db())
)

if auto_approval['status'] == 'approved':
    print("Task auto-approved")
else:
    print(f"Task requires manual approval: {auto_approval['reason']}")
```

##### `agent_approve_task(task_id: str, agent_id: int, task_data: Dict[str, Any], db: Session) -> Dict[str, Any]`
Use an agent to approve a task.

**Parameters:**
- `task_id` (str): Task identifier
- `agent_id` (int): Agent identifier (Judge Agent or Ethicist Agent)
- `task_data` (Dict[str, Any]): Task data for approval
- `db` (Session): Database session

**Returns:**
- `Dict[str, Any]`: Agent approval result

**Example:**
```python
# Use Judge Agent for approval
judge_approval = await service.agent_approve_task(
    task_id="task_123",
    agent_id=456,  # Judge Agent ID
    task_data={
        "task_type": "agent",
        "action": "execute",
        "parameters": {"model": "gpt-4", "prompt": "Analyze data"}
    },
    db=next(get_db())
)

print(f"Judge Agent decision: {judge_approval['status']}")
print(f"Reasoning: {judge_approval['reasoning']}")
```

**Agent Approval Format:**
```python
{
    "status": "approved",
    "approval_method": "agent",
    "agent_id": 456,
    "agent_name": "Judge Agent",
    "reasoning": "Task is safe to execute based on ethical guidelines",
    "confidence": 0.85,
    "approved_at": "2024-01-01T10:00:00Z"
}
```

##### `manual_approve_task(task_id: str, user_id: int, approval_decision: str, reason: str, db: Session) -> Dict[str, Any]`
Process manual approval for a task.

**Parameters:**
- `task_id` (str): Task identifier
- `user_id` (int): User identifier who approved/rejected
- `approval_decision` (str): "approved" or "rejected"
- `reason` (str): Reason for the decision
- `db` (Session): Database session

**Returns:**
- `Dict[str, Any]`: Manual approval result

**Example:**
```python
# Manual approval
manual_approval = await service.manual_approve_task(
    task_id="task_123",
    user_id=789,
    approval_decision="approved",
    reason="Task meets all requirements and is safe to execute",
    db=next(get_db())
)

print(f"Manual approval: {manual_approval['status']}")
print(f"Approved by user: {manual_approval['approved_by']}")
```

##### `get_approval_rules(ecosystem_id: int, task_type: str, action_type: str, db: Session) -> Optional[EcosystemTaskApprovalRule]`
Get approval rules for a specific task type and action.

**Parameters:**
- `ecosystem_id` (int): Ecosystem identifier
- `task_type` (str): Task type
- `action_type` (str): Action type
- `db` (Session): Database session

**Returns:**
- `Optional[EcosystemTaskApprovalRule]`: Approval rule or None if not found

**Example:**
```python
# Get approval rules
approval_rule = await service.get_approval_rules(
    ecosystem_id=1,
    task_type="agent",
    action_type="execute",
    db=next(get_db())
)

if approval_rule:
    print(f"Approval method: {approval_rule.approval_method}")
    print(f"Risk threshold: {approval_rule.risk_threshold}")
    print(f"Required agents: {approval_rule.required_agents}")
else:
    print("No approval rules found - using default")
```

## Usage Examples

### Basic Task Approval
```python
from modules.task_approval_service import TaskApprovalService
from modules.database import get_db

service = TaskApprovalService()

# Process task approval
async def approve_task(task_id: str, task_type: str, action_type: str, ecosystem_id: int):
    """Approve a task using the approval service."""
    db = next(get_db())
    
    try:
        approval_result = await service.process_task_approval(
            task_id=task_id,
            task_type=task_type,
            action_type=action_type,
            ecosystem_id=ecosystem_id,
            db=db
        )
        
        print(f"Task {task_id} approval result:")
        print(f"  Status: {approval_result['status']}")
        print(f"  Method: {approval_result['approval_method']}")
        print(f"  Reason: {approval_result['reason']}")
        
        return approval_result
        
    except Exception as e:
        print(f"Approval failed: {e}")
        return None

# Approve a task
result = await approve_task("task_123", "agent", "execute", 1)
```

### Agent-Based Approval
```python
# Use Judge Agent for approval
async def judge_approval(task_id: str, task_data: Dict[str, Any]):
    """Use Judge Agent to approve a task."""
    service = TaskApprovalService()
    db = next(get_db())
    
    # Get Judge Agent ID
    judge_agent = db.query(Agent).filter(
        Agent.name == "Judge Agent",
        Agent.is_platform_agent == True
    ).first()
    
    if not judge_agent:
        print("Judge Agent not found")
        return None
    
    # Get agent approval
    approval = await service.agent_approve_task(
        task_id=task_id,
        agent_id=judge_agent.id,
        task_data=task_data,
        db=db
    )
    
    print(f"Judge Agent decision: {approval['status']}")
    print(f"Reasoning: {approval['reasoning']}")
    
    return approval

# Use Judge Agent
task_data = {
    "task_type": "agent",
    "action": "execute",
    "parameters": {"model": "gpt-4", "prompt": "Analyze user data"}
}

judge_result = await judge_approval("task_123", task_data)
```

### Manual Approval Workflow
```python
# Manual approval workflow
async def manual_approval_workflow(task_id: str, user_id: int):
    """Handle manual approval workflow."""
    service = TaskApprovalService()
    db = next(get_db())
    
    # Get task details
    task = db.query(Task).filter(Task.id == task_id).first()
    if not task:
        print("Task not found")
        return None
    
    # Display task information for review
    print(f"Task Review:")
    print(f"  ID: {task.id}")
    print(f"  Type: {task.task_type}")
    print(f"  Name: {task.name}")
    print(f"  Parameters: {task.parameters}")
    
    # Simulate user decision
    decision = input("Approve this task? (y/n): ")
    reason = input("Reason for decision: ")
    
    if decision.lower() == 'y':
        approval_decision = "approved"
    else:
        approval_decision = "rejected"
    
    # Process manual approval
    approval = await service.manual_approve_task(
        task_id=task_id,
        user_id=user_id,
        approval_decision=approval_decision,
        reason=reason,
        db=db
    )
    
    print(f"Manual approval result: {approval['status']}")
    return approval

# Manual approval
manual_result = await manual_approval_workflow("task_123", 789)
```

### Approval Rule Management
```python
# Manage approval rules
async def manage_approval_rules(ecosystem_id: int):
    """Manage approval rules for an ecosystem."""
    service = TaskApprovalService()
    db = next(get_db())
    
    # Get approval rules for different task types
    task_types = ["system", "agent", "ecosystem", "business"]
    action_types = ["create", "update", "delete", "execute"]
    
    for task_type in task_types:
        for action_type in action_types:
            rule = await service.get_approval_rules(
                ecosystem_id=ecosystem_id,
                task_type=task_type,
                action_type=action_type,
                db=db
            )
            
            if rule:
                print(f"{task_type}/{action_type}: {rule.approval_method}")
            else:
                print(f"{task_type}/{action_type}: No rule (default)")

# Manage rules
await manage_approval_rules(1)
```

## Integration with LaborForge

### Agent System Integration
```python
# The approval service integrates with the agent system
from modules.agents.unified_agent import UnifiedAgent

# Use agents for approval
async def agent_approval_workflow(task_id: str, task_data: Dict[str, Any]):
    """Use agents for task approval."""
    service = TaskApprovalService()
    db = next(get_db())
    
    # Get available approval agents
    approval_agents = db.query(Agent).filter(
        Agent.name.in_(["Judge Agent", "Ethicist Agent"]),
        Agent.is_platform_agent == True
    ).all()
    
    for agent in approval_agents:
        approval = await service.agent_approve_task(
            task_id=task_id,
            agent_id=agent.id,
            task_data=task_data,
            db=db
        )
        
        print(f"{agent.name} decision: {approval['status']}")
        if approval['status'] == 'approved':
            return approval
    
    return None
```

### Database Integration
```python
# The approval service integrates with LaborForge's database
from modules.models import TaskApproval, EcosystemTaskApprovalRule

# Access approval history
def get_approval_history(task_id: str):
    """Get approval history for a task."""
    db = next(get_db())
    try:
        approvals = db.query(TaskApproval).filter(
            TaskApproval.task_id == task_id
        ).order_by(TaskApproval.created_at.desc()).all()
        
        return approvals
    finally:
        db.close()

# Get approval history
history = get_approval_history("task_123")
print(f"Found {len(history)} approval records")
```

### Ecosystem Integration
```python
# The approval service supports multi-tenant ecosystems
def get_ecosystem_approval_rules(ecosystem_id: int):
    """Get all approval rules for an ecosystem."""
    db = next(get_db())
    try:
        rules = db.query(EcosystemTaskApprovalRule).filter(
            EcosystemTaskApprovalRule.ecosystem_id == ecosystem_id
        ).all()
        
        return rules
    finally:
        db.close()

# Get ecosystem rules
rules = get_ecosystem_approval_rules(1)
print(f"Found {len(rules)} approval rules for ecosystem 1")
```

## Performance Considerations

### Approval Processing
- **Async Processing**: All approval operations are async for better performance
- **Database Optimization**: Efficient database queries for approval rules and history
- **Caching**: Cache approval rules to avoid repeated database queries
- **Error Handling**: Robust error handling to prevent approval failures

### Agent Integration
- **Agent Response Time**: Monitor agent response times for approval decisions
- **Fallback Strategies**: Implement fallback strategies when agents are unavailable
- **Resource Management**: Proper resource cleanup after agent interactions

## Error Handling

### Approval Errors
```python
try:
    approval_result = await service.process_task_approval(...)
except Exception as e:
    logger.error(f"Task approval failed: {e}")
    # Handle approval error
```

### Agent Errors
```python
try:
    agent_approval = await service.agent_approve_task(...)
except Exception as e:
    logger.error(f"Agent approval failed: {e}")
    # Fallback to manual approval
```

## Security Considerations

### Approval Security
- **Access Control**: Implement proper access controls for approval operations
- **Audit Logging**: Log all approval decisions and changes
- **Data Validation**: Validate approval data and decisions

### Agent Security
- **Agent Authentication**: Ensure proper agent authentication for approval
- **Input Validation**: Validate agent inputs and responses
- **Output Sanitization**: Sanitize agent outputs before processing

## Dependencies

- `asyncio`: Async programming support
- `typing`: Type hints and annotations
- `datetime`: Date and time operations
- `sqlalchemy.orm.Session`: Database session management
- `sqlalchemy.and_`: Database query functions
- `modules.database.get_db`: Database access
- `modules.models`: Database models
- `modules.api.conversations._generate_agent_response`: Agent response generation
- `modules.logging_utils.get_logger`: Logging functionality
