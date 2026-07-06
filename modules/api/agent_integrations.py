"""
Agent Integrations API

CRUD operations for agent integration bindings (calendar, project, email).
Allows configuring which resources specific agents can access
with granular permissions.
"""

from typing import List, Dict, Any, Optional
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, status, Query
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import (
    Agent,
    AgentCalendarBinding,
    AgentProjectBinding,
    AgentEmailBinding,
    AgentCommunicationBinding,
    CalendarProvider,
    ProjectProvider,
    EmailProvider,
    CommunicationProvider,
    User,
)
from modules.api.auth import current_active_user
from modules.api.agents import get_current_ecosystem_id, require_ecosystem_membership
from modules.log_handlers_utils import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/agent-integrations", tags=["agent_integrations"])


# ============================================================
# PYDANTIC SCHEMAS - CALENDAR BINDINGS
# ============================================================

class CalendarBindingBase(BaseModel):
    """Base schema for calendar binding"""
    calendar_provider_id: int = Field(..., description="Ecosystem calendar provider ID")
    provider_override_id: Optional[int] = Field(None, description="Agent-specific provider override ID")
    calendar_id: str = Field(default="primary", description="Calendar ID (e.g., 'primary' or email)")
    calendar_name: Optional[str] = Field(None, description="Display name for the calendar")
    can_read: bool = Field(default=True)
    can_write: bool = Field(default=True)
    can_delete: bool = Field(default=False)
    can_manage_attendees: bool = Field(default=True)
    is_primary: bool = Field(default=False, description="Whether this is the agent's primary calendar")
    binding_config: Dict[str, Any] = Field(default_factory=dict)


class CalendarBindingCreate(CalendarBindingBase):
    """Schema for creating a calendar binding"""
    pass


class CalendarBindingUpdate(BaseModel):
    """Schema for updating a calendar binding"""
    provider_override_id: Optional[int] = None
    calendar_id: Optional[str] = None
    calendar_name: Optional[str] = None
    can_read: Optional[bool] = None
    can_write: Optional[bool] = None
    can_delete: Optional[bool] = None
    can_manage_attendees: Optional[bool] = None
    is_primary: Optional[bool] = None
    binding_config: Optional[Dict[str, Any]] = None


class CalendarBindingRead(CalendarBindingBase):
    """Schema for reading a calendar binding"""
    id: int
    agent_id: int
    provider_name: Optional[str] = None
    is_agent_specific: bool = False
    oauth_status: str = "unknown"
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ============================================================
# PYDANTIC SCHEMAS - PROJECT BINDINGS
# ============================================================

class ProjectBindingBase(BaseModel):
    """Base schema for project binding"""
    project_provider_id: int = Field(..., description="Ecosystem project provider ID")
    provider_override_id: Optional[int] = Field(None, description="Agent-specific provider override ID")
    project_id: str = Field(..., description="Project/team ID in the provider")
    project_name: Optional[str] = Field(None, description="Display name for the project")
    project_key: Optional[str] = Field(None, description="Short project key (e.g., 'ENG')")
    can_read: bool = Field(default=True)
    can_create: bool = Field(default=True)
    can_update: bool = Field(default=True)
    can_delete: bool = Field(default=False)
    can_assign: bool = Field(default=True)
    can_transition: bool = Field(default=True)
    can_comment: bool = Field(default=True)
    is_primary: bool = Field(default=False, description="Whether this is the agent's primary project")
    binding_config: Dict[str, Any] = Field(default_factory=dict)


class ProjectBindingCreate(ProjectBindingBase):
    """Schema for creating a project binding"""
    pass


class ProjectBindingUpdate(BaseModel):
    """Schema for updating a project binding"""
    provider_override_id: Optional[int] = None
    project_id: Optional[str] = None
    project_name: Optional[str] = None
    project_key: Optional[str] = None
    can_read: Optional[bool] = None
    can_create: Optional[bool] = None
    can_update: Optional[bool] = None
    can_delete: Optional[bool] = None
    can_assign: Optional[bool] = None
    can_transition: Optional[bool] = None
    can_comment: Optional[bool] = None
    is_primary: Optional[bool] = None
    binding_config: Optional[Dict[str, Any]] = None


class ProjectBindingRead(ProjectBindingBase):
    """Schema for reading a project binding"""
    id: int
    agent_id: int
    provider_name: Optional[str] = None
    is_agent_specific: bool = False
    oauth_status: str = "unknown"
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ============================================================
# PYDANTIC SCHEMAS - EMAIL BINDINGS
# ============================================================

class EmailBindingBase(BaseModel):
    """Base schema for email binding"""
    email_provider_id: int = Field(..., description="Ecosystem email provider ID")
    provider_override_id: Optional[int] = Field(None, description="Agent-specific provider override ID")
    mailbox_id: str = Field(default="inbox", description="Mailbox ID (e.g., 'inbox', email address, or folder ID)")
    mailbox_name: Optional[str] = Field(None, description="Display name for the mailbox")
    email_address: Optional[str] = Field(None, description="Email address for the mailbox")
    can_read: bool = Field(default=True)
    can_send: bool = Field(default=True)
    can_reply: bool = Field(default=True)
    can_forward: bool = Field(default=False)
    can_delete: bool = Field(default=False)
    can_manage_labels: bool = Field(default=True)
    can_manage_drafts: bool = Field(default=True)
    is_primary: bool = Field(default=False, description="Whether this is the agent's primary email")
    binding_config: Dict[str, Any] = Field(default_factory=dict)


class EmailBindingCreate(EmailBindingBase):
    """Schema for creating an email binding"""
    pass


