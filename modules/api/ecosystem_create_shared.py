"""Shared validation + service dispatch for ecosystem create endpoints.

REST (`/api/admin/ecosystems`), superuser auth alias
(`/api/auth/admin/ecosystems`), and internal Admin MCP
(`/api/internal/admin/ecosystems/create`) all converge on
``EcosystemService.create()``; this module holds the slug validation and
service call they share so the three doors cannot drift.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional

from fastapi import HTTPException
from slugify import slugify
from sqlalchemy.orm import Session

from modules.constants import is_reserved_ecosystem_slug
from modules.models import Ecosystem
from modules.services.entity_management import EcosystemService
from modules.services.entity_management.types import EntityResult

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*[a-z0-9]$|^[a-z0-9]$")


def normalize_ecosystem_slug(name: str, slug: Optional[str] = None) -> str:
    return slug or slugify(name)


def validate_ecosystem_slug(slug: str) -> None:
    if not _SLUG_RE.match(slug):
        raise HTTPException(
            status_code=400,
            detail=(
                "Slug must contain only lowercase letters, numbers, and hyphens, "
                "and cannot start or end with a hyphen"
            ),
        )
    if is_reserved_ecosystem_slug(slug):
        raise HTTPException(
            status_code=400,
            detail=f"Slug '{slug}' is reserved and cannot be used for tenant ecosystems",
        )


def assert_slug_available(db: Session, slug: str) -> None:
    existing = db.query(Ecosystem).filter_by(slug=slug).first()
    if existing:
        raise HTTPException(
            status_code=400,
            detail=f"Ecosystem with slug '{slug}' already exists",
        )


def create_ecosystem_via_service(
    db: Session,
    *,
    name: str,
    slug: Optional[str] = None,
    description: Optional[str] = None,
    ecosystem_prompt: Optional[str] = None,
    logo_url: Optional[str] = None,
    website_url: Optional[str] = None,
    contact_email: Optional[str] = None,
    settings: Optional[dict] = None,
    is_active: bool = True,
    primary_agent_id: Optional[int] = None,
    user_id: Optional[int] = None,
    validate_slug: bool = True,
) -> EntityResult:
    resolved_slug = normalize_ecosystem_slug(name, slug)
    if validate_slug:
        validate_ecosystem_slug(resolved_slug)
    assert_slug_available(db, resolved_slug)

    service = EcosystemService(db=db, user_id=user_id)
    return service.create(
        name=name,
        slug=resolved_slug,
        description=description,
        ecosystem_prompt=ecosystem_prompt,
        logo_url=logo_url,
        website_url=website_url,
        contact_email=contact_email,
        settings=settings or {},
        is_active=is_active,
        primary_agent_id=primary_agent_id,
    )


def ecosystem_create_response(
    ecosystem: Ecosystem,
    *,
    iso_timestamps: bool = False,
) -> Dict[str, Any]:
    created_at = ecosystem.created_at
    if iso_timestamps and created_at is not None and hasattr(created_at, "isoformat"):
        created_at = created_at.isoformat()
    return {
        "id": ecosystem.id,
        "name": ecosystem.name,
        "slug": ecosystem.slug,
        "description": ecosystem.description,
        "ecosystem_prompt": ecosystem.ecosystem_prompt,
        "logo_url": ecosystem.logo_url,
        "website_url": ecosystem.website_url,
        "contact_email": ecosystem.contact_email,
        "settings": ecosystem.settings,
        "is_active": ecosystem.is_active,
        "primary_agent_id": ecosystem.primary_agent_id,
        "created_at": created_at,
    }
