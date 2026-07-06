"""
Public Projects API

Unauthenticated endpoints for discovering public projects.
Only shows projects with visibility='public'.
"""

import logging
from datetime import datetime
from typing import List, Dict, Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy.orm import Session
from sqlalchemy import func

from modules.database import get_db_session
from modules.models import (
    InternalProject,
    InternalIssue,
    InternalIssueComment,
    InternalIssueLabel,
    InternalIssueActivity,
    Ecosystem,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/public/projects", tags=["public-projects"])


# =============================================================================
# PYDANTIC SCHEMAS (Public versions with limited fields)
# =============================================================================

class PublicEcosystemInfo(BaseModel):
    id: int
    slug: str
    name: str
    logo_url: str | None = None


class PublicProjectRead(BaseModel):
    id: int
    key: str
    name: str
    description: str | None = None
    icon: str | None = None
    color: str | None = None
    issue_count: int = 0
    open_issue_count: int = 0
    ecosystem: PublicEcosystemInfo
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PublicLabelRead(BaseModel):
    id: int
    name: str
    color: str | None = None


class PublicIssueRead(BaseModel):
    id: int
    identifier: str
    title: str
    description: str | None = None
    status: str
    priority: str
    issue_type: str
    labels: List[PublicLabelRead] = Field(default_factory=list)
    comment_count: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PublicCommentRead(BaseModel):
    id: int
    body: str
    author_name: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PublicProjectDetail(PublicProjectRead):
    """Extended project info for detail view."""
    labels: List[PublicLabelRead] = Field(default_factory=list)
    status_counts: Dict[str, int] = Field(default_factory=dict)


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def _build_public_project(
    project: InternalProject,
    db: Session,
    include_counts: bool = True
) -> Dict[str, Any]:
    """Build public project response."""
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == project.ecosystem_id).first()

    result = {
        "id": project.id,
        "key": project.key,
        "name": project.name,
        "description": project.description,
        "icon": project.icon,
        "color": project.color,
        "ecosystem": {
            "id": ecosystem.id if ecosystem else project.ecosystem_id,
            "slug": ecosystem.slug if ecosystem else "",
            "name": ecosystem.name if ecosystem else "",
            "logo_url": ecosystem.logo_url if ecosystem else None,
        },
        "created_at": project.created_at,
        "updated_at": project.updated_at,
    }

    if include_counts:
        result["issue_count"] = db.query(InternalIssue).filter(
            InternalIssue.project_id == project.id
        ).count()

        result["open_issue_count"] = db.query(InternalIssue).filter(
            InternalIssue.project_id == project.id,
            InternalIssue.status.notin_(["done", "cancelled"])
        ).count()

    return result


def _build_public_issue(issue: InternalIssue, db: Session) -> Dict[str, Any]:
    """Build public issue response."""
    labels = []
    for la in (issue.label_assignments or []):
        if la.label:
            labels.append({
                "id": la.label.id,
                "name": la.label.name,
                "color": la.label.color,
            })

    comment_count = db.query(InternalIssueComment).filter(
        InternalIssueComment.issue_id == issue.id
    ).count()

    return {
        "id": issue.id,
        "identifier": issue.identifier,
        "title": issue.title,
        "description": issue.description,
        "status": issue.status,
        "priority": issue.priority,
        "issue_type": issue.issue_type,
        "labels": labels,
        "comment_count": comment_count,
        "created_at": issue.created_at,
        "updated_at": issue.updated_at,
    }


# =============================================================================
# PUBLIC ENDPOINTS
# =============================================================================

@router.get("", response_model=Dict[str, Any])
def list_public_projects(
    db: Session = Depends(get_db_session),
    q: str | None = Query(None, description="Search by name or description"),
    ecosystem_slug: str | None = Query(None, description="Filter by ecosystem slug"),
    limit: int = Query(20, ge=1, le=100),
    skip: int = Query(0, ge=0),
):
    """
    List all public projects for discovery.

    Only returns projects with visibility='public'.
    No authentication required.
    """
    query = db.query(InternalProject).filter(
        InternalProject.visibility == "public",
        InternalProject.is_archived == False,
    )

    # Filter by ecosystem
    if ecosystem_slug:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
        if ecosystem:
            query = query.filter(InternalProject.ecosystem_id == ecosystem.id)
        else:
            # Ecosystem not found, return empty
            return {"total": 0, "skip": skip, "limit": limit, "results": []}

    # Search
    if q:
        search = f"%{q}%"
        query = query.filter(
            (InternalProject.name.ilike(search)) |
            (InternalProject.description.ilike(search)) |
            (InternalProject.key.ilike(search))
        )

    total = query.count()
    projects = query.order_by(InternalProject.updated_at.desc()).offset(skip).limit(limit).all()

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "results": [_build_public_project(p, db) for p in projects],
    }


