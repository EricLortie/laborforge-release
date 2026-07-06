"""
Images API - Unified image serving and upload endpoints.

This module provides centralized endpoints for serving uploaded images
from ecosystem-scoped storage. All image uploads (avatars, logos, covers, etc.)
are served through this API using FileStorageService to support all storage providers.

Routes:
    GET /api/images/{file_path:path} - Serve uploaded image file by canonical key
"""

import os
import logging
import io
from fastapi import APIRouter, HTTPException, status, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import FileRecord
from modules.services.file_storage_service import FileStorageService

router = APIRouter()
logger = logging.getLogger("api.images")

SIZE_ORDER = ["thumb", "small", "medium", "large", "xl", "full"]


def _coerce_size(value: str | None) -> str | None:
    if not value:
        return None
    v = str(value).strip().lower()
    if v in SIZE_ORDER:
        return v
    return None


def _choose_variant_key(
    *,
    original_key: str,
    requested_size: str,
    file_record: FileRecord,
    db: Session,
) -> str:
    """
    Resolve which canonical_key to serve for a requested size.

    Priority:
    - If original FileRecord.processing_metadata has `image_variants`, prefer it.
    - Else, try deterministic key pattern: `{original_key}__{size}.webp` if it exists.
    - Else, fallback to original.
    """
    if requested_size == "full":
        return original_key

    try:
        pm = file_record.processing_metadata if isinstance(file_record.processing_metadata, dict) else {}
        variants = pm.get("image_variants") if isinstance(pm.get("image_variants"), dict) else {}
        if variants:
            # exact match first
            entry = variants.get(requested_size)
            if isinstance(entry, dict) and isinstance(entry.get("canonical_key"), str):
                return entry["canonical_key"]

            # fallback to nearest within SIZE_ORDER
            try:
                idx = SIZE_ORDER.index(requested_size)
            except ValueError:
                idx = -1
            if idx >= 0:
                fallback_candidates = []
                # prefer next larger then next smaller for legibility
                for step in range(1, len(SIZE_ORDER)):
                    up = idx + step
                    down = idx - step
                    if up < len(SIZE_ORDER) and SIZE_ORDER[up] != "full":
                        fallback_candidates.append(SIZE_ORDER[up])
                    if down >= 0 and SIZE_ORDER[down] != "full":
                        fallback_candidates.append(SIZE_ORDER[down])
                for cand in fallback_candidates:
                    ent = variants.get(cand)
                    if isinstance(ent, dict) and isinstance(ent.get("canonical_key"), str):
                        return ent["canonical_key"]
    except Exception:
        pass

    # Deterministic key fallback (even if metadata wasn't updated)
    det_key = f"{original_key}__{requested_size}.webp"
    exists = db.query(FileRecord).filter(
        FileRecord.canonical_key == det_key,
        FileRecord.ecosystem_id == file_record.ecosystem_id,
        FileRecord.content_type.like("image/%"),
    ).first()
    if exists:
        return det_key

    return original_key


@router.get("/{file_path:path}")
async def serve_image(
    file_path: str,
    size: str | None = Query(None, description="Optional image variant size: thumb|small|medium|large|xl|full"),
    db: Session = Depends(get_db)
):
    """
    Serve an uploaded image file using FileStorageService.
    
    This endpoint serves images from any configured storage provider (local, S3, Azure, etc.)
    by looking up the FileRecord and using FileStorageService to download the file.
    
    Args:
        file_path: Canonical key path (e.g., "eco/1/2025/11/23/uuid_filename.png")
        db: Database session
    
    Returns:
        StreamingResponse with the image file and proper content type
    
    Security:
        - File lookup via database (canonical_key) prevents path traversal
        - 404 for non-existent files or files not in database
    """
    # Look up FileRecord by canonical_key (file_path is the canonical key)
    # Canonical keys are stored as "eco/{ecosystem_id}/..." so we can search directly
    file_record = db.query(FileRecord).filter(
        FileRecord.canonical_key == file_path,
        FileRecord.content_type.like("image/%")
    ).first()
    
    if not file_record:
        logger.warning(f"Image record not found for canonical key: {file_path}")
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Image not found"
        )
    
    ecosystem_id = file_record.ecosystem_id

    requested_size = _coerce_size(size)
    serve_key = file_path
    serve_record = file_record
    if requested_size:
        serve_key = _choose_variant_key(
            original_key=file_path,
            requested_size=requested_size,
            file_record=file_record,
            db=db,
        )
        if serve_key != file_path:
            # Critical: constrain the variant lookup to the same ecosystem
            # as the original file.  Without the ecosystem_id filter a
            # canonical_key collision (e.g. a deterministic variant key
            # scheme that happens to exist under another tenant) would
            # cause us to serve a different ecosystem's file — and worse,
            # to rebuild the FileStorageService with that ecosystem's
            # credentials below.
            maybe = db.query(FileRecord).filter(
                FileRecord.canonical_key == serve_key,
                FileRecord.ecosystem_id == file_record.ecosystem_id,
                FileRecord.content_type.like("image/%"),
            ).first()
            if maybe:
                serve_record = maybe
                ecosystem_id = maybe.ecosystem_id
            else:
                # No variant for this tenant — fall back to serving the
                # original rather than risking a cross-tenant match.
                serve_key = file_path
    
    # Download file using FileStorageService (works with all storage providers)
    storage_service = FileStorageService(db, ecosystem_id)
    file_data = await storage_service.download_file_by_key(canonical_key=serve_key)
    
    if not file_data:
        logger.warning(f"Could not download image file for key: {file_path}")
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Image file not found in storage"
        )
    
    # Read file data
    content = file_data.read()
    
    # Return streaming response with proper content type
    return StreamingResponse(
        io.BytesIO(content),
        media_type=serve_record.content_type,
        headers={
            "Content-Disposition": f'inline; filename="{serve_record.original_filename}"',
            "Cache-Control": "public, max-age=31536000"  # Cache for 1 year
        }
    )

