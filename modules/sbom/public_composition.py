"""Public-safe platform composition rollup for /stats and dashboard snapshots."""

from __future__ import annotations

import logging
from typing import Any, Dict

from sqlalchemy.orm import Session

from modules.models import Ecosystem
from modules.sbom.generator import generate_sbom_summary

logger = logging.getLogger(__name__)


def build_public_platform_composition_summary(db: Session) -> Dict[str, Any]:
    """Aggregate CycloneDX composition counts across active ecosystems.

    Public-safe: counts and signature coverage only (no vulnerabilities).
    """
    ecosystems = (
        db.query(Ecosystem)
        .filter(
            Ecosystem.is_active == True,  # noqa: E712
            ~Ecosystem.slug.like("memtest%"),
            ~Ecosystem.slug.like("test%"),
            ~Ecosystem.slug.like("dbg%"),
        )
        .all()
    )

    total_components = 0
    total_services = 0
    total_signed = 0
    total_unsigned = 0
    type_counts: Dict[str, int] = {}
    eco_summaries = []

    for eco in ecosystems:
        try:
            summary = generate_sbom_summary(db, eco.id)
            total_components += summary["total_components"]
            total_services += summary["total_services"]
            total_signed += summary["signed_components"]
            total_unsigned += summary["unsigned_components"]
            for t, c in summary["component_counts"].items():
                type_counts[t] = type_counts.get(t, 0) + c
            eco_summaries.append({
                "slug": eco.slug,
                "name": eco.name,
                "components": summary["total_components"],
                "services": summary["total_services"],
            })
        except Exception as exc:
            logger.warning(
                "Public platform composition: skipped ecosystem %s: %s",
                getattr(eco, "slug", eco.id),
                exc,
            )

    sig_pct = round(total_signed / total_components * 100, 1) if total_components else 0

    return {
        "format": "CycloneDX 1.6",
        "ecosystems": len(eco_summaries),
        "total_components": total_components,
        "total_services": total_services,
        "component_types": type_counts,
        "signature_coverage_pct": sig_pct,
        "ecosystems_detail": eco_summaries,
    }
