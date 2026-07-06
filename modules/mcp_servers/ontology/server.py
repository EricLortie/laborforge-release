"""
MCP Ontology Server Implementation

This server exposes knowledge graph and ontology tools to AI agents for
managing ecosystem-specific entity extraction, relationship tracking,
graph traversal, and terminology resolution.

MULTI-TENANT: All operations are scoped to the calling agent's ecosystem.
Each ecosystem has its own ontology schema and entity graph.
"""

import logging
from typing import Any, Dict, List, Optional

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class OntologyServer(BaseMCPServer):
    """
    MCP Ontology Server for knowledge graph management.

    Provides tools for:
    - Schema introspection (entity types, relationship types, terminology)
    - Entity management (search, create, update, archive)
    - Relationship management (create, query)
    - Graph traversal (BFS from entity)
    - Terminology resolution (domain-specific vocabulary)
    - Extraction from conversations and documents
    - Statistics and monitoring
    """

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """Initialize the ontology server."""
        super().__init__(config)
        self.name = self.config.get("name", "ontology-server")
        self.version = "0.1.0"
        logger.info(f"OntologyServer initialized: {self.name} v{self.version}")

    # ========================================================================
    # SCHEMA INTROSPECTION TOOLS
    # ========================================================================

    @mcp_tool(
        name="get_ontology_schema",
        title="Get Ontology Schema",
        description="Get the complete ontology schema for this ecosystem including entity types, relationships, and terminology",
        read_only=True,
        cacheable=True,
    )
    async def get_ontology_schema(
        self,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Get the complete ontology schema for this ecosystem.

        Returns the full schema including entity types, relationship types,
        terminology mappings, and extraction configuration.

        Returns:
            Complete ontology schema or error if not enabled
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            schema = service.get_active_ontology()
            if not schema:
                return {
                    "success": False,
                    "error": "Ontology not enabled for this ecosystem"
                }

            version = service.get_active_version()

            return {
                "success": True,
                "ecosystem_id": ecosystem_id,
                "version": version.version if version else None,
                "base_template": version.base_template if version else None,
                "schema": schema
            }
        except Exception as e:
            logger.error(f"Error getting ontology schema: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_entity_types",
        title="List Entity Types",
        description="List all valid entity types for this ecosystem's ontology with their properties",
        read_only=True,
        cacheable=True,
    )
    async def list_entity_types(
        self,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        List all valid entity types for this ecosystem's ontology.

        Returns entity type definitions including properties and descriptions.

        Returns:
            List of entity type definitions
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            entity_types = service.get_entity_types()

            return {
                "success": True,
                "ecosystem_id": ecosystem_id,
                "entity_types": entity_types,
                "count": len(entity_types)
            }
        except Exception as e:
            logger.error(f"Error listing entity types: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_relationship_types",
        title="List Relationship Types",
        description="List all valid relationship types for this ecosystem's ontology with domain/range constraints",
        read_only=True,
        cacheable=True,
    )
    async def list_relationship_types(
        self,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        List all valid relationship types for this ecosystem's ontology.

        Returns relationship type definitions including domain/range constraints.

        Returns:
            List of relationship type definitions
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            relationship_types = service.get_relationship_types()

            return {
                "success": True,
                "ecosystem_id": ecosystem_id,
                "relationship_types": relationship_types,
                "count": len(relationship_types)
            }
        except Exception as e:
            logger.error(f"Error listing relationship types: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_terminology",
        title="Get Terminology",
        description="Get terminology mappings for domain-specific term resolution (e.g., 'customer' -> 'client')",
        read_only=True,
        cacheable=True,
    )
    async def get_terminology(
        self,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Get terminology mappings for this ecosystem.

        Terminology maps domain-specific terms to canonical forms.
        Example: "customer" -> "client", "gig" -> "project"

        Returns:
            Terminology mapping dictionary
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            terminology = service.get_terminology()

            return {
                "success": True,
                "ecosystem_id": ecosystem_id,
                "terminology": terminology,
                "count": len(terminology)
            }
        except Exception as e:
            logger.error(f"Error getting terminology: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    # ========================================================================
    # ENTITY OPERATIONS
    # ========================================================================

    @mcp_tool(
        name="search_entities",
        title="Search Entities",
        description="Search for entities in the knowledge graph by text query and/or type",
        ui_resource="ui://ontology/entity-card",
        read_only=True,
        cacheable=True,
    )
    async def search_entities(
        self,
        query: Optional[str] = None,
        entity_type: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
        include_archived: bool = False,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Search for entities in the knowledge graph.

        Search by text query (matches name/description) and/or filter by type.

        Args:
            query: Text to search for in entity names and descriptions
            entity_type: Filter by entity type (e.g., "Person", "Client")
            limit: Maximum results to return (default 20, max 100)
            offset: Pagination offset
            include_archived: Include archived entities

        Returns:
            List of matching entities
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        # Clamp limit
        limit = min(limit, 100)

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            entities = service.search_entities(
                query=query,
                entity_type=entity_type,
                limit=limit,
                offset=offset,
                include_archived=include_archived
            )

            return {
                "success": True,
                "ecosystem_id": ecosystem_id,
                "query": query,
                "entity_type": entity_type,
                "entities": entities,
                "count": len(entities),
                "limit": limit,
                "offset": offset
            }
        except Exception as e:
            logger.error(f"Error searching entities: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_entity",
        title="Get Entity",
        description="Get a specific entity by ID with all its details",
        ui_resource="ui://ontology/entity-card",
        read_only=True,
        cacheable=True,
    )
    async def get_entity(
        self,
        entity_id: int,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Get a specific entity by ID.

        Args:
            entity_id: The entity ID

        Returns:
            Entity details or error if not found
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            entity = service.get_entity(entity_id)

            if not entity:
                return {
                    "success": False,
                    "error": f"Entity {entity_id} not found"
                }

            return {
                "success": True,
                "entity": entity
            }
        except Exception as e:
            logger.error(f"Error getting entity {entity_id}: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_entity_by_name",
        title="Get Entity by Name",
        description="Find an entity by its type and name",
        read_only=True,
        cacheable=True,
    )
    async def get_entity_by_name(
        self,
        entity_type: str,
        name: str,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Find an entity by type and name.

        Useful for looking up entities when you know their name but not ID.

        Args:
            entity_type: The entity type (e.g., "Person", "Client")
            name: The entity name

        Returns:
            Entity details or error if not found
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            entity = service.get_entity_by_name(entity_type, name)

            if not entity:
                return {
                    "success": False,
                    "error": f"Entity '{name}' of type '{entity_type}' not found"
                }

            return {
                "success": True,
                "entity": entity
            }
        except Exception as e:
            logger.error(f"Error getting entity by name: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="add_entity",
        title="Add Entity",
        description="Add a new entity to the knowledge graph (merges if exists)",
        estimated_duration=DurationEstimate.FAST,
    )
    async def add_entity(
        self,
        entity_type: str,
        name: str,
        properties: Optional[Dict[str, Any]] = None,
        description: Optional[str] = None,
        source_context: Optional[str] = None,
        confidence: float = 1.0,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Add a new entity to the knowledge graph.

        If an entity with the same type and name already exists,
        its properties will be merged with the new properties.

        Args:
            entity_type: Entity type from ontology schema (e.g., "Person", "Client")
            name: Entity name
            properties: Property dict matching ontology schema
            description: Optional description
            source_context: Text context where entity was found
            confidence: Confidence score (0.0-1.0, default 1.0)

        Returns:
            Created/updated entity with 'created' flag
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            entity = service.add_entity(
                entity_type=entity_type,
                name=name,
                properties=properties,
                description=description,
                source_type="agent",
                source_context=source_context,
                extracted_by_agent_id=agent_id,
                confidence=confidence
            )

            return {
                "success": True,
                "entity": entity,
                "created": entity.get("created", True),
                "message": "Entity created" if entity.get("created") else "Entity updated"
            }
        except ValueError as e:
            return {"success": False, "error": str(e)}
        except Exception as e:
            logger.error(f"Error adding entity: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="update_entity",
        title="Update Entity",
        description="Update an existing entity's properties or description",
        estimated_duration=DurationEstimate.FAST,
    )
    async def update_entity(
        self,
        entity_id: int,
        properties: Optional[Dict[str, Any]] = None,
        description: Optional[str] = None,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Update an existing entity's properties or description.

        Properties are merged with existing properties, not replaced.

        Args:
            entity_id: Entity to update
            properties: Properties to merge
            description: New description (replaces existing)

        Returns:
            Updated entity
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            entity = service.update_entity(
                entity_id=entity_id,
                properties=properties,
                description=description
            )

            if not entity:
                return {
                    "success": False,
                    "error": f"Entity {entity_id} not found"
                }

            return {
                "success": True,
                "entity": entity,
                "message": "Entity updated"
            }
        except Exception as e:
            logger.error(f"Error updating entity {entity_id}: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="archive_entity",
        title="Archive Entity",
        description="Archive an entity (soft delete, excluded from searches by default)",
        destructive=True,
        confirmation_required=True,
    )
    async def archive_entity(
        self,
        entity_id: int,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Archive an entity (soft delete).

        Archived entities are excluded from searches by default.

        Args:
            entity_id: Entity to archive

        Returns:
            Success status
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            success = service.archive_entity(entity_id)

            if not success:
                return {
                    "success": False,
                    "error": f"Entity {entity_id} not found"
                }

            return {
                "success": True,
                "message": f"Entity {entity_id} archived"
            }
        except Exception as e:
            logger.error(f"Error archiving entity {entity_id}: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="verify_entity",
        title="Verify Entity",
        description="Mark an entity as verified by a trusted source",
        estimated_duration=DurationEstimate.FAST,
    )
    async def verify_entity(
        self,
        entity_id: int,
        is_verified: bool = True,
        verification_notes: Optional[str] = None,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Mark an entity as verified (or unverified).

        Verified entities have been confirmed by a human or trusted agent.

        Args:
            entity_id: Entity to verify
            is_verified: Verification status (default True)
            verification_notes: Optional notes about verification

        Returns:
            Updated entity
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            entity = service.update_entity(
                entity_id=entity_id,
                is_verified=is_verified,
                verification_notes=verification_notes
            )

            if not entity:
                return {
                    "success": False,
                    "error": f"Entity {entity_id} not found"
                }

            return {
                "success": True,
                "entity": entity,
                "message": f"Entity {'verified' if is_verified else 'unverified'}"
            }
        except Exception as e:
            logger.error(f"Error verifying entity {entity_id}: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    # ========================================================================
    # ENTITY DEDUPLICATION
    # ========================================================================

    @mcp_tool(
        name="find_similar_entities",
        title="Find Similar Entities",
        description="Find entities similar to a given name using fuzzy string matching and embedding similarity",
        read_only=True,
        cacheable=True,
    )
    async def find_similar_entities(
        self,
        name: str,
        entity_type: str,
        similarity_threshold: float = 0.8,
        limit: int = 5,
        exclude_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Find entities similar to a given name.

        Uses multiple similarity strategies:
        1. Exact canonical name match
        2. Fuzzy string similarity (Levenshtein-based)
        3. Embedding cosine similarity (if available)

        Useful for detecting duplicates before creating new entities.

        Args:
            name: Name to search for
            entity_type: Entity type to search within
            similarity_threshold: Minimum similarity score (0.0-1.0, default 0.8)
            limit: Maximum results (default 5, max 20)
            exclude_id: Entity ID to exclude from results (useful when checking for self)

        Returns:
            List of similar entities with similarity scores
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()
        limit = min(limit, 20)

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            similar = service.find_similar_entities(
                name=name,
                entity_type=entity_type,
                similarity_threshold=similarity_threshold,
                limit=limit,
                exclude_id=exclude_id
            )

            return {
                "success": True,
                "query_name": name,
                "entity_type": entity_type,
                "similarity_threshold": similarity_threshold,
                "similar_entities": similar,
                "count": len(similar),
                "has_potential_duplicates": len(similar) > 0
            }
        except Exception as e:
            logger.error(f"Error finding similar entities for '{name}': {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="merge_entities",
        title="Merge Entities",
        description="Merge two entities into one, transferring relationships and preserving history",
        destructive=True,
        confirmation_required=True,
    )
    async def merge_entities(
        self,
        keep_entity_id: int,
        merge_entity_id: int,
        merge_properties: bool = True,
        merge_reason: Optional[str] = None,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Merge two entities into one.

        The 'keep' entity is preserved and enhanced with data from 'merge' entity.
        The 'merge' entity is archived. All relationships are transferred.

        This is useful for consolidating duplicate entities discovered by
        find_duplicate_candidates or find_similar_entities.

        Args:
            keep_entity_id: Entity to keep (will be enhanced)
            merge_entity_id: Entity to merge into keep (will be archived)
            merge_properties: Whether to merge properties (default True)
            merge_reason: Optional reason for the merge (for audit trail)

        Returns:
            Merge result including transferred relationship counts
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            result = service.merge_entities(
                keep_entity_id=keep_entity_id,
                merge_entity_id=merge_entity_id,
                merge_properties=merge_properties,
                merge_reason=merge_reason
            )

            return {
                "success": True,
                "kept_entity_id": keep_entity_id,
                "merged_entity_id": merge_entity_id,
                "relationships_transferred": result.get("relationships_transferred", 0),
                "aliases_added": result.get("aliases_added", []),
                "properties_merged": result.get("properties_merged", False),
                "message": f"Entity {merge_entity_id} merged into {keep_entity_id}"
            }
        except ValueError as e:
            return {"success": False, "error": str(e)}
        except Exception as e:
            logger.error(f"Error merging entities {merge_entity_id} into {keep_entity_id}: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="find_duplicate_candidates",
        title="Find Duplicate Candidates",
        description="Find groups of potentially duplicate entities for review and merging",
        read_only=True,
        cacheable=True,
    )
    async def find_duplicate_candidates(
        self,
        entity_type: Optional[str] = None,
        similarity_threshold: float = 0.85,
        limit: int = 50,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Find groups of potentially duplicate entities.

        Scans entities of a given type (or all types) and groups those
        that appear to be duplicates based on name similarity.

        Each group contains a recommended primary entity (highest confidence
        or most relationships) and candidates for merging.

        Args:
            entity_type: Filter by entity type (optional, scans all if not specified)
            similarity_threshold: Minimum similarity to consider as duplicate (default 0.85)
            limit: Maximum groups to return (default 50, max 100)

        Returns:
            List of duplicate groups with recommended merge actions
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()
        limit = min(limit, 100)

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            groups = service.find_duplicate_candidates(
                entity_type=entity_type,
                similarity_threshold=similarity_threshold,
                limit=limit
            )

            return {
                "success": True,
                "entity_type": entity_type or "all",
                "similarity_threshold": similarity_threshold,
                "duplicate_groups": groups,
                "group_count": len(groups),
                "total_duplicates": sum(len(g.get("duplicates", [])) for g in groups),
                "message": f"Found {len(groups)} potential duplicate groups"
            }
        except Exception as e:
            logger.error(f"Error finding duplicate candidates: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="auto_deduplicate",
        title="Auto Deduplicate",
        description="Automatically merge obvious duplicates (high similarity only)",
        destructive=True,
        confirmation_required=True,
    )
    async def auto_deduplicate(
        self,
        entity_type: Optional[str] = None,
        similarity_threshold: float = 0.95,
        max_merges: int = 10,
        dry_run: bool = True,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Automatically merge obvious duplicate entities.

        Only merges entities with very high similarity (default 0.95+).
        Use dry_run=True first to preview what would be merged.

        Conservative by default to avoid merging legitimately similar entities.

        Args:
            entity_type: Filter by entity type (optional)
            similarity_threshold: Minimum similarity for auto-merge (default 0.95)
            max_merges: Maximum merges to perform (default 10)
            dry_run: If True, only preview without merging (default True)

        Returns:
            List of merges performed (or would be performed if dry_run)
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        # Enforce high threshold for safety
        similarity_threshold = max(similarity_threshold, 0.90)
        max_merges = min(max_merges, 50)

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            # Find high-confidence duplicates
            groups = service.find_duplicate_candidates(
                entity_type=entity_type,
                similarity_threshold=similarity_threshold,
                limit=max_merges * 2  # Get more to filter
            )

            merges = []
            performed = 0

            for group in groups:
                if performed >= max_merges:
                    break

                # Get primary entity and duplicates from group
                primary = group.get("primary", {})
                duplicates = group.get("duplicates", [])

                if not primary or not duplicates:
                    continue

                for secondary in duplicates:
                    if performed >= max_merges:
                        break

                    merge_info = {
                        "keep_entity": {
                            "id": primary["id"],
                            "name": primary["name"],
                            "type": primary.get("entity_type", "Unknown")
                        },
                        "merge_entity": {
                            "id": secondary["id"],
                            "name": secondary["name"],
                            "type": secondary.get("entity_type", "Unknown")
                        },
                        "similarity": secondary.get("similarity", group.get("max_similarity", 0.0))
                    }

                    if not dry_run:
                        try:
                            result = service.merge_entities(
                                keep_entity_id=primary["id"],
                                merge_entity_id=secondary["id"],
                                merge_properties=True,
                                merge_reason="Auto-deduplicated due to high similarity"
                            )
                            merge_info["merged"] = True
                            merge_info["relationships_transferred"] = result.get("relationships_transferred", 0)
                        except Exception as e:
                            merge_info["merged"] = False
                            merge_info["error"] = str(e)
                    else:
                        merge_info["would_merge"] = True

                    merges.append(merge_info)
                    performed += 1

            return {
                "success": True,
                "dry_run": dry_run,
                "entity_type": entity_type or "all",
                "similarity_threshold": similarity_threshold,
                "merges": merges,
                "merge_count": len(merges),
                "message": f"{'Would merge' if dry_run else 'Merged'} {len(merges)} duplicate pairs"
            }
        except Exception as e:
            logger.error(f"Error in auto-deduplicate: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    # ========================================================================
    # RELATIONSHIP OPERATIONS
    # ========================================================================

    @mcp_tool(
        name="add_relationship",
        title="Add Relationship",
        description="Add a relationship between two entities in the knowledge graph",
        estimated_duration=DurationEstimate.FAST,
    )
    async def add_relationship(
        self,
        source_entity_id: int,
        target_entity_id: int,
        relationship_type: str,
        properties: Optional[Dict[str, Any]] = None,
        confidence: float = 1.0,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Add a relationship between two entities.

        If the relationship already exists, properties are merged.

        Args:
            source_entity_id: Source entity ID
            target_entity_id: Target entity ID
            relationship_type: Type from ontology schema (e.g., "works_for", "manages")
            properties: Optional relationship properties
            confidence: Confidence score (0.0-1.0)

        Returns:
            Created relationship
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            relationship = service.add_relationship(
                source_entity_id=source_entity_id,
                target_entity_id=target_entity_id,
                relationship_type=relationship_type,
                properties=properties,
                source_type="agent",
                extracted_by_agent_id=agent_id,
                confidence=confidence
            )

            return {
                "success": True,
                "relationship": relationship,
                "message": "Relationship created"
            }
        except ValueError as e:
            return {"success": False, "error": str(e)}
        except Exception as e:
            logger.error(f"Error adding relationship: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_entity_relationships",
        title="Get Entity Relationships",
        description="Get all relationships for an entity with optional direction and type filtering",
        read_only=True,
        cacheable=True,
    )
    async def get_entity_relationships(
        self,
        entity_id: int,
        direction: str = "both",
        relationship_types: Optional[List[str]] = None,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Get relationships for an entity.

        Args:
            entity_id: Entity to get relationships for
            direction: "outgoing", "incoming", or "both" (default)
            relationship_types: Optional filter by relationship types

        Returns:
            List of relationships
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            relationships = service.get_entity_relationships(
                entity_id=entity_id,
                direction=direction,
                relationship_types=relationship_types
            )

            return {
                "success": True,
                "entity_id": entity_id,
                "direction": direction,
                "relationships": relationships,
                "count": len(relationships)
            }
        except Exception as e:
            logger.error(f"Error getting relationships for entity {entity_id}: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_relationships",
        title="Get Relationships",
        description="Get relationships for an entity (alias for get_entity_relationships)",
        read_only=True,
        cacheable=True,
    )
    async def get_relationships(
        self,
        entity_id: int,
        direction: str = "both",
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Get relationships for an entity.

        Alias for get_entity_relationships for compatibility.

        Args:
            entity_id: Entity to get relationships for
            direction: Filter by relationship direction (incoming, outgoing, both)

        Returns:
            List of relationships
        """
        return await self.get_entity_relationships(
            entity_id=entity_id,
            direction=direction,
            ecosystem_id=ecosystem_id
        )

    @mcp_tool(
        name="remove_relationship",
        title="Remove Relationship",
        description="Remove a relationship from the knowledge graph (soft delete preserving history)",
        destructive=True,
        confirmation_required=True,
    )
    async def remove_relationship(
        self,
        relationship_id: int,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Remove a relationship from the knowledge graph.

        This sets the valid_to timestamp to mark the relationship as ended,
        preserving history. The relationship will no longer appear in queries.

        Args:
            relationship_id: Relationship to remove

        Returns:
            Success status
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from datetime import datetime
            from modules.models import OntologyRelationship

            relationship = db.query(OntologyRelationship).filter(
                OntologyRelationship.id == relationship_id,
                OntologyRelationship.ecosystem_id == ecosystem_id,
                OntologyRelationship.valid_to.is_(None)
            ).first()

            if not relationship:
                return {
                    "success": False,
                    "error": f"Active relationship {relationship_id} not found"
                }

            # Soft delete by setting valid_to
            relationship.valid_to = datetime.now(timezone.utc)
            db.commit()

            return {
                "success": True,
                "message": f"Relationship {relationship_id} removed",
                "relationship_id": relationship_id
            }
        except Exception as e:
            db.rollback()
            logger.error(f"Error removing relationship {relationship_id}: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    # ========================================================================
    # GRAPH TRAVERSAL
    # ========================================================================

    @mcp_tool(
        name="traverse_graph",
        title="Traverse Graph",
        description="Traverse the knowledge graph from an entity using BFS to get connected subgraph",
        read_only=True,
        cacheable=True,
    )
    async def traverse_graph(
        self,
        entity_id: int,
        max_hops: int = 2,
        relationship_types: Optional[List[str]] = None,
        direction: str = "both",
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Traverse the knowledge graph from an entity.

        Performs BFS traversal and returns connected subgraph.

        Args:
            entity_id: Starting entity
            max_hops: Maximum traversal depth (default 2, max 5)
            relationship_types: Optional filter by relationship types
            direction: "outgoing", "incoming", or "both" (default)

        Returns:
            Subgraph with nodes and edges
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        # Clamp max_hops
        max_hops = min(max_hops, 5)

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            result = service.traverse_graph(
                entity_id=entity_id,
                max_hops=max_hops,
                relationship_types=relationship_types,
                direction=direction
            )

            return {
                "success": True,
                "root_id": entity_id,
                "max_hops": max_hops,
                "nodes": result.get("nodes", []),
                "edges": result.get("edges", []),
                "node_count": len(result.get("nodes", [])),
                "edge_count": len(result.get("edges", []))
            }
        except Exception as e:
            logger.error(f"Error traversing graph from entity {entity_id}: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_connected_entities",
        title="Get Connected Entities",
        description="Get entities directly connected to an entity (immediate neighbors)",
        read_only=True,
        cacheable=True,
    )
    async def get_connected_entities(
        self,
        entity_id: int,
        relationship_type: Optional[str] = None,
        direction: str = "both",
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Get entities directly connected to an entity.

        Simpler alternative to traverse_graph for immediate neighbors.

        Args:
            entity_id: Entity to get connections for
            relationship_type: Optional filter by single relationship type
            direction: "outgoing", "incoming", or "both" (default)

        Returns:
            List of connected entities with relationship info
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            rel_types = [relationship_type] if relationship_type else None
            relationships = service.get_entity_relationships(
                entity_id=entity_id,
                direction=direction,
                relationship_types=rel_types
            )

            # Collect connected entity IDs
            connected_ids = set()
            for rel in relationships:
                if rel["source_entity_id"] == entity_id:
                    connected_ids.add(rel["target_entity_id"])
                else:
                    connected_ids.add(rel["source_entity_id"])

            # Fetch connected entities
            connected = []
            for eid in connected_ids:
                entity = service.get_entity(eid)
                if entity:
                    # Find the relationship to this entity
                    rel = next(
                        (r for r in relationships
                         if r["source_entity_id"] == eid or r["target_entity_id"] == eid),
                        None
                    )
                    connected.append({
                        "entity": entity,
                        "relationship": rel
                    })

            return {
                "success": True,
                "entity_id": entity_id,
                "connected": connected,
                "count": len(connected)
            }
        except Exception as e:
            logger.error(f"Error getting connected entities for {entity_id}: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    # ========================================================================
    # TERMINOLOGY
    # ========================================================================

    @mcp_tool(
        name="resolve_term",
        title="Resolve Term",
        description="Resolve a term to its canonical form using ecosystem terminology",
        read_only=True,
        cacheable=True,
    )
    async def resolve_term(
        self,
        term: str,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Resolve a term to its canonical form using ecosystem terminology.

        Example: "customer" -> "client", "gig" -> "project"

        Args:
            term: Term to resolve

        Returns:
            Resolution result with canonical form and aliases
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            result = service.resolve_terminology(term)

            return {
                "success": True,
                **result
            }
        except Exception as e:
            logger.error(f"Error resolving term '{term}': {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="add_terminology",
        title="Add Terminology",
        description="Add or update terminology mappings (aliases to canonical term)",
        estimated_duration=DurationEstimate.FAST,
    )
    async def add_terminology(
        self,
        canonical_term: str,
        aliases: List[str],
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Add or update terminology mappings for this ecosystem.

        Maps aliases to a canonical term. For example:
        - canonical_term: "client"
        - aliases: ["customer", "buyer", "account"]

        Args:
            canonical_term: The standard/canonical term
            aliases: List of alternative terms that should map to canonical

        Returns:
            Updated terminology mapping
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.models import OntologyVersion

            # Get active version
            version = db.query(OntologyVersion).filter(
                OntologyVersion.ecosystem_id == ecosystem_id,
                OntologyVersion.is_active == True
            ).first()

            if not version:
                return {
                    "success": False,
                    "error": "No active ontology version for this ecosystem"
                }

            # Get current terminology
            terminology = version.terminology or {}

            # Add/update the canonical term entry
            if canonical_term not in terminology:
                terminology[canonical_term] = {"aliases": []}

            # Merge aliases (avoid duplicates)
            existing_aliases = set(terminology[canonical_term].get("aliases", []))
            for alias in aliases:
                # Normalize alias
                normalized = alias.strip().lower()
                if normalized and normalized != canonical_term.lower():
                    existing_aliases.add(normalized)

            terminology[canonical_term]["aliases"] = sorted(list(existing_aliases))

            # Update the version
            version.terminology = terminology
            db.commit()

            # Invalidate cache (schema cache contains terminology)
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)
            service.invalidate_all_cache()

            return {
                "success": True,
                "canonical_term": canonical_term,
                "aliases": terminology[canonical_term]["aliases"],
                "message": f"Added {len(aliases)} aliases for '{canonical_term}'"
            }
        except Exception as e:
            db.rollback()
            logger.error(f"Error adding terminology: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    # ========================================================================
    # EXTRACTION
    # ========================================================================

    @mcp_tool(
        name="extract_from_conversation",
        title="Extract from Conversation",
        description="Extract entities and relationships from a conversation using LLM",
        estimated_duration=DurationEstimate.FAST,
    )
    async def extract_from_conversation(
        self,
        target_conversation_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Extract entities from a conversation using LLM.

        Analyzes conversation messages and extracts entities and relationships
        according to the ecosystem's ontology schema.

        Args:
            target_conversation_id: Conversation to extract from

        Returns:
            Extraction results with counts
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.ontology_extraction_service import OntologyExtractionService
            service = OntologyExtractionService(db, ecosystem_id, agent_id)

            result = service.extract_from_conversation(
                conversation_id=target_conversation_id,
                trigger_type="agent"
            )

            return {
                "success": result.get("success", False),
                "conversation_id": target_conversation_id,
                "entities_created": result.get("entities_created", 0),
                "entities_updated": result.get("entities_updated", 0),
                "relationships_created": result.get("relationships_created", 0),
                "log_id": result.get("log_id"),
                "error": result.get("error")
            }
        except Exception as e:
            logger.error(f"Error extracting from conversation {target_conversation_id}: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="extract_from_document",
        title="Extract from Document",
        description="Extract entities and relationships from a document using LLM",
        estimated_duration=DurationEstimate.FAST,
    )
    async def extract_from_document(
        self,
        document_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Extract entities from a document using LLM.

        Analyzes document content and extracts entities and relationships
        according to the ecosystem's ontology schema.

        Args:
            document_id: Document to extract from

        Returns:
            Extraction results with counts
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.ontology_extraction_service import OntologyExtractionService
            service = OntologyExtractionService(db, ecosystem_id, agent_id)

            result = service.extract_from_document(
                document_id=document_id,
                trigger_type="agent"
            )

            return {
                "success": result.get("success", False),
                "document_id": document_id,
                "entities_created": result.get("entities_created", 0),
                "entities_updated": result.get("entities_updated", 0),
                "relationships_created": result.get("relationships_created", 0),
                "log_id": result.get("log_id"),
                "error": result.get("error")
            }
        except Exception as e:
            logger.error(f"Error extracting from document {document_id}: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_extraction_history",
        title="Get Extraction History",
        description="Get extraction history for this ecosystem with optional filtering",
        read_only=True,
        cacheable=True,
    )
    async def get_extraction_history(
        self,
        source_type: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 20,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Get extraction history for this ecosystem.

        Args:
            source_type: Filter by "conversation" or "document"
            status: Filter by "completed", "failed", "running"
            limit: Maximum records (default 20, max 100)

        Returns:
            List of extraction logs
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        limit = min(limit, 100)

        try:
            from modules.services.ontology_extraction_service import OntologyExtractionService
            service = OntologyExtractionService(db, ecosystem_id)

            logs = service.get_extraction_history(
                source_type=source_type,
                status=status,
                limit=limit
            )

            return {
                "success": True,
                "ecosystem_id": ecosystem_id,
                "logs": logs,
                "count": len(logs)
            }
        except Exception as e:
            logger.error(f"Error getting extraction history: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    # ========================================================================
    # GLOSSARY (Vocabulary Definitions)
    # ========================================================================

    @mcp_tool(
        name="lookup_glossary_term",
        title="Lookup Glossary Term",
        description="Look up a term in the glossary with cascading resolution (ecosystem then platform)",
        ui_resource="ui://ontology/glossary-card",
        read_only=True,
        cacheable=True,
    )
    async def lookup_glossary_term(
        self,
        term: str,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Look up a term in the glossary with cascading resolution.

        Resolution order:
        1. Ecosystem-specific term (exact match)
        2. Ecosystem alias match
        3. Platform-wide term (exact match)
        4. Platform alias match

        Use this when you encounter an unfamiliar term to get its definition.

        Args:
            term: The term to look up

        Returns:
            Term details including definition, or not found
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.glossary_service import GlossaryService
            service = GlossaryService(db, ecosystem_id)

            result = service.lookup_term(term)

            if result:
                return {
                    "success": True,
                    "found": True,
                    "term": result["term"],
                    "definition": result["definition"],
                    "short_definition": result.get("short_definition"),
                    "aliases": result.get("aliases", []),
                    "domain": result.get("domain"),
                    "example": result.get("example"),
                    "is_platform_term": result.get("is_platform_term", False),
                    "matched_via_alias": result.get("matched_via_alias", False),
                }
            else:
                return {
                    "success": True,
                    "found": False,
                    "query": term,
                    "message": f"No definition found for '{term}'"
                }
        except Exception as e:
            logger.error(f"Error looking up term '{term}': {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="define_term",
        title="Define Term",
        description="Get just the definition for a term (convenience method for quick lookups)",
        ui_resource="ui://ontology/glossary-card",
        read_only=True,
        cacheable=True,
    )
    async def define_term(
        self,
        term: str,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Get just the definition for a term (convenience method).

        Returns a simple definition string, useful for quick lookups
        without full metadata.

        Args:
            term: The term to define

        Returns:
            Definition string or not found message
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.glossary_service import GlossaryService
            service = GlossaryService(db, ecosystem_id)

            definition = service.get_definition(term, short=False)

            if definition:
                return {
                    "success": True,
                    "found": True,
                    "term": term,
                    "definition": definition
                }
            else:
                return {
                    "success": True,
                    "found": False,
                    "term": term,
                    "message": f"No definition found for '{term}'"
                }
        except Exception as e:
            logger.error(f"Error getting definition for '{term}': {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="add_glossary_term",
        title="Add Glossary Term",
        description="Add or update a glossary term definition for this ecosystem",
        estimated_duration=DurationEstimate.FAST,
    )
    async def add_glossary_term(
        self,
        term: str,
        definition: str,
        aliases: Optional[List[str]] = None,
        domain: Optional[str] = None,
        short_definition: Optional[str] = None,
        example: Optional[str] = None,
        broader_term: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Add or update a glossary term for this ecosystem.

        Creates ecosystem-specific vocabulary definitions that agents
        can use to understand domain concepts.

        Args:
            term: The term to define
            definition: Full definition (clear, concise)
            aliases: Synonyms that should map to this term
            domain: Knowledge domain (e.g., "business", "technical")
            short_definition: One-liner definition (max 500 chars)
            example: Usage example sentence
            broader_term: Parent term name for hierarchy

        Returns:
            Created/updated term details
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.glossary_service import GlossaryService
            service = GlossaryService(db, ecosystem_id)

            result = service.add_term(
                term=term,
                definition=definition,
                aliases=aliases,
                domain=domain,
                short_definition=short_definition,
                example=example,
                broader_term=broader_term,
                source_type="agent",
                added_by_agent_id=agent_id,
            )

            return {
                "success": True,
                "created": result.get("created", False),
                "term_id": result["id"],
                "term": result["term"],
                "canonical_term": result["canonical_term"],
                "definition": result["definition"],
                "aliases": result.get("aliases", []),
                "domain": result.get("domain"),
                "message": f"Term '{term}' {'created' if result.get('created') else 'updated'}"
            }
        except Exception as e:
            logger.error(f"Error adding glossary term '{term}': {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="search_glossary",
        title="Search Glossary",
        description="Search glossary terms by text query and optional domain filter",
        ui_resource="ui://ontology/glossary-card",
        read_only=True,
        cacheable=True,
    )
    async def search_glossary(
        self,
        query: Optional[str] = None,
        domain: Optional[str] = None,
        limit: int = 20,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Search glossary terms.

        Searches term names, definitions, and aliases.
        Results include both ecosystem-specific and platform-wide terms.

        Args:
            query: Text to search for
            domain: Filter by domain (e.g., "business", "technical")
            limit: Maximum results (default 20, max 50)

        Returns:
            List of matching terms
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        limit = min(limit, 50)

        try:
            from modules.services.glossary_service import GlossaryService
            service = GlossaryService(db, ecosystem_id)

            terms = service.search_terms(
                query=query,
                domain=domain,
                include_platform=True,
                limit=limit
            )

            # Simplify response for agent consumption
            simplified = []
            for t in terms:
                simplified.append({
                    "term": t["term"],
                    "definition": t.get("short_definition") or t["definition"][:200],
                    "domain": t.get("domain"),
                    "is_platform_term": t.get("is_platform_term", False),
                })

            return {
                "success": True,
                "count": len(simplified),
                "terms": simplified
            }
        except Exception as e:
            logger.error(f"Error searching glossary: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_glossary_stats",
        title="Get Glossary Stats",
        description="Get glossary statistics showing term counts and available domains",
        read_only=True,
        cacheable=True,
    )
    async def get_glossary_stats(
        self,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Get glossary statistics for this ecosystem.

        Shows term counts (platform vs ecosystem) and available domains.

        Returns:
            Statistics summary
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.glossary_service import GlossaryService
            service = GlossaryService(db, ecosystem_id)

            stats = service.get_stats()

            return {
                "success": True,
                **stats
            }
        except Exception as e:
            logger.error(f"Error getting glossary stats: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="update_glossary_term",
        title="Update Glossary Term",
        description="Update an existing glossary term's definition, aliases, or metadata",
        estimated_duration=DurationEstimate.FAST,
    )
    async def update_glossary_term(
        self,
        term_id: int,
        definition: Optional[str] = None,
        short_definition: Optional[str] = None,
        aliases: Optional[List[str]] = None,
        domain: Optional[str] = None,
        example: Optional[str] = None,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Update an existing glossary term.

        Only updates fields that are provided. Can update definition,
        aliases, domain classification, or add usage examples.

        Args:
            term_id: ID of the term to update
            definition: New full definition
            short_definition: New one-liner definition (max 500 chars)
            aliases: New list of synonyms (replaces existing)
            domain: New knowledge domain
            example: New usage example sentence

        Returns:
            Updated term details
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.glossary_service import GlossaryService
            service = GlossaryService(db, ecosystem_id)

            result = service.update_term(
                term_id=term_id,
                definition=definition,
                short_definition=short_definition,
                aliases=aliases,
                domain=domain,
                example=example,
            )

            if result is None:
                return {"success": False, "error": f"Term with ID {term_id} not found"}

            return {
                "success": True,
                "term_id": result["id"],
                "term": result["term"],
                "definition": result["definition"],
                "aliases": result.get("aliases", []),
                "domain": result.get("domain"),
                "message": f"Term '{result['term']}' updated"
            }
        except PermissionError as e:
            return {"success": False, "error": str(e)}
        except Exception as e:
            logger.error(f"Error updating glossary term {term_id}: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="delete_glossary_term",
        title="Delete Glossary Term",
        description="Archive (soft delete) a glossary term from this ecosystem",
        estimated_duration=DurationEstimate.FAST,
    )
    async def delete_glossary_term(
        self,
        term_id: int,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Delete (archive) a glossary term.

        This performs a soft delete - the term is archived rather than
        permanently removed. Platform-wide terms cannot be deleted by
        ecosystem agents.

        Args:
            term_id: ID of the term to delete

        Returns:
            Success status
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.glossary_service import GlossaryService
            service = GlossaryService(db, ecosystem_id)

            success = service.archive_term(term_id)

            if not success:
                return {"success": False, "error": f"Term with ID {term_id} not found or cannot be deleted"}

            return {
                "success": True,
                "term_id": term_id,
                "message": f"Term {term_id} has been archived"
            }
        except Exception as e:
            logger.error(f"Error deleting glossary term {term_id}: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    # ========================================================================
    # INFERENCE RULES
    # ========================================================================

    @mcp_tool(
        name="get_inference_rules",
        title="Get Inference Rules",
        description="Get the inference rules configuration for this ecosystem's ontology",
        read_only=True,
        cacheable=True,
    )
    async def get_inference_rules(
        self,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Get inference rules configuration.

        Returns the rules used for automatic relationship inference:
        - transitive rules (e.g., manages -> manages = has_authority_over)
        - inverse rules (e.g., works_for creates inverse employs)
        - confidence multiplier for inferred relationships

        Returns:
            Inference rules configuration
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            rules = service.get_inference_rules()

            return {
                "success": True,
                "ecosystem_id": ecosystem_id,
                **rules
            }
        except Exception as e:
            logger.error(f"Error getting inference rules: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="update_inference_rules",
        title="Update Inference Rules",
        description="Update the inference rules configuration for this ecosystem",
        estimated_duration=DurationEstimate.FAST,
    )
    async def update_inference_rules(
        self,
        enabled: Optional[bool] = None,
        enabled_types: Optional[List[str]] = None,
        confidence_multiplier: Optional[float] = None,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Update inference rules configuration.

        Allows enabling/disabling inference and adjusting parameters.

        Args:
            enabled: Enable or disable inference entirely
            enabled_types: List of inference types to enable (transitive, inverse, compositional)
            confidence_multiplier: Multiplier for inferred relationship confidence (0.0-1.0)

        Returns:
            Updated inference rules
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            rules = service.update_inference_rules(
                enabled=enabled,
                enabled_types=enabled_types,
                confidence_multiplier=confidence_multiplier
            )

            return {
                "success": True,
                "ecosystem_id": ecosystem_id,
                **rules,
                "message": "Inference rules updated"
            }
        except ValueError as e:
            return {"success": False, "error": str(e)}
        except Exception as e:
            logger.error(f"Error updating inference rules: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="add_transitive_rule",
        title="Add Transitive Rule",
        description="Add a custom transitive inference rule",
        estimated_duration=DurationEstimate.FAST,
    )
    async def add_transitive_rule(
        self,
        from_relationships: List[str],
        to_relationship: str,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Add a custom transitive inference rule.

        Transitive rules define how relationship chains create new relationships.
        For example: if A manages B and B manages C, then A has_authority_over C.

        Args:
            from_relationships: List of 2 relationship types that form the chain
            to_relationship: The relationship type to infer

        Returns:
            Updated transitive rules list
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        if len(from_relationships) != 2:
            return {
                "success": False,
                "error": "from_relationships must have exactly 2 items"
            }

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            # Get current rules
            current_rules = service.get_inference_rules()
            transitive_rules = list(current_rules.get("transitive_rules", []))

            # Check if rule already exists
            for rule in transitive_rules:
                if rule.get("from") == from_relationships and rule.get("to") == to_relationship:
                    return {
                        "success": True,
                        "message": "Rule already exists",
                        "transitive_rules": transitive_rules
                    }

            # Add new rule
            transitive_rules.append({
                "from": from_relationships,
                "to": to_relationship
            })

            # Update
            service.update_inference_rules(transitive_rules=transitive_rules)

            return {
                "success": True,
                "message": f"Added rule: {from_relationships[0]} + {from_relationships[1]} -> {to_relationship}",
                "transitive_rules": transitive_rules
            }
        except ValueError as e:
            return {"success": False, "error": str(e)}
        except Exception as e:
            logger.error(f"Error adding transitive rule: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="add_inverse_rule",
        title="Add Inverse Rule",
        description="Add a custom inverse relationship rule",
        estimated_duration=DurationEstimate.FAST,
    )
    async def add_inverse_rule(
        self,
        relationship: str,
        inverse_relationship: str,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Add a custom inverse relationship rule.

        Inverse rules define symmetric relationships.
        For example: works_for creates inverse employs.

        Args:
            relationship: The source relationship type
            inverse_relationship: The inverse relationship type to create

        Returns:
            Updated inverse rules dict
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            # Get current rules
            current_rules = service.get_inference_rules()
            inverse_rules = dict(current_rules.get("inverse_rules", {}))

            # Add or update
            inverse_rules[relationship] = inverse_relationship

            # Update
            service.update_inference_rules(inverse_rules=inverse_rules)

            return {
                "success": True,
                "message": f"Added inverse rule: {relationship} -> {inverse_relationship}",
                "inverse_rules": inverse_rules
            }
        except ValueError as e:
            return {"success": False, "error": str(e)}
        except Exception as e:
            logger.error(f"Error adding inverse rule: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    # ========================================================================
    # CONFLICT DETECTION
    # ========================================================================

    @mcp_tool(
        name="detect_conflicts",
        title="Detect Conflicts",
        description="Detect conflicts and contradictions in the knowledge graph",
        read_only=True,
        cacheable=True,
    )
    async def detect_conflicts(
        self,
        entity_id: Optional[int] = None,
        check_all: bool = False,
        limit: int = 50,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Detect conflicts in the knowledge graph.

        Checks for:
        - Circular relationships (A works_for B, B works_for A)
        - Mutually exclusive relationships
        - Property value contradictions

        Args:
            entity_id: Check conflicts for specific entity (optional)
            check_all: Check entire ecosystem (can be slow)
            limit: Maximum conflicts to return (default 50)

        Returns:
            List of detected conflicts with severity
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            result = service.detect_conflicts(
                entity_id=entity_id,
                check_all=check_all,
                limit=limit
            )

            return {
                "success": True,
                **result,
                "has_conflicts": result.get("count", 0) > 0
            }
        except Exception as e:
            logger.error(f"Error detecting conflicts: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="resolve_conflict",
        title="Resolve Conflict",
        description="Resolve a detected conflict using a specified strategy",
        destructive=True,
        confirmation_required=True,
    )
    async def resolve_conflict(
        self,
        conflict_type: str,
        resolution_strategy: str,
        entity_id: Optional[int] = None,
        relationship_ids: Optional[List[int]] = None,
        property_name: Optional[str] = None,
        preferred_value: Optional[str] = None,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Resolve a detected conflict.

        Args:
            conflict_type: Type of conflict (circular_relationship, mutually_exclusive, property_contradiction)
            resolution_strategy: How to resolve:
                - keep_newer: Keep the more recently created item
                - keep_older: Keep the older item
                - keep_higher_confidence: Keep item with higher confidence
                - remove_both: Remove both conflicting items
            entity_id: Entity involved (for property conflicts)
            relationship_ids: List of relationship IDs involved
            property_name: Property name (for property conflicts)
            preferred_value: Value to keep (for property conflicts)

        Returns:
            Resolution result
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        valid_strategies = ["keep_newer", "keep_older", "keep_higher_confidence", "remove_both"]
        if resolution_strategy not in valid_strategies:
            return {
                "success": False,
                "error": f"Invalid strategy. Must be one of: {valid_strategies}"
            }

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            result = service.resolve_conflict(
                conflict_type=conflict_type,
                resolution_strategy=resolution_strategy,
                entity_id=entity_id,
                relationship_ids=relationship_ids,
                property_name=property_name,
                preferred_value=preferred_value
            )

            return result
        except Exception as e:
            logger.error(f"Error resolving conflict: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="check_new_fact",
        title="Check New Fact",
        description="Check if a new fact would contradict existing knowledge before adding it",
        read_only=True,
        cacheable=True,
    )
    async def check_new_fact(
        self,
        entity_id: int,
        property_name: str,
        new_value: str,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Check if setting a property value would contradict existing facts.

        Use this before updating entity properties to detect potential conflicts.

        Args:
            entity_id: Entity to check
            property_name: Property to set
            new_value: Proposed new value

        Returns:
            Whether a conflict would occur and details
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            conflict = service.check_fact_contradiction(
                entity_id=entity_id,
                property_name=property_name,
                new_value=new_value
            )

            if conflict:
                return {
                    "success": True,
                    "has_conflict": True,
                    **conflict
                }
            else:
                return {
                    "success": True,
                    "has_conflict": False,
                    "message": "No conflict detected - safe to update"
                }
        except Exception as e:
            logger.error(f"Error checking fact contradiction: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    # ========================================================================
    # STATISTICS
    # ========================================================================

    @mcp_tool(
        name="get_ontology_stats",
        title="Get Ontology Stats",
        description="Get ontology statistics including entity and relationship counts",
        read_only=True,
        cacheable=True,
    )
    async def get_ontology_stats(
        self,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Get ontology statistics for this ecosystem.

        Includes entity counts by type, relationship counts,
        and ontology version information.

        Returns:
            Statistics summary
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.ontology_service import OntologyService
            service = OntologyService(db, ecosystem_id)

            stats = service.get_stats()

            return {
                "success": True,
                **stats
            }
        except Exception as e:
            logger.error(f"Error getting ontology stats: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    # ========================================================================
    # SCHEMA PROPOSAL TOOLS (Agential Ontology Evolution)
    # ========================================================================

    @mcp_tool(
        name="propose_entity_type",
        title="Propose Entity Type",
        description="Propose a new entity type for the ontology schema. Creates approval task for review.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def propose_entity_type(
        self,
        name: str,
        description: str,
        properties: List[Dict[str, Any]],
        confidence: float,
        evidence: List[str],
        extends: Optional[str] = None,
        similar_to: Optional[List[str]] = None,
        priority: str = "medium",
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Propose a new entity type for the ontology schema.

        Use this when you observe patterns suggesting a new entity type is needed.
        The proposal requires approval before being applied to the schema.

        Args:
            name: Entity type name (e.g., "Platform_Paradigm", "Integration_Pattern")
            description: What this entity type represents
            properties: List of property definitions
                [{"name": "...", "type": "string|text|number|boolean|list|date",
                  "required": true/false, "description": "..."}]
            confidence: Your confidence this type is needed (0.75-1.0)
            evidence: List of evidence supporting the proposal
                - "Observed 12 entities awkwardly typed as 'Concept'"
                - "Terms X, Y, Z lack proper entity type home"
            extends: Parent entity type if extending (optional)
            similar_to: Similar existing types for dedup check
            priority: "low", "medium", "high", "critical"

        Returns:
            Proposal details with ID and approval task info
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.schema_proposal_service import SchemaProposalService
            service = SchemaProposalService(
                db, ecosystem_id=ecosystem_id, agent_id=agent_id
            )

            result = service.propose_entity_type(
                name=name,
                description=description,
                properties=properties,
                confidence=confidence,
                evidence=evidence,
                extends=extends,
                similar_to=similar_to,
                priority=priority,
            )

            return result
        except Exception as e:
            logger.error(f"Error proposing entity type: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="propose_relationship_type",
        title="Propose Relationship Type",
        description="Propose a new relationship type for the ontology schema.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def propose_relationship_type(
        self,
        name: str,
        domain: str,
        range_type: str,
        description: str,
        confidence: float,
        evidence: List[str],
        inverse_of: Optional[str] = None,
        similar_to: Optional[List[str]] = None,
        priority: str = "medium",
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Propose a new relationship type for the ontology schema.

        Args:
            name: Relationship type name (e.g., "paradigm_of", "implements")
            domain: Source entity type (or "*" for any)
            range_type: Target entity type (or "*" for any)
            description: What this relationship represents
            confidence: Your confidence (0.75-1.0)
            evidence: List of evidence strings
            inverse_of: Inverse relationship name (optional, will be created too)
            similar_to: Similar existing types for dedup check
            priority: "low", "medium", "high", "critical"

        Returns:
            Proposal details with ID
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.schema_proposal_service import SchemaProposalService
            service = SchemaProposalService(
                db, ecosystem_id=ecosystem_id, agent_id=agent_id
            )

            result = service.propose_relationship_type(
                name=name,
                domain=domain,
                range_type=range_type,
                description=description,
                confidence=confidence,
                evidence=evidence,
                inverse_of=inverse_of,
                similar_to=similar_to,
                priority=priority,
            )

            return result
        except Exception as e:
            logger.error(f"Error proposing relationship type: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="propose_terminology",
        title="Propose Terminology",
        description="Propose terminology mappings (alias -> canonical) for the ontology.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def propose_terminology(
        self,
        mappings: Dict[str, str],
        confidence: float,
        evidence: List[str],
        preserve_source_term: bool = True,
        priority: str = "medium",
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Propose terminology mappings for the ontology.

        Use this when you observe terms that should resolve to canonical forms.

        Args:
            mappings: Dict of alias -> canonical mappings
                {"agent platform": "autonomous_ai_ecosystem",
                 "multi-agent system": "autonomous_ai_ecosystem"}
            confidence: Your confidence (0.0-1.0)
            evidence: List of evidence strings
            preserve_source_term: Whether to track original phrasing (default True)
            priority: "low", "medium", "high", "critical"

        Returns:
            Proposal details with ID
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.schema_proposal_service import SchemaProposalService
            service = SchemaProposalService(
                db, ecosystem_id=ecosystem_id, agent_id=agent_id
            )

            result = service.propose_terminology(
                mappings=mappings,
                confidence=confidence,
                evidence=evidence,
                preserve_source_term=preserve_source_term,
                priority=priority,
            )

            return result
        except Exception as e:
            logger.error(f"Error proposing terminology: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="propose_inference_rule",
        title="Propose Inference Rule",
        description="Propose a new inference rule (transitive or inverse) for the ontology.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def propose_inference_rule(
        self,
        rule_type: str,
        rule_definition: Dict[str, Any],
        confidence: float,
        evidence: List[str],
        priority: str = "medium",
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Propose a new inference rule for the ontology.

        Args:
            rule_type: "transitive" or "inverse"
            rule_definition: Rule definition
                transitive: {"from": ["manages", "manages"], "to": "has_authority_over"}
                inverse: {"relationship": "works_for", "inverse": "employs"}
            confidence: Your confidence (0.0-1.0)
            evidence: List of evidence strings
            priority: "low", "medium", "high", "critical"

        Returns:
            Proposal details with ID
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.schema_proposal_service import SchemaProposalService
            service = SchemaProposalService(
                db, ecosystem_id=ecosystem_id, agent_id=agent_id
            )

            result = service.propose_inference_rule(
                rule_type=rule_type,
                rule_definition=rule_definition,
                confidence=confidence,
                evidence=evidence,
                priority=priority,
            )

            return result
        except Exception as e:
            logger.error(f"Error proposing inference rule: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_schema_proposals",
        title="Get Schema Proposals",
        description="List schema proposals with optional filters.",
        read_only=True,
        cacheable=True,
    )
    async def get_schema_proposals(
        self,
        status: Optional[str] = None,
        proposal_type: Optional[str] = None,
        limit: int = 50,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List schema proposals.

        Args:
            status: Filter by status (pending, approved, rejected, applied, withdrawn)
            proposal_type: Filter by type (entity_type, relationship_type, terminology, inference_rule)
            limit: Max results (default 50)

        Returns:
            List of proposals
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.schema_proposal_service import SchemaProposalService
            service = SchemaProposalService(
                db, ecosystem_id=ecosystem_id, agent_id=agent_id
            )

            proposals = service.list_proposals(
                status=status,
                proposal_type=proposal_type,
                limit=limit,
            )

            return {
                "success": True,
                "proposals": proposals,
                "count": len(proposals),
            }
        except Exception as e:
            logger.error(f"Error listing proposals: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_schema_proposal",
        title="Get Schema Proposal",
        description="Get details of a specific schema proposal.",
        read_only=True,
        cacheable=True,
    )
    async def get_schema_proposal(
        self,
        proposal_id: int,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get a specific schema proposal by ID.

        Args:
            proposal_id: The proposal ID

        Returns:
            Proposal details
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.schema_proposal_service import SchemaProposalService
            service = SchemaProposalService(db, ecosystem_id=ecosystem_id)

            proposal = service.get_proposal(proposal_id)

            if not proposal:
                return {"success": False, "error": "Proposal not found"}

            return {
                "success": True,
                "proposal": proposal,
            }
        except Exception as e:
            logger.error(f"Error getting proposal: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="withdraw_schema_proposal",
        title="Withdraw Schema Proposal",
        description="Withdraw a pending schema proposal you created.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def withdraw_schema_proposal(
        self,
        proposal_id: int,
        reason: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Withdraw a pending schema proposal.

        You can only withdraw proposals you created.

        Args:
            proposal_id: The proposal ID to withdraw
            reason: Optional reason for withdrawal

        Returns:
            Withdrawal result
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.schema_proposal_service import SchemaProposalService
            service = SchemaProposalService(
                db, ecosystem_id=ecosystem_id, agent_id=agent_id
            )

            result = service.withdraw_proposal(proposal_id, reason)
            return result
        except Exception as e:
            logger.error(f"Error withdrawing proposal: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="review_schema_proposal",
        title="Review Schema Proposal",
        description="Review and decide on a schema proposal using natural language reasoning.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def review_schema_proposal(
        self,
        proposal_id: int,
        decision_reasoning: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Review and decide on a pending schema proposal.

        Describe your reasoning for approving or rejecting the proposal in
        natural language. The system will interpret your decision.

        Args:
            proposal_id: The proposal ID to review
            decision_reasoning: Your analysis and decision in natural language.
                Explain why you're approving or rejecting the proposal.

        Examples:
            "This entity type fills a clear gap - 12 entities were awkwardly
            typed as 'Concept' when they're clearly platform paradigms. The
            evidence is strong and confidence is high. I approve this proposal."

            "The proposed relationship type 'kinda_related_to' is too vague
            and would pollute the ontology. We already have 'possibly_related_to'
            for uncertain relationships. Rejecting to maintain schema quality."

        Returns:
            Review result with inferred decision
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.schema_proposal_service import SchemaProposalService
            service = SchemaProposalService(
                db, ecosystem_id=ecosystem_id, agent_id=agent_id
            )

            result = service.review_proposal(proposal_id, decision_reasoning)
            return result
        except Exception as e:
            logger.error(f"Error reviewing proposal: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="apply_schema_proposal",
        title="Apply Schema Proposal",
        description="Apply an approved schema proposal to the ontology.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def apply_schema_proposal(
        self,
        proposal_id: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Apply an approved proposal to the ontology schema.

        This creates a new schema version with the proposed changes.
        Only approved proposals can be applied.

        Args:
            proposal_id: The approved proposal ID to apply

        Returns:
            Application result with new version info
        """
        ecosystem_id = ecosystem_id or 1
        db = self._get_db_session()

        try:
            from modules.services.schema_proposal_service import SchemaProposalService
            service = SchemaProposalService(
                db, ecosystem_id=ecosystem_id, agent_id=agent_id
            )

            result = service.apply_proposal(proposal_id)
            return result
        except Exception as e:
            logger.error(f"Error applying proposal: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="ontology_health_check",
        title="Ontology Health Check",
        description="Check the health status of the Ontology MCP Server",
        read_only=True,
        cacheable=True,
    )
    async def health_check(self) -> Dict[str, Any]:
        """Check server health."""
        return {
            "status": "healthy",
            "server": self.name,
            "version": self.version,
            "tools_available": len(self.get_tool_handlers()),
        }