@router.get("/{project_key}", response_model=PublicProjectDetail)
def get_public_project(
    project_key: str,
    db: Session = Depends(get_db_session),
):
    """
    Get a public project by its key.

    Returns 404 if project doesn't exist or is not public.
    """
    project = db.query(InternalProject).filter(
        InternalProject.key == project_key.upper(),
        InternalProject.visibility == "public",
        InternalProject.is_archived == False,
    ).first()

    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_key}' not found"
        )

    result = _build_public_project(project, db)

    # Add labels
    labels = db.query(InternalIssueLabel).filter(
        InternalIssueLabel.project_id == project.id
    ).all()
    result["labels"] = [
        {"id": l.id, "name": l.name, "color": l.color}
        for l in labels
    ]

    # Add status counts
    status_counts = {}
    for status_name in ["backlog", "todo", "in_progress", "in_review", "done", "cancelled"]:
        count = db.query(InternalIssue).filter(
            InternalIssue.project_id == project.id,
            InternalIssue.status == status_name,
        ).count()
        status_counts[status_name] = count
    result["status_counts"] = status_counts

    return result


@router.get("/{project_key}/issues", response_model=Dict[str, Any])
def list_public_project_issues(
    project_key: str,
    db: Session = Depends(get_db_session),
    status_filter: str | None = Query(None, alias="status", description="Filter by status"),
    priority: str | None = Query(None, description="Filter by priority"),
    issue_type: str | None = Query(None, description="Filter by type"),
    label: str | None = Query(None, description="Filter by label name"),
    q: str | None = Query(None, description="Search in title/description"),
    limit: int = Query(20, ge=1, le=100),
    skip: int = Query(0, ge=0),
):
    """
    List issues in a public project.

    Returns 404 if project doesn't exist or is not public.
    """
    project = db.query(InternalProject).filter(
        InternalProject.key == project_key.upper(),
        InternalProject.visibility == "public",
        InternalProject.is_archived == False,
    ).first()

    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_key}' not found"
        )

    query = db.query(InternalIssue).filter(InternalIssue.project_id == project.id)

    # Filters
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

    # Filter by label (requires join)
    if label:
        from modules.models import InternalIssueLabelAssignment
        label_record = db.query(InternalIssueLabel).filter(
            InternalIssueLabel.project_id == project.id,
            InternalIssueLabel.name.ilike(label),
        ).first()
        if label_record:
            query = query.join(InternalIssueLabelAssignment).filter(
                InternalIssueLabelAssignment.label_id == label_record.id
            )

    total = query.count()
    issues = query.order_by(InternalIssue.updated_at.desc()).offset(skip).limit(limit).all()

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "project": {
            "id": project.id,
            "key": project.key,
            "name": project.name,
        },
        "results": [_build_public_issue(i, db) for i in issues],
    }


