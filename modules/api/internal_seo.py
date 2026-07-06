"""
Internal SEO Metadata API Endpoints

JWT-authenticated endpoints intended for internal service-to-service communication
(MCP servers, background workers).

These endpoints are mounted under:
  /api/internal/seo/*
via `runtime/api.py`.
"""

import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from modules.api.internal_auth import verify_internal_jwt
from modules.database import SessionLocal
from modules.models import SeoMetadata as SeoMetadataModel
from modules.seo.schema import SeoMetadataUpsertGeneratedRequest
from modules.seo.store import upsert_generated_seo_metadata

router = APIRouter(tags=["internal-seo"], prefix="/internal/seo")
logger = logging.getLogger(__name__)


def _extract_ecosystem_id(claims: dict, x_ecosystem_id: Optional[int]) -> Optional[int]:
    eco = claims.get("ecosystem_id")
    if eco is not None:
        try:
            return int(eco)
        except Exception:
            return None
    if x_ecosystem_id is not None:
        try:
            return int(x_ecosystem_id)
        except Exception:
            return None
    return None


@router.post("/metadata/upsert-generated")
def upsert_generated_metadata_internal(
    payload: SeoMetadataUpsertGeneratedRequest,
    claims: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: Optional[int] = Header(None, alias="X-Ecosystem-ID"),
):
    """
    Upsert generated SEO metadata (Summarizer/MCP).

    Auth: any valid internal JWT (no specific scopes required yet).
    """
    db: Session = SessionLocal()
    try:
        agent_id = claims.get("agent_id")
        inferred_eco_id = _extract_ecosystem_id(claims, x_ecosystem_id)

        # Allow payload.ecosystem_id to win if provided, otherwise fallback to inferred.
        if payload.ecosystem_id is None and inferred_eco_id is not None:
            payload.ecosystem_id = inferred_eco_id

        row = upsert_generated_seo_metadata(
            db,
            payload=payload,
            generated_by_agent_id=int(agent_id) if agent_id is not None else None,
        )
        return {
            "success": True,
            "id": int(row.id),
            "subject_type": row.subject_type,
            "subject_id": int(row.subject_id),
            "ecosystem_id": int(row.ecosystem_id) if row.ecosystem_id is not None else None,
            "last_generated_at": row.last_generated_at.isoformat() if row.last_generated_at else None,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to upsert generated SEO metadata: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to upsert SEO metadata")
    finally:
        db.close()


@router.get("/metadata/{subject_type}/{subject_id}")
def get_seo_metadata_internal(
    subject_type: str,
    subject_id: int,
    claims: dict = Depends(verify_internal_jwt),
):
    """
    Fetch raw stored SEO metadata for debugging.

    Auth: any valid internal JWT.
    """
    db: Session = SessionLocal()
    try:
        row = (
            db.query(SeoMetadataModel)
            .filter(SeoMetadataModel.subject_type == subject_type, SeoMetadataModel.subject_id == int(subject_id))
            .first()
        )
        if not row:
            return {"success": True, "metadata": None}
        return {
            "success": True,
            "metadata": {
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
        }
    except Exception as e:
        logger.error("Failed to fetch SEO metadata: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to fetch SEO metadata")
    finally:
        db.close()