class EmailBindingUpdate(BaseModel):
    """Schema for updating an email binding"""
    provider_override_id: Optional[int] = None
    mailbox_id: Optional[str] = None
    mailbox_name: Optional[str] = None
    email_address: Optional[str] = None
    can_read: Optional[bool] = None
    can_send: Optional[bool] = None
    can_reply: Optional[bool] = None
    can_forward: Optional[bool] = None
    can_delete: Optional[bool] = None
    can_manage_labels: Optional[bool] = None
    can_manage_drafts: Optional[bool] = None
    is_primary: Optional[bool] = None
    binding_config: Optional[Dict[str, Any]] = None


class EmailBindingRead(EmailBindingBase):
    """Schema for reading an email binding"""
    id: int
    agent_id: int
    provider_name: Optional[str] = None
    provider_display_name: Optional[str] = None
    supports_inbound: bool = False
    oauth_status: str = "unknown"
    connected_account_id: Optional[int] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ============================================================
# PYDANTIC SCHEMAS - COMMUNICATION BINDINGS
# ============================================================

class CommunicationBindingBase(BaseModel):
    """Base schema for communication binding"""
    communication_provider_id: int = Field(..., description="Ecosystem communication provider ID")
    provider_override_id: Optional[int] = Field(None, description="Agent-specific provider override ID")
    channel_id: str = Field(..., description="Channel ID (Slack channel, DM, etc.)")
    channel_name: Optional[str] = Field(None, description="Display name for the channel")
    channel_type: Optional[str] = Field(None, description="channel, dm, group, thread")
    workspace_id: Optional[str] = Field(None, description="Workspace/team identifier")
    can_read: bool = Field(default=True)
    can_post: bool = Field(default=True)
    can_reply: bool = Field(default=True)
    can_react: bool = Field(default=False)
    can_mention: bool = Field(default=False)
    can_upload: bool = Field(default=False)
    can_manage_threads: bool = Field(default=False)
    is_primary: bool = Field(default=False, description="Whether this is the agent's primary channel")
    binding_config: Dict[str, Any] = Field(default_factory=dict)


class CommunicationBindingCreate(CommunicationBindingBase):
    """Schema for creating a communication binding"""
    pass


class CommunicationBindingUpdate(BaseModel):
    """Schema for updating a communication binding"""
    provider_override_id: Optional[int] = None
    channel_id: Optional[str] = None
    channel_name: Optional[str] = None
    channel_type: Optional[str] = None
    workspace_id: Optional[str] = None
    can_read: Optional[bool] = None
    can_post: Optional[bool] = None
    can_reply: Optional[bool] = None
    can_react: Optional[bool] = None
    can_mention: Optional[bool] = None
    can_upload: Optional[bool] = None
    can_manage_threads: Optional[bool] = None
    is_primary: Optional[bool] = None
    binding_config: Optional[Dict[str, Any]] = None


class CommunicationBindingRead(CommunicationBindingBase):
    """Schema for reading a communication binding"""
    id: int
    agent_id: int
    provider_name: Optional[str] = None
    is_agent_specific: bool = False
    oauth_status: str = "unknown"
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

# ============================================================
# UTILITY FUNCTIONS
# ============================================================

def _require_admin_or_superuser(db: Session, user: User, ecosystem_id: int):
    """Check if user is superuser or ecosystem admin"""
    if user.is_superuser:
        return True
    return require_ecosystem_membership(db, user, ecosystem_id)


def _get_agent_or_404(db: Session, agent_id: int, ecosystem_id: int) -> Agent:
    """Get agent or raise 404"""
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id,
    ).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    return agent


def _enrich_calendar_binding(binding: AgentCalendarBinding, db: Session) -> Dict[str, Any]:
    """Add provider info to calendar binding"""
    provider_id = binding.provider_override_id or binding.calendar_provider_id
    provider = db.query(CalendarProvider).filter(CalendarProvider.id == provider_id).first()

    return {
        "id": binding.id,
        "agent_id": binding.agent_id,
        "calendar_provider_id": binding.calendar_provider_id,
        "provider_override_id": binding.provider_override_id,
        "calendar_id": binding.calendar_id,
        "calendar_name": binding.calendar_name,
        "can_read": binding.can_read,
        "can_write": binding.can_write,
        "can_delete": binding.can_delete,
        "can_manage_attendees": binding.can_manage_attendees,
        "is_primary": binding.is_primary,
        "binding_config": binding.binding_config or {},
        "provider_name": provider.provider_name if provider else None,
        "is_agent_specific": provider.is_agent_specific if provider else False,
        "oauth_status": provider.oauth_status if provider else "unknown",
        "created_at": binding.created_at,
        "updated_at": binding.updated_at,
    }


def _enrich_project_binding(binding: AgentProjectBinding, db: Session) -> Dict[str, Any]:
    """Add provider info to project binding"""
    provider_id = binding.provider_override_id or binding.project_provider_id
    provider = db.query(ProjectProvider).filter(ProjectProvider.id == provider_id).first()

    return {
        "id": binding.id,
        "agent_id": binding.agent_id,
        "project_provider_id": binding.project_provider_id,
        "provider_override_id": binding.provider_override_id,
        "project_id": binding.project_id,
        "project_name": binding.project_name,
        "project_key": binding.project_key,
        "can_read": binding.can_read,
        "can_create": binding.can_create,
        "can_update": binding.can_update,
        "can_delete": binding.can_delete,
        "can_assign": binding.can_assign,
        "can_transition": binding.can_transition,
        "can_comment": binding.can_comment,
        "is_primary": binding.is_primary,
        "binding_config": binding.binding_config or {},
        "provider_name": provider.provider_name if provider else None,
        "is_agent_specific": provider.is_agent_specific if provider else False,
        "oauth_status": provider.oauth_status if provider else "unknown",
        "created_at": binding.created_at,
        "updated_at": binding.updated_at,
    }


