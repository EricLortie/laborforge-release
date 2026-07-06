# modules/api/tasks.py

from datetime import datetime, timezone
import uuid
from typing import List, Any, Mapping, Optional, Dict

from fastapi import APIRouter, Depends, HTTPException, Query, status, Request
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import Task as ORMTask, User, UserEcosystemMembership, Ecosystem, Agent, EcosystemTaskApprovalRule, TaskApproval
from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_membership_or_superuser, require_ecosystem_membership
from modules.constants import UserEcosystemRole
from modules.api.dependencies import get_ecosystem_id_from_header
from modules.log_handlers_utils import get_logger
from modules.task_approval_service import task_approval_service
from modules.utils.resource_reference import create_resource_reference, get_resource_display_name
# Unified seeding manager removed - using proven import_all_data approach instead

router = APIRouter(prefix="/tasks", tags=["tasks"])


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


class Task(BaseModel):
    task_id: str
    created_by: str
    provider: str
    action_type: str
    description: str
    input_data: dict
    scheduled_for: datetime
    status: str
    requires_approval: bool
    approval_status: str
    dependencies: str
    confidence: float
    result: str

    model_config = ConfigDict(from_attributes=True)


class TaskExecutionHistory(BaseModel):
    """Individual execution attempt record."""
    executed_at: datetime
    status: str
    duration_seconds: Optional[float] = None
    error_message: Optional[str] = None
    retry_count: int
    result_summary: Optional[str] = None


class TaskRelatedData(BaseModel):
    """Related data specific to task type."""
    # Content-related data (for RAG tasks)
    content: Optional[Dict[str, Any]] = None
    
    # Agent-related data
    agent: Optional[Dict[str, Any]] = None
    
    # Ecosystem-related data
    ecosystem: Optional[Dict[str, Any]] = None
    
    # Vector processing specific data
    vector_processing: Optional[Dict[str, Any]] = None
    
    # Custom data for other task types
    custom_data: Optional[Dict[str, Any]] = None


class TaskDetailDTO(BaseModel):
    """Comprehensive task details for detailed view."""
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
    
    # Scheduling details
    schedule: Optional[str] = None
    cron_expression: Optional[str] = None
    timezone: str = "UTC"
    
    # User/Agent context
    created_by_user_id: Optional[int] = None
    created_by_agent_id: Optional[int] = None
    target_agent_id: Optional[int] = None
    
    # Function execution
    function_name: Optional[str] = None
    function_params: Dict[str, Any] = Field(default_factory=dict)
    
    # Execution history
    execution_history: List[TaskExecutionHistory] = Field(default_factory=list)
    
    # Related data (populated based on task type)
    related_data: TaskRelatedData = Field(default_factory=TaskRelatedData)
    
    # Timestamps
    created_at: datetime
    updated_at: datetime
    
    # Resource references
    resource_refs: Optional[Dict[str, Any]] = Field(default_factory=dict)
    display_name: str  # Always present (aliased from description)
    
    model_config = ConfigDict(from_attributes=True)


