"""
Internal Projects API

Authenticated endpoints for internal project management.
Ecosystem-scoped CRUD operations for projects, issues, comments, and labels.
"""

import logging
from datetime import datetime, date, timezone
from typing import List, Dict, Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy.orm import Session

from modules.api.auth import current_active_user
from modules.api.dependencies import get_current_ecosystem_id
from modules.api.access import require_ecosystem_membership
from modules.database import get_db_session
from modules.models import (
    User,
    Ecosystem,
    InternalProject,
    InternalIssue,
    InternalIssueComment,
    InternalIssueLabel,
    InternalIssueLabelAssignment,
    InternalIssueAssignee,
    InternalIssueActivity,
    InternalIssueWatcher,
)
from modules.project_providers import get_internal_project_client
from modules.timeline.emitters import emit_scoped_timeline_event_sync

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/internal-projects", tags=["internal-projects"])


# =============================================================================
# PYDANTIC SCHEMAS
# =============================================================================

# Project Schemas
class ProjectBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: str | None = None
    icon: str | None = None
    color: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
    visibility: str = Field(default="ecosystem", pattern=r"^(private|ecosystem|public)$")


class ProjectCreate(ProjectBase):
    key: str = Field(..., min_length=2, max_length=10, pattern=r"^[A-Z0-9]+$")


class ProjectUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = None
    icon: str | None = None
    color: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
    visibility: str | None = Field(None, pattern=r"^(private|ecosystem|public)$")
    is_archived: bool | None = None


class ProjectRead(ProjectBase):
    id: int
    key: str
    is_archived: bool
    issue_counter: int
    issue_count: int = 0
    created_at: datetime
    updated_at: datetime
    created_by_user_id: int | None

    model_config = ConfigDict(from_attributes=True)


# Issue Schemas
class IssueBase(BaseModel):
    title: str = Field(..., min_length=1, max_length=500)
    description: str | None = None
    status: str = Field(default="backlog", pattern=r"^(backlog|todo|in_progress|in_review|done|cancelled)$")
    priority: str = Field(default="medium", pattern=r"^(urgent|high|medium|low|no_priority)$")
    issue_type: str = Field(default="task", pattern=r"^(bug|feature|task|story|epic|subtask|improvement|other)$")
    due_date: date | None = None
    estimate: float | None = None
    parent_id: int | None = None


class IssueCreate(IssueBase):
    assignee_ids: List[str] = Field(default_factory=list)
    label_ids: List[int] = Field(default_factory=list)


class IssueUpdate(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=500)
    description: str | None = None
    status: str | None = Field(None, pattern=r"^(backlog|todo|in_progress|in_review|done|cancelled)$")
    priority: str | None = Field(None, pattern=r"^(urgent|high|medium|low|no_priority)$")
    issue_type: str | None = Field(None, pattern=r"^(bug|feature|task|story|epic|subtask|improvement|other)$")
    due_date: date | None = None
    estimate: float | None = None
    parent_id: int | None = None
    assignee_ids: List[str] | None = None
    label_ids: List[int] | None = None


class AssigneeRead(BaseModel):
    id: str
    type: str
    name: str
    email: str | None = None
    avatar_url: str | None = None


class LabelRead(BaseModel):
    id: int
    name: str
    color: str | None = None
    description: str | None = None


class IssueRead(IssueBase):
    id: int
    project_id: int
    identifier: str
    started_at: datetime | None = None
    closed_at: datetime | None = None
    reporter_user_id: int | None = None
    reporter_agent_id: int | None = None
    assignees: List[AssigneeRead] = Field(default_factory=list)
    labels: List[LabelRead] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# Comment Schemas
class CommentCreate(BaseModel):
    body: str = Field(..., min_length=1)


class CommentUpdate(BaseModel):
    body: str = Field(..., min_length=1)


class CommentRead(BaseModel):
    id: int
    issue_id: int
    body: str
    author_name: str
    author_user_id: int | None = None
    author_agent_id: int | None = None
    edited_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# Label Schemas
class LabelCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=50)
    description: str | None = Field(None, max_length=255)
    color: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")


class LabelUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=50)
    description: str | None = Field(None, max_length=255)
    color: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")


# Activity Schema
class ActivityRead(BaseModel):
    id: int
    issue_id: int
    activity_type: str
    field_name: str | None = None
    old_value: str | None = None
    new_value: str | None = None
    actor_name: str
    actor_user_id: int | None = None
    actor_agent_id: int | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class IssueWatchUpdate(BaseModel):
    enabled: bool = True


