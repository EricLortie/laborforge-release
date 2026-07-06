"""Public, read-only endpoint for the committed codebase-stats artifact.

The artifact (``frontend/public/codebase_stats.json``) is generated OFFLINE by
``lf stats generate`` and committed to the repo. This endpoint only ever READS
it — the analysis never runs here or on a request — and reports whether the
artifact is *fresh* relative to the deployed commit (i.e. regenerated for this
build). See the plan: public-stats-split-and-codebase-stats.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

logger = logging.getLogger(__name__)

router = APIRouter(tags=["public"])

# modules/api/public/codebase_stats.py -> parents[3] == repo root (/app in containers).
_REPO_ROOT = Path(__file__).resolve().parents[3]
_ARTIFACT_CANDIDATES = (
    _REPO_ROOT / "frontend" / "public" / "codebase_stats.json",
    Path("/app/frontend/public/codebase_stats.json"),
)
# Build-time data: changes only on deploy, so cache hard and revalidate by ETag.
_CACHE_CONTROL = "public, max-age=600, s-maxage=3600, stale-while-revalidate=86400"


def _load_artifact() -> Optional[Dict[str, Any]]:
    for path in _ARTIFACT_CANDIDATES:
        try:
            if path.is_file():
                return json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("codebase_stats: failed reading %s: %s", path, exc)
    return None


def _deploy_commit() -> Optional[str]:
    """The currently-deployed short commit, reused from the status diagnostics."""
    try:
        from modules.api.public.status import _get_deployment_diagnostics

        diag = _get_deployment_diagnostics() or {}
        return (diag.get("git") or {}).get("commit")
    except Exception:
        return None


def _freshness(artifact_commit: Optional[str], deploy_commit: Optional[str]) -> Optional[bool]:
    """True/False when comparable; None when the deploy commit is unknown."""
    if not deploy_commit:
        return None
    return bool(artifact_commit) and artifact_commit == deploy_commit


@router.get("/stats/codebase")
async def get_codebase_stats(request: Request):
    """Build-time codebase statistics (size / complexity / structure / provenance).

    Read-only mirror of the committed ``codebase_stats.json``. ``_meta.fresh`` is
    True when the artifact's commit matches the deployed commit, False when it
    lags (regenerate via ``lf stats generate``), or null when the deploy commit
    can't be determined.
    """
    artifact = _load_artifact()
    if artifact is None:
        return JSONResponse(
            {
                "available": False,
                "reason": "codebase_stats.json not found — run `lf stats generate` and deploy.",
            },
            headers={"Cache-Control": "public, max-age=60"},
        )

    meta = dict(artifact.get("_meta") or {})
    artifact_commit = meta.get("commit")
    deploy_commit = _deploy_commit()
    meta["deployCommit"] = deploy_commit
    meta["fresh"] = _freshness(artifact_commit, deploy_commit)
    artifact["_meta"] = meta
    artifact["available"] = True

    etag = f'"{artifact_commit or "unknown"}"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag, "Cache-Control": _CACHE_CONTROL})
    return JSONResponse(artifact, headers={"ETag": etag, "Cache-Control": _CACHE_CONTROL})
