"""
Knowledge Graph Building Workflow Helpers

Functions to support automatic knowledge graph population from content.
"""

import logging
import re
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


# Common entity type patterns
ENTITY_PATTERNS = {
    "person": [
        r'\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)\b',  # Names like "John Smith"
    ],
    "organization": [
        r'\b([A-Z][a-zA-Z]+(?:\s+(?:Inc|LLC|Corp|Ltd|Company|Organization|Foundation|Institute))?\.?)\b',
    ],
    "technology": [
        r'\b(AI|ML|LLM|API|SDK|Framework|Platform|System|Service|Database|Server)\b',
    ],
    "concept": [
        r'\b([A-Z][a-z]+(?:ization|ment|tion|ness|ity))\b',  # Abstract nouns
    ],
}

# Common relationship patterns
RELATIONSHIP_PATTERNS = [
    (r'(\w+)\s+(?:is|are)\s+(?:a|an|the)\s+(\w+)', "is_a"),
    (r'(\w+)\s+(?:works?\s+(?:for|at|with))\s+(\w+)', "works_with"),
    (r'(\w+)\s+(?:uses?|utilizes?)\s+(\w+)', "uses"),
    (r'(\w+)\s+(?:creates?|produces?|generates?)\s+(\w+)', "creates"),
    (r'(\w+)\s+(?:depends?\s+on|requires?)\s+(\w+)', "depends_on"),
    (r'(\w+)\s+(?:contains?|includes?|has)\s+(\w+)', "contains"),
]


def extract_entities_from_text(
    content: str,
    entity_types: Optional[List[str]] = None,
    min_mentions: int = 1,
    **kwargs,
) -> Dict[str, Any]:
    """
    Extract potential entities from text content.

    This is a heuristic extraction - agent should verify and enhance.

    Args:
        content: Text to extract entities from
        entity_types: Types to extract (person, organization, technology, concept)
        min_mentions: Minimum mentions to include

    Returns:
        Dict with extracted entities grouped by type
    """
    if not entity_types:
        entity_types = list(ENTITY_PATTERNS.keys())

    entities = {}
    all_mentions = {}

    for entity_type in entity_types:
        if entity_type not in ENTITY_PATTERNS:
            continue

        type_entities = []
        for pattern in ENTITY_PATTERNS[entity_type]:
            matches = re.findall(pattern, content)
            for match in matches:
                entity_name = match.strip() if isinstance(match, str) else match[0].strip()
                if len(entity_name) > 2:  # Skip very short matches
                    all_mentions[entity_name] = all_mentions.get(entity_name, 0) + 1

        # Filter by minimum mentions
        for name, count in all_mentions.items():
            if count >= min_mentions:
                type_entities.append({
                    "name": name,
                    "type": entity_type,
                    "mentions": count,
                    "confidence": min(0.9, 0.5 + (count * 0.1)),
                })

        if type_entities:
            entities[entity_type] = type_entities

    # Flatten for easier processing
    all_entities = []
    for entity_type, type_entities in entities.items():
        all_entities.extend(type_entities)

    return {
        "entities": all_entities,
        "entity_count": len(all_entities),
        "types_found": list(entities.keys()),
        "extraction_method": "pattern_matching",
    }


def extract_relationships_from_text(
    content: str,
    entities: List[Dict[str, Any]],
    **kwargs,
) -> Dict[str, Any]:
    """
    Extract potential relationships between entities.

    Args:
        content: Text to analyze
        entities: Previously extracted entities

    Returns:
        Dict with potential relationships
    """
    entity_names = {e["name"].lower(): e for e in entities}
    relationships = []

    for pattern, rel_type in RELATIONSHIP_PATTERNS:
        matches = re.findall(pattern, content, re.IGNORECASE)
        for match in matches:
            if len(match) >= 2:
                source = match[0].strip()
                target = match[1].strip()

                # Check if both entities are known
                source_entity = entity_names.get(source.lower())
                target_entity = entity_names.get(target.lower())

                if source_entity or target_entity:
                    relationships.append({
                        "source": source,
                        "target": target,
                        "relationship_type": rel_type,
                        "source_known": source_entity is not None,
                        "target_known": target_entity is not None,
                        "confidence": 0.6 if (source_entity and target_entity) else 0.4,
                    })

    # Deduplicate
    seen = set()
    unique_relationships = []
    for rel in relationships:
        key = (rel["source"].lower(), rel["target"].lower(), rel["relationship_type"])
        if key not in seen:
            seen.add(key)
            unique_relationships.append(rel)

    return {
        "relationships": unique_relationships,
        "relationship_count": len(unique_relationships),
        "extraction_method": "pattern_matching",
    }