class IssueWatchState(BaseModel):
    issue_id: int
    is_watching: bool
    watch_count: int = 0
    vocabulary: str = "Watch"


# Board Schema (for Kanban view)
class BoardColumn(BaseModel):
    status: str
    name: str
    issues: List[IssueRead] = Field(default_factory=list)


class BoardView(BaseModel):
    project_id: int
    project_key: str
    project_name: str
    columns: List[BoardColumn] = Field(default_factory=list)


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def _build_issue_read(issue: InternalIssue) -> IssueRead:
    """Convert issue model to read schema."""
    assignees = []
    for a in (issue.assignees or []):
        if a.user:
            name = f"{a.user.first_name or ''} {a.user.last_name or ''}".strip() or a.user.username
            assignees.append(AssigneeRead(
                id=f"user:{a.user_id}",
                type="user",
                name=name,
                email=a.user.email,
                avatar_url=a.user.avatar_url,
            ))
        elif a.agent:
            assignees.append(AssigneeRead(
                id=f"agent:{a.agent_id}",
                type="agent",
                name=a.agent.name,
                avatar_url=a.agent.avatar_url,
            ))

    labels = []
    for la in (issue.label_assignments or []):
        if la.label:
            labels.append(LabelRead(
                id=la.label.id,
                name=la.label.name,
                color=la.label.color,
                description=la.label.description,
            ))

    return IssueRead(
        id=issue.id,
        project_id=issue.project_id,
        identifier=issue.identifier,
        title=issue.title,
        description=issue.description,
        status=issue.status,
        priority=issue.priority,
        issue_type=issue.issue_type,
        due_date=issue.due_date,
        estimate=issue.estimate,
        parent_id=issue.parent_id,
        started_at=issue.started_at,
        closed_at=issue.closed_at,
        reporter_user_id=issue.reporter_user_id,
        reporter_agent_id=issue.reporter_agent_id,
        assignees=assignees,
        labels=labels,
        created_at=issue.created_at,
        updated_at=issue.updated_at,
    )


def _build_comment_read(comment: InternalIssueComment) -> CommentRead:
    """Convert comment model to read schema."""
    author_name = "Unknown"
    if comment.author_user:
        author_name = f"{comment.author_user.first_name or ''} {comment.author_user.last_name or ''}".strip()
        if not author_name:
            author_name = comment.author_user.username
    elif comment.author_agent:
        author_name = f"Agent: {comment.author_agent.name}"

    return CommentRead(
        id=comment.id,
        issue_id=comment.issue_id,
        body=comment.body,
        author_name=author_name,
        author_user_id=comment.author_user_id,
        author_agent_id=comment.author_agent_id,
        edited_at=comment.edited_at,
        created_at=comment.created_at,
        updated_at=comment.updated_at,
    )


def _log_activity(
    db: Session,
    issue_id: int,
    activity_type: str,
    user_id: int | None = None,
    agent_id: int | None = None,
    field_name: str | None = None,
    old_value: str | None = None,
    new_value: str | None = None,
    metadata: dict | None = None,
) -> InternalIssueActivity:
    """Log an activity to the audit trail."""
    activity = InternalIssueActivity(
        issue_id=issue_id,
        activity_type=activity_type,
        field_name=field_name,
        old_value=old_value,
        new_value=new_value,
        actor_user_id=user_id,
        actor_agent_id=agent_id,
        metadata=metadata or {},
    )
    db.add(activity)
    return activity


def _emit_issue_activity_event(
    db: Session,
    *,
    issue: InternalIssue,
    activity: InternalIssueActivity,
    actor_user_id: int | None = None,
    actor_agent_id: int | None = None,
) -> None:
    event_type = {
        "created": "internal_issue_created",
        "commented": "internal_issue_commented",
        "deleted": "internal_issue_deleted",
    }.get(activity.activity_type, "internal_issue_updated")
    issue_label = issue.identifier or issue.title or f"Issue #{issue.id}"
    project_key = issue.project.key if getattr(issue, "project", None) is not None else None
    action_url = (
        f"/discover/projects/{project_key}/issues/{issue.identifier}"
        if project_key and issue.identifier
        else "/discover/projects"
    )
    emit_scoped_timeline_event_sync(
        db,
        event_type=event_type,
        ecosystem_id=int(issue.project.ecosystem_id),
        agent_id=actor_agent_id,
        title=f"Issue activity: {issue_label}",
        summary=activity.new_value or activity.field_name or activity.activity_type,
        source_type="internal_issue",
        source_id=int(issue.id),
        target_scope_type="internal_issue",
        target_scope_id=int(issue.id),
        metadata={
            "issue_id": int(issue.id),
            "issue_identifier": issue.identifier,
            "project_id": int(issue.project_id),
            "project_key": project_key,
            "activity_id": int(activity.id),
            "activity_type": activity.activity_type,
            "field_name": activity.field_name,
            "actor_user_id": actor_user_id,
            "actor_agent_id": actor_agent_id,
            "subscription_target_label": issue_label,
            "action_url": action_url,
        },
        status="completed",
    )