@router.get("/{project_key}/issues/{issue_identifier}")
def get_public_issue(
    project_key: str,
    issue_identifier: str,
    db: Session = Depends(get_db_session),
):
    """
    Get a specific issue from a public project.

    Issue identifier can be either the numeric ID or the full identifier (e.g., "LF-123").
    """
    project = db.query(InternalProject).filter(
        InternalProject.key == project_key.upper(),
        InternalProject.visibility == "public",
        InternalProject.is_archived == False,
    ).first()

    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_key}' not found"
        )

    # Try to find issue by identifier or ID
    issue = None
    try:
        issue_id = int(issue_identifier)
        issue = db.query(InternalIssue).filter(
            InternalIssue.id == issue_id,
            InternalIssue.project_id == project.id,
        ).first()
    except ValueError:
        # Try by identifier
        issue = db.query(InternalIssue).filter(
            InternalIssue.identifier == issue_identifier.upper(),
            InternalIssue.project_id == project.id,
        ).first()

    if not issue:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Issue '{issue_identifier}' not found"
        )

    result = _build_public_issue(issue, db)

    # Add project info
    result["project"] = {
        "id": project.id,
        "key": project.key,
        "name": project.name,
    }

    # Add comments
    comments = db.query(InternalIssueComment).filter(
        InternalIssueComment.issue_id == issue.id
    ).order_by(InternalIssueComment.created_at).all()

    result["comments"] = []
    for c in comments:
        author_name = "Unknown"
        if c.author_user:
            author_name = f"{c.author_user.first_name or ''} {c.author_user.last_name or ''}".strip()
            if not author_name:
                author_name = c.author_user.username
        elif c.author_agent:
            author_name = f"Agent: {c.author_agent.name}"

        result["comments"].append({
            "id": c.id,
            "body": c.body,
            "author_name": author_name,
            "created_at": c.created_at,
        })

    # Add activity (last 20)
    activities = db.query(InternalIssueActivity).filter(
        InternalIssueActivity.issue_id == issue.id
    ).order_by(InternalIssueActivity.created_at.desc()).limit(20).all()

    result["activities"] = []
    for a in activities:
        actor_name = "System"
        if a.actor_user:
            actor_name = f"{a.actor_user.first_name or ''} {a.actor_user.last_name or ''}".strip()
            if not actor_name:
                actor_name = a.actor_user.username
        elif a.actor_agent:
            actor_name = f"Agent: {a.actor_agent.name}"

        result["activities"].append({
            "id": a.id,
            "activity_type": a.activity_type,
            "field_name": a.field_name,
            "old_value": a.old_value,
            "new_value": a.new_value,
            "actor_name": actor_name,
            "created_at": a.created_at,
        })

    # Add related issues (subtasks and links)
    subtasks = db.query(InternalIssue).filter(
        InternalIssue.parent_id == issue.id
    ).all()
    result["subtasks"] = [
        {
            "id": s.id,
            "identifier": s.identifier,
            "title": s.title,
            "status": s.status,
        }
        for s in subtasks
    ]

    # Parent issue
    if issue.parent_id:
        parent = db.query(InternalIssue).filter(InternalIssue.id == issue.parent_id).first()
        if parent:
            result["parent"] = {
                "id": parent.id,
                "identifier": parent.identifier,
                "title": parent.title,
                "status": parent.status,
            }

    return result


@router.get("/{project_key}/stats")
def get_public_project_stats(
    project_key: str,
    db: Session = Depends(get_db_session),
):
    """
    Get statistics for a public project.

    Returns issue counts by status, priority, and type.
    """
    project = db.query(InternalProject).filter(
        InternalProject.key == project_key.upper(),
        InternalProject.visibility == "public",
        InternalProject.is_archived == False,
    ).first()

    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_key}' not found"
        )

    # Status counts
    status_counts = db.query(
        InternalIssue.status,
        func.count(InternalIssue.id)
    ).filter(
        InternalIssue.project_id == project.id
    ).group_by(InternalIssue.status).all()

    # Priority counts
    priority_counts = db.query(
        InternalIssue.priority,
        func.count(InternalIssue.id)
    ).filter(
        InternalIssue.project_id == project.id
    ).group_by(InternalIssue.priority).all()

    # Type counts
    type_counts = db.query(
        InternalIssue.issue_type,
        func.count(InternalIssue.id)
    ).filter(
        InternalIssue.project_id == project.id
    ).group_by(InternalIssue.issue_type).all()

    # Label counts
    label_counts = db.query(
        InternalIssueLabel.name,
        func.count(InternalIssue.id)
    ).join(
        InternalIssue.label_assignments
    ).join(
        InternalIssueLabel
    ).filter(
        InternalIssue.project_id == project.id
    ).group_by(InternalIssueLabel.name).all()

    return {
        "project": {
            "id": project.id,
            "key": project.key,
            "name": project.name,
        },
        "total_issues": db.query(InternalIssue).filter(
            InternalIssue.project_id == project.id
        ).count(),
        "by_status": {s: c for s, c in status_counts},
        "by_priority": {p: c for p, c in priority_counts},
        "by_type": {t: c for t, c in type_counts},
        "by_label": {l: c for l, c in label_counts},
    }
