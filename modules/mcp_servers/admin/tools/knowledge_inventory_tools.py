"""Cross-tenant knowledge inventory tools for the admin MCP server.

Exposes the platform-wide ontology / memory / glossary aggregators
that already exist as REST endpoints, so the Guard-style scheduled
check-ins and any agent operating against the admin MCP can audit
knowledge accumulation across every ecosystem in one call.

These wrap, in order:

  * ``GET /ontology/admin/all-stats``        (per-eco + platform totals)
  * ``GET /api/memories/admin/all-stats``    (per-eco + platform totals)
  * ``GET /glossary/admin/platform-stats``   (platform totals + per-eco
                                              tenant-term counts)

Read-only tools. Each call hits the live DB through the service layer
the REST endpoints use, so the response shape is identical to the
REST aggregators and a downstream consumer can switch between them
without remapping fields.

The unified "knowledge inventory" report (one tool that combines all
three subjects into a single coherent per-tenant view, suitable for
"how well is each tenant building distinct knowledge?") is the
followup PR -- this module only ships the per-subject aggregators.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

from modules.mcp_servers._framework import mcp_tool

logger = logging.getLogger(__name__)


class KnowledgeInventoryToolsMixin:
    """Cross-tenant knowledge inventory tools.

    Tools:
      * ``get_platform_ontology_stats``  -- per-eco + platform totals
      * ``get_platform_memory_stats``    -- per-eco + platform totals
      * ``get_platform_glossary_stats``  -- platform totals + tenants
    """

    @mcp_tool()
    async def get_platform_ontology_stats(self) -> Dict[str, Any]:
        """Cross-tenant ontology statistics.

        Returns the same shape as ``GET /ontology/admin/all-stats``:
        per-ecosystem stats from ``OntologyService.get_stats()`` plus
        platform-wide totals (entities, relationships, ecosystems
        with ontology enabled).
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Ecosystem
            from modules.services.ontology_service import OntologyService

            db = SessionLocal()
            try:
                ecosystems = db.query(Ecosystem).order_by(Ecosystem.id.asc()).all()
                per_eco: List[Dict[str, Any]] = []
                total_entities = 0
                total_relationships = 0
                ecosystems_with_ontology = 0

                for eco in ecosystems:
                    try:
                        service = OntologyService(db, eco.id)
                        stats = service.get_stats() or {}
                    except Exception as exc:
                        logger.warning(
                            "get_stats failed for ecosystem %s: %s",
                            eco.id, exc,
                        )
                        stats = {"error": str(exc)}

                    if stats.get("ontology_enabled"):
                        ecosystems_with_ontology += 1
                        total_entities += int(stats.get("total_entities", 0) or 0)
                        total_relationships += int(stats.get("total_relationships", 0) or 0)

                    per_eco.append({
                        "ecosystem_id": eco.id,
                        "ecosystem_slug": eco.slug,
                        "ecosystem_name": eco.name,
                        **stats,
                    })

                return {
                    "success": True,
                    "ecosystems": per_eco,
                    "total_ecosystems_with_ontology": ecosystems_with_ontology,
                    "total_entities_platform": total_entities,
                    "total_relationships_platform": total_relationships,
                }
            finally:
                db.close()
        except Exception as exc:
            logger.exception("get_platform_ontology_stats failed: %s", exc)
            return {"success": False, "error": str(exc)}

    @mcp_tool()
    async def get_platform_memory_stats(self) -> Dict[str, Any]:
        """Cross-tenant memory statistics.

        Returns the same shape as ``GET /api/memories/admin/all-stats``:
        per-ecosystem stats from
        ``MemoryManager.get_memory_stats(ecosystem_id)`` plus
        platform-wide totals (memories, accesses, by-category histogram).
        Includes active AND inactive ecosystems so degraded tenants
        don't disappear from the inventory.
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Ecosystem
            from modules.conversations.memory_management import get_memory_manager

            db = SessionLocal()
            try:
                manager = get_memory_manager(db)
                ecosystems = db.query(Ecosystem).order_by(Ecosystem.id.asc()).all()
                per_eco: List[Dict[str, Any]] = []
                total_memories = 0
                total_accesses = 0
                ecosystems_with_memories = 0
                by_category_platform: Dict[str, int] = {}

                for eco in ecosystems:
                    stats = manager.get_memory_stats(ecosystem_id=eco.id) or {}
                    eco_total = int(stats.get("total_memories", 0) or 0)
                    eco_accesses = int(stats.get("total_accesses", 0) or 0)
                    eco_by_cat = stats.get("by_category", {}) or {}

                    if eco_total > 0:
                        ecosystems_with_memories += 1
                    total_memories += eco_total
                    total_accesses += eco_accesses
                    for category, count in eco_by_cat.items():
                        by_category_platform[category] = (
                            by_category_platform.get(category, 0) + int(count or 0)
                        )

                    per_eco.append({
                        "ecosystem_id": eco.id,
                        "ecosystem_slug": eco.slug,
                        "ecosystem_name": eco.name,
                        "total_memories": eco_total,
                        "by_category": eco_by_cat,
                        "average_importance": float(
                            stats.get("average_importance", 0.0) or 0.0
                        ),
                        "total_accesses": eco_accesses,
                        "old_memories_180d": int(stats.get("old_memories_180d", 0) or 0),
                        "low_importance_count": int(
                            stats.get("low_importance_count", 0) or 0
                        ),
                    })

                return {
                    "success": True,
                    "ecosystems": per_eco,
                    "total_ecosystems_with_memories": ecosystems_with_memories,
                    "total_memories_platform": total_memories,
                    "total_accesses_platform": total_accesses,
                    "by_category_platform": by_category_platform,
                }
            finally:
                db.close()
        except Exception as exc:
            logger.exception("get_platform_memory_stats failed: %s", exc)
            return {"success": False, "error": str(exc)}

    @mcp_tool()
    async def get_platform_glossary_stats(self) -> Dict[str, Any]:
        """Cross-tenant glossary statistics.

        Returns the same shape as ``GET /glossary/admin/platform-stats``:
        platform-wide term count (rows where ``ecosystem_id IS NULL``),
        ``ecosystems_with_terms`` count, plus per-ecosystem tenant-term
        counts.
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Ecosystem, GlossaryTerm

            db = SessionLocal()
            try:
                platform_count = (
                    db.query(GlossaryTerm)
                    .filter(
                        GlossaryTerm.ecosystem_id.is_(None),
                        GlossaryTerm.archived_at.is_(None),
                    )
                    .count()
                )
                ecosystems = db.query(Ecosystem).order_by(Ecosystem.id.asc()).all()
                per_eco: List[Dict[str, Any]] = []
                ecosystems_with_terms = 0
                total_tenant_terms = 0

                for eco in ecosystems:
                    eco_count = (
                        db.query(GlossaryTerm)
                        .filter(
                            GlossaryTerm.ecosystem_id == eco.id,
                            GlossaryTerm.archived_at.is_(None),
                        )
                        .count()
                    )
                    if eco_count > 0:
                        ecosystems_with_terms += 1
                    total_tenant_terms += eco_count
                    per_eco.append({
                        "ecosystem_id": eco.id,
                        "ecosystem_slug": eco.slug,
                        "ecosystem_name": eco.name,
                        "term_count": eco_count,
                    })

                return {
                    "success": True,
                    "platform_term_count": platform_count,
                    "ecosystems_with_terms": ecosystems_with_terms,
                    "total_tenant_terms": total_tenant_terms,
                    "ecosystems": per_eco,
                }
            finally:
                db.close()
        except Exception as exc:
            logger.exception("get_platform_glossary_stats failed: %s", exc)
            return {"success": False, "error": str(exc)}