def _enrich_task_response(task: ORMTask, db: Session, ecosystem_slug: Optional[str] = None) -> Dict[str, Any]:
    """
    Enrich task response with resource references.
    
    Args:
        task: Task model instance
        db: Database session
        ecosystem_slug: Ecosystem slug (will be fetched if not provided)
        
    Returns:
        Dictionary with resource_refs and display_name
    """
    # Get ecosystem slug if not provided
    if not ecosystem_slug and task.ecosystem_id:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == task.ecosystem_id).first()
        if ecosystem:
            ecosystem_slug = ecosystem.slug
    
    # Create resource references
    # Note: Use numeric ID for URL, but include task_id (UUID) in reference
    task_ref = create_resource_reference(
        "task",
        task.id,  # Use numeric ID for URL building
        db,
        ecosystem_slug=ecosystem_slug,
        display_name=task.description[:80] + "..." if len(task.description) > 80 else task.description if task.description else f"Task #{task.id}",
        summary=task.description
    )
    
    agent_ref = None
    if task.target_agent_id:
        agent_ref = create_resource_reference(
            "agent",
            task.target_agent_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
    elif task.created_by_agent_id:
        agent_ref = create_resource_reference(
            "agent",
            task.created_by_agent_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
    
    conversation_ref = None
    if task.source_conversation_id:
        conversation_ref = create_resource_reference(
            "conversation",
            task.source_conversation_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
    
    ecosystem_ref = None
    if task.ecosystem_id:
        ecosystem_ref = create_resource_reference(
            "ecosystem",
            task.ecosystem_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
    
    # Build resource_refs dict
    resource_refs = {}
    if task_ref:
        resource_refs["task"] = task_ref.to_dict()
        # Also include task_id (UUID) in the reference
        resource_refs["task"]["task_id"] = task.task_id
    if agent_ref:
        resource_refs["agent"] = agent_ref.to_dict()
    if conversation_ref:
        resource_refs["conversation"] = conversation_ref.to_dict()
    if ecosystem_ref:
        resource_refs["ecosystem"] = ecosystem_ref.to_dict()
    
    # Get display name
    if task.description:
        display_name = task.description[:80] + "..." if len(task.description) > 80 else task.description
    else:
        display_name = f"Task #{task.id}"
    
    return {
        "resource_refs": resource_refs,
        "display_name": display_name
    }

def list_tasks_for_gui(requires_approval: Optional[bool] = None, db: Session = None):
    """List tasks for GUI without user authentication - shows all tasks"""
    if requires_approval:
        qs = (
            db.query(ORMTask)
            .filter(
                ORMTask.requires_approval == True,
                ORMTask.status == "scheduled",
            )
            .order_by(ORMTask.id)
        )
    else:
        now = datetime.now(timezone.utc)
        qs = (
            db.query(ORMTask)
            .filter(
                ORMTask.status == "scheduled",
                ORMTask.scheduled_for <= now,
            )
            .order_by(ORMTask.id)
        )
    return qs.all()

@router.get("", response_model=List[Task])
def list_tasks(
    requires_approval: Optional[bool] = Query(None),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id_from_header),
    user: User = Depends(current_active_user),
):
    # Check if user is superuser - they can access any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)
    
    if requires_approval:
        qs = (
            db.query(ORMTask)
            .filter(
                ORMTask.requires_approval == True,
                ORMTask.status == "scheduled",
                ORMTask.ecosystem_id == ecosystem_id,
            )
            .order_by(ORMTask.id)
        )
    else:
        now = datetime.now(timezone.utc)
        qs = (
            db.query(ORMTask)
            .filter(
                ORMTask.status == "scheduled",
                ORMTask.scheduled_for <= now,
                ORMTask.ecosystem_id == ecosystem_id,
            )
            .order_by(ORMTask.id)
        )
    return qs.all()

@router.post("", response_model=Task, status_code=status.HTTP_201_CREATED)
def create_task(
    data: TaskCreate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id_from_header),
    user: User = Depends(current_active_user),
):
    # Check if user is superuser - they can create tasks in any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)
    
    tid = str(uuid.uuid4())
    sched_str = data.scheduled_for or datetime.now(timezone.utc).isoformat()
    try:
        sched_dt = datetime.fromisoformat(sched_str)
    except ValueError:
        sched_dt = datetime.now(timezone.utc)
    task = ORMTask(
        task_id=tid,
        created_by=data.created_by,
        provider=data.provider,
        action_type=data.action_type,
        description=data.description,
        input_data=data.input_data,
        scheduled_for=sched_dt,
        status="scheduled",
        requires_approval=data.requires_approval,
        approval_status="",
        dependencies=data.dependencies or "",
        confidence=data.confidence,
        result="",
        ecosystem_id=ecosystem_id,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return task

@router.post(
    "/{task_id}/approve",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "Task not found"}},
)
def approve_task(
    task_id: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id_from_header),
    user: User = Depends(current_active_user),
):
    # Check if user is superuser - they can approve tasks in any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)
    
    task = (
        db.query(ORMTask)
        .filter(ORMTask.task_id == task_id, ORMTask.ecosystem_id == ecosystem_id)
        .one_or_none()
    )
    if not task:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found in this ecosystem")
    task.status = "completed"
    task.result = "approved"
    db.commit()

