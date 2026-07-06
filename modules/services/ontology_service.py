"""
Ontology Service with Redis Caching

High-performance ontology access for ecosystem agents.
Provides knowledge graph operations including entity management,
relationship tracking, graph traversal, and terminology resolution.

MULTI-TENANT: All operations are scoped to a specific ecosystem.
CACHED: Uses Redis for high-performance schema and entity access.
"""

import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from modules.cache_manager import RedisCacheManager
from modules.models import (
    Agent,
    Ecosystem,
    OntologyEntity,
    OntologyExtractionLog,
    OntologyRelationship,
    OntologyVersion,
)

logger = logging.getLogger(__name__)


class OntologyService:
    """
    High-performance ontology access with Redis caching.

    Cache TTLs:
    - Schema: 1 hour (rarely changes)
    - Entity search: 30 minutes (moderate change rate)
    - Graph traversal: 15 minutes (frequently accessed, moderate staleness OK)
    - Entity by ID: 1 hour (immutable once created)

    MULTI-TENANT: Each instance is scoped to a single ecosystem.
    """

    CACHE_TTL_SCHEMA = 3600       # 1 hour
    CACHE_TTL_ENTITIES = 1800     # 30 minutes
    CACHE_TTL_GRAPH = 900         # 15 minutes
    CACHE_TTL_ENTITY = 3600       # 1 hour

    def __init__(self, db: Session, ecosystem_id: int):
        """
        Initialize ontology service for a specific ecosystem.

        Args:
            db: SQLAlchemy session
            ecosystem_id: Ecosystem this service operates within
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.cache = RedisCacheManager()

    # =========================================================================
    # SCHEMA OPERATIONS
    # =========================================================================

    def get_active_ontology(self) -> Optional[dict]:
        """
        Get the active ontology schema for this ecosystem.
        Cached for performance.

        Returns:
            The ontology schema dict or None if not enabled
        """
        cache_key = self.cache.build_key("ontology", "schema", str(self.ecosystem_id))

        # Check cache
        cached = self.cache.get_json(cache_key)
        if cached:
            logger.debug(f"Ontology schema cache hit for ecosystem {self.ecosystem_id}")
            return cached

        # Query database
        version = self.db.query(OntologyVersion).filter(
            OntologyVersion.ecosystem_id == self.ecosystem_id,
            OntologyVersion.is_active == True
        ).first()

        if not version:
            logger.debug(f"No active ontology for ecosystem {self.ecosystem_id}")
            return None

        result = version.schema_json
        self.cache.set_json(cache_key, result, ttl=self.CACHE_TTL_SCHEMA)
        return result

    def get_active_version(self) -> Optional[OntologyVersion]:
        """Get the active OntologyVersion record."""
        return self.db.query(OntologyVersion).filter(
            OntologyVersion.ecosystem_id == self.ecosystem_id,
            OntologyVersion.is_active == True
        ).first()

    def get_entity_types(self) -> list[dict]:
        """Get list of valid entity types from ontology."""
        ontology = self.get_active_ontology()
        if not ontology:
            return []
        return ontology.get("entity_types", [])

    def get_relationship_types(self) -> list[dict]:
        """Get list of valid relationship types from ontology."""
        ontology = self.get_active_ontology()
        if not ontology:
            return []
        return ontology.get("relationship_types", [])

    def get_terminology(self) -> dict[str, str]:
        """Get terminology mappings for this ecosystem."""
        ontology = self.get_active_ontology()
        if not ontology:
            return {}
        return ontology.get("terminology", {})

    def get_extraction_config(self) -> dict:
        """Get extraction configuration for this ecosystem."""
        ontology = self.get_active_ontology()
        if not ontology:
            return {}
        return ontology.get("extraction_config", {})

    def get_inference_rules(self) -> dict:
        """
        Get inference rules configuration for this ecosystem.

        Returns dict with:
        - enabled: bool (whether inference is active)
        - enabled_types: list of enabled inference types
        - transitive_rules: list of transitive rule definitions
        - inverse_rules: dict of inverse mappings
        - confidence_multiplier: float for inferred relationship confidence
        """
        ontology = self.get_active_ontology()
        if not ontology:
            return self._get_default_inference_rules()

        config = ontology.get("inference_rules", {})
        # Merge with defaults for any missing keys
        defaults = self._get_default_inference_rules()
        return {
            "enabled": config.get("enabled", defaults["enabled"]),
            "enabled_types": config.get("enabled_types", defaults["enabled_types"]),
            "transitive_rules": config.get("transitive_rules", defaults["transitive_rules"]),
            "inverse_rules": config.get("inverse_rules", defaults["inverse_rules"]),
            "confidence_multiplier": config.get("confidence_multiplier", defaults["confidence_multiplier"]),
        }

    def _get_default_inference_rules(self) -> dict:
        """Get default inference rules configuration."""
        return {
            "enabled": True,
            "enabled_types": ["transitive", "inverse", "compositional"],
            "transitive_rules": [
                {"from": ["manages", "manages"], "to": "has_authority_over"},
                {"from": ["part_of", "part_of"], "to": "part_of"},
                {"from": ["subsidiary_of", "subsidiary_of"], "to": "subsidiary_of"},
                {"from": ["depends_on", "depends_on"], "to": "depends_on"},
            ],
            "inverse_rules": {
                "works_for": "employs",
                "manages": "managed_by",
                "reports_to": "has_report",
                "part_of": "contains",
                "subsidiary_of": "parent_of",
                "created": "created_by",
            },
            "confidence_multiplier": 0.9,
        }

    def update_inference_rules(
        self,
        enabled: Optional[bool] = None,
        enabled_types: Optional[list[str]] = None,
        transitive_rules: Optional[list[dict]] = None,
        inverse_rules: Optional[dict] = None,
        confidence_multiplier: Optional[float] = None
    ) -> dict:
        """
        Update inference rules configuration for this ecosystem.

        Args:
            enabled: Enable/disable inference
            enabled_types: List of inference types to enable
            transitive_rules: List of transitive rule definitions
            inverse_rules: Dict of inverse relationship mappings
            confidence_multiplier: Multiplier for inferred confidence scores

        Returns:
            Updated inference rules config
        """
        version = self.get_active_version()
        if not version:
            raise ValueError("No active ontology version for this ecosystem")

        schema = dict(version.schema_json)
        inference_rules = schema.get("inference_rules", self._get_default_inference_rules())

        # Update provided fields
        if enabled is not None:
            inference_rules["enabled"] = enabled
        if enabled_types is not None:
            # Validate types
            valid_types = {"transitive", "inverse", "compositional"}
            for t in enabled_types:
                if t not in valid_types:
                    raise ValueError(f"Invalid inference type: {t}. Valid: {valid_types}")
            inference_rules["enabled_types"] = enabled_types
        if transitive_rules is not None:
            # Validate structure
            for rule in transitive_rules:
                if "from" not in rule or "to" not in rule:
                    raise ValueError("Transitive rules must have 'from' and 'to' keys")
                if not isinstance(rule["from"], list) or len(rule["from"]) != 2:
                    raise ValueError("'from' must be a list of exactly 2 relationship types")
            inference_rules["transitive_rules"] = transitive_rules
        if inverse_rules is not None:
            inference_rules["inverse_rules"] = inverse_rules
        if confidence_multiplier is not None:
            if not 0.0 <= confidence_multiplier <= 1.0:
                raise ValueError("confidence_multiplier must be between 0.0 and 1.0")
            inference_rules["confidence_multiplier"] = confidence_multiplier

        # Save to schema
        schema["inference_rules"] = inference_rules
        version.schema_json = schema
        self.db.commit()

        # Invalidate cache
        self.invalidate_schema_cache()

        return inference_rules

    # =========================================================================
    # ENTITY OPERATIONS
    # =========================================================================

    def search_entities(
        self,
        query: Optional[str] = None,
        entity_type: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
        include_archived: bool = False
    ) -> list[dict]:
        """
        Search entities by text query and/or type.

        Args:
            query: Text to search for in name/description
            entity_type: Filter by entity type
            limit: Maximum results to return
            offset: Offset for pagination
            include_archived: Include archived entities

        Returns:
            List of entity dicts
        """
        # Build cache key
        cache_components = [
            str(self.ecosystem_id),
            query or "",
            entity_type or "",
            str(limit),
            str(offset),
            str(include_archived)
        ]
        cache_hash = hashlib.sha256(":".join(cache_components).encode()).hexdigest()[:12]
        cache_key = self.cache.build_key("ontology", "search", str(self.ecosystem_id), cache_hash)

        # Check cache
        cached = self.cache.get_json(cache_key)
        if cached:
            return cached

        # Build query
        q = self.db.query(OntologyEntity).filter(
            OntologyEntity.ecosystem_id == self.ecosystem_id
        )

        if not include_archived:
            q = q.filter(OntologyEntity.archived_at == None)
            q = q.filter(OntologyEntity.valid_to == None)

        if entity_type:
            q = q.filter(OntologyEntity.entity_type == entity_type)

        # Text search on name and description
        if query and query.strip():
            search_term = f"%{query.strip().lower()}%"
            q = q.filter(or_(
                func.lower(OntologyEntity.name).like(search_term),
                func.lower(OntologyEntity.canonical_name).like(search_term),
                func.lower(OntologyEntity.description).like(search_term)
            ))

        # Order by recency
        q = q.order_by(OntologyEntity.created_at.desc())

        results = q.offset(offset).limit(limit).all()
        result_dicts = [self._entity_to_dict(e) for e in results]

        self.cache.set_json(cache_key, result_dicts, ttl=self.CACHE_TTL_ENTITIES)
        return result_dicts

    def count_entities(
        self,
        query: Optional[str] = None,
        entity_type: Optional[str] = None,
        include_archived: bool = False
    ) -> int:
        """
        Count entities matching search criteria.

        Args:
            query: Text to search for in name/description
            entity_type: Filter by entity type
            include_archived: Include archived entities

        Returns:
            Total count of matching entities
        """
        q = self.db.query(func.count(OntologyEntity.id)).filter(
            OntologyEntity.ecosystem_id == self.ecosystem_id
        )

        if not include_archived:
            q = q.filter(OntologyEntity.archived_at == None)
            q = q.filter(OntologyEntity.valid_to == None)

        if entity_type:
            q = q.filter(OntologyEntity.entity_type == entity_type)

        if query and query.strip():
            search_term = f"%{query.strip().lower()}%"
            q = q.filter(or_(
                func.lower(OntologyEntity.name).like(search_term),
                func.lower(OntologyEntity.canonical_name).like(search_term),
                func.lower(OntologyEntity.description).like(search_term)
            ))

        return q.scalar() or 0

    def get_entity(self, entity_id: int) -> Optional[dict]:
        """Get entity by ID with caching."""
        cache_key = self.cache.build_key(
            "ontology", "entity", str(self.ecosystem_id), str(entity_id)
        )

        cached = self.cache.get_json(cache_key)
        if cached:
            return cached

        entity = self.db.query(OntologyEntity).filter(
            OntologyEntity.id == entity_id,
            OntologyEntity.ecosystem_id == self.ecosystem_id
        ).first()

        if not entity:
            return None

        result = self._entity_to_dict(entity)
        self.cache.set_json(cache_key, result, ttl=self.CACHE_TTL_ENTITY)
        return result

    def get_entity_by_name(
        self,
        entity_type: str,
        name: str,
        include_archived: bool = False
    ) -> Optional[dict]:
        """
        Find entity by type and name.

        Args:
            entity_type: The entity type
            name: The entity name (will be normalized)
            include_archived: Include archived entities

        Returns:
            Entity dict or None
        """
        canonical_name = self._normalize_name(name)

        q = self.db.query(OntologyEntity).filter(
            OntologyEntity.ecosystem_id == self.ecosystem_id,
            OntologyEntity.entity_type == entity_type,
            OntologyEntity.canonical_name == canonical_name
        )

        if not include_archived:
            q = q.filter(OntologyEntity.archived_at == None)
            q = q.filter(OntologyEntity.valid_to == None)

        entity = q.first()
        return self._entity_to_dict(entity) if entity else None

    def add_entity(
        self,
        entity_type: str,
        name: str,
        properties: Optional[dict] = None,
        description: Optional[str] = None,
        source_type: str = "manual",
        source_id: Optional[str] = None,
        source_context: Optional[str] = None,
        extracted_by_agent_id: Optional[int] = None,
        confidence: float = 1.0
    ) -> dict:
        """
        Add or update an entity.
        Checks for duplicates by canonical name.

        Args:
            entity_type: Type from ontology schema (e.g., "Person", "Client")
            name: Entity name
            properties: Property dict matching ontology schema
            description: Optional description
            source_type: Provenance ("conversation", "document", "manual", "agent", "import")
            source_id: Reference to source
            source_context: Text context where entity was found
            extracted_by_agent_id: Agent that extracted this entity
            confidence: Extraction confidence (0.0-1.0)

        Returns:
            Entity dict with 'created' bool indicating if new

        Raises:
            ValueError: If entity_type is not valid for this ontology
        """
        # Validate entity type
        ontology = self.get_active_ontology()
        if ontology:
            valid_types = [e["name"] for e in ontology.get("entity_types", [])]
            if entity_type not in valid_types:
                raise ValueError(
                    f"Invalid entity type '{entity_type}'. "
                    f"Valid types: {', '.join(valid_types)}"
                )

        # Normalize name
        canonical_name = self._normalize_name(name)

        # Check for existing entity
        existing = self.db.query(OntologyEntity).filter(
            OntologyEntity.ecosystem_id == self.ecosystem_id,
            OntologyEntity.entity_type == entity_type,
            OntologyEntity.canonical_name == canonical_name,
            OntologyEntity.archived_at == None
        ).first()

        if existing:
            # Update existing entity
            if properties:
                existing.properties = {**(existing.properties or {}), **(properties or {})}
            if description and not existing.description:
                existing.description = description
            existing.updated_at = datetime.now(timezone.utc)
            self.db.commit()
            # Property updates don't need search invalidation (name didn't change)
            self._invalidate_entity_cache(existing.id, invalidate_search=False)
            result = self._entity_to_dict(existing)
            result["created"] = False
            return result

        # Get active version
        version = self.get_active_version()

        # Create new entity
        entity = OntologyEntity(
            ecosystem_id=self.ecosystem_id,
            ontology_version_id=version.id if version else None,
            entity_type=entity_type,
            name=name,
            canonical_name=canonical_name,
            description=description,
            properties=properties or {},
            source_type=source_type,
            source_id=source_id,
            source_context=source_context,
            extracted_by_agent_id=extracted_by_agent_id,
            confidence=confidence
        )

        # Generate embedding if possible
        embedding = self._generate_embedding(f"{entity_type}: {name}. {description or ''}")
        if embedding:
            entity.embedding = json.dumps(embedding)

        self.db.add(entity)
        self.db.commit()

        self._invalidate_search_cache()
        logger.info(f"Created entity: {entity_type}/{name} (id={entity.id})")

        result = self._entity_to_dict(entity)
        result["created"] = True
        return result

    def update_entity(
        self,
        entity_id: int,
        properties: Optional[dict] = None,
        description: Optional[str] = None,
        is_verified: Optional[bool] = None,
        verification_notes: Optional[str] = None
    ) -> Optional[dict]:
        """
        Update an existing entity.

        Args:
            entity_id: Entity to update
            properties: Properties to merge (not replace)
            description: New description
            is_verified: Mark as verified
            verification_notes: Verification notes

        Returns:
            Updated entity dict or None if not found
        """
        entity = self.db.query(OntologyEntity).filter(
            OntologyEntity.id == entity_id,
            OntologyEntity.ecosystem_id == self.ecosystem_id
        ).first()

        if not entity:
            return None

        if properties:
            entity.properties = {**(entity.properties or {}), **properties}
        if description is not None:
            entity.description = description
        if is_verified is not None:
            entity.is_verified = is_verified
        if verification_notes is not None:
            entity.verification_notes = verification_notes

        entity.updated_at = datetime.now(timezone.utc)
        self.db.commit()

        self._invalidate_entity_cache(entity_id)
        return self._entity_to_dict(entity)

    def archive_entity(self, entity_id: int) -> bool:
        """
        Archive an entity (soft delete).

        Args:
            entity_id: Entity to archive

        Returns:
            True if archived, False if not found
        """
        entity = self.db.query(OntologyEntity).filter(
            OntologyEntity.id == entity_id,
            OntologyEntity.ecosystem_id == self.ecosystem_id
        ).first()

        if not entity:
            return False

        entity.archived_at = datetime.now(timezone.utc)
        self.db.commit()

        # Archived entities need search invalidation (removed from results)
        self._invalidate_entity_cache(entity_id, invalidate_search=True, invalidate_graph=True)
        logger.info(f"Archived entity: {entity.entity_type}/{entity.name} (id={entity_id})")
        return True

    def expire_entity(self, entity_id: int, valid_to: Optional[datetime] = None) -> bool:
        """
        Mark an entity's fact as no longer valid (bi-temporal).

        Args:
            entity_id: Entity to expire
            valid_to: When the fact became invalid (defaults to now)

        Returns:
            True if expired, False if not found
        """
        entity = self.db.query(OntologyEntity).filter(
            OntologyEntity.id == entity_id,
            OntologyEntity.ecosystem_id == self.ecosystem_id
        ).first()

        if not entity:
            return False

        entity.valid_to = valid_to or datetime.now(timezone.utc)
        entity.updated_at = datetime.now(timezone.utc)
        self.db.commit()

        # Expired entities need search invalidation (validity affects search)
        self._invalidate_entity_cache(entity_id, invalidate_search=True)
        return True

    # =========================================================================
    # ENTITY DEDUPLICATION
    # =========================================================================

    def find_similar_entities(
        self,
        name: str,
        entity_type: str,
        similarity_threshold: float = 0.8,
        limit: int = 5,
        exclude_id: Optional[int] = None
    ) -> list[dict]:
        """
        Find entities similar to the given name using fuzzy string matching
        and semantic embedding similarity.

        Uses multiple strategies:
        1. Exact canonical name match
        2. Fuzzy string similarity (Levenshtein-based)
        3. Embedding cosine similarity (if available)

        Args:
            name: Entity name to match
            entity_type: Entity type to search within
            similarity_threshold: Minimum similarity score (0.0-1.0)
            limit: Maximum results
            exclude_id: Entity ID to exclude (for finding duplicates of existing entity)

        Returns:
            List of similar entities with similarity scores
        """
        results = []
        canonical = self._normalize_name(name)

        # Get all active entities of this type for comparison
        query = self.db.query(OntologyEntity).filter(
            OntologyEntity.ecosystem_id == self.ecosystem_id,
            OntologyEntity.entity_type == entity_type,
            OntologyEntity.archived_at == None
        )
        if exclude_id:
            query = query.filter(OntologyEntity.id != exclude_id)

        entities = query.limit(500).all()  # Cap for performance

        for entity in entities:
            # Strategy 1: Exact canonical match
            if entity.canonical_name == canonical:
                results.append({
                    **self._entity_to_dict(entity),
                    "similarity": 1.0,
                    "match_type": "exact"
                })
                continue

            # Strategy 2: Fuzzy string similarity
            string_sim = self._string_similarity(canonical, entity.canonical_name)
            if string_sim >= similarity_threshold:
                results.append({
                    **self._entity_to_dict(entity),
                    "similarity": round(string_sim, 3),
                    "match_type": "fuzzy"
                })
                continue

            # Strategy 3: Embedding similarity (if both have embeddings)
            if entity.embedding:
                try:
                    # Generate embedding for query name
                    query_embedding = self._generate_embedding(f"{entity_type}: {name}")
                    if query_embedding:
                        entity_embedding = json.loads(entity.embedding)
                        embed_sim = self._cosine_similarity(query_embedding, entity_embedding)
                        if embed_sim >= similarity_threshold:
                            results.append({
                                **self._entity_to_dict(entity),
                                "similarity": round(embed_sim, 3),
                                "match_type": "semantic"
                            })
                except Exception as e:
                    logger.debug(f"Embedding comparison failed: {e}")

        # Sort by similarity descending
        results.sort(key=lambda x: x["similarity"], reverse=True)
        return results[:limit]

    def merge_entities(
        self,
        keep_entity_id: int,
        merge_entity_id: int,
        merge_properties: bool = True,
        merge_reason: Optional[str] = None
    ) -> dict:
        """
        Merge two entities into one, transferring all relationships.

        The 'keep' entity is preserved, the 'merge' entity is archived.
        All relationships pointing to/from merge_entity are updated to keep_entity.

        Args:
            keep_entity_id: Entity to keep (primary)
            merge_entity_id: Entity to merge into keep (will be archived)
            merge_properties: Whether to merge properties from merge entity
            merge_reason: Reason for merge (audit trail)

        Returns:
            Dict with merge results including relationships transferred

        Raises:
            ValueError: If entities don't exist or are different types
        """
        # Get both entities
        keep_entity = self.db.query(OntologyEntity).filter(
            OntologyEntity.id == keep_entity_id,
            OntologyEntity.ecosystem_id == self.ecosystem_id
        ).first()

        merge_entity = self.db.query(OntologyEntity).filter(
            OntologyEntity.id == merge_entity_id,
            OntologyEntity.ecosystem_id == self.ecosystem_id
        ).first()

        if not keep_entity or not merge_entity:
            raise ValueError("One or both entities not found")

        if keep_entity.entity_type != merge_entity.entity_type:
            raise ValueError(
                f"Cannot merge entities of different types: "
                f"{keep_entity.entity_type} vs {merge_entity.entity_type}"
            )

        if keep_entity.id == merge_entity.id:
            raise ValueError("Cannot merge entity with itself")

        # Track merge in properties
        merge_history = keep_entity.properties.get("_merge_history", [])
        merge_history.append({
            "merged_id": merge_entity_id,
            "merged_name": merge_entity.name,
            "merged_at": datetime.now(timezone.utc).isoformat(),
            "reason": merge_reason
        })

        # Merge properties if requested
        if merge_properties and merge_entity.properties:
            for key, value in merge_entity.properties.items():
                if key not in keep_entity.properties and not key.startswith("_"):
                    keep_entity.properties[key] = value

        # Store known aliases
        aliases = keep_entity.properties.get("_aliases", [])
        if merge_entity.name not in aliases and merge_entity.name != keep_entity.name:
            aliases.append(merge_entity.name)
        if merge_entity.canonical_name not in [a.lower() for a in aliases]:
            aliases.append(merge_entity.canonical_name)
        keep_entity.properties["_aliases"] = aliases[:20]  # Cap aliases
        keep_entity.properties["_merge_history"] = merge_history[-10:]  # Cap history

        # Update description if keep doesn't have one
        if not keep_entity.description and merge_entity.description:
            keep_entity.description = merge_entity.description

        # Boost confidence if both were confident
        if merge_entity.confidence > 0.5:
            keep_entity.confidence = min(1.0, keep_entity.confidence + 0.1)

        keep_entity.updated_at = datetime.now(timezone.utc)

        # Transfer relationships
        rels_updated = 0

        # Relationships where merge_entity is source
        source_rels = self.db.query(OntologyRelationship).filter(
            OntologyRelationship.source_entity_id == merge_entity_id
        ).all()
        for rel in source_rels:
            # Check if relationship already exists
            existing = self.db.query(OntologyRelationship).filter(
                OntologyRelationship.source_entity_id == keep_entity_id,
                OntologyRelationship.target_entity_id == rel.target_entity_id,
                OntologyRelationship.relationship_type == rel.relationship_type,
                OntologyRelationship.valid_to == None
            ).first()
            if not existing:
                rel.source_entity_id = keep_entity_id
                rels_updated += 1
            else:
                # Archive duplicate relationship
                rel.valid_to = datetime.now(timezone.utc)

        # Relationships where merge_entity is target
        target_rels = self.db.query(OntologyRelationship).filter(
            OntologyRelationship.target_entity_id == merge_entity_id
        ).all()
        for rel in target_rels:
            existing = self.db.query(OntologyRelationship).filter(
                OntologyRelationship.source_entity_id == rel.source_entity_id,
                OntologyRelationship.target_entity_id == keep_entity_id,
                OntologyRelationship.relationship_type == rel.relationship_type,
                OntologyRelationship.valid_to == None
            ).first()
            if not existing:
                rel.target_entity_id = keep_entity_id
                rels_updated += 1
            else:
                rel.valid_to = datetime.now(timezone.utc)

        # Archive the merged entity
        merge_entity.archived_at = datetime.now(timezone.utc)
        merge_entity.properties["_merged_into"] = keep_entity_id

        self.db.commit()

        # Merging affects both search (entity archived) and graph (relationships moved)
        self._invalidate_entity_cache(keep_entity_id, invalidate_search=True, invalidate_graph=True)
        self._invalidate_entity_cache(merge_entity_id, invalidate_search=True, invalidate_graph=True)

        logger.info(
            f"Merged entity {merge_entity_id} ({merge_entity.name}) "
            f"into {keep_entity_id} ({keep_entity.name}), "
            f"{rels_updated} relationships transferred"
        )

        return {
            "status": "success",
            "keep_entity": self._entity_to_dict(keep_entity),
            "merged_entity_id": merge_entity_id,
            "merged_entity_name": merge_entity.name,
            "relationships_transferred": rels_updated,
            "aliases_added": len(aliases)
        }

    def find_duplicate_candidates(
        self,
        entity_type: Optional[str] = None,
        similarity_threshold: float = 0.85,
        limit: int = 50
    ) -> list[dict]:
        """
        Find potential duplicate entity groups for review.

        Scans entities and groups them by similarity for manual review or auto-merge.

        Args:
            entity_type: Filter to specific type (or all types if None)
            similarity_threshold: Minimum similarity to consider duplicate
            limit: Maximum groups to return

        Returns:
            List of duplicate groups, each with entities and suggested keep
        """
        duplicate_groups = []
        processed_ids = set()

        # Get all active entities
        query = self.db.query(OntologyEntity).filter(
            OntologyEntity.ecosystem_id == self.ecosystem_id,
            OntologyEntity.archived_at == None
        )
        if entity_type:
            query = query.filter(OntologyEntity.entity_type == entity_type)

        entities = query.order_by(OntologyEntity.created_at).limit(1000).all()

        for entity in entities:
            if entity.id in processed_ids:
                continue

            # Find similar entities
            similar = self.find_similar_entities(
                name=entity.name,
                entity_type=entity.entity_type,
                similarity_threshold=similarity_threshold,
                limit=10,
                exclude_id=entity.id
            )

            if similar:
                # Create a group
                group = {
                    "primary": self._entity_to_dict(entity),
                    "duplicates": similar,
                    "suggested_keep_id": entity.id,  # Oldest is usually canonical
                    "entity_type": entity.entity_type,
                    "total_count": len(similar) + 1
                }
                duplicate_groups.append(group)

                # Mark as processed
                processed_ids.add(entity.id)
                for sim in similar:
                    processed_ids.add(sim["id"])

            if len(duplicate_groups) >= limit:
                break

        return duplicate_groups

    def _string_similarity(self, s1: str, s2: str) -> float:
        """
        Calculate string similarity using normalized Levenshtein distance.
        Returns 0.0-1.0 where 1.0 is exact match.
        """
        if s1 == s2:
            return 1.0
        if not s1 or not s2:
            return 0.0

        # Use ratio-based comparison for efficiency
        len1, len2 = len(s1), len(s2)
        max_len = max(len1, len2)

        # Quick length-based rejection
        if abs(len1 - len2) / max_len > 0.5:
            return 0.0

        # Levenshtein distance
        distance = self._levenshtein_distance(s1, s2)
        similarity = 1.0 - (distance / max_len)

        return max(0.0, similarity)

    def _levenshtein_distance(self, s1: str, s2: str) -> int:
        """Calculate Levenshtein edit distance between two strings."""
        if len(s1) < len(s2):
            s1, s2 = s2, s1

        if len(s2) == 0:
            return len(s1)

        previous_row = range(len(s2) + 1)
        for i, c1 in enumerate(s1):
            current_row = [i + 1]
            for j, c2 in enumerate(s2):
                insertions = previous_row[j + 1] + 1
                deletions = current_row[j] + 1
                substitutions = previous_row[j] + (c1 != c2)
                current_row.append(min(insertions, deletions, substitutions))
            previous_row = current_row

        return previous_row[-1]

    def _cosine_similarity(self, vec1: list[float], vec2: list[float]) -> float:
        """Calculate cosine similarity between two vectors."""
        if not vec1 or not vec2 or len(vec1) != len(vec2):
            return 0.0

        dot_product = sum(a * b for a, b in zip(vec1, vec2))
        norm1 = sum(a * a for a in vec1) ** 0.5
        norm2 = sum(b * b for b in vec2) ** 0.5

        if norm1 == 0 or norm2 == 0:
            return 0.0

        return dot_product / (norm1 * norm2)

    # =========================================================================
    # RELATIONSHIP OPERATIONS
    # =========================================================================

    def add_relationship(
        self,
        source_entity_id: int,
        target_entity_id: int,
        relationship_type: str,
        properties: Optional[dict] = None,
        source_type: str = "manual",
        source_id: Optional[str] = None,
        extracted_by_agent_id: Optional[int] = None,
        confidence: float = 1.0
    ) -> dict:
        """
        Add a relationship between two entities.

        Args:
            source_entity_id: Source entity ID
            target_entity_id: Target entity ID
            relationship_type: Type from ontology schema
            properties: Optional relationship properties
            source_type: Provenance
            source_id: Reference to source
            extracted_by_agent_id: Agent that extracted this
            confidence: Extraction confidence

        Returns:
            Relationship dict

        Raises:
            ValueError: If relationship type is invalid or entities don't exist
        """
        # Validate relationship type
        ontology = self.get_active_ontology()
        if ontology:
            valid_types = [r["name"] for r in ontology.get("relationship_types", [])]
            if relationship_type not in valid_types:
                raise ValueError(
                    f"Invalid relationship type '{relationship_type}'. "
                    f"Valid types: {', '.join(valid_types)}"
                )

        # Validate entities exist
        source = self.db.query(OntologyEntity).filter(
            OntologyEntity.id == source_entity_id,
            OntologyEntity.ecosystem_id == self.ecosystem_id
        ).first()
        target = self.db.query(OntologyEntity).filter(
            OntologyEntity.id == target_entity_id,
            OntologyEntity.ecosystem_id == self.ecosystem_id
        ).first()

        if not source:
            raise ValueError(f"Source entity {source_entity_id} not found")
        if not target:
            raise ValueError(f"Target entity {target_entity_id} not found")

        # Check for existing relationship
        existing = self.db.query(OntologyRelationship).filter(
            OntologyRelationship.ecosystem_id == self.ecosystem_id,
            OntologyRelationship.source_entity_id == source_entity_id,
            OntologyRelationship.target_entity_id == target_entity_id,
            OntologyRelationship.relationship_type == relationship_type,
            OntologyRelationship.valid_to == None
        ).first()

        if existing:
            # Update properties
            if properties:
                existing.properties = {**(existing.properties or {}), **properties}
            existing.updated_at = datetime.now(timezone.utc)
            self.db.commit()
            return self._relationship_to_dict(existing)

        # Create new relationship
        rel = OntologyRelationship(
            ecosystem_id=self.ecosystem_id,
            source_entity_id=source_entity_id,
            target_entity_id=target_entity_id,
            relationship_type=relationship_type,
            properties=properties or {},
            source_type=source_type,
            source_id=source_id,
            extracted_by_agent_id=extracted_by_agent_id,
            confidence=confidence
        )

        self.db.add(rel)
        self.db.commit()

        self._invalidate_graph_cache()
        logger.info(
            f"Created relationship: {source.name} --[{relationship_type}]--> {target.name}"
        )

        return self._relationship_to_dict(rel)

    def get_entity_relationships(
        self,
        entity_id: int,
        direction: str = "both",
        relationship_types: Optional[list[str]] = None,
        include_expired: bool = False
    ) -> list[dict]:
        """
        Get relationships for an entity.

        Args:
            entity_id: Entity to get relationships for
            direction: "outgoing", "incoming", or "both"
            relationship_types: Filter by types
            include_expired: Include expired relationships

        Returns:
            List of relationship dicts
        """
        conditions = [OntologyRelationship.ecosystem_id == self.ecosystem_id]

        if direction == "outgoing":
            conditions.append(OntologyRelationship.source_entity_id == entity_id)
        elif direction == "incoming":
            conditions.append(OntologyRelationship.target_entity_id == entity_id)
        else:
            conditions.append(or_(
                OntologyRelationship.source_entity_id == entity_id,
                OntologyRelationship.target_entity_id == entity_id
            ))

        if not include_expired:
            conditions.append(OntologyRelationship.valid_to == None)

        if relationship_types:
            conditions.append(OntologyRelationship.relationship_type.in_(relationship_types))

        rels = self.db.query(OntologyRelationship).filter(and_(*conditions)).all()
        return [self._relationship_to_dict(r) for r in rels]

    # =========================================================================
    # RELATIONSHIP INFERENCE
    # =========================================================================

    def infer_relationships(
        self,
        entity_ids: list[int],
        inference_types: Optional[list[str]] = None
    ) -> dict:
        """
        Infer new relationships based on existing ones using transitive and inverse rules.

        Rules are loaded from the ontology schema's inference_rules config, with sensible
        defaults if not configured.

        Supported inference types:
        - transitive: If A manages B and B manages C, infer A has authority over C
        - inverse: If A works_for B, infer B employs A (symmetric awareness)
        - compositional: If A part_of B and B part_of C, infer A part_of C

        Args:
            entity_ids: Entities to analyze for relationship inference
            inference_types: Which inference rules to apply (default: from config or all)

        Returns:
            Dict with inferred_count, inferred_relationships list
        """
        inferred = []
        ontology = self.get_active_ontology()
        if not ontology:
            return {"inferred_count": 0, "inferred_relationships": []}

        # Get inference config from ontology schema
        inference_config = ontology.get("inference_rules", {})

        # Check if inference is enabled (defaults to True for backward compatibility)
        if not inference_config.get("enabled", True):
            return {"inferred_count": 0, "inferred_relationships": [], "disabled": True}

        # Get inference types from config or use provided/defaults
        if inference_types is None:
            inference_types = inference_config.get(
                "enabled_types",
                ["transitive", "inverse", "compositional"]
            )

        # Get confidence multiplier for inferred relationships
        confidence_multiplier = inference_config.get("confidence_multiplier", 0.9)

        # Load transitive rules from config or use defaults
        transitive_rules_config = inference_config.get("transitive_rules", [])
        transitive_rules = {}

        # Default transitive rules (used if none configured)
        default_transitive = [
            {"from": ["manages", "manages"], "to": "has_authority_over"},
            {"from": ["part_of", "part_of"], "to": "part_of"},
            {"from": ["subsidiary_of", "subsidiary_of"], "to": "subsidiary_of"},
            {"from": ["depends_on", "depends_on"], "to": "depends_on"},
        ]

        # Use configured rules or defaults
        rules_to_use = transitive_rules_config if transitive_rules_config else default_transitive
        for rule in rules_to_use:
            from_rels = rule.get("from", [])
            if len(from_rels) == 2:
                transitive_rules[(from_rels[0], from_rels[1])] = rule.get("to")

        # Load inverse rules from config or use defaults
        inverse_rules_config = inference_config.get("inverse_rules", {})

        # Default inverse rules
        default_inverse = {
            "works_for": "employs",
            "manages": "managed_by",
            "reports_to": "has_report",
            "part_of": "contains",
            "subsidiary_of": "parent_of",
            "created": "created_by",
        }

        # Use configured rules or defaults
        inverse_rules = inverse_rules_config if inverse_rules_config else default_inverse

        # Get valid relationship types from schema
        valid_rel_types = {r["name"] for r in ontology.get("relationship_types", [])}

        for entity_id in entity_ids:
            # Get outgoing relationships
            outgoing = self.get_entity_relationships(entity_id, direction="outgoing")

            if "transitive" in inference_types or "compositional" in inference_types:
                # For each outgoing relationship, check if target has same type going out
                for rel1 in outgoing:
                    target_outgoing = self.get_entity_relationships(
                        rel1["target_entity_id"], direction="outgoing"
                    )
                    for rel2 in target_outgoing:
                        key = (rel1["relationship_type"], rel2["relationship_type"])
                        if key in transitive_rules:
                            inferred_type = transitive_rules[key]
                            # Only create if the inferred type is valid
                            if inferred_type in valid_rel_types:
                                # Check if this relationship already exists
                                existing = self._relationship_exists(
                                    entity_id, rel2["target_entity_id"], inferred_type
                                )
                                if not existing:
                                    try:
                                        self.add_relationship(
                                            source_entity_id=entity_id,
                                            target_entity_id=rel2["target_entity_id"],
                                            relationship_type=inferred_type,
                                            properties={"inferred": True, "via": [rel1["id"], rel2["id"]]},
                                            source_type="inference",
                                            confidence=min(rel1["confidence"], rel2["confidence"]) * confidence_multiplier
                                        )
                                        inferred.append({
                                            "source_id": entity_id,
                                            "target_id": rel2["target_entity_id"],
                                            "type": inferred_type,
                                            "rule": "transitive"
                                        })
                                    except Exception as e:
                                        logger.debug(f"Could not create inferred relationship: {e}")

        self._invalidate_graph_cache()
        return {
            "inferred_count": len(inferred),
            "inferred_relationships": inferred
        }

    def _relationship_exists(
        self,
        source_id: int,
        target_id: int,
        relationship_type: str
    ) -> bool:
        """Check if a relationship already exists."""
        existing = self.db.query(OntologyRelationship).filter(
            OntologyRelationship.ecosystem_id == self.ecosystem_id,
            OntologyRelationship.source_entity_id == source_id,
            OntologyRelationship.target_entity_id == target_id,
            OntologyRelationship.relationship_type == relationship_type,
            OntologyRelationship.valid_to == None
        ).first()
        return existing is not None

    # =========================================================================
    # GRAPH TRAVERSAL
    # =========================================================================

    def traverse_graph(
        self,
        entity_id: int,
        max_hops: int = 2,
        relationship_types: Optional[list[str]] = None,
        direction: str = "both"
    ) -> dict:
        """
        BFS traversal from entity through relationships.
        Returns connected subgraph.

        Args:
            entity_id: Starting entity
            max_hops: Maximum traversal depth
            relationship_types: Filter by relationship types
            direction: "outgoing", "incoming", or "both"

        Returns:
            Dict with "nodes" and "edges" lists
        """
        # Build cache key
        rel_types_key = ",".join(sorted(relationship_types or []))
        cache_key = self.cache.build_key(
            "ontology", "graph", str(self.ecosystem_id),
            str(entity_id), str(max_hops), direction, rel_types_key
        )

        cached = self.cache.get_json(cache_key)
        if cached:
            return cached

        visited = set()
        nodes = []
        edges = []
        queue = [(entity_id, 0)]

        while queue:
            current_id, depth = queue.pop(0)

            if current_id in visited or depth > max_hops:
                continue
            visited.add(current_id)

            # Get entity
            entity = self.db.query(OntologyEntity).filter(
                OntologyEntity.id == current_id,
                OntologyEntity.ecosystem_id == self.ecosystem_id
            ).first()

            if entity:
                nodes.append(self._entity_to_dict(entity))

            if depth >= max_hops:
                continue

            # Get relationships
            rel_conditions = [
                OntologyRelationship.ecosystem_id == self.ecosystem_id,
                OntologyRelationship.valid_to == None
            ]

            if direction == "outgoing":
                rel_conditions.append(OntologyRelationship.source_entity_id == current_id)
            elif direction == "incoming":
                rel_conditions.append(OntologyRelationship.target_entity_id == current_id)
            else:
                rel_conditions.append(or_(
                    OntologyRelationship.source_entity_id == current_id,
                    OntologyRelationship.target_entity_id == current_id
                ))

            if relationship_types:
                rel_conditions.append(
                    OntologyRelationship.relationship_type.in_(relationship_types)
                )

            rels = self.db.query(OntologyRelationship).filter(
                and_(*rel_conditions)
            ).all()

            for rel in rels:
                edges.append(self._relationship_to_dict(rel))
                next_id = (
                    rel.target_entity_id
                    if rel.source_entity_id == current_id
                    else rel.source_entity_id
                )
                if next_id not in visited:
                    queue.append((next_id, depth + 1))

        result = {"nodes": nodes, "edges": edges, "root_id": entity_id}
        self.cache.set_json(cache_key, result, ttl=self.CACHE_TTL_GRAPH)
        return result

    # =========================================================================
    # TERMINOLOGY
    # =========================================================================

    def resolve_terminology(self, term: str) -> dict:
        """
        Resolve ecosystem-specific terminology to canonical form.

        Args:
            term: Term to resolve

        Returns:
            Dict with "original", "canonical", "aliases", "was_resolved"
        """
        ontology = self.get_active_ontology()
        if not ontology:
            return {"original": term, "canonical": term, "aliases": [], "was_resolved": False}

        terminology = ontology.get("terminology", {})
        term_lower = term.lower()

        # Check if term is a key (maps to canonical)
        if term_lower in terminology:
            canonical = terminology[term_lower]
            aliases = [k for k, v in terminology.items() if v == canonical and k != term_lower]
            return {
                "original": term,
                "canonical": canonical,
                "aliases": aliases,
                "was_resolved": True
            }

        # Check if term is already canonical (appears as value)
        if term_lower in terminology.values():
            aliases = [k for k, v in terminology.items() if v == term_lower]
            return {
                "original": term,
                "canonical": term_lower,
                "aliases": aliases,
                "was_resolved": False
            }

        return {
            "original": term,
            "canonical": term,
            "aliases": [],
            "was_resolved": False
        }

    # =========================================================================
    # CONFLICT DETECTION
    # =========================================================================

    def detect_conflicts(
        self,
        entity_id: Optional[int] = None,
        relationship_id: Optional[int] = None,
        check_all: bool = False,
        limit: int = 50
    ) -> dict:
        """
        Detect conflicts and contradictions in the knowledge graph.

        Checks for:
        1. Circular relationships (A works_for B, B works_for A)
        2. Mutually exclusive relationships
        3. Property value contradictions
        4. Temporal inconsistencies

        Args:
            entity_id: Check conflicts for specific entity
            relationship_id: Check conflicts for specific relationship
            check_all: Check entire ecosystem (can be slow)
            limit: Maximum conflicts to return

        Returns:
            Dict with conflicts list and summary
        """
        conflicts = []

        ontology = self.get_active_ontology()
        if not ontology:
            return {"conflicts": [], "count": 0, "error": "No active ontology"}

        # Get conflict rules from ontology config
        conflict_config = ontology.get("conflict_rules", {})
        mutually_exclusive = conflict_config.get("mutually_exclusive_relationships", [
            # Default mutually exclusive pairs
            ["works_for", "employs"],  # Can't both work for AND employ same entity
            ["parent_of", "child_of"],  # Same direction
            ["manages", "managed_by"],  # Same direction
        ])

        circular_forbidden = conflict_config.get("circular_forbidden", [
            # Relationships that shouldn't form cycles
            "works_for", "reports_to", "manages", "parent_of", "subsidiary_of"
        ])

        if entity_id:
            # Check conflicts for specific entity
            conflicts.extend(self._check_entity_conflicts(entity_id, circular_forbidden, mutually_exclusive))
        elif relationship_id:
            # Check conflicts for specific relationship
            conflicts.extend(self._check_relationship_conflicts(relationship_id, circular_forbidden, mutually_exclusive))
        elif check_all:
            # Check all entities (limited)
            entities = self.db.query(OntologyEntity.id).filter(
                OntologyEntity.ecosystem_id == self.ecosystem_id,
                OntologyEntity.archived_at == None
            ).limit(limit * 2).all()

            for (eid,) in entities:
                entity_conflicts = self._check_entity_conflicts(eid, circular_forbidden, mutually_exclusive)
                conflicts.extend(entity_conflicts)
                if len(conflicts) >= limit:
                    break

        # Deduplicate conflicts
        seen = set()
        unique_conflicts = []
        for c in conflicts:
            key = (c["type"], c.get("entity_id"), c.get("relationship_ids", ()))
            if key not in seen:
                seen.add(key)
                unique_conflicts.append(c)
                if len(unique_conflicts) >= limit:
                    break

        return {
            "conflicts": unique_conflicts,
            "count": len(unique_conflicts),
            "checked_entity_id": entity_id,
            "checked_relationship_id": relationship_id,
        }

    def _check_entity_conflicts(
        self,
        entity_id: int,
        circular_forbidden: list,
        mutually_exclusive: list
    ) -> list:
        """Check conflicts for a specific entity."""
        conflicts = []

        # Get all relationships for this entity
        outgoing = self.get_entity_relationships(entity_id, direction="outgoing")
        incoming = self.get_entity_relationships(entity_id, direction="incoming")

        # Check for circular relationships
        for out_rel in outgoing:
            if out_rel["relationship_type"] not in circular_forbidden:
                continue

            # Check if target has same relationship back to source
            target_id = out_rel["target_entity_id"]
            for in_rel in incoming:
                if (in_rel["source_entity_id"] == target_id and
                    in_rel["relationship_type"] == out_rel["relationship_type"]):
                    conflicts.append({
                        "type": "circular_relationship",
                        "entity_id": entity_id,
                        "relationship_type": out_rel["relationship_type"],
                        "relationship_ids": tuple(sorted([out_rel["id"], in_rel["id"]])),
                        "description": f"Circular {out_rel['relationship_type']} between entities {entity_id} and {target_id}",
                        "severity": "high"
                    })

        # Check for mutually exclusive relationships
        for exclusive_pair in mutually_exclusive:
            if len(exclusive_pair) != 2:
                continue

            rel_type_1, rel_type_2 = exclusive_pair

            # Find relationships of each type
            rels_1 = [r for r in outgoing + incoming if r["relationship_type"] == rel_type_1]
            rels_2 = [r for r in outgoing + incoming if r["relationship_type"] == rel_type_2]

            # Check for same pair having both relationships
            for r1 in rels_1:
                other_id = r1["target_entity_id"] if r1["source_entity_id"] == entity_id else r1["source_entity_id"]
                for r2 in rels_2:
                    other_id_2 = r2["target_entity_id"] if r2["source_entity_id"] == entity_id else r2["source_entity_id"]
                    if other_id == other_id_2:
                        conflicts.append({
                            "type": "mutually_exclusive",
                            "entity_id": entity_id,
                            "other_entity_id": other_id,
                            "relationship_types": [rel_type_1, rel_type_2],
                            "relationship_ids": tuple(sorted([r1["id"], r2["id"]])),
                            "description": f"Entity {entity_id} has mutually exclusive relationships with {other_id}: {rel_type_1} and {rel_type_2}",
                            "severity": "medium"
                        })

        return conflicts

    def _check_relationship_conflicts(
        self,
        relationship_id: int,
        circular_forbidden: list,
        mutually_exclusive: list
    ) -> list:
        """Check conflicts for a specific relationship."""
        relationship = self.db.query(OntologyRelationship).filter(
            OntologyRelationship.id == relationship_id,
            OntologyRelationship.ecosystem_id == self.ecosystem_id
        ).first()

        if not relationship:
            return []

        # Check conflicts from both ends
        source_conflicts = self._check_entity_conflicts(
            relationship.source_entity_id, circular_forbidden, mutually_exclusive
        )
        target_conflicts = self._check_entity_conflicts(
            relationship.target_entity_id, circular_forbidden, mutually_exclusive
        )

        # Filter to only conflicts involving this relationship
        relevant_conflicts = []
        for c in source_conflicts + target_conflicts:
            if relationship_id in c.get("relationship_ids", ()):
                relevant_conflicts.append(c)

        return relevant_conflicts

    def check_fact_contradiction(
        self,
        entity_id: int,
        property_name: str,
        new_value: Any,
    ) -> Optional[dict]:
        """
        Check if a new property value contradicts existing facts.

        Returns conflict info if contradiction found, None otherwise.
        """
        entity = self.db.query(OntologyEntity).filter(
            OntologyEntity.id == entity_id,
            OntologyEntity.ecosystem_id == self.ecosystem_id
        ).first()

        if not entity:
            return None

        current_props = entity.properties or {}
        current_value = current_props.get(property_name)

        if current_value is None:
            return None

        # Check for direct contradiction
        if current_value != new_value:
            # Check if this is a single-value property
            ontology = self.get_active_ontology()
            entity_type_def = None
            for et in ontology.get("entity_types", []):
                if et["name"] == entity.entity_type:
                    entity_type_def = et
                    break

            if entity_type_def:
                for prop in entity_type_def.get("properties", []):
                    if prop["name"] == property_name:
                        is_multi = prop.get("multi_value", False)
                        if not is_multi:
                            # Single value property - this is a contradiction
                            return {
                                "type": "property_contradiction",
                                "entity_id": entity_id,
                                "property_name": property_name,
                                "current_value": current_value,
                                "new_value": new_value,
                                "description": f"Property '{property_name}' has conflicting values: '{current_value}' vs '{new_value}'",
                                "severity": "medium"
                            }

        return None

    def resolve_conflict(
        self,
        conflict_type: str,
        resolution_strategy: str,
        entity_id: Optional[int] = None,
        relationship_ids: Optional[list[int]] = None,
        property_name: Optional[str] = None,
        preferred_value: Optional[Any] = None
    ) -> dict:
        """
        Resolve a detected conflict.

        Args:
            conflict_type: Type of conflict (circular_relationship, mutually_exclusive, property_contradiction)
            resolution_strategy: How to resolve (keep_newer, keep_older, keep_higher_confidence, remove_both, manual)
            entity_id: Entity involved in conflict
            relationship_ids: Relationship IDs involved
            property_name: Property name for property conflicts
            preferred_value: Value to keep for property conflicts

        Returns:
            Resolution result
        """
        if conflict_type == "circular_relationship" and relationship_ids:
            return self._resolve_circular_conflict(relationship_ids, resolution_strategy)
        elif conflict_type == "mutually_exclusive" and relationship_ids:
            return self._resolve_exclusive_conflict(relationship_ids, resolution_strategy)
        elif conflict_type == "property_contradiction" and entity_id and property_name:
            return self._resolve_property_conflict(entity_id, property_name, preferred_value)

        return {"success": False, "error": "Invalid conflict resolution parameters"}

    def _resolve_circular_conflict(self, relationship_ids: list[int], strategy: str) -> dict:
        """Resolve a circular relationship conflict."""
        relationships = self.db.query(OntologyRelationship).filter(
            OntologyRelationship.id.in_(relationship_ids),
            OntologyRelationship.ecosystem_id == self.ecosystem_id
        ).all()

        if len(relationships) != 2:
            return {"success": False, "error": "Expected 2 relationships for circular conflict"}

        rel_to_remove = None

        if strategy == "keep_newer":
            rel_to_remove = min(relationships, key=lambda r: r.created_at)
        elif strategy == "keep_older":
            rel_to_remove = max(relationships, key=lambda r: r.created_at)
        elif strategy == "keep_higher_confidence":
            rel_to_remove = min(relationships, key=lambda r: r.confidence or 0)
        elif strategy == "remove_both":
            for rel in relationships:
                rel.valid_to = datetime.now(timezone.utc)
            self.db.commit()
            self._invalidate_graph_cache()
            return {"success": True, "removed": [r.id for r in relationships]}
        else:
            return {"success": False, "error": f"Unknown strategy: {strategy}"}

        if rel_to_remove:
            rel_to_remove.valid_to = datetime.now(timezone.utc)
            self.db.commit()
            self._invalidate_graph_cache()
            return {"success": True, "removed": [rel_to_remove.id]}

        return {"success": False, "error": "Could not determine which relationship to remove"}

    def _resolve_exclusive_conflict(self, relationship_ids: list[int], strategy: str) -> dict:
        """Resolve a mutually exclusive relationship conflict."""
        # Same logic as circular for now
        return self._resolve_circular_conflict(relationship_ids, strategy)

    def _resolve_property_conflict(
        self,
        entity_id: int,
        property_name: str,
        preferred_value: Any
    ) -> dict:
        """Resolve a property value conflict."""
        entity = self.db.query(OntologyEntity).filter(
            OntologyEntity.id == entity_id,
            OntologyEntity.ecosystem_id == self.ecosystem_id
        ).first()

        if not entity:
            return {"success": False, "error": f"Entity {entity_id} not found"}

        props = dict(entity.properties or {})
        old_value = props.get(property_name)
        props[property_name] = preferred_value
        entity.properties = props
        self.db.commit()

        # Property changes don't need search invalidation
        self._invalidate_entity_cache(entity_id, invalidate_search=False)

        return {
            "success": True,
            "entity_id": entity_id,
            "property_name": property_name,
            "old_value": old_value,
            "new_value": preferred_value
        }

    # =========================================================================
    # STATISTICS
    # =========================================================================

    def get_stats(self) -> dict:
        """Get ontology statistics for this ecosystem including entity resolution metrics."""
        entity_count = self.db.query(func.count(OntologyEntity.id)).filter(
            OntologyEntity.ecosystem_id == self.ecosystem_id,
            OntologyEntity.archived_at == None
        ).scalar() or 0

        relationship_count = self.db.query(func.count(OntologyRelationship.id)).filter(
            OntologyRelationship.ecosystem_id == self.ecosystem_id,
            OntologyRelationship.valid_to == None
        ).scalar() or 0

        entity_type_counts = dict(
            self.db.query(
                OntologyEntity.entity_type,
                func.count(OntologyEntity.id)
            ).filter(
                OntologyEntity.ecosystem_id == self.ecosystem_id,
                OntologyEntity.archived_at == None
            ).group_by(OntologyEntity.entity_type).all()
        )

        # Entity resolution metrics from extraction logs
        extraction_stats = self.db.query(
            func.sum(OntologyExtractionLog.entities_created).label("total_created"),
            func.sum(OntologyExtractionLog.entities_updated).label("total_merged"),
            func.sum(OntologyExtractionLog.entities_skipped).label("total_skipped"),
            func.sum(OntologyExtractionLog.entities_with_context).label("total_with_context"),
            func.sum(OntologyExtractionLog.entities_found).label("total_found"),
            func.sum(OntologyExtractionLog.relationships_inferred).label("total_inferred"),
            func.count(OntologyExtractionLog.id).label("extraction_count")
        ).filter(
            OntologyExtractionLog.ecosystem_id == self.ecosystem_id,
            OntologyExtractionLog.status == "completed"
        ).first()

        # Calculate metrics
        total_created = extraction_stats.total_created or 0
        total_merged = extraction_stats.total_merged or 0
        total_with_context = extraction_stats.total_with_context or 0
        total_found = extraction_stats.total_found or 0
        total_inferred = extraction_stats.total_inferred or 0
        extraction_count = extraction_stats.extraction_count or 0

        # Merge rate: what % of extractions updated existing entities vs creating new
        merge_rate = (total_merged / (total_created + total_merged) * 100) if (total_created + total_merged) > 0 else 0.0
        # Chunk coverage: what % of extracted entities have source context
        chunk_coverage = (total_with_context / total_found * 100) if total_found > 0 else 0.0

        # Entities with source_context populated (for direct measurement)
        entities_with_context = self.db.query(func.count(OntologyEntity.id)).filter(
            OntologyEntity.ecosystem_id == self.ecosystem_id,
            OntologyEntity.archived_at == None,
            OntologyEntity.source_context != None,
            OntologyEntity.source_context != ""
        ).scalar() or 0

        direct_chunk_coverage = (entities_with_context / entity_count * 100) if entity_count > 0 else 0.0

        version = self.get_active_version()

        return {
            "ecosystem_id": self.ecosystem_id,
            "ontology_version": version.version if version else None,
            "base_template": version.base_template if version else None,
            "total_entities": entity_count,
            "total_relationships": relationship_count,
            "entities_by_type": entity_type_counts,
            "extraction_config": self.get_extraction_config(),
            # Entity resolution metrics
            "entity_resolution": {
                "total_extractions": extraction_count,
                "entities_created": total_created,
                "entities_merged": total_merged,
                "merge_rate_pct": round(merge_rate, 1),
                "relationships_inferred": total_inferred,
            },
            # Chunk coverage metrics
            "chunk_coverage": {
                "entities_with_context": entities_with_context,
                "coverage_pct": round(direct_chunk_coverage, 1),
                "extraction_coverage_pct": round(chunk_coverage, 1),
            }
        }

    # =========================================================================
    # INTERNAL HELPERS
    # =========================================================================

    def _normalize_name(self, name: str) -> str:
        """Normalize name for deduplication."""
        # Lowercase, remove extra whitespace, strip
        normalized = name.lower().strip()
        normalized = re.sub(r'\s+', ' ', normalized)
        return normalized

    def _entity_to_dict(self, entity: OntologyEntity) -> dict:
        """Convert entity to dict for JSON response."""
        return {
            "id": entity.id,
            "ecosystem_id": entity.ecosystem_id,
            "entity_type": entity.entity_type,
            "name": entity.name,
            "canonical_name": entity.canonical_name,
            "description": entity.description,
            "properties": entity.properties,
            "source_type": entity.source_type,
            "source_id": entity.source_id,
            "confidence": entity.confidence,
            "is_verified": entity.is_verified,
            "valid_from": entity.valid_from.isoformat() if entity.valid_from else None,
            "valid_to": entity.valid_to.isoformat() if entity.valid_to else None,
            "created_at": entity.created_at.isoformat() if entity.created_at else None,
            "updated_at": entity.updated_at.isoformat() if entity.updated_at else None,
            "is_active": entity.is_active
        }

    def _relationship_to_dict(self, rel: OntologyRelationship) -> dict:
        """Convert relationship to dict for JSON response."""
        return {
            "id": rel.id,
            "source_entity_id": rel.source_entity_id,
            "target_entity_id": rel.target_entity_id,
            "relationship_type": rel.relationship_type,
            "properties": rel.properties,
            "confidence": rel.confidence,
            "is_verified": rel.is_verified,
            "source_type": rel.source_type,
            "valid_from": rel.valid_from.isoformat() if rel.valid_from else None,
            "valid_to": rel.valid_to.isoformat() if rel.valid_to else None
        }

    def _generate_embedding(self, text: str) -> Optional[list[float]]:
        """Generate embedding for text using ecosystem's embedding model."""
        try:
            from modules.utils import get_embedding
            # `operation` tag attributes the resulting UnifiedCostRecord to
            # the ontology subsystem; without it ontology-entity embedding
            # calls write unattributed rows.
            embedding = get_embedding(
                text,
                ecosystem_id=getattr(self, "ecosystem_id", None),
                operation="ontology.entity_embedding",
            )
            return embedding
        except Exception as e:
            logger.warning(f"Failed to generate embedding: {e}")
            return None

    def _invalidate_entity_cache(
        self,
        entity_id: int,
        invalidate_search: bool = False,
        invalidate_graph: bool = False
    ):
        """
        Invalidate cache for specific entity.

        Args:
            entity_id: Entity ID to invalidate
            invalidate_search: Also invalidate search cache (needed for name/type changes)
            invalidate_graph: Also invalidate graph cache (needed when relationships change)
        """
        key = self.cache.build_key(
            "ontology", "entity", str(self.ecosystem_id), str(entity_id)
        )
        self.cache.delete(key)

        if invalidate_search:
            self._invalidate_search_cache()
        if invalidate_graph:
            self._invalidate_entity_graph_cache(entity_id)

    def _invalidate_search_cache(self, entity_type: Optional[str] = None):
        """
        Invalidate search caches for this ecosystem.

        Args:
            entity_type: If provided, only invalidate searches for this type.
                        If None, invalidates all search caches.
        """
        if entity_type:
            # More precise invalidation - only searches that include this type
            pattern = self.cache.build_key(
                "ontology", "search", str(self.ecosystem_id), f"*{entity_type}*"
            )
        else:
            pattern = self.cache.build_key("ontology", "search", str(self.ecosystem_id), "*")
        self.cache.delete_pattern(pattern)

    def _invalidate_entity_graph_cache(self, entity_id: int):
        """
        Invalidate graph cache entries involving a specific entity.

        More precise than invalidating all graph cache - only invalidates
        traversals starting from this entity.
        """
        # Invalidate traversals starting from this entity
        pattern = self.cache.build_key(
            "ontology", "graph", str(self.ecosystem_id), str(entity_id), "*"
        )
        self.cache.delete_pattern(pattern)

        # Also invalidate the broader graph cache as relationships may have changed
        # This is still more precise than full invalidation
        self._invalidate_graph_cache()

    def _invalidate_graph_cache(self):
        """Invalidate all graph caches for this ecosystem."""
        pattern = self.cache.build_key("ontology", "graph", str(self.ecosystem_id), "*")
        self.cache.delete_pattern(pattern)

    def invalidate_schema_cache(self):
        """Invalidate the ontology schema cache for this ecosystem."""
        cache_key = self.cache.build_key("ontology", "schema", str(self.ecosystem_id))
        self.cache.delete(cache_key)
        logger.debug(f"Invalidated schema cache for ecosystem {self.ecosystem_id}")

    def invalidate_all_cache(self):
        """Invalidate all ontology caches for this ecosystem."""
        pattern = self.cache.build_key("ontology", "*", str(self.ecosystem_id), "*")
        self.cache.delete_pattern(pattern)
        logger.info(f"Invalidated all ontology cache for ecosystem {self.ecosystem_id}")
