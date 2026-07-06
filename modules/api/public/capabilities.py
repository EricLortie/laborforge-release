"""Public, read-only capability & access census served from a committed artifact.

The artifact (``frontend/public/capability_census.json``) is generated OFFLINE from the
platform capability & access audit (``docs/audit/``) and committed to the repo. This endpoint
only ever READS it — no analysis runs here or on a request — mirroring the
``/api/public/stats/codebase`` pattern.

It exposes the capability x access-paradigm matrix (public / user / agent x view / act) plus a
built-vs-proven maturity field, a provider-depth summary, and a point-in-time "what fires vs
idle" live overlay. Regenerate the artifact after a re-audit (the Phase-4 analog of
``lf stats generate`` for codebase_stats.json).

v2 (noted, not yet wired): refresh ``liveOverlay`` per-request from the live status census
(``modules.api.public.status._build_public_platform_stats_from_snapshot``) so the volatile
proven/idle signals stay current without regenerating the whole artifact.
"""
from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

logger = logging.getLogger(__name__)

router = APIRouter(tags=["public"])

# modules/api/public/capabilities.py -> parents[3] == repo root (/app in containers).
_REPO_ROOT = Path(__file__).resolve().parents[3]
_ARTIFACT_CANDIDATES = (
    _REPO_ROOT / "frontend" / "public" / "capability_census.json",
    Path("/app/frontend/public/capability_census.json"),
)
# Build-time data: changes only when the audit is regenerated and deployed. Cache hard, revalidate by ETag.
_CACHE_CONTROL = "public, max-age=600, s-maxage=3600, stale-while-revalidate=86400"


def _load_artifact() -> Optional[Dict[str, Any]]:
    for path in _ARTIFACT_CANDIDATES:
        try:
            if path.is_file():
                return json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("capability_census: failed reading %s: %s", path, exc)
    return None


def _etag(artifact: Dict[str, Any]) -> str:
    """Stable ETag derived from the artifact's identity (no commit in _meta to key on)."""
    meta = artifact.get("_meta") or {}
    basis = f"{meta.get('generatedAt', '')}-{meta.get('schemaVersion', '')}-{len(artifact.get('domains') or [])}"
    return f'"{hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16]}"'


def _summary_view(artifact: Dict[str, Any]) -> Dict[str, Any]:
    """Aggregate counts + overlay only — omits the per-capability detail for lightweight consumers."""
    return {
        "_meta": artifact.get("_meta"),
        "summary": artifact.get("summary"),
        "legend": artifact.get("legend"),
        "liveOverlay": artifact.get("liveOverlay"),
        "docs": artifact.get("docs"),
        "available": True,
    }


@router.get("/capabilities")
async def get_capability_census(request: Request, view: Optional[str] = None):
    """Platform capability & access census (read-only mirror of the committed artifact).

    Returns the capability x access-paradigm matrix (public / user / agent x view / act), a
    built-vs-proven maturity field, a provider-depth summary, and a live "fires vs idle" overlay.
    Pass ``?view=summary`` for the aggregate counts only (omits per-capability detail).
    """
    artifact = _load_artifact()
    if artifact is None:
        return JSONResponse(
            {
                "available": False,
                "reason": "capability_census.json not found — regenerate from the audit and deploy.",
            },
            headers={"Cache-Control": "public, max-age=60"},
        )

    etag = _etag(artifact)
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag, "Cache-Control": _CACHE_CONTROL})

    body = _summary_view(artifact) if (view or "").lower() == "summary" else {**artifact, "available": True}
    return JSONResponse(body, headers={"ETag": etag, "Cache-Control": _CACHE_CONTROL})