@router.post(
    "/{task_id}/reject",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "Task not found"}},
)
def reject_task(
    task_id: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id_from_header),
    user: User = Depends(current_active_user),
):
    # Check if user is superuser - they can reject tasks in any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)
    
    task = (
        db.query(ORMTask)
        .filter(ORMTask.task_id == task_id, ORMTask.ecosystem_id == ecosystem_id)
        .one_or_none()
    )
    if not task:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found in this ecosystem")
    task.status = "completed"
    task.result = "rejected"
    db.commit()

# Task Approval API Endpoints

class EcosystemTaskApprovalRuleCreate(BaseModel):
    task_type: str  # "system", "agent", "ecosystem"
    action_type: str  # Specific action like "analytics", "cleanup", etc.
    approval_level: str  # "auto", "agent", "manual"
    approval_agent_id: Optional[int] = None  # Judge Agent, Ethicist Agent, etc.
    system_prompt: Optional[str] = None  # Custom prompt for approval agent
    is_active: bool = True

class EcosystemTaskApprovalRuleUpdate(BaseModel):
    approval_level: Optional[str] = None
    approval_agent_id: Optional[int] = None
    system_prompt: Optional[str] = None
    is_active: Optional[bool] = None

class TaskApprovalResponse(BaseModel):
    task_id: str
    approval_status: str
    approval_level: str
    approval_message: Optional[str] = None
    ethical_review_message: Optional[str] = None
    approved_at: Optional[datetime] = None

@router.get("/ecosystem/{ecosystem_id}/approval-rules", response_model=List[Dict[str, Any]])
async def get_ecosystem_approval_rules(
    ecosystem_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """Get task approval rules for an ecosystem."""
    # Check if user has access to this ecosystem
    user_membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == current_user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id
    ).first()
    
    if not user_membership and not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Access denied to this ecosystem")
    
    rules = db.query(EcosystemTaskApprovalRule).filter(
        EcosystemTaskApprovalRule.ecosystem_id == ecosystem_id
    ).all()
    
    return [
        {
            "id": rule.id,
            "task_type": rule.task_type,
            "action_type": rule.action_type,
            "approval_level": rule.approval_level,
            "approval_agent_id": rule.approval_agent_id,
            "approval_agent_name": rule.approval_agent.name if rule.approval_agent else None,
            "system_prompt": rule.system_prompt,
            "is_active": rule.is_active,
            "created_at": rule.created_at,
            "updated_at": rule.updated_at
        }
        for rule in rules
    ]

@router.post("/ecosystem/{ecosystem_id}/approval-rules", response_model=Dict[str, Any])
async def create_ecosystem_approval_rule(
    ecosystem_id: int,
    rule: EcosystemTaskApprovalRuleCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """Create a new task approval rule for an ecosystem."""
    # Check if user is admin or superuser
    user_membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == current_user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id,
        UserEcosystemMembership.role.in_(UserEcosystemRole.admin_roles())
    ).first()

    if not user_membership and not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Admin access required")

    # Validate ecosystem exists
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    
    # Validate approval agent if specified
    if rule.approval_agent_id:
        agent = db.query(Agent).filter(Agent.id == rule.approval_agent_id).first()
        if not agent:
            raise HTTPException(status_code=404, detail="Approval agent not found")
    
    # Check if rule already exists
    existing_rule = db.query(EcosystemTaskApprovalRule).filter(
        EcosystemTaskApprovalRule.ecosystem_id == ecosystem_id,
        EcosystemTaskApprovalRule.task_type == rule.task_type,
        EcosystemTaskApprovalRule.action_type == rule.action_type
    ).first()
    
    if existing_rule:
        raise HTTPException(status_code=400, detail="Approval rule already exists for this task type and action")
    
    # Create new rule
    new_rule = EcosystemTaskApprovalRule(
        ecosystem_id=ecosystem_id,
        task_type=rule.task_type,
        action_type=rule.action_type,
        approval_level=rule.approval_level,
        approval_agent_id=rule.approval_agent_id,
        system_prompt=rule.system_prompt,
        is_active=rule.is_active
    )
    
    db.add(new_rule)
    db.commit()
    db.refresh(new_rule)
    
    return {
        "id": new_rule.id,
        "ecosystem_id": new_rule.ecosystem_id,
        "task_type": new_rule.task_type,
        "action_type": new_rule.action_type,
        "approval_level": new_rule.approval_level,
        "approval_agent_id": new_rule.approval_agent_id,
        "system_prompt": new_rule.system_prompt,
        "is_active": new_rule.is_active,
        "created_at": new_rule.created_at,
        "updated_at": new_rule.updated_at
    }

