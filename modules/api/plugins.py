"""Tenant plugin REST API — the self-service upload door.

Lets a tenant UPLOAD a plugin package (manifest + source files) at runtime. The
code is written to a writable, ecosystem-scoped uploads root, audited (AST
code-analysis risk scan), and ingested via ``PluginService``. Tenant-uploaded
code is **unsigned**, so it lands ``pending`` (human review) unless it's
high-risk (rejected) — never auto-approved (plan Decision 4). A superuser
approves it; ``PluginRuntime`` then runs it from the uploads root.

See docs/plans/TENANT_PLUGIN_SYSTEM.md §1 (ingest) + the tenant-upload door.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from modules.api.auth import current_active_user, get_current_superuser
from modules.api.dependencies import get_current_ecosystem_id
from modules.database import get_db
from modules.models import TenantPlugin, User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/plugins", tags=["plugins"])

_UPLOADS_ROOT = os.environ.get("LF_TENANT_PLUGINS_ROOT", "data/uploads/plugins")


def ingest_uploaded_plugin(
    db: Session,
    ecosystem_id: int,
    manifest: Dict[str, Any],
    files: Dict[str, str],
    *,
    user_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Store an uploaded plugin package, audit it, and ingest it (pending review).

    Returns a dict with ``ok`` + the ingest outcome. Never raises. Tenant uploads
    are unsigned → ``pending`` unless high-risk → ``rejected``.
    """
    slug = manifest.get("plugin_slug") or manifest.get("package_id")
    if not slug or not str(slug).strip():
        return {"ok": False, "error": "manifest missing plugin_slug"}
    slug = str(slug).strip()

    # Ecosystem-scoped, writable location.
    root = Path(_UPLOADS_ROOT) / f"ecosystem_{ecosystem_id}" / slug
    try:
        root.mkdir(parents=True, exist_ok=True)
        # Force the trust-relevant fields — a tenant cannot claim platform status.
        mani = dict(manifest)
        mani["package_type"] = "plugin"
        mani["is_platform_agent"] = False
        mani["plugin_slug"] = slug
        (root / "manifest.json").write_text(json.dumps(mani, indent=2), encoding="utf-8")
        for rel, content in (files or {}).items():
            p = Path(rel)
            if p.is_absolute() or ".." in p.parts:
                return {"ok": False, "error": f"illegal source path: {rel}"}
            dest = root / p
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content if isinstance(content, str) else str(content), encoding="utf-8")
    except Exception as exc:
        return {"ok": False, "error": f"could not store package: {exc}"}

    from modules.import_package.code_analyzer import analyze_plugin_code
    from modules.import_package.reader import PluginPackageReader
    from modules.services.entity_management.plugin_service import PluginService

    try:
        reader = PluginPackageReader(str(root))
    except Exception as exc:
        return {"ok": False, "error": f"invalid plugin package: {exc}"}
    errors = reader.validate()
    if errors:
        return {"ok": False, "error": f"package validation failed: {errors}"}

    code = analyze_plugin_code(reader)
    # Tenant-uploaded, unsigned: high risk rejects; everything else needs human
    # review (pending). Never auto-approve unsigned tenant code (Decision 4).
    verdict = "reject" if code.risk_score >= 65 else "escalate"

    try:
        svc = PluginService(db, user_id=user_id, auto_commit=True)
        res = svc.ingest_package(
            reader, ecosystem_id=ecosystem_id, verdict=verdict, risk_score=code.risk_score
        )
    except Exception as exc:
        logger.error("plugin upload ingest failed for %s: %s", slug, exc)
        return {"ok": False, "error": f"ingest failed: {exc}"}
    if not getattr(res, "success", False):
        return {"ok": False, "error": res.error}

    row = res.entity
    return {
        "ok": True,
        "plugin_id": row.id,
        "slug": row.slug,
        "approval_state": row.approval_state,
        "risk_score": row.risk_score,
        "code_issues": [i.code for i in code.issues][:20],
    }


@router.post("/upload")
async def upload_plugin(
    body: Dict[str, Any],
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """Upload a plugin package. Body: ``{"manifest": {...}, "files": {"plugin.py": "..."}}``."""
    manifest = body.get("manifest")
    files = body.get("files") or {}
    if not isinstance(manifest, dict):
        raise HTTPException(status_code=400, detail="'manifest' (object) is required")
    if not isinstance(files, dict) or not files:
        raise HTTPException(status_code=400, detail="'files' (object of path->source) is required")
    result = ingest_uploaded_plugin(
        db, ecosystem_id, manifest, files, user_id=getattr(user, "id", None)
    )
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error"))
    return result


@router.get("")
async def list_plugins(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """List this ecosystem's plugins (+ platform-shipped ones that cascade)."""
    from sqlalchemy import or_

    rows = (
        db.query(TenantPlugin)
        .filter(or_(TenantPlugin.ecosystem_id == ecosystem_id, TenantPlugin.ecosystem_id.is_(None)))
        .all()
    )
    return [
        {
            "id": r.id,
            "slug": r.slug,
            "ecosystem_id": r.ecosystem_id,
            "approval_state": r.approval_state,
            "risk_score": r.risk_score,
            "is_active": r.is_active,
            "entry_points": [e.get("name") for e in (r.entry_points or [])],
        }
        for r in rows
    ]


@router.post("/{plugin_id}/approve")
async def approve_plugin(
    plugin_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_superuser),
):
    """Superuser: approve a pending plugin so it can execute."""
    row = db.query(TenantPlugin).filter(TenantPlugin.id == plugin_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="plugin not found")
    if row.approval_state == "rejected":
        raise HTTPException(status_code=400, detail="cannot approve a rejected plugin")
    row.approval_state = "approved"
    db.commit()
    return {"ok": True, "id": row.id, "slug": row.slug, "approval_state": row.approval_state}