# =============================================================================
# PROJECT ENDPOINTS
# =============================================================================

@router.get("", response_model=Dict[str, Any])
def list_projects(
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    include_archived: bool = Query(False, description="Include archived projects"),
    q: str | None = Query(None, description="Search by name or key"),
    limit: int = Query(50, ge=1, le=200),
    skip: int = Query(0, ge=0),
):
    """List all projects in the ecosystem."""
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    query = db.query(InternalProject).filter(
        InternalProject.ecosystem_id == ecosystem_id,
    )

    if not include_archived:
        query = query.filter(InternalProject.is_archived == False)

    if q:
        search = f"%{q}%"
        query = query.filter(
            (InternalProject.name.ilike(search)) |
            (InternalProject.key.ilike(search))
        )

    total = query.count()
    projects = query.order_by(InternalProject.name).offset(skip).limit(limit).all()

    results = []
    for p in projects:
        issue_count = db.query(InternalIssue).filter(
            InternalIssue.project_id == p.id
        ).count()
        results.append({
            "id": p.id,
            "key": p.key,
            "name": p.name,
            "description": p.description,
            "icon": p.icon,
            "color": p.color,
            "visibility": p.visibility,
            "is_archived": p.is_archived,
            "issue_counter": p.issue_counter,
            "issue_count": issue_count,
            "created_at": p.created_at.isoformat() if p.created_at else None,
            "updated_at": p.updated_at.isoformat() if p.updated_at else None,
            "created_by_user_id": p.created_by_user_id,
        })

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "results": results,
    }


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Create a new project."""
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    # Check for duplicate key
    existing = db.query(InternalProject).filter(
        InternalProject.ecosystem_id == ecosystem_id,
        InternalProject.key == payload.key.upper(),
    ).first()

    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Project with key '{payload.key}' already exists in this ecosystem"
        )

    project = InternalProject(
        ecosystem_id=ecosystem_id,
        key=payload.key.upper(),
        name=payload.name,
        description=payload.description,
        icon=payload.icon,
        color=payload.color,
        visibility=payload.visibility,
        created_by_user_id=user.id,
    )
    db.add(project)
    db.commit()
    db.refresh(project)

    return ProjectRead(
        id=project.id,
        key=project.key,
        name=project.name,
        description=project.description,
        icon=project.icon,
        color=project.color,
        visibility=project.visibility,
        is_archived=project.is_archived,
        issue_counter=project.issue_counter,
        issue_count=0,
        created_at=project.created_at,
        updated_at=project.updated_at,
        created_by_user_id=project.created_by_user_id,
    )


@router.get("/{project_id}", response_model=ProjectRead)
def get_project(
    project_id: int,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Get a project by ID."""
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    project = db.query(InternalProject).filter(
        InternalProject.id == project_id,
        InternalProject.ecosystem_id == ecosystem_id,
    ).first()

    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found"
        )

    issue_count = db.query(InternalIssue).filter(
        InternalIssue.project_id == project.id
    ).count()

    return ProjectRead(
        id=project.id,
        key=project.key,
        name=project.name,
        description=project.description,
        icon=project.icon,
        color=project.color,
        visibility=project.visibility,
        is_archived=project.is_archived,
        issue_counter=project.issue_counter,
        issue_count=issue_count,
        created_at=project.created_at,
        updated_at=project.updated_at,
        created_by_user_id=project.created_by_user_id,
    )