@router.put("/ecosystem/{ecosystem_id}/approval-rules/{rule_id}", response_model=Dict[str, Any])
async def update_ecosystem_approval_rule(
    ecosystem_id: int,
    rule_id: int,
    rule_update: EcosystemTaskApprovalRuleUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """Update a task approval rule for an ecosystem."""
    # Check if user is admin or superuser
    user_membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == current_user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id,
        UserEcosystemMembership.role.in_(UserEcosystemRole.admin_roles())
    ).first()

    if not user_membership and not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Admin access required")

    # Get the rule
    rule = db.query(EcosystemTaskApprovalRule).filter(
        EcosystemTaskApprovalRule.id == rule_id,
        EcosystemTaskApprovalRule.ecosystem_id == ecosystem_id
    ).first()

    if not rule:
        raise HTTPException(status_code=404, detail="Approval rule not found")

    # Update fields
    if rule_update.approval_level is not None:
        rule.approval_level = rule_update.approval_level
    if rule_update.approval_agent_id is not None:
        rule.approval_agent_id = rule_update.approval_agent_id
    if rule_update.system_prompt is not None:
        rule.system_prompt = rule_update.system_prompt
    if rule_update.is_active is not None:
        rule.is_active = rule_update.is_active
    
    rule.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(rule)
    
    return {
        "id": rule.id,
        "ecosystem_id": rule.ecosystem_id,
        "task_type": rule.task_type,
        "action_type": rule.action_type,
        "approval_level": rule.approval_level,
        "approval_agent_id": rule.approval_agent_id,
        "system_prompt": rule.system_prompt,
        "is_active": rule.is_active,
        "created_at": rule.created_at,
        "updated_at": rule.updated_at
    }

@router.delete("/ecosystem/{ecosystem_id}/approval-rules/{rule_id}")
async def delete_ecosystem_approval_rule(
    ecosystem_id: int,
    rule_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """Delete a task approval rule for an ecosystem."""
    # Check if user is admin or superuser
    user_membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == current_user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id,
        UserEcosystemMembership.role.in_(UserEcosystemRole.admin_roles())
    ).first()

    if not user_membership and not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Admin access required")

    # Get the rule
    rule = db.query(EcosystemTaskApprovalRule).filter(
        EcosystemTaskApprovalRule.id == rule_id,
        EcosystemTaskApprovalRule.ecosystem_id == ecosystem_id
    ).first()

    if not rule:
        raise HTTPException(status_code=404, detail="Approval rule not found")

    db.delete(rule)
    db.commit()
    
    return {"message": "Approval rule deleted successfully"}