def _enrich_email_binding(binding: AgentEmailBinding, db: Session) -> Dict[str, Any]:
    """Add provider info to email binding"""
    provider_id = binding.provider_override_id or binding.email_provider_id
    provider = db.query(EmailProvider).filter(EmailProvider.id == provider_id).first()

    return {
        "id": binding.id,
        "agent_id": binding.agent_id,
        "email_provider_id": binding.email_provider_id,
        "provider_override_id": binding.provider_override_id,
        "mailbox_id": binding.mailbox_id,
        "mailbox_name": binding.mailbox_name,
        "email_address": binding.email_address,
        "can_read": binding.can_read,
        "can_send": binding.can_send,
        "can_reply": binding.can_reply,
        "can_forward": binding.can_forward,
        "can_delete": binding.can_delete,
        "can_manage_labels": binding.can_manage_labels,
        "can_manage_drafts": binding.can_manage_drafts,
        "is_primary": binding.is_primary,
        "binding_config": binding.binding_config or {},
        "provider_name": provider.provider_name if provider else None,
        "provider_display_name": provider.display_name if provider else None,
        "supports_inbound": provider.supports_inbound if provider else False,
        "oauth_status": provider.oauth_status if provider else "unknown",
        "connected_account_id": provider.connected_account_id if provider else None,
        "created_at": binding.created_at,
        "updated_at": binding.updated_at,
    }


def _enrich_communication_binding(binding: AgentCommunicationBinding, db: Session) -> Dict[str, Any]:
    """Add provider info to communication binding"""
    provider_id = binding.provider_override_id or binding.communication_provider_id
    provider = db.query(CommunicationProvider).filter(CommunicationProvider.id == provider_id).first()

    return {
        "id": binding.id,
        "agent_id": binding.agent_id,
        "communication_provider_id": binding.communication_provider_id,
        "provider_override_id": binding.provider_override_id,
        "channel_id": binding.channel_id,
        "channel_name": binding.channel_name,
        "channel_type": binding.channel_type,
        "workspace_id": binding.workspace_id,
        "can_read": binding.can_read,
        "can_post": binding.can_post,
        "can_reply": binding.can_reply,
        "can_react": binding.can_react,
        "can_mention": binding.can_mention,
        "can_upload": binding.can_upload,
        "can_manage_threads": binding.can_manage_threads,
        "is_primary": binding.is_primary,
        "binding_config": binding.binding_config or {},
        "provider_name": provider.provider_name if provider else None,
        "is_agent_specific": provider.is_agent_specific if provider else False,
        "oauth_status": provider.oauth_status if provider else "unknown",
        "created_at": binding.created_at,
        "updated_at": binding.updated_at,
    }


# ============================================================
# CALENDAR BINDING ENDPOINTS
# ============================================================

