"""
SBOM API — CycloneDX 1.6 bill of materials per ecosystem.

Endpoints:
    GET /api/ecosystems/{ecosystem_id}/sbom   — ecosystem-scoped SBOM
    GET /api/admin/platform/sbom              — platform-wide (superuser only)
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy.orm import Session

from modules.database import get_db_session
from modules.api.dependencies import get_current_ecosystem_id
from modules.api.auth import current_active_user, get_current_superuser
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.models import DashboardSnapshot, Ecosystem, User
from modules.sbom.public_composition import build_public_platform_composition_summary

logger = logging.getLogger(__name__)

router = APIRouter(tags=["sbom"])

_COMPOSITION_CACHE_CONTROL = "public, max-age=300, s-maxage=900"


def _composition_etag(snapshot_at: Optional[str]) -> str:
    return f"\"{snapshot_at or 'live'}\""


def _read_platform_composition_from_snapshot(db: Session) -> tuple[Optional[dict], Optional[str]]:
    snapshot = (
        db.query(DashboardSnapshot)
        .filter(DashboardSnapshot.scope == "platform", DashboardSnapshot.ecosystem_id.is_(None))
        .order_by(DashboardSnapshot.snapshot_at.desc())
        .first()
    )
    if not snapshot or not isinstance(snapshot.dashboard_data, dict):
        return None, None
    composition = snapshot.dashboard_data.get("composition")
    if not isinstance(composition, dict) or composition.get("error"):
        return None, None
    snapshot_at = snapshot.snapshot_at.isoformat() if snapshot.snapshot_at else None
    return composition, snapshot_at


@router.get("/public/sbom/platform-summary")
async def get_public_platform_composition(
    request: Request,
    response: Response,
    db: Session = Depends(get_db_session),
):
    """Public platform composition summary — component counts and signature
    coverage across all active ecosystems. No vulnerabilities, no details."""
    try:
        composition, snapshot_at = _read_platform_composition_from_snapshot(db)
        if composition is None:
            composition = build_public_platform_composition_summary(db)
            snapshot_at = None

        etag = _composition_etag(snapshot_at)
        if request.headers.get("if-none-match") == etag:
            response.status_code = 304
            response.headers["ETag"] = etag
            response.headers["Cache-Control"] = _COMPOSITION_CACHE_CONTROL
            return {}

        response.headers["ETag"] = etag
        response.headers["Cache-Control"] = _COMPOSITION_CACHE_CONTROL
        if snapshot_at:
            composition = {**composition, "_meta": {"source": "snapshot", "snapshot_at": snapshot_at}}
        else:
            composition = {**composition, "_meta": {"source": "live", "snapshot_at": None}}
        return composition
    except Exception as e:
        logger.exception(f"Public SBOM summary failed: {e}")
        return {"error": str(e)}


@router.get("/public/sbom/ecosystem/{ecosystem_slug}")
async def get_public_ecosystem_composition(
    ecosystem_slug: str,
    db: Session = Depends(get_db_session),
):
    """Public per-ecosystem composition — counts only, no vulnerabilities."""
    eco = db.query(Ecosystem).filter(
        Ecosystem.slug == ecosystem_slug,
        Ecosystem.is_active == True,
    ).first()
    if not eco:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    try:
        from modules.sbom.generator import generate_sbom_summary
        s = generate_sbom_summary(db, eco.id)
        return {
            "ecosystem_slug": eco.slug,
            "ecosystem_name": eco.name,
            "format": "CycloneDX 1.6",
            "total_components": s["total_components"],
            "total_services": s["total_services"],
            "component_types": s["component_counts"],
            "signature_coverage_pct": s["signature_coverage_pct"],
        }
    except Exception as e:
        logger.exception(f"Public ecosystem composition failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# =========================================================================
# AUTHENTICATED endpoints (ecosystem member or superuser)
# =========================================================================


@router.get("/ecosystems/{ecosystem_id}/sbom")
async def get_ecosystem_sbom(
    ecosystem_id: int,
    include_tools: bool = Query(True, description="Include per-MCP-server discovered tools"),
    redact: bool = Query(False, description="Strip persona/instructions content for external sharing"),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user),
):
    """Generate a CycloneDX 1.6 SBOM for an ecosystem.

    Returns the full composition: agents, skills, workflows, jobs, MCP servers,
    their dependencies, and any active vulnerabilities (degraded entities, open
    circuit breakers, failed integrity checks).
    """
    eco = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not eco:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    try:
        from modules.sbom.generator import generate_ecosystem_sbom
        sbom = generate_ecosystem_sbom(
            db, ecosystem_id, include_tools=include_tools, redact=redact,
        )
        return sbom
    except Exception as e:
        logger.exception(f"SBOM generation failed for ecosystem {ecosystem_id}: {e}")
        raise HTTPException(status_code=500, detail=f"SBOM generation failed: {e}")


@router.get("/admin/platform/sbom")
async def get_platform_sbom(
    include_tools: bool = Query(False, description="Include tools (large payload)"),
    redact: bool = Query(False, description="Strip content for external sharing"),
    db: Session = Depends(get_db_session),
    user: User = Depends(get_current_superuser),
):
    """Generate a platform-wide SBOM covering all active ecosystems.

    Superuser only. Aggregates per-ecosystem SBOMs into a single CycloneDX document.
    """
    try:
        from modules.sbom.generator import generate_ecosystem_sbom
        import uuid
        from datetime import datetime, timezone

        ecosystems = (
            db.query(Ecosystem)
            .filter(
                Ecosystem.is_active == True,
                ~Ecosystem.slug.like("memtest%"),
                ~Ecosystem.slug.like("test%"),
                ~Ecosystem.slug.like("dbg%"),
            )
            .all()
        )

        all_components = []
        all_services = []
        all_dependencies = []
        all_vulnerabilities = []

        for eco in ecosystems:
            try:
                sbom = generate_ecosystem_sbom(
                    db, eco.id, include_tools=include_tools, redact=redact,
                )
                all_components.extend(sbom.get("components", []))
                all_services.extend(sbom.get("services", []))
                all_dependencies.extend(sbom.get("dependencies", []))
                all_vulnerabilities.extend(sbom.get("vulnerabilities", []))
            except Exception as e:
                logger.warning(f"SBOM generation failed for ecosystem {eco.slug}: {e}")

        # Deduplicate system-wide MCP services (they appear in every ecosystem SBOM)
        seen_refs = set()
        deduped_services = []
        for svc in all_services:
            ref = svc.get("bom-ref", "")
            if ref not in seen_refs:
                seen_refs.add(ref)
                deduped_services.append(svc)

        platform_sbom = {
            "bomFormat": "CycloneDX",
            "specVersion": "1.6",
            "serialNumber": f"urn:uuid:{uuid.uuid4()}",
            "version": 1,
            "metadata": {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "tools": {
                    "components": [
                        {
                            "type": "application",
                            "name": "laborforge-sbom-generator",
                            "version": "1.0.0",
                        }
                    ]
                },
                "component": {
                    "type": "application",
                    "bom-ref": "platform:laborforge",
                    "name": "LaborForge Platform",
                    "version": "1.0.0",
                    "description": "Multi-tenant autonomous AI platform",
                },
            },
            "components": all_components,
            "services": deduped_services,
            "dependencies": all_dependencies,
            "vulnerabilities": all_vulnerabilities,
        }

        return platform_sbom

    except Exception as e:
        logger.exception(f"Platform SBOM generation failed: {e}")
        raise HTTPException(status_code=500, detail=f"SBOM generation failed: {e}")