@router.get("/approvals/pending", response_model=List[Dict[str, Any]])
async def get_pending_approvals(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """Get pending task approvals for the current user's ecosystems."""
    # Get user's ecosystems
    user_ecosystems = db.query(UserEcosystemMembership.ecosystem_id).filter(
        UserEcosystemMembership.user_id == current_user.id
    ).all()
    ecosystem_ids = [e.ecosystem_id for e in user_ecosystems]
    
    # Get pending approvals
    pending_approvals = db.query(TaskApproval).filter(
        TaskApproval.approval_status == "pending",
        TaskApproval.ecosystem_id.in_(ecosystem_ids)
    ).all()
    
    return [
        {
            "id": approval.id,
            "task_id": approval.task_id,
            "ecosystem_id": approval.ecosystem_id,
            "approval_status": approval.approval_status,
            "approval_level": approval.approval_level,
            "approval_message": approval.approval_message,
            "ethical_review_message": approval.ethical_review_message,
            "created_at": approval.created_at
        }
        for approval in pending_approvals
    ]

@router.post("/approvals/{task_id}/approve")
async def approve_task(
    task_id: str,
    approval_message: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """Approve a pending task."""
    # Get the task approval
    task_approval = db.query(TaskApproval).filter(TaskApproval.task_id == task_id).first()
    if not task_approval:
        raise HTTPException(status_code=404, detail="Task approval not found")
    
    # Check if user has permission to approve
    user_membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == current_user.id,
        UserEcosystemMembership.ecosystem_id == task_approval.ecosystem_id,
        UserEcosystemMembership.role.in_(UserEcosystemRole.admin_roles())
    ).first()

    if not user_membership and not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Admin access required to approve tasks")
    
    # Update approval
    task_approval.approval_status = "approved"
    task_approval.approval_message = approval_message
    task_approval.approved_by_user_id = current_user.id
    task_approval.approved_at = datetime.now(timezone.utc)
    task_approval.updated_at = datetime.now(timezone.utc)
    
    # Update task status
    task = db.query(ORMTask).filter(ORMTask.task_id == task_id).first()
    if task:
        task.status = "approved"
        task.approval_status = "approved"
    
    db.commit()
    
    return {"message": "Task approved successfully"}

@router.post("/approvals/{task_id}/reject")
async def reject_task(
    task_id: str,
    rejection_message: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """Reject a pending task."""
    # Get the task approval
    task_approval = db.query(TaskApproval).filter(TaskApproval.task_id == task_id).first()
    if not task_approval:
        raise HTTPException(status_code=404, detail="Task approval not found")
    
    # Check if user has permission to reject
    user_membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == current_user.id,
        UserEcosystemMembership.ecosystem_id == task_approval.ecosystem_id,
        UserEcosystemMembership.role.in_(UserEcosystemRole.admin_roles())
    ).first()

    if not user_membership and not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Admin access required to reject tasks")
    
    # Update approval
    task_approval.approval_status = "rejected"
    task_approval.approval_message = rejection_message
    task_approval.approved_by_user_id = current_user.id
    task_approval.approved_at = datetime.now(timezone.utc)
    task_approval.updated_at = datetime.now(timezone.utc)
    
    # Update task status
    task = db.query(ORMTask).filter(ORMTask.task_id == task_id).first()
    if task:
        task.status = "rejected"
        task.approval_status = "rejected"
    
    db.commit()
    
    return {"message": "Task rejected successfully"}

# Seeding endpoints removed - seeding is handled by the reset script using import_all_data


def enrich_task_related_data(task: ORMTask, db: Session) -> TaskRelatedData:
    """Enrich task with related data based on task type."""
    related_data = TaskRelatedData()
    
    try:
        # Get ecosystem data
        if task.ecosystem_id:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == task.ecosystem_id).first()
            if ecosystem:
                related_data.ecosystem = {
                    "id": ecosystem.id,
                    "name": ecosystem.name,
                    "slug": ecosystem.slug,
                    "description": ecosystem.description
                }
        
        # Get agent data
        if task.created_by_agent_id:
            agent = db.query(Agent).filter(Agent.id == task.created_by_agent_id).first()
            if agent:
                related_data.agent = {
                    "id": agent.id,
                    "name": agent.name,
                    "slug": agent.slug,
                    "description": agent.public_description,
                }
        
        # Handle RAG/document processing tasks
        if task.action_type == "rag_document_processing" and task.input_data:
            content_id = task.input_data.get("content_id")
            if content_id:
                from modules.models import Content
                content = db.query(Content).filter(Content.id == content_id).first()
                if content:
                    related_data.content = {
                        "id": content.id,
                        "filename": content.filename,
                        "path": content.path,
                        "uploaded_at": content.uploaded_at.isoformat() if content.uploaded_at else None,
                        "vector_processing_status": content.vector_processing_status,
                        "vector_processed_at": content.vector_processed_at.isoformat() if content.vector_processed_at else None,
                        "vector_processing_error": content.vector_processing_error,
                        "agent_id": content.agent_id,
                        "ecosystem_id": content.ecosystem_id
                    }
                    
                    # Add vector processing specific data
                    related_data.vector_processing = {
                        "chunking_strategy": task.input_data.get("chunking_strategy", "smart"),
                        "chunk_size": task.input_data.get("chunk_size"),
                        "chunk_overlap": task.input_data.get("chunk_overlap"),
                        "collection_name": task.input_data.get("collection_name"),
                        "embedding_model": task.provider,  # This is the vector provider
                        "processing_stage": _determine_processing_stage(task, content)
                    }
        
        # Handle other task types here as needed
        # Example: agent tasks, system maintenance tasks, etc.
        
    except Exception as e:
        # Log error but don't fail the entire request
        logger = get_logger(__name__)
        logger.warning(f"Error enriching task {task.task_id} related data: {e}")
    
    return related_data


