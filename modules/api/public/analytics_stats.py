"""Public, read-only endpoint for audience/traffic analytics (the read path).

Serves the latest precomputed ``ga_analytics_snapshots`` row — never calls the
Data API on a request. Gated by the per-scope public opt-in
(``settings.public_transparency.show_public_analytics``, default OFF) and exposes
an aggregate-only subset (no property ID / PII). Sibling to /stats/codebase.
See docs/features/GA4_ANALYTICS_READPATH.md.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.database import get_db

logger = logging.getLogger(__name__)

router = APIRouter(tags=["public"])

# Snapshot data refreshes daily; cache moderately and revalidate by ETag.
_CACHE_CONTROL = "public, max-age=300, s-maxage=900, stale-while-revalidate=86400"


def is_public_analytics_visible(db: Session, ecosystem_id: int) -> bool:
    """Whether a scope's public surfaces may expose audience analytics.

    Opt-in, default OFF (fail-closed) — mirrors is_platform_public_cost_visible
    but inverts the default for the more sensitive audience data.
    """
    from modules.cascading_config import CascadingConfigManager

    try:
        cfg, _, _ = CascadingConfigManager(db).get_public_transparency_config(ecosystem_id)
        return bool(cfg.get("show_public_analytics", False))
    except Exception as exc:
        logger.warning("Failed to resolve public analytics visibility: %s", exc)
        return False


def build_public_analytics_payload(snapshot) -> Dict[str, Any]:
    """Aggregate-only public subset from a snapshot row (no property_id / PII)."""
    if snapshot is None:
        return {"available": False, "reason": "no analytics snapshot yet"}
    breakdowns = snapshot.breakdowns or {}
    return {
        "available": True,
        "scope": snapshot.scope,
        "window": snapshot.window,
        "metrics": snapshot.metrics or {},
        "topPages": breakdowns.get("topPages", []),
        "topCountries": breakdowns.get("topCountries", []),
        "capturedAt": snapshot.captured_at.isoformat() if snapshot.captured_at else None,
        "source": "snapshot",
    }


@router.get("/stats/analytics")
async def get_public_analytics(
    request: Request,
    ecosystem: Optional[str] = None,
    window: str = "28d",
    db: Session = Depends(get_db),
):
    """Latest audience/traffic snapshot for the public /stats surface.

    Platform scope by default; ``?ecosystem=<slug>`` for a tenant that has opted
    in. Gated by ``settings.public_transparency.show_public_analytics`` (default
    OFF) and aggregate-only. Returns ``{available: false}`` when opted out, the
    ecosystem is unknown, or no snapshot exists yet (no provider configured).
    """
    from modules.models import Ecosystem
    from modules.services.ga_analytics_snapshot_service import GaAnalyticsSnapshotService

    scope = "platform"
    opt_in_ecosystem_id = ADMIN_ECOSYSTEM_ID
    snapshot_ecosystem_id: Optional[int] = None

    if ecosystem:
        eco = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem).first()
        if not eco:
            return JSONResponse(
                {"available": False, "reason": "unknown ecosystem"},
                headers={"Cache-Control": "public, max-age=60"},
            )
        scope = "ecosystem"
        opt_in_ecosystem_id = eco.id
        snapshot_ecosystem_id = eco.id

    if not is_public_analytics_visible(db, opt_in_ecosystem_id):
        return JSONResponse(
            {"available": False, "reason": "public analytics disabled"},
            headers={"Cache-Control": "public, max-age=300"},
        )

    service = GaAnalyticsSnapshotService(db)
    snapshot = service.get_latest(scope=scope, window=window, ecosystem_id=snapshot_ecosystem_id)
    payload = build_public_analytics_payload(snapshot)

    etag = f'"{payload.get("capturedAt") or "none"}-{scope}-{window}"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag, "Cache-Control": _CACHE_CONTROL})
    return JSONResponse(payload, headers={"ETag": etag, "Cache-Control": _CACHE_CONTROL})
