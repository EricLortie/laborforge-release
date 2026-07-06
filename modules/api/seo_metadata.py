from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from modules.api.auth import current_active_user
from modules.database import get_db
from modules.models import (
    User,
    UserEcosystemMembership,
    SeoMetadata as SeoMetadataModel,
    Ecosystem,
    Agent,
    Content,
    SocialPost,
    SocialRoom,
)
from modules.seo.resolver import resolve_effective_seo_metadata
from modules.seo.schema import SeoMetadataUpsertOverrideRequest
from modules.seo.store import upsert_override_seo_metadata
from modules.constants import UserEcosystemRole

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/seo-metadata", tags=["seo-metadata"])


def _require_admin(db: Session, user: User, ecosystem_id: int) -> None:
    if user.is_superuser:
        return
    membership = (
        db.query(UserEcosystemMembership)
        .filter(UserEcosystemMembership.user_id == user.id, UserEcosystemMembership.ecosystem_id == int(ecosystem_id))
        .first()
    )
    if not membership or membership.role not in UserEcosystemRole.admin_roles():
        raise HTTPException(status_code=403, detail="Admin role required")


def _require_subject_in_ecosystem(db: Session, *, subject_type: str, subject_id: int, ecosystem_id: int) -> None:
    st = (subject_type or "").strip()
    sid = int(subject_id)
    eco = int(ecosystem_id)

    if st == "ecosystem":
        if sid != eco:
            raise HTTPException(status_code=400, detail="ecosystem subject_id must match X-Ecosystem-ID")
        if not db.query(Ecosystem).filter(Ecosystem.id == sid).first():
            raise HTTPException(status_code=404, detail="Ecosystem not found")
        return

    if st == "agent":
        a = db.query(Agent).filter(Agent.id == sid).first()
        if not a:
            raise HTTPException(status_code=404, detail="Agent not found")
        if int(a.ecosystem_id or 0) != eco:
            raise HTTPException(status_code=403, detail="Agent not in this ecosystem")
        return

    if st == "content":
        c = db.query(Content).filter(Content.id == sid).first()
        if not c:
            raise HTTPException(status_code=404, detail="Content not found")
        if int(c.ecosystem_id or 0) != eco:
            raise HTTPException(status_code=403, detail="Content not in this ecosystem")
        return

    if st == "social_post":
        p = db.query(SocialPost).filter(SocialPost.id == sid).first()
        if not p:
            raise HTTPException(status_code=404, detail="Post not found")
        if int(p.ecosystem_id or 0) != eco:
            raise HTTPException(status_code=403, detail="Post not in this ecosystem")
        return

    if st == "social_room":
        r = db.query(SocialRoom).filter(SocialRoom.id == sid).first()
        if not r:
            raise HTTPException(status_code=404, detail="Room not found")
        if int(r.owner_ecosystem_id or 0) != eco:
            raise HTTPException(status_code=403, detail="Room not in this ecosystem")
        return

    raise HTTPException(status_code=400, detail=f"Unsupported subject_type '{st}'")


@router.get("/{subject_type}/{subject_id}")
async def get_seo_metadata(
    subject_type: str,
    subject_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
    user: User = Depends(current_active_user),
):
    _require_admin(db, user, ecosystem_id)
    _require_subject_in_ecosystem(db, subject_type=subject_type, subject_id=subject_id, ecosystem_id=ecosystem_id)

    row = (
        db.query(SeoMetadataModel)
        .filter(SeoMetadataModel.subject_type == subject_type, SeoMetadataModel.subject_id == int(subject_id))
        .first()
    )
    effective = resolve_effective_seo_metadata(
        db,
        subject_type=subject_type,
        subject_id=int(subject_id),
        request_path=None,
        request_base_url=None,
    )

    return {
        "success": True,
        "record": None
        if not row
        else {
            "id": int(row.id),
            "ecosystem_id": int(row.ecosystem_id) if row.ecosystem_id is not None else None,
            "subject_type": row.subject_type,
            "subject_id": int(row.subject_id),
            "generated_title": row.generated_title,
            "generated_description": row.generated_description,
            "generated_image_url": row.generated_image_url,
            "generated_type": row.generated_type,
            "generated_canonical_path": row.generated_canonical_path,
            "override_title": row.override_title,
            "override_description": row.override_description,
            "override_image_url": row.override_image_url,
            "override_type": row.override_type,
            "override_canonical_path": row.override_canonical_path,
            "last_generated_at": row.last_generated_at.isoformat() if row.last_generated_at else None,
            "last_generated_by_agent_id": int(row.last_generated_by_agent_id) if row.last_generated_by_agent_id is not None else None,
            "source_summary_id": int(row.source_summary_id) if row.source_summary_id is not None else None,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        },
        "effective": effective.model_dump(),
    }


@router.put("/{subject_type}/{subject_id}/override")
async def upsert_seo_override(
    subject_type: str,
    subject_id: int,
    payload: SeoMetadataUpsertOverrideRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
    user: User = Depends(current_active_user),
):
    _require_admin(db, user, ecosystem_id)
    _require_subject_in_ecosystem(db, subject_type=subject_type, subject_id=subject_id, ecosystem_id=ecosystem_id)

    # Ensure payload subject fields match path
    payload.subject_type = subject_type
    payload.subject_id = int(subject_id)
    payload.ecosystem_id = int(ecosystem_id)

    row = upsert_override_seo_metadata(db, payload=payload)
    effective = resolve_effective_seo_metadata(
        db,
        subject_type=subject_type,
        subject_id=int(subject_id),
        request_path=None,
        request_base_url=None,
    )
    return {
        "success": True,
        "id": int(row.id),
        "effective": effective.model_dump(),
    }