def _determine_processing_stage(task: ORMTask, content) -> str:
    """Determine the current processing stage for RAG tasks."""
    if task.status == "completed":
        return "completed"
    elif task.status == "failed":
        return "failed"
    elif task.status == "running":
        return "processing"
    elif content.vector_processing_status == "pending":
        return "queued"
    elif content.vector_processing_status == "processing":
        return "processing"
    else:
        return "scheduled"


def parse_execution_history(task: ORMTask) -> List[TaskExecutionHistory]:
    """Parse execution history from task's execution_history JSON field."""
    if not task.execution_history:
        return []
    
    history = []
    for entry in task.execution_history:
        history.append(TaskExecutionHistory(
            executed_at=datetime.fromisoformat(entry.get("executed_at", datetime.now(timezone.utc).isoformat())),
            status=entry.get("status", "unknown"),
            duration_seconds=entry.get("duration_seconds"),
            error_message=entry.get("error_message"),
            retry_count=entry.get("retry_count", 0),
            result_summary=entry.get("result_summary")
        ))
    
    return history


@router.get("/{task_id}/detail", response_model=TaskDetailDTO)
async def get_task_detail(
    task_id: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id_from_header),
    user: User = Depends(current_active_user),
):
    """Get comprehensive task details with related data."""
    # Get ecosystem slug for enrichment
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    ecosystem_slug = ecosystem.slug if ecosystem else None
    # Check if user is superuser - they can access any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)
    
    # Get the task
    task = db.query(ORMTask).filter(
        ORMTask.task_id == task_id,
        ORMTask.ecosystem_id == ecosystem_id
    ).first()
    
    if not task:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found")
    
    # Enrich with related data
    related_data = enrich_task_related_data(task, db)
    
    # Parse execution history
    execution_history = parse_execution_history(task)
    
    # Enrich with resource references
    enrichment = _enrich_task_response(task, db, ecosystem_slug)
    
    # Create comprehensive response
    task_detail = TaskDetailDTO(
        id=task.id,
        task_id=task.task_id,
        created_by=task.created_by,
        provider=task.provider,
        action_type=task.action_type,
        description=task.description,
        input_data=task.input_data or {},
        result=task.result,
        status=task.status,
        priority=task.priority,
        task_type=task.task_type,
        task_category=task.task_category,
        scheduled_for=task.scheduled_for,
        last_run=task.last_run,
        next_run=task.next_run,
        requires_approval=task.requires_approval,
        approval_status=task.approval_status or "",
        dependencies=task.dependencies or "",
        confidence=task.confidence,
        retry_count=task.retry_count or 0,
        max_retries=task.max_retries or 3,
        retry_delay=task.retry_delay or 300,
        execution_timeout=task.execution_timeout or 3600,
        error=task.error,
        last_error=task.last_error,
        schedule=task.schedule,
        cron_expression=task.cron_expression,
        timezone=task.timezone or "UTC",
        created_by_user_id=task.created_by_user_id,
        created_by_agent_id=task.created_by_agent_id,
        target_agent_id=task.target_agent_id,
        function_name=task.function_name,
        function_params=task.function_params or {},
        execution_history=execution_history,
        related_data=related_data,
        created_at=task.created_at,
        updated_at=task.updated_at,
        # Resource references
        resource_refs=enrichment["resource_refs"],
        display_name=enrichment["display_name"]
    )
    
    return task_detail


# =============================================================================
# TENANT-CONFIGURABLE TASK SCHEDULING ENDPOINTS
# =============================================================================
# See Phase 7 of Pre-Launch Code Refactoring Plan

from modules.services.task_scheduling_service import TaskSchedulingService
from modules.models import (
    PlatformTaskDefinition,
    EcosystemTaskConfig,
    EcosystemTaskPolicy,
)


