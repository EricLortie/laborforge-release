"""
Discoveries Report Section

Analyzes memories and ontology data to identify high-signal, high-value
new discoveries from agent learning and knowledge extraction.

This section surfaces:
- New high-confidence ontology entities
- Important relationships discovered
- Memory patterns and insights
- Knowledge growth metrics
"""

import logging
from datetime import datetime
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session
from sqlalchemy import func, and_, or_, desc

from modules.services.report_sections.base import (
    SectionRenderer,
    SectionMetadata,
    SectionResult,
)
from modules.services.report_sections.registry import register_section

logger = logging.getLogger(__name__)


@register_section("discoveries")
class DiscoveriesSectionRenderer(SectionRenderer):
    """
    Render high-signal discoveries from ontology and memory analysis.

    Identifies valuable new knowledge extracted by agents during the period.
    """

    metadata = SectionMetadata(
        name="discoveries",
        display_name="Discoveries",
        description="High-signal insights from agent learning and knowledge extraction",
        default_priority=3,  # After highlights, before conversations
        default_enabled=True,
        tags=["intelligence", "ontology", "memory", "insights"],
        applicable_report_types=["daily", "weekly", "monthly"],
    )

    async def render(
        self,
        db: Session,
        ecosystem_id: int,
        period_start: datetime,
        period_end: datetime,
        config: Dict[str, Any],
    ) -> SectionResult:
        from modules.models import OntologyEntity, OntologyRelationship, MemoryEntry

        # Configuration
        min_confidence = config.get("min_confidence", 0.7)
        top_n_entities = config.get("top_n_entities", 10)
        top_n_relationships = config.get("top_n_relationships", 5)

        # === NEW ONTOLOGY ENTITIES ===
        new_entities = (
            db.query(OntologyEntity)
            .filter(
                OntologyEntity.ecosystem_id == ecosystem_id,
                OntologyEntity.recorded_at >= period_start,
                OntologyEntity.recorded_at <= period_end,
                OntologyEntity.archived_at.is_(None),
            )
            .order_by(desc(OntologyEntity.confidence))
            .all()
        )

        # Filter high-confidence entities
        high_confidence_entities = [
            e for e in new_entities
            if e.confidence and e.confidence >= min_confidence
        ]

        # Count by entity type
        entities_by_type: Dict[str, int] = {}
        for e in new_entities:
            entities_by_type[e.entity_type] = entities_by_type.get(e.entity_type, 0) + 1

        # Top entities for display
        top_entities = [
            {
                "name": e.name,
                "type": e.entity_type,
                "confidence": round(e.confidence, 2) if e.confidence else None,
                "description": e.description[:100] if e.description else None,
            }
            for e in high_confidence_entities[:top_n_entities]
        ]

        # === NEW RELATIONSHIPS ===
        new_relationships = (
            db.query(OntologyRelationship)
            .filter(
                OntologyRelationship.ecosystem_id == ecosystem_id,
                OntologyRelationship.recorded_at >= period_start,
                OntologyRelationship.recorded_at <= period_end,
                OntologyRelationship.valid_to.is_(None),  # Active relationships only
            )
            .order_by(desc(OntologyRelationship.confidence))
            .limit(50)
            .all()
        )

        # Filter high-confidence relationships
        high_confidence_rels = [
            r for r in new_relationships
            if r.confidence and r.confidence >= min_confidence
        ]

        # Count by relationship type
        rels_by_type: Dict[str, int] = {}
        for r in new_relationships:
            rels_by_type[r.relationship_type] = rels_by_type.get(r.relationship_type, 0) + 1

        # Top relationships with entity names
        top_relationships = []
        for r in high_confidence_rels[:top_n_relationships]:
            source = db.query(OntologyEntity).filter(
                OntologyEntity.id == r.source_entity_id
            ).first()
            target = db.query(OntologyEntity).filter(
                OntologyEntity.id == r.target_entity_id
            ).first()
            if source and target:
                top_relationships.append({
                    "source": source.name,
                    "relationship": r.relationship_type,
                    "target": target.name,
                    "confidence": round(r.confidence, 2) if r.confidence else None,
                })

        # === MEMORY INSIGHTS ===
        # Count new memories in period
        new_memories = (
            db.query(func.count(MemoryEntry.id))
            .filter(
                MemoryEntry.ecosystem_id == ecosystem_id,
                MemoryEntry.timestamp >= period_start,
                MemoryEntry.timestamp <= period_end,
            )
            .scalar() or 0
        )

        # === BUILD RESULT ===
        data = {
            "new_entities_count": len(new_entities),
            "high_confidence_entities": len(high_confidence_entities),
            "entities_by_type": dict(sorted(
                entities_by_type.items(),
                key=lambda x: x[1],
                reverse=True
            )[:10]),
            "top_entities": top_entities,
            "new_relationships_count": len(new_relationships),
            "high_confidence_relationships": len(high_confidence_rels),
            "relationships_by_type": dict(sorted(
                rels_by_type.items(),
                key=lambda x: x[1],
                reverse=True
            )[:10]),
            "top_relationships": top_relationships,
            "new_memories": new_memories,
            "min_confidence_threshold": min_confidence,
        }

        # Calculate discovery score (simple heuristic)
        discovery_score = (
            len(high_confidence_entities) * 2 +
            len(high_confidence_rels) * 3 +
            (new_memories // 10)
        )
        data["discovery_score"] = discovery_score

        markdown = self._render_markdown(data, config)
        metrics = self.extract_metrics(data)

        return SectionResult(name="discoveries", data=data, markdown=markdown, metrics=metrics)

    def _render_markdown(self, data: Dict[str, Any], config: Dict[str, Any]) -> str:
        lines = [
            "## Discoveries",
            f"**Discovery Score:** {data['discovery_score']} "
            f"({data['high_confidence_entities']} entities, "
            f"{data['high_confidence_relationships']} relationships)",
            "",
        ]

        # Top entities
        if data.get("top_entities"):
            lines.append("### New High-Signal Entities")
            for e in data["top_entities"][:5]:
                conf_str = f" ({e['confidence']:.0%})" if e.get('confidence') else ""
                lines.append(f"- **{e['name']}** [{e['type']}]{conf_str}")
                if e.get("description"):
                    lines.append(f"  _{e['description']}..._")
            lines.append("")

        # Entity type breakdown
        if data.get("entities_by_type"):
            lines.append("### Entities by Type")
            for etype, count in list(data["entities_by_type"].items())[:5]:
                lines.append(f"- {etype}: {count}")
            lines.append("")

        # Top relationships
        if data.get("top_relationships"):
            lines.append("### Key Relationships Discovered")
            for r in data["top_relationships"]:
                conf_str = f" ({r['confidence']:.0%})" if r.get('confidence') else ""
                lines.append(f"- {r['source']} **{r['relationship']}** {r['target']}{conf_str}")
            lines.append("")

        # Summary stats
        lines.append("### Knowledge Growth")
        lines.append(f"- **New Entities:** {data['new_entities_count']} "
                     f"({data['high_confidence_entities']} high-confidence)")
        lines.append(f"- **New Relationships:** {data['new_relationships_count']} "
                     f"({data['high_confidence_relationships']} high-confidence)")
        lines.append(f"- **Memory Entries:** {data['new_memories']}")
        lines.append("")

        return "\n".join(lines)

    def extract_metrics(self, data: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "discovery_score": data["discovery_score"],
            "new_entities": data["new_entities_count"],
            "new_relationships": data["new_relationships_count"],
            "high_confidence_discoveries": (
                data["high_confidence_entities"] +
                data["high_confidence_relationships"]
            ),
        }


@register_section("knowledge_graph")
class KnowledgeGraphSectionRenderer(SectionRenderer):
    """
    Render overall knowledge graph statistics and health.

    Provides a summary of the ecosystem's accumulated knowledge.
    """

    metadata = SectionMetadata(
        name="knowledge_graph",
        display_name="Knowledge Graph",
        description="Overall ontology statistics and knowledge base health",
        default_priority=80,
        default_enabled=False,  # Enable for weekly/monthly or on-demand
        tags=["ontology", "knowledge"],
        applicable_report_types=["weekly", "monthly"],
    )

    async def render(
        self,
        db: Session,
        ecosystem_id: int,
        period_start: datetime,
        period_end: datetime,
        config: Dict[str, Any],
    ) -> SectionResult:
        from modules.models import OntologyEntity, OntologyRelationship, OntologyVersion

        # Total active entities
        total_entities = (
            db.query(func.count(OntologyEntity.id))
            .filter(
                OntologyEntity.ecosystem_id == ecosystem_id,
                OntologyEntity.archived_at.is_(None),
                OntologyEntity.valid_to.is_(None),
            )
            .scalar() or 0
        )

        # Total active relationships
        total_relationships = (
            db.query(func.count(OntologyRelationship.id))
            .filter(
                OntologyRelationship.ecosystem_id == ecosystem_id,
                OntologyRelationship.valid_to.is_(None),  # No archived_at on relationships
            )
            .scalar() or 0
        )

        # Entities by type (overall)
        entities_by_type = dict(
            db.query(OntologyEntity.entity_type, func.count(OntologyEntity.id))
            .filter(
                OntologyEntity.ecosystem_id == ecosystem_id,
                OntologyEntity.archived_at.is_(None),
            )
            .group_by(OntologyEntity.entity_type)
            .order_by(desc(func.count(OntologyEntity.id)))
            .limit(10)
            .all()
        )

        # Average confidence
        avg_confidence = (
            db.query(func.avg(OntologyEntity.confidence))
            .filter(
                OntologyEntity.ecosystem_id == ecosystem_id,
                OntologyEntity.archived_at.is_(None),
                OntologyEntity.confidence.isnot(None),
            )
            .scalar()
        )

        # Current ontology version
        current_version = (
            db.query(OntologyVersion)
            .filter(OntologyVersion.ecosystem_id == ecosystem_id)
            .order_by(desc(OntologyVersion.created_at))
            .first()
        )

        data = {
            "total_entities": total_entities,
            "total_relationships": total_relationships,
            "entities_by_type": entities_by_type,
            "average_confidence": round(float(avg_confidence or 0), 2),
            "ontology_version": current_version.version if current_version else "N/A",
            "graph_density": round(total_relationships / max(total_entities, 1), 2),
        }

        markdown = self._render_markdown(data, config)

        return SectionResult(name="knowledge_graph", data=data, markdown=markdown, metrics={})

    def _render_markdown(self, data: Dict[str, Any], config: Dict[str, Any]) -> str:
        lines = [
            "## Knowledge Graph",
            f"- **Total Entities:** {data['total_entities']}",
            f"- **Total Relationships:** {data['total_relationships']}",
            f"- **Graph Density:** {data['graph_density']} relationships/entity",
            f"- **Average Confidence:** {data['average_confidence']:.0%}",
            f"- **Ontology Version:** {data['ontology_version']}",
        ]

        if data.get("entities_by_type"):
            lines.append("\n**Entity Types:**")
            for etype, count in list(data["entities_by_type"].items())[:5]:
                lines.append(f"- {etype}: {count}")

        lines.append("")
        return "\n".join(lines)