def prepare_entity_for_graph(
    entity: Dict[str, Any],
    ecosystem_id: int,
    source_content_id: Optional[int] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Prepare an entity for insertion into the knowledge graph.

    Args:
        entity: Extracted entity dict
        ecosystem_id: Ecosystem context
        source_content_id: ID of source content (for provenance)

    Returns:
        Dict formatted for ontology API
    """
    return {
        "name": entity.get("name"),
        "entity_type": entity.get("type", "concept"),
        "ecosystem_id": ecosystem_id,
        "properties": {
            "extraction_confidence": entity.get("confidence", 0.5),
            "mention_count": entity.get("mentions", 1),
            "source_content_id": source_content_id,
            "extracted_at": datetime.now(timezone.utc).isoformat(),
        },
        "needs_verification": entity.get("confidence", 0.5) < 0.7,
    }


def prepare_relationship_for_graph(
    relationship: Dict[str, Any],
    source_entity_id: int,
    target_entity_id: int,
    ecosystem_id: int,
    **kwargs,
) -> Dict[str, Any]:
    """
    Prepare a relationship for insertion into the knowledge graph.

    Args:
        relationship: Extracted relationship dict
        source_entity_id: ID of source entity in graph
        target_entity_id: ID of target entity in graph
        ecosystem_id: Ecosystem context

    Returns:
        Dict formatted for ontology API
    """
    return {
        "source_entity_id": source_entity_id,
        "target_entity_id": target_entity_id,
        "relationship_type": relationship.get("relationship_type", "related_to"),
        "ecosystem_id": ecosystem_id,
        "properties": {
            "extraction_confidence": relationship.get("confidence", 0.5),
            "extracted_at": datetime.now(timezone.utc).isoformat(),
        },
        "needs_verification": relationship.get("confidence", 0.5) < 0.6,
    }


def deduplicate_with_existing(
    new_entities: List[Dict[str, Any]],
    existing_entities: List[Dict[str, Any]],
    similarity_threshold: float = 0.85,
    **kwargs,
) -> Dict[str, Any]:
    """
    Check new entities against existing ones to avoid duplicates.

    Args:
        new_entities: Newly extracted entities
        existing_entities: Entities already in the graph
        similarity_threshold: Threshold for considering a match

    Returns:
        Dict with new entities, matches, and merge suggestions
    """
    truly_new = []
    matches = []
    merge_suggestions = []

    existing_names = {e.get("name", "").lower(): e for e in existing_entities}

    for entity in new_entities:
        name = entity.get("name", "").lower()

        # Exact match
        if name in existing_names:
            matches.append({
                "new": entity,
                "existing": existing_names[name],
                "match_type": "exact",
            })
            continue

        # Fuzzy match (simple containment check)
        fuzzy_match = None
        for existing_name, existing in existing_names.items():
            if name in existing_name or existing_name in name:
                # Check word overlap
                new_words = set(name.split())
                existing_words = set(existing_name.split())
                overlap = len(new_words & existing_words) / max(len(new_words), len(existing_words))
                if overlap >= similarity_threshold:
                    fuzzy_match = existing
                    break

        if fuzzy_match:
            merge_suggestions.append({
                "new": entity,
                "existing": fuzzy_match,
                "similarity": overlap,
            })
        else:
            truly_new.append(entity)

    return {
        "new_entities": truly_new,
        "exact_matches": matches,
        "merge_suggestions": merge_suggestions,
        "new_count": len(truly_new),
        "match_count": len(matches),
        "merge_count": len(merge_suggestions),
    }


# ============================================================================
# Workflow-callable functions
# ============================================================================

def workflow_extract_entities(
    content: str,
    entity_types: Optional[List[str]] = None,
    min_mentions: int = 1,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for entity extraction."""
    return extract_entities_from_text(
        content=content,
        entity_types=entity_types,
        min_mentions=min_mentions,
    )


def workflow_extract_relationships(
    content: str,
    entities: List[Dict[str, Any]],
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for relationship extraction."""
    return extract_relationships_from_text(
        content=content,
        entities=entities,
    )


def workflow_prepare_entity(
    entity: Dict[str, Any],
    ecosystem_id: int,
    source_content_id: Optional[int] = None,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for entity preparation."""
    return prepare_entity_for_graph(
        entity=entity,
        ecosystem_id=ecosystem_id,
        source_content_id=source_content_id,
    )


def workflow_deduplicate_entities(
    new_entities: List[Dict[str, Any]],
    existing_entities: List[Dict[str, Any]],
    similarity_threshold: float = 0.85,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for deduplication."""
    return deduplicate_with_existing(
        new_entities=new_entities,
        existing_entities=existing_entities,
        similarity_threshold=similarity_threshold,
    )