class PlatformTaskDTO(BaseModel):
    """Platform task definition for API response."""
    id: int
    task_name: str
    display_name: str
    description: Optional[str]
    category: str
    default_schedule: str
    default_queue: str
    default_priority: int
    is_overridable: bool
    is_disableable: bool
    is_critical: bool
    requires_agent: bool
    requires_llm: bool

    model_config = ConfigDict(from_attributes=True)


class EffectiveScheduleDTO(BaseModel):
    """Effective schedule after cascade resolution."""
    schedule: str
    queue: str
    priority: int
    enabled: bool
    config: Dict[str, Any]
    source: str  # "ecosystem", "admin", "default"
    task_name: str


class EcosystemTaskConfigDTO(BaseModel):
    """Ecosystem task configuration."""
    id: int
    ecosystem_id: int
    platform_task_id: int
    platform_task_name: Optional[str]
    enabled: bool
    schedule_override: Optional[str]
    priority_override: Optional[int]
    config_json: Optional[Dict[str, Any]]

    model_config = ConfigDict(from_attributes=True)


class EcosystemTaskConfigUpdate(BaseModel):
    """Request body for updating ecosystem task config."""
    enabled: Optional[bool] = None
    schedule_override: Optional[str] = None
    priority_override: Optional[int] = None
    config_json: Optional[Dict[str, Any]] = None


class EcosystemTaskPolicyDTO(BaseModel):
    """Ecosystem task policy."""
    id: int
    ecosystem_id: int
    max_concurrent_tasks: int
    max_tasks_per_hour: int
    agent_can_create_tasks: bool
    agent_max_tasks_per_day: int
    agent_max_pending_tasks: int
    require_approval_for_cross_agent: bool
    allowed_windows: Optional[List[Dict[str, Any]]]
    blackout_windows: Optional[List[Dict[str, Any]]]

    model_config = ConfigDict(from_attributes=True)


class EcosystemTaskPolicyUpdate(BaseModel):
    """Request body for updating ecosystem task policy."""
    max_concurrent_tasks: Optional[int] = None
    max_tasks_per_hour: Optional[int] = None
    agent_can_create_tasks: Optional[bool] = None
    agent_max_tasks_per_day: Optional[int] = None
    agent_max_pending_tasks: Optional[int] = None
    require_approval_for_cross_agent: Optional[bool] = None
    allowed_windows: Optional[List[Dict[str, Any]]] = None
    blackout_windows: Optional[List[Dict[str, Any]]] = None


# ---------------------------------------------------------------------------
# Platform Task Endpoints
# ---------------------------------------------------------------------------

@router.get("/platform", response_model=List[PlatformTaskDTO])
async def list_platform_tasks(
    category: Optional[str] = None,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id_from_header),
    user: User = Depends(current_active_user),
):
    """List all platform task definitions."""
    require_ecosystem_membership(db, user, ecosystem_id)
    service = TaskSchedulingService(db, ecosystem_id, user.id)
    tasks = service.list_platform_tasks(category=category)
    return [PlatformTaskDTO.model_validate(t) for t in tasks]


@router.get("/platform/{task_name}", response_model=EffectiveScheduleDTO)
async def get_platform_task_effective_config(
    task_name: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id_from_header),
    user: User = Depends(current_active_user),
):
    """Get effective configuration for a platform task after cascade resolution."""
    require_ecosystem_membership(db, user, ecosystem_id)
    service = TaskSchedulingService(db, ecosystem_id, user.id)
    effective = service.get_effective_schedule(task_name)
    if not effective:
        raise HTTPException(status_code=404, detail=f"Platform task '{task_name}' not found")
    return EffectiveScheduleDTO(
        schedule=effective.schedule,
        queue=effective.queue,
        priority=effective.priority,
        enabled=effective.enabled,
        config=effective.config,
        source=effective.source,
        task_name=effective.task_name,
    )


