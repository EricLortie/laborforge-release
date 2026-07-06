"""
Pydantic schemas for the ecosystem membership role CRUD API.

Mirrors the shape of ``modules/schemas/org_structure.py`` so the two role
surfaces feel consistent to frontend and MCP consumers.  The underlying
model is ``modules/_models_core.py::EcosystemMembershipRole``.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, Optional

from pydantic import BaseModel, ConfigDict, Field


class AccessTier(str, Enum):
    """Permission boundary a membership role maps onto."""

    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"
    VIEWER = "viewer"


class MembershipRoleCreate(BaseModel):
    """Payload for creating an ecosystem-scoped membership role.

    System roles (``ecosystem_id=NULL``, ``is_system=True``) are seeded via
    ``imports/packages/platform/system/membership_roles.yaml`` and cannot be
    created through this endpoint by ordinary ecosystem admins; see the API
    layer for the superuser-only override.
    """

    slug: str = Field(
        ...,
        min_length=1,
        max_length=50,
        description="URL-safe identifier, unique within the ecosystem.",
    )
    display_name: str = Field(
        ...,
        min_length=1,
        max_length=100,
        description="Human-readable label.",
    )
    description: Optional[str] = Field(
        None,
        description="Optional long-form description.",
    )
    access_tier: AccessTier = Field(
        default=AccessTier.MEMBER,
        description="Permission boundary the role maps onto.",
    )
    badge_color: str = Field(
        default="default",
        max_length=30,
        description="MUI badge color (primary, secondary, success, warning, error, info, default).",
    )
    badge_icon: Optional[str] = Field(
        None,
        max_length=50,
        description="MUI icon name for badge display.",
    )
    sort_order: int = Field(
        default=100,
        description="Display ordering — lower appears first.",
    )
    role_config: Dict[str, Any] = Field(
        default_factory=dict,
        description="Free-form JSONB config (capabilities, routing hints, etc.).",
    )


class MembershipRoleUpdate(BaseModel):
    """Partial update payload. All fields optional; slug is immutable."""

    display_name: Optional[str] = Field(None, min_length=1, max_length=100)
    description: Optional[str] = None
    access_tier: Optional[AccessTier] = None
    badge_color: Optional[str] = Field(None, max_length=30)
    badge_icon: Optional[str] = Field(None, max_length=50)
    sort_order: Optional[int] = None
    role_config: Optional[Dict[str, Any]] = None
    is_active: Optional[bool] = None


class MembershipRoleResponse(BaseModel):
    """Serialized membership role returned by list/get endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    slug: str
    display_name: str
    description: Optional[str] = None
    access_tier: AccessTier
    ecosystem_id: Optional[int] = Field(
        None,
        description="NULL indicates a system role inherited by all ecosystems.",
    )
    badge_color: str = "default"
    badge_icon: Optional[str] = None
    role_config: Dict[str, Any] = Field(default_factory=dict)
    is_system: bool = False
    is_active: bool = True
    sort_order: int = 100
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    # Derived: number of active memberships currently using this role.
    member_count: Optional[int] = Field(
        None,
        description="Number of active memberships currently referencing this role.",
    )