@router.put("/{project_id}", response_model=ProjectRead)
def update_project(
    project_id: int,
    payload: ProjectUpdate,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Update a project."""
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    project = db.query(InternalProject).filter(
        InternalProject.id == project_id,
        InternalProject.ecosystem_id == ecosystem_id,
    ).first()

    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found"
        )

    update_data = payload.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(project, field, value)

    db.commit()
    db.refresh(project)

    issue_count = db.query(InternalIssue).filter(
        InternalIssue.project_id == project.id
    ).count()

    return ProjectRead(
        id=project.id,
        key=project.key,
        name=project.name,
        description=project.description,
        icon=project.icon,
        color=project.color,
        visibility=project.visibility,
        is_archived=project.is_archived,
        issue_counter=project.issue_counter,
        issue_count=issue_count,
        created_at=project.created_at,
        updated_at=project.updated_at,
        created_by_user_id=project.created_by_user_id,
    )


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: int,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Delete a project (and all its issues)."""
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    project = db.query(InternalProject).filter(
        InternalProject.id == project_id,
        InternalProject.ecosystem_id == ecosystem_id,
    ).first()

    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found"
        )

    db.delete(project)
    db.commit()


# =============================================================================
# ISSUE ENDPOINTS
# =============================================================================

@router.get("/{project_id}/issues", response_model=Dict[str, Any])
def list_issues(
    project_id: int,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    status_filter: str | None = Query(None, alias="status", description="Filter by status"),
    priority: str | None = Query(None, description="Filter by priority"),
    issue_type: str | None = Query(None, description="Filter by issue type"),
    assignee: str | None = Query(None, description="Filter by assignee ID"),
    q: str | None = Query(None, description="Search in title/description"),
    limit: int = Query(50, ge=1, le=200),
    skip: int = Query(0, ge=0),
):
    """List issues in a project."""
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    # Verify project exists
    project = db.query(InternalProject).filter(
        InternalProject.id == project_id,
        InternalProject.ecosystem_id == ecosystem_id,
    ).first()

    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found"
        )

    query = db.query(InternalIssue).filter(InternalIssue.project_id == project_id)

    if status_filter:
        query = query.filter(InternalIssue.status == status_filter)
    if priority:
        query = query.filter(InternalIssue.priority == priority)
    if issue_type:
        query = query.filter(InternalIssue.issue_type == issue_type)
    if q:
        search = f"%{q}%"
        query = query.filter(
            (InternalIssue.title.ilike(search)) |
            (InternalIssue.description.ilike(search)) |
            (InternalIssue.identifier.ilike(search))
        )

    total = query.count()
    issues = query.order_by(InternalIssue.updated_at.desc()).offset(skip).limit(limit).all()

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "results": [_build_issue_read(i).model_dump() for i in issues],
    }


@router.post("/{project_id}/issues", response_model=IssueRead, status_code=status.HTTP_201_CREATED)
def create_issue(
    project_id: int,
    payload: IssueCreate,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Create a new issue in a project."""
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    project = db.query(InternalProject).filter(
        InternalProject.id == project_id,
        InternalProject.ecosystem_id == ecosystem_id,
    ).first()

    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found"
        )

    # Generate identifier
    issue_number = project.get_next_issue_number()
    identifier = f"{project.key}-{issue_number}"

    issue = InternalIssue(
        project_id=project_id,
        identifier=identifier,
        title=payload.title,
        description=payload.description,
        status=payload.status,
        priority=payload.priority,
        issue_type=payload.issue_type,
        due_date=payload.due_date,
        estimate=payload.estimate,
        parent_id=payload.parent_id,
        reporter_user_id=user.id,
    )
    db.add(issue)
    db.flush()

    # Add assignees
    for assignee_id in payload.assignee_ids:
        if assignee_id.startswith("user:"):
            uid = int(assignee_id.split(":")[1])
            assignee = InternalIssueAssignee(
                issue_id=issue.id,
                user_id=uid,
                assigned_by_user_id=user.id,
            )
        elif assignee_id.startswith("agent:"):
            aid = int(assignee_id.split(":")[1])
            assignee = InternalIssueAssignee(
                issue_id=issue.id,
                agent_id=aid,
                assigned_by_user_id=user.id,
            )
        else:
            try:
                uid = int(assignee_id)
                assignee = InternalIssueAssignee(
                    issue_id=issue.id,
                    user_id=uid,
                    assigned_by_user_id=user.id,
                )
            except ValueError:
                continue
        db.add(assignee)

    # Add labels
    for label_id in payload.label_ids:
        la = InternalIssueLabelAssignment(
            issue_id=issue.id,
            label_id=label_id,
            assigned_by_user_id=user.id,
        )
        db.add(la)

    # Log activity
    created_activity = _log_activity(db, issue.id, "created", user_id=user.id)

    db.commit()
    db.refresh(issue)
    db.refresh(created_activity)
    _emit_issue_activity_event(db, issue=issue, activity=created_activity, actor_user_id=user.id)

    return _build_issue_read(issue)


@router.get("/{project_id}/issues/{issue_id}", response_model=IssueRead)
def get_issue(
    project_id: int,
    issue_id: int,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Get an issue by ID."""
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    issue = db.query(InternalIssue).join(InternalProject).filter(
        InternalIssue.id == issue_id,
        InternalIssue.project_id == project_id,
        InternalProject.ecosystem_id == ecosystem_id,
    ).first()

    if not issue:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Issue {issue_id} not found"
        )

    return _build_issue_read(issue)