@router.get(
    "/agents/{agent_id}/calendars",
    response_model=List[CalendarBindingRead],
    summary="List calendar bindings for an agent"
)
async def list_agent_calendar_bindings(
    agent_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Get all calendar bindings for an agent."""
    _require_admin_or_superuser(db, user, ecosystem_id)
    _get_agent_or_404(db, agent_id, ecosystem_id)

    bindings = db.query(AgentCalendarBinding).filter(
        AgentCalendarBinding.agent_id == agent_id,
    ).order_by(AgentCalendarBinding.is_primary.desc(), AgentCalendarBinding.created_at).all()

    return [CalendarBindingRead(**_enrich_calendar_binding(b, db)) for b in bindings]


@router.post(
    "/agents/{agent_id}/calendars",
    response_model=CalendarBindingRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create calendar binding for an agent"
)
async def create_agent_calendar_binding(
    agent_id: int,
    payload: CalendarBindingCreate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Create a new calendar binding for an agent."""
    _require_admin_or_superuser(db, user, ecosystem_id)
    _get_agent_or_404(db, agent_id, ecosystem_id)

    # Verify provider exists in ecosystem
    provider = db.query(CalendarProvider).filter(
        CalendarProvider.id == payload.calendar_provider_id,
        CalendarProvider.ecosystem_id == ecosystem_id,
    ).first()
    if not provider:
        raise HTTPException(status_code=400, detail="Calendar provider not found in ecosystem")

    # Check for duplicate binding
    existing = db.query(AgentCalendarBinding).filter(
        AgentCalendarBinding.agent_id == agent_id,
        AgentCalendarBinding.calendar_provider_id == payload.calendar_provider_id,
        AgentCalendarBinding.calendar_id == payload.calendar_id,
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail="Binding already exists for this calendar")

    # If setting as primary, unset any existing primary
    if payload.is_primary:
        db.query(AgentCalendarBinding).filter(
            AgentCalendarBinding.agent_id == agent_id,
            AgentCalendarBinding.is_primary == True,
        ).update({"is_primary": False})

    binding = AgentCalendarBinding(
        agent_id=agent_id,
        calendar_provider_id=payload.calendar_provider_id,
        provider_override_id=payload.provider_override_id,
        calendar_id=payload.calendar_id,
        calendar_name=payload.calendar_name,
        can_read=payload.can_read,
        can_write=payload.can_write,
        can_delete=payload.can_delete,
        can_manage_attendees=payload.can_manage_attendees,
        is_primary=payload.is_primary,
        binding_config=payload.binding_config,
    )

    db.add(binding)
    db.commit()
    db.refresh(binding)

    logger.info(f"Calendar binding created for agent {agent_id}: {payload.calendar_id}")

    return CalendarBindingRead(**_enrich_calendar_binding(binding, db))


@router.get(
    "/agents/{agent_id}/calendars/{binding_id}",
    response_model=CalendarBindingRead,
    summary="Get a specific calendar binding"
)
async def get_agent_calendar_binding(
    agent_id: int,
    binding_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Get details of a specific calendar binding."""
    _require_admin_or_superuser(db, user, ecosystem_id)
    _get_agent_or_404(db, agent_id, ecosystem_id)

    binding = db.query(AgentCalendarBinding).filter(
        AgentCalendarBinding.id == binding_id,
        AgentCalendarBinding.agent_id == agent_id,
    ).first()

    if not binding:
        raise HTTPException(status_code=404, detail="Calendar binding not found")

    return CalendarBindingRead(**_enrich_calendar_binding(binding, db))


@router.put(
    "/agents/{agent_id}/calendars/{binding_id}",
    response_model=CalendarBindingRead,
    summary="Update a calendar binding"
)
async def update_agent_calendar_binding(
    agent_id: int,
    binding_id: int,
    payload: CalendarBindingUpdate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Update a calendar binding."""
    _require_admin_or_superuser(db, user, ecosystem_id)
    _get_agent_or_404(db, agent_id, ecosystem_id)

    binding = db.query(AgentCalendarBinding).filter(
        AgentCalendarBinding.id == binding_id,
        AgentCalendarBinding.agent_id == agent_id,
    ).first()

    if not binding:
        raise HTTPException(status_code=404, detail="Calendar binding not found")

    # If setting as primary, unset any existing primary
    if payload.is_primary and not binding.is_primary:
        db.query(AgentCalendarBinding).filter(
            AgentCalendarBinding.agent_id == agent_id,
            AgentCalendarBinding.is_primary == True,
            AgentCalendarBinding.id != binding_id,
        ).update({"is_primary": False})

    update_data = payload.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(binding, field, value)

    db.commit()
    db.refresh(binding)

    logger.info(f"Calendar binding updated for agent {agent_id}: {binding_id}")

    return CalendarBindingRead(**_enrich_calendar_binding(binding, db))


@router.delete(
    "/agents/{agent_id}/calendars/{binding_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a calendar binding"
)
async def delete_agent_calendar_binding(
    agent_id: int,
    binding_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Delete a calendar binding."""
    _require_admin_or_superuser(db, user, ecosystem_id)
    _get_agent_or_404(db, agent_id, ecosystem_id)

    binding = db.query(AgentCalendarBinding).filter(
        AgentCalendarBinding.id == binding_id,
        AgentCalendarBinding.agent_id == agent_id,
    ).first()

    if not binding:
        raise HTTPException(status_code=404, detail="Calendar binding not found")

    db.delete(binding)
    db.commit()

    logger.info(f"Calendar binding deleted for agent {agent_id}: {binding_id}")

    return None


# ============================================================
# PROJECT BINDING ENDPOINTS
# ============================================================

@router.get(
    "/agents/{agent_id}/projects",
    response_model=List[ProjectBindingRead],
    summary="List project bindings for an agent"
)
async def list_agent_project_bindings(
    agent_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Get all project bindings for an agent."""
    _require_admin_or_superuser(db, user, ecosystem_id)
    _get_agent_or_404(db, agent_id, ecosystem_id)

    bindings = db.query(AgentProjectBinding).filter(
        AgentProjectBinding.agent_id == agent_id,
    ).order_by(AgentProjectBinding.is_primary.desc(), AgentProjectBinding.created_at).all()

    return [ProjectBindingRead(**_enrich_project_binding(b, db)) for b in bindings]


@router.post(
    "/agents/{agent_id}/projects",
    response_model=ProjectBindingRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create project binding for an agent"
)
async def create_agent_project_binding(
    agent_id: int,
    payload: ProjectBindingCreate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Create a new project binding for an agent."""
    _require_admin_or_superuser(db, user, ecosystem_id)
    _get_agent_or_404(db, agent_id, ecosystem_id)

    # Verify provider exists in ecosystem
    provider = db.query(ProjectProvider).filter(
        ProjectProvider.id == payload.project_provider_id,
        ProjectProvider.ecosystem_id == ecosystem_id,
    ).first()
    if not provider:
        raise HTTPException(status_code=400, detail="Project provider not found in ecosystem")

    # Check for duplicate binding
    existing = db.query(AgentProjectBinding).filter(
        AgentProjectBinding.agent_id == agent_id,
        AgentProjectBinding.project_provider_id == payload.project_provider_id,
        AgentProjectBinding.project_id == payload.project_id,
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail="Binding already exists for this project")

    # If setting as primary, unset any existing primary
    if payload.is_primary:
        db.query(AgentProjectBinding).filter(
            AgentProjectBinding.agent_id == agent_id,
            AgentProjectBinding.is_primary == True,
        ).update({"is_primary": False})

    binding = AgentProjectBinding(
        agent_id=agent_id,
        project_provider_id=payload.project_provider_id,
        provider_override_id=payload.provider_override_id,
        project_id=payload.project_id,
        project_name=payload.project_name,
        project_key=payload.project_key,
        can_read=payload.can_read,
        can_create=payload.can_create,
        can_update=payload.can_update,
        can_delete=payload.can_delete,
        can_assign=payload.can_assign,
        can_transition=payload.can_transition,
        can_comment=payload.can_comment,
        is_primary=payload.is_primary,
        binding_config=payload.binding_config,
    )

    db.add(binding)
    db.commit()
    db.refresh(binding)

    logger.info(f"Project binding created for agent {agent_id}: {payload.project_id}")

    return ProjectBindingRead(**_enrich_project_binding(binding, db))


@router.get(
    "/agents/{agent_id}/projects/{binding_id}",
    response_model=ProjectBindingRead,
    summary="Get a specific project binding"
)
async def get_agent_project_binding(
    agent_id: int,
    binding_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Get details of a specific project binding."""
    _require_admin_or_superuser(db, user, ecosystem_id)
    _get_agent_or_404(db, agent_id, ecosystem_id)

    binding = db.query(AgentProjectBinding).filter(
        AgentProjectBinding.id == binding_id,
        AgentProjectBinding.agent_id == agent_id,
    ).first()

    if not binding:
        raise HTTPException(status_code=404, detail="Project binding not found")

    return ProjectBindingRead(**_enrich_project_binding(binding, db))


@router.put(
    "/agents/{agent_id}/projects/{binding_id}",
    response_model=ProjectBindingRead,
    summary="Update a project binding"
)
async def update_agent_project_binding(
    agent_id: int,
    binding_id: int,
    payload: ProjectBindingUpdate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Update a project binding."""
    _require_admin_or_superuser(db, user, ecosystem_id)
    _get_agent_or_404(db, agent_id, ecosystem_id)

    binding = db.query(AgentProjectBinding).filter(
        AgentProjectBinding.id == binding_id,
        AgentProjectBinding.agent_id == agent_id,
    ).first()

    if not binding:
        raise HTTPException(status_code=404, detail="Project binding not found")

    # If setting as primary, unset any existing primary
    if payload.is_primary and not binding.is_primary:
        db.query(AgentProjectBinding).filter(
            AgentProjectBinding.agent_id == agent_id,
            AgentProjectBinding.is_primary == True,
            AgentProjectBinding.id != binding_id,
        ).update({"is_primary": False})

    update_data = payload.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(binding, field, value)

    db.commit()
    db.refresh(binding)

    logger.info(f"Project binding updated for agent {agent_id}: {binding_id}")

    return ProjectBindingRead(**_enrich_project_binding(binding, db))


@router.delete(
    "/agents/{agent_id}/projects/{binding_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a project binding"
)
async def delete_agent_project_binding(
    agent_id: int,
    binding_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Delete a project binding."""
    _require_admin_or_superuser(db, user, ecosystem_id)
    _get_agent_or_404(db, agent_id, ecosystem_id)

    binding = db.query(AgentProjectBinding).filter(
        AgentProjectBinding.id == binding_id,
        AgentProjectBinding.agent_id == agent_id,
    ).first()

    if not binding:
        raise HTTPException(status_code=404, detail="Project binding not found")

    db.delete(binding)
    db.commit()

    logger.info(f"Project binding deleted for agent {agent_id}: {binding_id}")

    return None


# ============================================================
# EMAIL BINDING ENDPOINTS
# ============================================================

@router.get(
    "/agents/{agent_id}/emails",
    response_model=List[EmailBindingRead],
    summary="List email bindings for an agent"
)
async def list_agent_email_bindings(
    agent_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Get all email bindings for an agent."""
    _require_admin_or_superuser(db, user, ecosystem_id)
    _get_agent_or_404(db, agent_id, ecosystem_id)

    bindings = db.query(AgentEmailBinding).filter(
        AgentEmailBinding.agent_id == agent_id,
    ).order_by(AgentEmailBinding.is_primary.desc(), AgentEmailBinding.created_at).all()

    return [EmailBindingRead(**_enrich_email_binding(b, db)) for b in bindings]


@router.post(
    "/agents/{agent_id}/emails",
    response_model=EmailBindingRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create email binding for an agent"
)
async def create_agent_email_binding(
    agent_id: int,
    payload: EmailBindingCreate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Create a new email binding for an agent."""
    _require_admin_or_superuser(db, user, ecosystem_id)
    _get_agent_or_404(db, agent_id, ecosystem_id)

    # Verify provider exists in ecosystem
    provider = db.query(EmailProvider).filter(
        EmailProvider.id == payload.email_provider_id,
        EmailProvider.ecosystem_id == ecosystem_id,
    ).first()
    if not provider:
        raise HTTPException(status_code=400, detail="Email provider not found in ecosystem")

    # Check for duplicate binding
    existing = db.query(AgentEmailBinding).filter(
        AgentEmailBinding.agent_id == agent_id,
        AgentEmailBinding.email_provider_id == payload.email_provider_id,
        AgentEmailBinding.mailbox_id == payload.mailbox_id,
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail="Binding already exists for this mailbox")

    # If setting as primary, unset any existing primary
    if payload.is_primary:
        db.query(AgentEmailBinding).filter(
            AgentEmailBinding.agent_id == agent_id,
            AgentEmailBinding.is_primary == True,
        ).update({"is_primary": False})

    binding = AgentEmailBinding(
        agent_id=agent_id,
        email_provider_id=payload.email_provider_id,
        provider_override_id=payload.provider_override_id,
        mailbox_id=payload.mailbox_id,
        mailbox_name=payload.mailbox_name,
        email_address=payload.email_address,
        can_read=payload.can_read,
        can_send=payload.can_send,
        can_reply=payload.can_reply,
        can_forward=payload.can_forward,
        can_delete=payload.can_delete,
        can_manage_labels=payload.can_manage_labels,
        can_manage_drafts=payload.can_manage_drafts,
        is_primary=payload.is_primary,
        binding_config=payload.binding_config,
    )

    db.add(binding)
    db.commit()
    db.refresh(binding)

    logger.info(f"Email binding created for agent {agent_id}: {payload.mailbox_id}")

    return EmailBindingRead(**_enrich_email_binding(binding, db))


@router.get(
    "/agents/{agent_id}/emails/{binding_id}",
    response_model=EmailBindingRead,
    summary="Get a specific email binding"
)
async def get_agent_email_binding(
    agent_id: int,
    binding_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Get details of a specific email binding."""
    _require_admin_or_superuser(db, user, ecosystem_id)
    _get_agent_or_404(db, agent_id, ecosystem_id)

    binding = db.query(AgentEmailBinding).filter(
        AgentEmailBinding.id == binding_id,
        AgentEmailBinding.agent_id == agent_id,
    ).first()

    if not binding:
        raise HTTPException(status_code=404, detail="Email binding not found")

    return EmailBindingRead(**_enrich_email_binding(binding, db))


@router.put(
    "/agents/{agent_id}/emails/{binding_id}",
    response_model=EmailBindingRead,
    summary="Update an email binding"
)
async def update_agent_email_binding(
    agent_id: int,
    binding_id: int,
    payload: EmailBindingUpdate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Update an email binding."""
    _require_admin_or_superuser(db, user, ecosystem_id)
    _get_agent_or_404(db, agent_id, ecosystem_id)

    binding = db.query(AgentEmailBinding).filter(
        AgentEmailBinding.id == binding_id,
        AgentEmailBinding.agent_id == agent_id,
    ).first()

    if not binding:
        raise HTTPException(status_code=404, detail="Email binding not found")

    # If setting as primary, unset any existing primary
    if payload.is_primary and not binding.is_primary:
        db.query(AgentEmailBinding).filter(
            AgentEmailBinding.agent_id == agent_id,
            AgentEmailBinding.is_primary == True,
            AgentEmailBinding.id != binding_id,
        ).update({"is_primary": False})

    update_data = payload.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(binding, field, value)

    db.commit()
    db.refresh(binding)

    logger.info(f"Email binding updated for agent {agent_id}: {binding_id}")

    return EmailBindingRead(**_enrich_email_binding(binding, db))


@router.delete(
    "/agents/{agent_id}/emails/{binding_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an email binding"
)
async def delete_agent_email_binding(
    agent_id: int,
    binding_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Delete an email binding."""
    _require_admin_or_superuser(db, user, ecosystem_id)
    _get_agent_or_404(db, agent_id, ecosystem_id)

    binding = db.query(AgentEmailBinding).filter(
        AgentEmailBinding.id == binding_id,
        AgentEmailBinding.agent_id == agent_id,
    ).first()

    if not binding:
        raise HTTPException(status_code=404, detail="Email binding not found")

    db.delete(binding)
    db.commit()

    logger.info(f"Email binding deleted for agent {agent_id}: {binding_id}")

    return None


# ============================================================
# INBOX PROVISIONING (service-backed, idempotent)
# ============================================================
# The email-binding CRUD above writes AgentEmailBinding rows directly. These
# two endpoints instead go through AgentInboxProvisioningService — the same
# path the seed/reconcile flow uses — so they resolve the provider's sending
# domain, handle local-part collisions, sync Agent.email, and are idempotent.
# This is the runtime answer to "add email to an existing agent."

class InboxProvisionRequest(BaseModel):
    """Request to provision (or look up) an agent's inbox."""
    mode: str = Field(default="compose", description="'compose' (<local>@<provider-domain>) or 'external' (bind an existing address)")
    local_part: Optional[str] = Field(None, description="Compose mode: defaults to the agent slug")
    address: Optional[str] = Field(None, description="External mode: the existing address to bind (required for external)")
    email_provider_id: Optional[int] = Field(None, description="Explicit provider id; else 'provider' name; else the ecosystem default")
    provider: Optional[str] = Field(None, description="Provider display_name or provider_name (alternative to email_provider_id)")
    mailbox_name: Optional[str] = Field(None, description="Display label for the binding")
    primary: bool = Field(default=True)


@router.post(
    "/agents/{agent_id}/inbox",
    response_model=EmailBindingRead,
    status_code=status.HTTP_201_CREATED,
    summary="Provision (idempotently) an addressable inbox for an agent",
)
async def provision_agent_inbox_endpoint(
    agent_id: int,
    payload: InboxProvisionRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Provision an inbox via AgentInboxProvisioningService.

    Idempotent: re-provisioning an agent already bound to the resolved
    provider returns the existing binding. Operator-only.
    """
    _require_admin_or_superuser(db, user, ecosystem_id)
    _get_agent_or_404(db, agent_id, ecosystem_id)

    from modules.services.agent_inbox_provisioning_service import (
        AgentInboxProvisioningService,
        AgentInboxProvisioningError,
    )
    from modules.agents.email_inbox_intent import (
        normalize_email_inbox_intent,
        EmailInboxIntentError,
    )

    raw: Dict[str, Any] = {"mode": payload.mode, "primary": payload.primary}
    if payload.local_part:
        raw["local_part"] = payload.local_part
    if payload.address:
        raw["address"] = payload.address
    if payload.provider:
        raw["provider"] = payload.provider
    if payload.mailbox_name:
        raw["mailbox_name"] = payload.mailbox_name

    try:
        intent = normalize_email_inbox_intent(raw) or {"mode": "compose", "primary": payload.primary}
        # Numeric provider id is an operator selector, threaded in after
        # normalization (it isn't a declarative authoring field).
        if payload.email_provider_id is not None:
            intent["email_provider_id"] = payload.email_provider_id
        info = AgentInboxProvisioningService(db, ecosystem_id).provision_from_intent(agent_id, intent)
    except EmailInboxIntentError as e:
        raise HTTPException(status_code=400, detail=f"Invalid inbox request: {e}")
    except AgentInboxProvisioningError as e:
        raise HTTPException(status_code=400, detail=str(e))

    binding = db.query(AgentEmailBinding).filter(AgentEmailBinding.id == info.binding_id).first()
    if not binding:
        raise HTTPException(status_code=500, detail="Provisioning reported success but the binding was not found")
    logger.info(
        "Provisioned inbox for agent %d via API: %s (binding=%d, new=%s)",
        agent_id, info.email_address, info.binding_id, info.newly_provisioned,
    )
    return EmailBindingRead(**_enrich_email_binding(binding, db))


@router.get(
    "/agents/{agent_id}/inbox",
    response_model=Optional[EmailBindingRead],
    summary="Get an agent's primary inbox binding (or null)",
)
async def get_agent_inbox_endpoint(
    agent_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Return the agent's primary inbox binding, or ``null`` if none exists."""
    _require_admin_or_superuser(db, user, ecosystem_id)
    _get_agent_or_404(db, agent_id, ecosystem_id)

    from modules.services.agent_inbox_provisioning_service import AgentInboxProvisioningService

    info = AgentInboxProvisioningService(db, ecosystem_id).get_agent_inbox(agent_id)
    if info is None:
        return None
    binding = db.query(AgentEmailBinding).filter(AgentEmailBinding.id == info.binding_id).first()
    if binding is None:
        return None
    return EmailBindingRead(**_enrich_email_binding(binding, db))


# ============================================================
# COMMUNICATION BINDING ENDPOINTS
# ============================================================

@router.get(
    "/agents/{agent_id}/communications",
    response_model=List[CommunicationBindingRead],
    summary="List communication bindings for an agent"
)
async def list_agent_communication_bindings(
    agent_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    _require_admin_or_superuser(db, user, ecosystem_id)
    _get_agent_or_404(db, agent_id, ecosystem_id)

    bindings = db.query(AgentCommunicationBinding).filter(
        AgentCommunicationBinding.agent_id == agent_id,
    ).order_by(AgentCommunicationBinding.is_primary.desc(), AgentCommunicationBinding.created_at).all()

    return [CommunicationBindingRead(**_enrich_communication_binding(b, db)) for b in bindings]


@router.post(
    "/agents/{agent_id}/communications",
    response_model=CommunicationBindingRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a communication binding"
)
async def create_agent_communication_binding(
    agent_id: int,
    payload: CommunicationBindingCreate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    _require_admin_or_superuser(db, user, ecosystem_id)
    _get_agent_or_404(db, agent_id, ecosystem_id)

    provider = db.query(CommunicationProvider).filter(
        CommunicationProvider.id == payload.communication_provider_id,
        CommunicationProvider.ecosystem_id == ecosystem_id,
    ).first()
    if not provider:
        raise HTTPException(status_code=404, detail="Communication provider not found")

    existing = db.query(AgentCommunicationBinding).filter(
        AgentCommunicationBinding.agent_id == agent_id,
        AgentCommunicationBinding.communication_provider_id == payload.communication_provider_id,
        AgentCommunicationBinding.channel_id == payload.channel_id,
    ).first()
    if existing:
        return CommunicationBindingRead(**_enrich_communication_binding(existing, db))

    if payload.is_primary:
        db.query(AgentCommunicationBinding).filter(
            AgentCommunicationBinding.agent_id == agent_id,
            AgentCommunicationBinding.is_primary == True,
        ).update({"is_primary": False})

    binding = AgentCommunicationBinding(
        agent_id=agent_id,
        communication_provider_id=payload.communication_provider_id,
        provider_override_id=payload.provider_override_id,
        channel_id=payload.channel_id,
        channel_name=payload.channel_name,
        channel_type=payload.channel_type,
        workspace_id=payload.workspace_id,
        can_read=payload.can_read,
        can_post=payload.can_post,
        can_reply=payload.can_reply,
        can_react=payload.can_react,
        can_mention=payload.can_mention,
        can_upload=payload.can_upload,
        can_manage_threads=payload.can_manage_threads,
        is_primary=payload.is_primary,
        binding_config=payload.binding_config or {},
    )
    db.add(binding)
    db.commit()
    db.refresh(binding)

    return CommunicationBindingRead(**_enrich_communication_binding(binding, db))


@router.put(
    "/agents/{agent_id}/communications/{binding_id}",
    response_model=CommunicationBindingRead,
    summary="Update a communication binding"
)
async def update_agent_communication_binding(
    agent_id: int,
    binding_id: int,
    payload: CommunicationBindingUpdate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    _require_admin_or_superuser(db, user, ecosystem_id)
    _get_agent_or_404(db, agent_id, ecosystem_id)

    binding = db.query(AgentCommunicationBinding).filter(
        AgentCommunicationBinding.id == binding_id,
        AgentCommunicationBinding.agent_id == agent_id,
    ).first()
    if not binding:
        raise HTTPException(status_code=404, detail="Communication binding not found")

    if payload.is_primary:
        db.query(AgentCommunicationBinding).filter(
            AgentCommunicationBinding.agent_id == agent_id,
            AgentCommunicationBinding.is_primary == True,
            AgentCommunicationBinding.id != binding_id,
        ).update({"is_primary": False})

    update_data = payload.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(binding, key, value)

    db.add(binding)
    db.commit()
    db.refresh(binding)

    return CommunicationBindingRead(**_enrich_communication_binding(binding, db))


@router.delete(
    "/agents/{agent_id}/communications/{binding_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a communication binding"
)
async def delete_agent_communication_binding(
    agent_id: int,
    binding_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    _require_admin_or_superuser(db, user, ecosystem_id)
    _get_agent_or_404(db, agent_id, ecosystem_id)

    binding = db.query(AgentCommunicationBinding).filter(
        AgentCommunicationBinding.id == binding_id,
        AgentCommunicationBinding.agent_id == agent_id,
    ).first()
    if not binding:
        raise HTTPException(status_code=404, detail="Communication binding not found")

    db.delete(binding)
    db.commit()

    logger.info("Communication binding deleted for agent %s: %s", agent_id, binding_id)
    return None

# ============================================================
# INTEGRATION SUMMARY ENDPOINTS
# ============================================================

@router.get(
    "/agents/{agent_id}/summary",
    summary="Get integration summary for an agent"
)
async def get_agent_integration_summary(
    agent_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Get a summary of all integrations configured for an agent."""
    _require_admin_or_superuser(db, user, ecosystem_id)
    agent = _get_agent_or_404(db, agent_id, ecosystem_id)

    # Get calendar bindings
    calendar_bindings = db.query(AgentCalendarBinding).filter(
        AgentCalendarBinding.agent_id == agent_id,
    ).all()

    # Get project bindings
    project_bindings = db.query(AgentProjectBinding).filter(
        AgentProjectBinding.agent_id == agent_id,
    ).all()

    # Get email bindings
    email_bindings = db.query(AgentEmailBinding).filter(
        AgentEmailBinding.agent_id == agent_id,
    ).all()

    # Get communication bindings
    communication_bindings = db.query(AgentCommunicationBinding).filter(
        AgentCommunicationBinding.agent_id == agent_id,
    ).all()

    # Get agent-specific providers
    agent_calendar_providers = db.query(CalendarProvider).filter(
        CalendarProvider.ecosystem_id == ecosystem_id,
        CalendarProvider.agent_id == agent_id,
    ).all()

    agent_project_providers = db.query(ProjectProvider).filter(
        ProjectProvider.ecosystem_id == ecosystem_id,
        ProjectProvider.agent_id == agent_id,
    ).all()

    agent_communication_providers = db.query(CommunicationProvider).filter(
        CommunicationProvider.ecosystem_id == ecosystem_id,
        CommunicationProvider.agent_id == agent_id,
    ).all()

    return {
        "agent_id": agent_id,
        "agent_name": agent.name,
        "calendar": {
            "bindings_count": len(calendar_bindings),
            "has_primary": any(b.is_primary for b in calendar_bindings),
            "agent_specific_providers": len(agent_calendar_providers),
            "bindings": [_enrich_calendar_binding(b, db) for b in calendar_bindings],
        },
        "projects": {
            "bindings_count": len(project_bindings),
            "has_primary": any(b.is_primary for b in project_bindings),
            "agent_specific_providers": len(agent_project_providers),
            "bindings": [_enrich_project_binding(b, db) for b in project_bindings],
        },
        "email": {
            "bindings_count": len(email_bindings),
            "has_primary": any(b.is_primary for b in email_bindings),
            "bindings": [_enrich_email_binding(b, db) for b in email_bindings],
        },
        "communication": {
            "bindings_count": len(communication_bindings),
            "has_primary": any(b.is_primary for b in communication_bindings),
            "agent_specific_providers": len(agent_communication_providers),
            "bindings": [_enrich_communication_binding(b, db) for b in communication_bindings],
        },
    }


@router.get(
    "/ecosystem/providers",
    summary="List all ecosystem integration providers"
)
async def list_ecosystem_providers(
    include_agent_specific: bool = Query(False, description="Include agent-specific providers"),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """List all integration providers available in the ecosystem."""
    _require_admin_or_superuser(db, user, ecosystem_id)

    # Get calendar providers
    calendar_query = db.query(CalendarProvider).filter(
        CalendarProvider.ecosystem_id == ecosystem_id,
    )
    if not include_agent_specific:
        calendar_query = calendar_query.filter(CalendarProvider.agent_id == None)

    calendar_providers = calendar_query.all()

    # Get project providers
    project_query = db.query(ProjectProvider).filter(
        ProjectProvider.ecosystem_id == ecosystem_id,
    )
    if not include_agent_specific:
        project_query = project_query.filter(ProjectProvider.agent_id == None)

    project_providers = project_query.all()

    # Get email providers (email providers don't have agent_id, they're always ecosystem-level)
    email_providers = db.query(EmailProvider).filter(
        EmailProvider.ecosystem_id == ecosystem_id,
    ).all()

    communication_query = db.query(CommunicationProvider).filter(
        CommunicationProvider.ecosystem_id == ecosystem_id,
    )
    if not include_agent_specific:
        communication_query = communication_query.filter(CommunicationProvider.agent_id == None)
    communication_providers = communication_query.all()

    return {
        "calendar_providers": [
            {
                "id": p.id,
                "provider_name": p.provider_name,
                "is_active": p.is_active,
                "is_default": p.is_default,
                "oauth_status": p.oauth_status,
                "agent_id": p.agent_id,
                "is_agent_specific": p.is_agent_specific,
            }
            for p in calendar_providers
        ],
        "project_providers": [
            {
                "id": p.id,
                "provider_name": p.provider_name,
                "is_active": p.is_active,
                "is_default": p.is_default,
                "oauth_status": p.oauth_status,
                "agent_id": p.agent_id,
                "is_agent_specific": p.is_agent_specific,
            }
            for p in project_providers
        ],
        "email_providers": [
            {
                "id": p.id,
                "provider_name": p.provider_name,
                "is_active": p.is_active,
                "is_default": p.is_default,
                "supports_inbound": p.supports_inbound,
            }
            for p in email_providers
        ],
        "communication_providers": [
            {
                "id": p.id,
                "provider_name": p.provider_name,
                "is_active": p.is_active,
                "is_default": p.is_default,
                "agent_id": p.agent_id,
                "oauth_status": p.oauth_status,
                "capabilities": p.capabilities or {},
            }
            for p in communication_providers
        ],
    }
