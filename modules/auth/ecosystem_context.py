from __future__ import annotations

import logging
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import Ecosystem

logger = logging.getLogger(__name__)


def _parse_header_ecosystem_id(request: Request) -> Optional[int]:
    raw = request.headers.get("X-Ecosystem-ID")
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid X-Ecosystem-ID header")


def resolve_ecosystem_id(
    request: Request,
    db: Session,
) -> int:
    """
    Canonical ecosystem resolver.

    Priority:
    1) Path param ecosystem_id (authoritative)
    2) Path param ecosystem_slug or slug (authoritative; resolved via DB)
    3) Header X-Ecosystem-ID (fallback)

    Guardrail:
    - If a path-based ecosystem resolves to an ID and the header is present but mismatched,
      reject with 400 to prevent privilege confusion.
    """
    path_params = getattr(request, "path_params", {}) or {}

    header_id = _parse_header_ecosystem_id(request)

    # 1) ecosystem_id path param (int)
    if "ecosystem_id" in path_params and path_params["ecosystem_id"] is not None:
        try:
            eco_id = int(path_params["ecosystem_id"])
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid ecosystem_id path parameter")

        if header_id is not None and header_id != eco_id:
            raise HTTPException(
                status_code=400,
                detail="Ecosystem context mismatch (path ecosystem_id != X-Ecosystem-ID)",
            )
        return eco_id

    # 2) ecosystem_slug or slug path param (string)
    slug = None
    if "ecosystem_slug" in path_params and path_params["ecosystem_slug"]:
        slug = str(path_params["ecosystem_slug"])
    elif "slug" in path_params and path_params["slug"]:
        slug = str(path_params["slug"])

    if slug:
        eco = db.query(Ecosystem).filter(Ecosystem.slug == slug).first()
        if not eco:
            raise HTTPException(status_code=404, detail="Ecosystem not found")

        if header_id is not None and header_id != int(eco.id):
            raise HTTPException(
                status_code=400,
                detail="Ecosystem context mismatch (path ecosystem_slug != X-Ecosystem-ID)",
            )
        return int(eco.id)

    # 3) header fallback
    if header_id is not None:
        return header_id

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Ecosystem context required (missing path params and X-Ecosystem-ID header)",
    )


def require_ecosystem_id(
    request: Request,
    db: Session = Depends(get_db),
) -> int:
    """FastAPI dependency wrapper around resolve_ecosystem_id()."""
    return resolve_ecosystem_id(request=request, db=db)