@router.get("/{project_id}/issues/{issue_id}/watch", response_model=IssueWatchState)
def get_issue_watch_state(
    project_id: int,
    issue_id: int,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    issue = db.query(InternalIssue).join(InternalProject).filter(
        InternalIssue.id == issue_id,
        InternalIssue.project_id == project_id,
        InternalProject.ecosystem_id == ecosystem_id,
    ).first()
    if not issue:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Issue {issue_id} not found")

    watcher = db.query(InternalIssueWatcher).filter(
        InternalIssueWatcher.issue_id == issue.id,
        InternalIssueWatcher.user_id == user.id,
    ).first()
    watch_count = db.query(InternalIssueWatcher).filter(InternalIssueWatcher.issue_id == issue.id).count()
    return IssueWatchState(issue_id=int(issue.id), is_watching=watcher is not None, watch_count=int(watch_count))


@router.put("/{project_id}/issues/{issue_id}/watch", response_model=IssueWatchState)
def update_issue_watch_state(
    project_id: int,
    issue_id: int,
    payload: IssueWatchUpdate,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    issue = db.query(InternalIssue).join(InternalProject).filter(
        InternalIssue.id == issue_id,
        InternalIssue.project_id == project_id,
        InternalProject.ecosystem_id == ecosystem_id,
    ).first()
    if not issue:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Issue {issue_id} not found")

    watcher = db.query(InternalIssueWatcher).filter(
        InternalIssueWatcher.issue_id == issue.id,
        InternalIssueWatcher.user_id == user.id,
    ).first()
    was_enabled = watcher is not None
    if payload.enabled and watcher is None:
        watcher = InternalIssueWatcher(issue_id=issue.id, user_id=user.id)
        db.add(watcher)
    elif not payload.enabled and watcher is not None:
        db.delete(watcher)
    db.commit()

    if payload.enabled != was_enabled:
        issue_label = issue.identifier or issue.title or f"Issue #{issue.id}"
        project_key = issue.project.key if getattr(issue, "project", None) is not None else None
        emit_scoped_timeline_event_sync(
            db,
            event_type="internal_issue_watched" if payload.enabled else "internal_issue_unwatched",
            ecosystem_id=int(ecosystem_id),
            agent_id=None,
            title=f"{'Watching' if payload.enabled else 'Stopped watching'} {issue_label}",
            summary=issue.title,
            source_type="internal_issue",
            source_id=int(issue.id),
            target_scope_type="internal_issue",
            target_scope_id=int(issue.id),
            metadata={
                "issue_id": int(issue.id),
                "project_id": int(project_id),
                "project_key": project_key,
                "actor_user_id": user.id,
                "subscription_target_label": issue_label,
                "action_url": (
                    f"/discover/projects/{project_key}/issues/{issue.identifier}"
                    if project_key and issue.identifier
                    else "/discover/projects"
                ),
            },
        )

    watch_count = db.query(InternalIssueWatcher).filter(InternalIssueWatcher.issue_id == issue.id).count()
    return IssueWatchState(issue_id=int(issue.id), is_watching=bool(payload.enabled), watch_count=int(watch_count))


@router.put("/{project_id}/issues/{issue_id}", response_model=IssueRead)
def update_issue(
    project_id: int,
    issue_id: int,
    payload: IssueUpdate,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Update an issue."""
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    issue = db.query(InternalIssue).join(InternalProject).filter(
        InternalIssue.id == issue_id,
        InternalIssue.project_id == project_id,
        InternalProject.ecosystem_id == ecosystem_id,
    ).first()

    if not issue:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Issue {issue_id} not found"
        )

    update_data = payload.model_dump(exclude_unset=True)

    activities_to_emit: List[InternalIssueActivity] = []
    # Track changes for activity log
    for field in ["title", "description", "status", "priority", "issue_type", "due_date", "estimate"]:
        if field in update_data:
            old_val = getattr(issue, field)
            new_val = update_data[field]
            if old_val != new_val:
                activities_to_emit.append(
                    _log_activity(
                        db, issue.id, "updated",
                        user_id=user.id,
                        field_name=field,
                        old_value=str(old_val) if old_val else None,
                        new_value=str(new_val) if new_val else None,
                    )
                )

    # Update simple fields
    for field in ["title", "description", "status", "priority", "issue_type", "due_date", "estimate", "parent_id"]:
        if field in update_data:
            setattr(issue, field, update_data[field])

    # Handle status changes
    if "status" in update_data:
        if update_data["status"] in ("done", "cancelled"):
            issue.closed_at = datetime.now(timezone.utc)
        else:
            issue.closed_at = None

    # Handle assignees
    if "assignee_ids" in update_data:
        for a in issue.assignees[:]:
            db.delete(a)

        for assignee_id in update_data["assignee_ids"]:
            if assignee_id.startswith("user:"):
                uid = int(assignee_id.split(":")[1])
                assignee = InternalIssueAssignee(
                    issue_id=issue.id,
                    user_id=uid,
                    assigned_by_user_id=user.id,
                )
            elif assignee_id.startswith("agent:"):
                aid = int(assignee_id.split(":")[1])
                assignee = InternalIssueAssignee(
                    issue_id=issue.id,
                    agent_id=aid,
                    assigned_by_user_id=user.id,
                )
            else:
                try:
                    uid = int(assignee_id)
                    assignee = InternalIssueAssignee(
                        issue_id=issue.id,
                        user_id=uid,
                        assigned_by_user_id=user.id,
                    )
                except ValueError:
                    continue
            db.add(assignee)

        activities_to_emit.append(_log_activity(db, issue.id, "assignees_updated", user_id=user.id))

    # Handle labels
    if "label_ids" in update_data:
        for la in issue.label_assignments[:]:
            db.delete(la)

        for label_id in update_data["label_ids"]:
            la = InternalIssueLabelAssignment(
                issue_id=issue.id,
                label_id=label_id,
                assigned_by_user_id=user.id,
            )
            db.add(la)

        activities_to_emit.append(_log_activity(db, issue.id, "labels_updated", user_id=user.id))

    db.commit()
    db.refresh(issue)
    for activity in activities_to_emit:
        db.refresh(activity)
        _emit_issue_activity_event(db, issue=issue, activity=activity, actor_user_id=user.id)

    return _build_issue_read(issue)


@router.delete("/{project_id}/issues/{issue_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_issue(
    project_id: int,
    issue_id: int,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Delete an issue."""
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    issue = db.query(InternalIssue).join(InternalProject).filter(
        InternalIssue.id == issue_id,
        InternalIssue.project_id == project_id,
        InternalProject.ecosystem_id == ecosystem_id,
    ).first()

    if not issue:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Issue {issue_id} not found"
        )

    deleted_label = issue.identifier or issue.title or f"Issue #{issue.id}"
    project_key = issue.project.key if getattr(issue, "project", None) is not None else None
    db.delete(issue)
    db.commit()
    emit_scoped_timeline_event_sync(
        db,
        event_type="internal_issue_deleted",
        ecosystem_id=int(ecosystem_id),
        agent_id=None,
        title=f"Issue deleted: {deleted_label}",
        summary="The issue was removed.",
        source_type="internal_issue",
        source_id=int(issue_id),
        target_scope_type="internal_issue",
        target_scope_id=int(issue_id),
        metadata={
            "issue_id": int(issue_id),
            "project_id": int(project_id),
            "project_key": project_key,
            "actor_user_id": user.id,
            "subscription_target_label": deleted_label,
            "action_url": "/discover/projects",
        },
    )


# =============================================================================
# COMMENT ENDPOINTS
# =============================================================================

@router.get("/{project_id}/issues/{issue_id}/comments", response_model=List[CommentRead])
def list_comments(
    project_id: int,
    issue_id: int,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """List comments on an issue."""
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    # Verify issue exists
    issue = db.query(InternalIssue).join(InternalProject).filter(
        InternalIssue.id == issue_id,
        InternalIssue.project_id == project_id,
        InternalProject.ecosystem_id == ecosystem_id,
    ).first()

    if not issue:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Issue {issue_id} not found"
        )

    comments = db.query(InternalIssueComment).filter(
        InternalIssueComment.issue_id == issue_id
    ).order_by(InternalIssueComment.created_at).all()

    return [_build_comment_read(c) for c in comments]


@router.post("/{project_id}/issues/{issue_id}/comments", response_model=CommentRead, status_code=status.HTTP_201_CREATED)
def create_comment(
    project_id: int,
    issue_id: int,
    payload: CommentCreate,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Add a comment to an issue."""
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    # Verify issue exists
    issue = db.query(InternalIssue).join(InternalProject).filter(
        InternalIssue.id == issue_id,
        InternalIssue.project_id == project_id,
        InternalProject.ecosystem_id == ecosystem_id,
    ).first()

    if not issue:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Issue {issue_id} not found"
        )

    comment = InternalIssueComment(
        issue_id=issue_id,
        body=payload.body,
        author_user_id=user.id,
    )
    db.add(comment)

    activity = _log_activity(
        db, issue_id, "commented",
        user_id=user.id,
        metadata={"comment_preview": payload.body[:100] if payload.body else ""}
    )

    db.commit()
    db.refresh(comment)
    db.refresh(activity)
    db.refresh(issue)
    _emit_issue_activity_event(db, issue=issue, activity=activity, actor_user_id=user.id)

    return _build_comment_read(comment)


@router.put("/{project_id}/issues/{issue_id}/comments/{comment_id}", response_model=CommentRead)
def update_comment(
    project_id: int,
    issue_id: int,
    comment_id: int,
    payload: CommentUpdate,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Update a comment."""
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    comment = db.query(InternalIssueComment).join(
        InternalIssue
    ).join(
        InternalProject
    ).filter(
        InternalIssueComment.id == comment_id,
        InternalIssue.id == issue_id,
        InternalIssue.project_id == project_id,
        InternalProject.ecosystem_id == ecosystem_id,
    ).first()

    if not comment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Comment {comment_id} not found"
        )

    # Only author can edit
    if comment.author_user_id != user.id and not user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only edit your own comments"
        )

    comment.body = payload.body
    comment.edited_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(comment)

    return _build_comment_read(comment)


@router.delete("/{project_id}/issues/{issue_id}/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_comment(
    project_id: int,
    issue_id: int,
    comment_id: int,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Delete a comment."""
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    comment = db.query(InternalIssueComment).join(
        InternalIssue
    ).join(
        InternalProject
    ).filter(
        InternalIssueComment.id == comment_id,
        InternalIssue.id == issue_id,
        InternalIssue.project_id == project_id,
        InternalProject.ecosystem_id == ecosystem_id,
    ).first()

    if not comment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Comment {comment_id} not found"
        )

    # Only author can delete
    if comment.author_user_id != user.id and not user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only delete your own comments"
        )

    db.delete(comment)
    db.commit()


# =============================================================================
# LABEL ENDPOINTS
# =============================================================================

@router.get("/{project_id}/labels", response_model=List[LabelRead])
def list_labels(
    project_id: int,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """List labels in a project."""
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    # Verify project exists
    project = db.query(InternalProject).filter(
        InternalProject.id == project_id,
        InternalProject.ecosystem_id == ecosystem_id,
    ).first()

    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found"
        )

    labels = db.query(InternalIssueLabel).filter(
        InternalIssueLabel.project_id == project_id
    ).order_by(InternalIssueLabel.name).all()

    return [
        LabelRead(
            id=l.id,
            name=l.name,
            color=l.color,
            description=l.description,
        )
        for l in labels
    ]


@router.post("/{project_id}/labels", response_model=LabelRead, status_code=status.HTTP_201_CREATED)
def create_label(
    project_id: int,
    payload: LabelCreate,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Create a new label in a project."""
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    # Verify project exists
    project = db.query(InternalProject).filter(
        InternalProject.id == project_id,
        InternalProject.ecosystem_id == ecosystem_id,
    ).first()

    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found"
        )

    # Check for duplicate name
    existing = db.query(InternalIssueLabel).filter(
        InternalIssueLabel.project_id == project_id,
        InternalIssueLabel.name == payload.name,
    ).first()

    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Label '{payload.name}' already exists in this project"
        )

    label = InternalIssueLabel(
        project_id=project_id,
        name=payload.name,
        description=payload.description,
        color=payload.color,
    )
    db.add(label)
    db.commit()
    db.refresh(label)

    return LabelRead(
        id=label.id,
        name=label.name,
        color=label.color,
        description=label.description,
    )


