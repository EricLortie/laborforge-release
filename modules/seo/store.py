from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from modules.models import SeoMetadata
from modules.seo.schema import SeoMetadataUpsertGeneratedRequest, SeoMetadataUpsertOverrideRequest
from modules.utils import utcnow


def upsert_generated_seo_metadata(
    db: Session,
    *,
    payload: SeoMetadataUpsertGeneratedRequest,
    generated_by_agent_id: Optional[int] = None,
) -> SeoMetadata:
    row = (
        db.query(SeoMetadata)
        .filter(SeoMetadata.subject_type == payload.subject_type, SeoMetadata.subject_id == int(payload.subject_id))
        .first()
    )
    if not row:
        row = SeoMetadata(
            ecosystem_id=payload.ecosystem_id,
            subject_type=payload.subject_type,
            subject_id=int(payload.subject_id),
        )

    # Keep ecosystem_id stable if present; allow first-write to set it.
    if row.ecosystem_id is None and payload.ecosystem_id is not None:
        row.ecosystem_id = int(payload.ecosystem_id)

    row.generated_title = (payload.generated_title or None)
    row.generated_description = (payload.generated_description or None)
    row.generated_image_url = (payload.generated_image_url or None)
    row.generated_type = (payload.generated_type or None)
    row.generated_canonical_path = (payload.generated_canonical_path or None)

    row.last_generated_at = utcnow()
    row.last_generated_by_agent_id = int(generated_by_agent_id) if generated_by_agent_id is not None else None
    row.source_summary_id = int(payload.source_summary_id) if payload.source_summary_id is not None else None

    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def upsert_override_seo_metadata(
    db: Session,
    *,
    payload: SeoMetadataUpsertOverrideRequest,
) -> SeoMetadata:
    row = (
        db.query(SeoMetadata)
        .filter(SeoMetadata.subject_type == payload.subject_type, SeoMetadata.subject_id == int(payload.subject_id))
        .first()
    )
    if not row:
        row = SeoMetadata(
            ecosystem_id=payload.ecosystem_id,
            subject_type=payload.subject_type,
            subject_id=int(payload.subject_id),
        )

    # Keep ecosystem_id stable if present; allow first-write to set it.
    if row.ecosystem_id is None and payload.ecosystem_id is not None:
        row.ecosystem_id = int(payload.ecosystem_id)

    row.override_title = (payload.override_title or None)
    row.override_description = (payload.override_description or None)
    row.override_image_url = (payload.override_image_url or None)
    row.override_type = (payload.override_type or None)
    row.override_canonical_path = (payload.override_canonical_path or None)

    db.add(row)
    db.commit()
    db.refresh(row)
    return row



