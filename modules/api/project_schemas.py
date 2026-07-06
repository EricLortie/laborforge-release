"""
Pydantic schemas for the project provider router.

Extracted from ``modules/api/project_providers.py`` as part of the
integration-providers initiative (PR 4 — project migration). Field
definitions are byte-equal to the originals so the generated OpenAPI
spec and frontend client codegen stay stable.

Three groups:

- Provider CRUD: ``ProjectProviderBase`` / ``Create`` / ``Update`` /
  ``Read`` — consumed by the router factory via the kind YAML.
- Project / issue / comment / label / assignee / status domain
  schemas — consumed by handlers in
  ``modules/api/project_extras.py`` for the kind's extra endpoints.
- Provider info schemas (only the standard CRUD-relevant ones — the
  ``GET /available/types`` endpoint returns an untyped dict for
  symmetry with the legacy router).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


# ──────────────────────────────────────────────────────────────────────
# Provider CRUD schemas (consumed by the router factory)
# ──────────────────────────────────────────────────────────────────────


class ProjectProviderBase(BaseModel):
    """Base project provider schema."""

    provider_name: str = Field(
        ...,
        description="Provider type (linear, jira, github_issues, etc.)",
    )
    provider_config: Dict[str, Any] = Field(
        default_factory=dict, description="Provider-specific configuration"
    )
    is_default: bool = Field(
        default=False, description="Whether this is the default provider"
    )
    is_active: bool = Field(
        default=True, description="Whether this provider is active"
    )


class ProjectProviderCreate(ProjectProviderBase):
    """Schema for creating a project provider."""


class ProjectProviderUpdate(BaseModel):
    """Schema for updating a project provider (all fields optional)."""

    provider_name: Optional[str] = None
    provider_config: Optional[Dict[str, Any]] = None
    is_default: Optional[bool] = None
    is_active: Optional[bool] = None


class ProjectProviderRead(ProjectProviderBase):
    """Schema for reading a project provider."""

    id: int
    ecosystem_id: int
    oauth_status: str
    oauth_user_id: Optional[int]
    oauth_connected_at: Optional[datetime]
    oauth_expires_at: Optional[datetime]
    oauth_scopes: List[str]
    capabilities: Dict[str, Any]
    binding_count: int = 0
    dependent_agent_count: int = 0
    blocked_agent_count: int = 0
    watch_strategy: str = "deferred"
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ──────────────────────────────────────────────────────────────────────
# Project / issue / comment / label / assignee / status domain schemas
# ──────────────────────────────────────────────────────────────────────


class ProjectRead(BaseModel):
    """Schema for a project."""

    id: str
    name: str
    provider: str
    key: Optional[str] = None
    description: Optional[str] = None
    url: Optional[str] = None
    is_archived: bool = False


class IssueRead(BaseModel):
    """Schema for an issue."""

    id: str
    title: str
    project_id: str
    provider: str
    identifier: Optional[str] = None
    description: Optional[str] = None
    status: str
    priority: str
    issue_type: str
    assignees: List[Dict[str, Any]] = []
    labels: List[Dict[str, Any]] = []
    parent_id: Optional[str] = None
    due_date: Optional[datetime] = None
    estimate: Optional[float] = None
    url: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class IssueCreate(BaseModel):
    """Schema for creating an issue."""

    title: str
    project_id: str
    description: Optional[str] = None
    priority: Optional[str] = Field(
        None, description="urgent, high, medium, low, no_priority"
    )
    issue_type: str = Field(
        default="task",
        description="bug, feature, task, story, epic, subtask",
    )
    assignee_ids: List[str] = Field(default_factory=list)
    label_ids: List[str] = Field(default_factory=list)
    parent_id: Optional[str] = None
    due_date: Optional[datetime] = None
    estimate: Optional[float] = None


class IssueUpdate(BaseModel):
    """Schema for updating an issue."""

    title: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = None
    priority: Optional[str] = None
    assignee_ids: Optional[List[str]] = None
    label_ids: Optional[List[str]] = None
    due_date: Optional[datetime] = None
    estimate: Optional[float] = None


class CommentCreate(BaseModel):
    """Schema for creating a comment."""

    body: str


class CommentRead(BaseModel):
    """Schema for a comment."""

    id: str
    body: str
    author_name: str
    author_email: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class LabelRead(BaseModel):
    """Schema for a label."""

    id: str
    name: str
    color: Optional[str] = None
    description: Optional[str] = None


class AssigneeRead(BaseModel):
    """Schema for an assignee."""

    id: str
    name: str
    email: Optional[str] = None
    avatar_url: Optional[str] = None


class StatusRead(BaseModel):
    """Schema for a status."""

    id: str
    name: str
    category: str
    color: Optional[str] = None