@router.delete("/{project_id}/labels/{label_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_label(
    project_id: int,
    label_id: int,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Delete a label."""
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    label = db.query(InternalIssueLabel).join(InternalProject).filter(
        InternalIssueLabel.id == label_id,
        InternalIssueLabel.project_id == project_id,
        InternalProject.ecosystem_id == ecosystem_id,
    ).first()

    if not label:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Label {label_id} not found"
        )

    db.delete(label)
    db.commit()


# =============================================================================
# BOARD VIEW ENDPOINT
# =============================================================================

@router.get("/{project_id}/board", response_model=BoardView)
def get_board(
    project_id: int,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Get a Kanban board view of a project."""
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    project = db.query(InternalProject).filter(
        InternalProject.id == project_id,
        InternalProject.ecosystem_id == ecosystem_id,
    ).first()

    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found"
        )

    # Define column order
    status_config = [
        ("backlog", "Backlog"),
        ("todo", "To Do"),
        ("in_progress", "In Progress"),
        ("in_review", "In Review"),
        ("done", "Done"),
    ]

    columns = []
    for status_key, status_name in status_config:
        issues = db.query(InternalIssue).filter(
            InternalIssue.project_id == project_id,
            InternalIssue.status == status_key,
        ).order_by(InternalIssue.sort_order, InternalIssue.updated_at.desc()).all()

        columns.append(BoardColumn(
            status=status_key,
            name=status_name,
            issues=[_build_issue_read(i) for i in issues],
        ))

    return BoardView(
        project_id=project.id,
        project_key=project.key,
        project_name=project.name,
        columns=columns,
    )