@router.put("/platform/{task_name}/config", response_model=EcosystemTaskConfigDTO)
async def update_platform_task_config(
    task_name: str,
    config: EcosystemTaskConfigUpdate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id_from_header),
    user: User = Depends(current_active_user),
):
    """Update ecosystem override for a platform task. Requires admin role."""
    # Check admin access
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id,
    ).first()
    if not membership or (membership.role not in [UserEcosystemRole.ADMIN, UserEcosystemRole.OWNER] and not user.is_superuser):
        raise HTTPException(status_code=403, detail="Admin access required")

    service = TaskSchedulingService(db, ecosystem_id, user.id)
    result, error = service.update_ecosystem_task_config(
        task_name=task_name,
        enabled=config.enabled,
        schedule_override=config.schedule_override,
        priority_override=config.priority_override,
        config_json=config.config_json,
    )
    if error:
        raise HTTPException(status_code=400, detail=error)
    return EcosystemTaskConfigDTO.model_validate(result)


@router.post("/platform/{task_name}/enable")
async def enable_platform_task(
    task_name: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id_from_header),
    user: User = Depends(current_active_user),
):
    """Enable a platform task for this ecosystem."""
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id,
    ).first()
    if not membership or (membership.role not in [UserEcosystemRole.ADMIN, UserEcosystemRole.OWNER] and not user.is_superuser):
        raise HTTPException(status_code=403, detail="Admin access required")

    service = TaskSchedulingService(db, ecosystem_id, user.id)
    result, error = service.update_ecosystem_task_config(task_name=task_name, enabled=True)
    if error:
        raise HTTPException(status_code=400, detail=error)
    return {"status": "enabled", "task_name": task_name}


@router.post("/platform/{task_name}/disable")
async def disable_platform_task(
    task_name: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id_from_header),
    user: User = Depends(current_active_user),
):
    """Disable a platform task for this ecosystem."""
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id,
    ).first()
    if not membership or (membership.role not in [UserEcosystemRole.ADMIN, UserEcosystemRole.OWNER] and not user.is_superuser):
        raise HTTPException(status_code=403, detail="Admin access required")

    service = TaskSchedulingService(db, ecosystem_id, user.id)
    result, error = service.update_ecosystem_task_config(task_name=task_name, enabled=False)
    if error:
        raise HTTPException(status_code=400, detail=error)
    return {"status": "disabled", "task_name": task_name}


# ---------------------------------------------------------------------------
# Ecosystem Task Policy Endpoints
# ---------------------------------------------------------------------------

@router.get("/policy", response_model=Optional[EcosystemTaskPolicyDTO])
async def get_ecosystem_task_policy(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id_from_header),
    user: User = Depends(current_active_user),
):
    """Get ecosystem task policy."""
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id,
    ).first()
    if not membership or (membership.role not in [UserEcosystemRole.ADMIN, UserEcosystemRole.OWNER] and not user.is_superuser):
        raise HTTPException(status_code=403, detail="Admin access required")

    service = TaskSchedulingService(db, ecosystem_id, user.id)
    policy = service.get_ecosystem_policy()
    if not policy:
        return None
    return EcosystemTaskPolicyDTO.model_validate(policy)


@router.put("/policy", response_model=EcosystemTaskPolicyDTO)
async def update_ecosystem_task_policy(
    policy_update: EcosystemTaskPolicyUpdate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_ecosystem_id_from_header),
    user: User = Depends(current_active_user),
):
    """Update ecosystem task policy."""
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id,
    ).first()
    if not membership or (membership.role not in [UserEcosystemRole.ADMIN, UserEcosystemRole.OWNER] and not user.is_superuser):
        raise HTTPException(status_code=403, detail="Admin access required")

    service = TaskSchedulingService(db, ecosystem_id, user.id)
    policy = service.update_ecosystem_policy(**policy_update.model_dump(exclude_unset=True))
    return EcosystemTaskPolicyDTO.model_validate(policy)


# ---------------------------------------------------------------------------
# Agent Scheduled Tasks Endpoints
# ---------------------------------------------------------------------------

# NOTE: The /scheduled HTTP routes (list, detail, approve, reject) and
# their backing AgentScheduledTaskDTO / AgentScheduledTaskCreate DTOs
# were removed as part of the §6.4 retirement in
# docs/architecture/SCHEDULING_AUDIT_AND_CLEANUP.md. No client called
# them; the per-agent scheduling use case is served by the generic
# `tasks` table via the dispatcher in modules/tasks/scheduled_tasks.py.
# Approval gating for ad-hoc agent-task creation, when needed, belongs
# on the `task_approvals` table (purpose-built state machine).