# =============================================================================
# ACTIVITY ENDPOINT
# =============================================================================

@router.get("/{project_id}/issues/{issue_id}/activities", response_model=List[ActivityRead])
def list_activities(
    project_id: int,
    issue_id: int,
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    limit: int = Query(50, ge=1, le=200),
):
    """List activity history for an issue."""
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    # Verify issue exists
    issue = db.query(InternalIssue).join(InternalProject).filter(
        InternalIssue.id == issue_id,
        InternalIssue.project_id == project_id,
        InternalProject.ecosystem_id == ecosystem_id,
    ).first()

    if not issue:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Issue {issue_id} not found"
        )

    activities = db.query(InternalIssueActivity).filter(
        InternalIssueActivity.issue_id == issue_id
    ).order_by(InternalIssueActivity.created_at.desc()).limit(limit).all()

    result = []
    for a in activities:
        actor_name = "System"
        if a.actor_user:
            actor_name = f"{a.actor_user.first_name or ''} {a.actor_user.last_name or ''}".strip()
            if not actor_name:
                actor_name = a.actor_user.username
        elif a.actor_agent:
            actor_name = f"Agent: {a.actor_agent.name}"

        result.append(ActivityRead(
            id=a.id,
            issue_id=a.issue_id,
            activity_type=a.activity_type,
            field_name=a.field_name,
            old_value=a.old_value,
            new_value=a.new_value,
            actor_name=actor_name,
            actor_user_id=a.actor_user_id,
            actor_agent_id=a.actor_agent_id,
            created_at=a.created_at,
        ))

    return result


# =============================================================================
# TEAM MEMBERS ENDPOINT
# =============================================================================

@router.get("/team-members", response_model=List[AssigneeRead])
def list_team_members(
    db: Session = Depends(get_db_session),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """List team members (users + agents) who can be assigned to issues."""
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    from modules.models import UserEcosystemMembership, Agent

    members = []

    # Get ecosystem members (users)
    memberships = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.ecosystem_id == ecosystem_id,
    ).all()

    for m in memberships:
        u = db.query(User).filter(User.id == m.user_id).first()
        if u:
            name = f"{u.first_name or ''} {u.last_name or ''}".strip() or u.username
            members.append(AssigneeRead(
                id=f"user:{u.id}",
                type="user",
                name=name,
                email=u.email,
                avatar_url=u.avatar_url,
            ))

    # Get ecosystem agents
    agents = db.query(Agent).filter(
        Agent.ecosystem_id == ecosystem_id,
        Agent.enabled == True,
    ).all()

    for a in agents:
        members.append(AssigneeRead(
            id=f"agent:{a.id}",
            type="agent",
            name=f"Agent: {a.name}",
            avatar_url=a.avatar_url,
        ))

    return members
