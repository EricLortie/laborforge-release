"""
Ontology API endpoints.

Provides REST access to knowledge graph operations including:
- Schema introspection (entity types, relationship types, terminology)
- Entity management (search, create, update, archive)
- Relationship management (create, query)
- Graph traversal
- Terminology resolution
- Statistics and monitoring
"""

from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import User, Ecosystem
from modules.api.auth import current_active_user, get_current_superuser
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.api.dependencies import get_current_ecosystem_id
from modules.log_handlers_utils import get_logger
from modules.services.ontology_service import OntologyService
from modules.schemas.ontology import (
    OntologySchemaResponse,
    EntityCreate,
    EntityUpdate,
    EntityResponse,
    EntitySearchResponse,
    RelationshipCreate,
    RelationshipResponse,
    RelationshipListResponse,
    GraphTraversalResponse,
    GraphNodeResponse,
    GraphEdgeResponse,
    TerminologyResolveResponse,
    TerminologyAddRequest,
    TerminologyAddResponse,
    OntologyStatsResponse,
    PlatformOntologyStatsResponse,
    ExtractionResultResponse,
    ExtractionHistoryResponse,
    ExtractionLogResponse,
)

router = APIRouter(prefix="/ontology", tags=["ontology"])
logger = get_logger(__name__)


# =============================================================================
# SCHEMA INTROSPECTION
# =============================================================================

@router.get("/schema", response_model=OntologySchemaResponse)
def get_ontology_schema(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get the active ontology schema for this ecosystem.

    Returns entity types, relationship types, terminology mappings,
    business rules, and extraction configuration.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OntologyService(db, ecosystem_id)
    schema = service.get_active_ontology()

    if not schema:
        raise HTTPException(
            status_code=404,
            detail="No active ontology for this ecosystem. Enable ontology in ecosystem settings."
        )

    version = service.get_active_version()

    return OntologySchemaResponse(
        ecosystem_id=ecosystem_id,
        version=version.version if version else None,
        base_template=version.base_template if version else None,
        entity_types=schema.get("entity_types", []),
        relationship_types=schema.get("relationship_types", []),
        terminology=schema.get("terminology", {}),
        business_rules=schema.get("business_rules", []),
        extraction_config=schema.get("extraction_config", {}),
    )


@router.get("/entity-types")
def list_entity_types(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """List all valid entity types for this ecosystem's ontology."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OntologyService(db, ecosystem_id)
    entity_types = service.get_entity_types()

    return {
        "entity_types": entity_types,
        "count": len(entity_types)
    }


@router.get("/relationship-types")
def list_relationship_types(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """List all valid relationship types for this ecosystem's ontology."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OntologyService(db, ecosystem_id)
    relationship_types = service.get_relationship_types()

    return {
        "relationship_types": relationship_types,
        "count": len(relationship_types)
    }


@router.get("/terminology")
def get_terminology(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get terminology mappings for this ecosystem.

    Terminology maps domain-specific terms to canonical forms.
    Example: "customer" -> "client", "gig" -> "project"
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OntologyService(db, ecosystem_id)
    terminology = service.get_terminology()

    return {
        "terminology": terminology,
        "count": len(terminology)
    }


# =============================================================================
# ENTITY OPERATIONS
# =============================================================================

@router.get("/entities", response_model=EntitySearchResponse)
def search_entities(
    q: str = Query("", description="Search query for entity names/descriptions"),
    entity_type: Optional[str] = Query(None, description="Filter by entity type"),
    include_archived: bool = Query(False, description="Include archived entities"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Search for entities in the knowledge graph.

    Search by text query (matches name/description) and/or filter by type.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OntologyService(db, ecosystem_id)

    # Get entities with pagination
    entities = service.search_entities(
        query=q if q else None,
        entity_type=entity_type,
        limit=limit,
        offset=skip,
        include_archived=include_archived
    )

    # Get total count for pagination
    total = service.count_entities(
        query=q if q else None,
        entity_type=entity_type,
        include_archived=include_archived
    )

    return EntitySearchResponse(
        total=total,
        skip=skip,
        limit=limit,
        results=[EntityResponse(**e) for e in entities]
    )


@router.get("/entities/{entity_id}", response_model=EntityResponse)
def get_entity(
    entity_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get a specific entity by ID."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OntologyService(db, ecosystem_id)
    entity = service.get_entity(entity_id)

    if not entity:
        raise HTTPException(status_code=404, detail=f"Entity {entity_id} not found")

    return EntityResponse(**entity)


@router.post("/entities", response_model=EntityResponse, status_code=201)
def create_entity(
    body: EntityCreate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Create a new entity in the knowledge graph.

    If an entity with the same type and name already exists,
    its properties will be merged with the new properties.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OntologyService(db, ecosystem_id)

    try:
        result = service.add_entity(
            entity_type=body.entity_type,
            name=body.name,
            properties=body.properties,
            description=body.description,
            source_type="api",
            source_id=f"user_{user.id}",
            source_context=body.source_context,
            confidence=body.confidence
        )
        return EntityResponse(**result)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.patch("/entities/{entity_id}", response_model=EntityResponse)
def update_entity(
    entity_id: int,
    body: EntityUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Update an existing entity's properties or description."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OntologyService(db, ecosystem_id)

    # Build update kwargs from non-None values
    update_kwargs = {}
    if body.properties is not None:
        update_kwargs["properties"] = body.properties
    if body.description is not None:
        update_kwargs["description"] = body.description
    if body.is_verified is not None:
        update_kwargs["is_verified"] = body.is_verified
    if body.verification_notes is not None:
        update_kwargs["verification_notes"] = body.verification_notes

    if not update_kwargs:
        raise HTTPException(status_code=400, detail="No fields to update")

    result = service.update_entity(entity_id, **update_kwargs)

    if not result:
        raise HTTPException(status_code=404, detail=f"Entity {entity_id} not found")

    return EntityResponse(**result)


@router.post("/entities/{entity_id}/archive", response_model=EntityResponse)
def archive_entity(
    entity_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Archive an entity (soft delete)."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OntologyService(db, ecosystem_id)

    # Get entity first to return it
    entity = service.get_entity(entity_id)
    if not entity:
        raise HTTPException(status_code=404, detail=f"Entity {entity_id} not found")

    success = service.archive_entity(entity_id)
    if not success:
        raise HTTPException(status_code=404, detail=f"Entity {entity_id} not found")

    # Get updated entity
    entity = service.get_entity(entity_id)
    return EntityResponse(**entity)


@router.post("/entities/{entity_id}/verify", response_model=EntityResponse)
def verify_entity(
    entity_id: int,
    is_verified: bool = Query(True),
    verification_notes: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Mark an entity as verified or unverified."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OntologyService(db, ecosystem_id)

    result = service.update_entity(
        entity_id,
        is_verified=is_verified,
        verification_notes=verification_notes
    )

    if not result:
        raise HTTPException(status_code=404, detail=f"Entity {entity_id} not found")

    return EntityResponse(**result)


# =============================================================================
# RELATIONSHIP OPERATIONS
# =============================================================================

@router.post("/relationships", response_model=RelationshipResponse, status_code=201)
def create_relationship(
    body: RelationshipCreate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Create a relationship between two entities."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OntologyService(db, ecosystem_id)

    try:
        result = service.add_relationship(
            source_entity_id=body.source_entity_id,
            target_entity_id=body.target_entity_id,
            relationship_type=body.relationship_type,
            properties=body.properties,
            source_type="api",
            source_id=f"user_{user.id}",
            confidence=body.confidence
        )
        return RelationshipResponse(**result)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/entities/{entity_id}/relationships", response_model=RelationshipListResponse)
def get_entity_relationships(
    entity_id: int,
    direction: str = Query("both", pattern="^(outgoing|incoming|both)$"),
    relationship_types: Optional[str] = Query(None, description="Comma-separated types"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get relationships for an entity."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OntologyService(db, ecosystem_id)

    # Parse relationship types
    rel_types = None
    if relationship_types:
        rel_types = [t.strip() for t in relationship_types.split(",") if t.strip()]

    relationships = service.get_entity_relationships(
        entity_id=entity_id,
        direction=direction,
        relationship_types=rel_types
    )

    return RelationshipListResponse(
        relationships=[RelationshipResponse(**r) for r in relationships],
        count=len(relationships)
    )


@router.delete("/relationships/{relationship_id}")
def remove_relationship(
    relationship_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Remove a relationship (soft delete by setting valid_to)."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    from datetime import datetime
    from modules.models import OntologyRelationship

    relationship = db.query(OntologyRelationship).filter(
        OntologyRelationship.id == relationship_id,
        OntologyRelationship.ecosystem_id == ecosystem_id,
        OntologyRelationship.valid_to.is_(None)
    ).first()

    if not relationship:
        raise HTTPException(status_code=404, detail=f"Active relationship {relationship_id} not found")

    relationship.valid_to = datetime.now(timezone.utc)
    db.commit()

    return {"message": f"Relationship {relationship_id} removed", "relationship_id": relationship_id}


# =============================================================================
# GRAPH TRAVERSAL
# =============================================================================

@router.get("/graph/{entity_id}", response_model=GraphTraversalResponse)
def traverse_graph(
    entity_id: int,
    max_hops: int = Query(2, ge=1, le=5),
    relationship_types: Optional[str] = Query(None, description="Comma-separated types"),
    direction: str = Query("both", pattern="^(outgoing|incoming|both)$"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Traverse the knowledge graph from an entity.

    Performs BFS traversal and returns connected subgraph within max_hops.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OntologyService(db, ecosystem_id)

    # Verify entity exists
    entity = service.get_entity(entity_id)
    if not entity:
        raise HTTPException(status_code=404, detail=f"Entity {entity_id} not found")

    # Parse relationship types
    rel_types = None
    if relationship_types:
        rel_types = [t.strip() for t in relationship_types.split(",") if t.strip()]

    result = service.traverse_graph(
        entity_id=entity_id,
        max_hops=max_hops,
        relationship_types=rel_types,
        direction=direction
    )

    return GraphTraversalResponse(
        root_id=entity_id,
        max_hops=max_hops,
        nodes=[GraphNodeResponse(**n) for n in result.get("nodes", [])],
        edges=[GraphEdgeResponse(**e) for e in result.get("edges", [])],
        node_count=len(result.get("nodes", [])),
        edge_count=len(result.get("edges", []))
    )


# =============================================================================
# TERMINOLOGY
# =============================================================================

@router.get("/terminology/resolve", response_model=TerminologyResolveResponse)
def resolve_terminology(
    term: str = Query(..., description="Term to resolve"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Resolve a term to its canonical form using ecosystem terminology."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OntologyService(db, ecosystem_id)
    result = service.resolve_terminology(term)

    return TerminologyResolveResponse(
        original_term=result.get("original", term),
        canonical_term=result.get("canonical", term),
        is_mapped=result.get("was_resolved", False),
        all_aliases=result.get("aliases", [])
    )


@router.post("/terminology", response_model=TerminologyAddResponse)
def add_terminology(
    body: TerminologyAddRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Add or update terminology mappings.

    Maps aliases to a canonical term. For example:
    - canonical_term: "client"
    - aliases: ["customer", "buyer", "account"]
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    from modules.models import OntologyVersion

    # Get active version
    version = db.query(OntologyVersion).filter(
        OntologyVersion.ecosystem_id == ecosystem_id,
        OntologyVersion.is_active == True
    ).first()

    if not version:
        raise HTTPException(
            status_code=404,
            detail="No active ontology version for this ecosystem"
        )

    # Get current terminology
    terminology = version.terminology or {}

    # Add/update the canonical term entry
    if body.canonical_term not in terminology:
        terminology[body.canonical_term] = {"aliases": []}

    # Merge aliases (avoid duplicates)
    existing_aliases = set(terminology[body.canonical_term].get("aliases", []))
    for alias in body.aliases:
        normalized = alias.strip().lower()
        if normalized and normalized != body.canonical_term.lower():
            existing_aliases.add(normalized)

    terminology[body.canonical_term]["aliases"] = sorted(list(existing_aliases))

    # Update the version
    version.terminology = terminology
    db.commit()

    # Invalidate cache
    service = OntologyService(db, ecosystem_id)
    service.invalidate_all_cache()

    return TerminologyAddResponse(
        canonical_term=body.canonical_term,
        aliases=terminology[body.canonical_term]["aliases"],
        message=f"Added {len(body.aliases)} aliases for '{body.canonical_term}'"
    )


# =============================================================================
# STATISTICS
# =============================================================================

@router.get("/stats", response_model=OntologyStatsResponse)
def get_stats(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get ontology statistics for this ecosystem."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = OntologyService(db, ecosystem_id)
    stats = service.get_stats()

    return OntologyStatsResponse(
        ecosystem_id=ecosystem_id,
        **stats
    )


# =============================================================================
# EXTRACTION (Manual Triggers)
# =============================================================================

@router.post("/extract/conversation/{conversation_id}", response_model=ExtractionResultResponse)
def extract_from_conversation(
    conversation_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Extract entities and relationships from a conversation.

    Uses LLM to analyze conversation messages and extract entities
    according to the ecosystem's ontology schema.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    from modules.services.ontology_extraction_service import OntologyExtractionService

    service = OntologyExtractionService(db, ecosystem_id)

    try:
        result = service.extract_from_conversation(
            conversation_id=conversation_id,
            trigger_type="api"
        )
        return ExtractionResultResponse(**result)
    except Exception as e:
        logger.error(f"Extraction failed for conversation {conversation_id}: {e}")
        return ExtractionResultResponse(
            success=False,
            source_type="conversation",
            source_id=str(conversation_id),
            error=str(e)
        )


@router.post("/extract/document/{document_id}", response_model=ExtractionResultResponse)
def extract_from_document(
    document_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Extract entities and relationships from a document.

    Uses LLM to analyze document content and extract entities
    according to the ecosystem's ontology schema.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    from modules.services.ontology_extraction_service import OntologyExtractionService

    service = OntologyExtractionService(db, ecosystem_id)

    try:
        result = service.extract_from_document(
            document_id=document_id,
            trigger_type="api"
        )
        return ExtractionResultResponse(**result)
    except Exception as e:
        logger.error(f"Extraction failed for document {document_id}: {e}")
        return ExtractionResultResponse(
            success=False,
            source_type="document",
            source_id=str(document_id),
            error=str(e)
        )


@router.get("/extraction-history", response_model=ExtractionHistoryResponse)
def get_extraction_history(
    source_type: Optional[str] = Query(None, pattern="^(conversation|document)$"),
    status: Optional[str] = Query(None, pattern="^(pending|running|completed|failed)$"),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get extraction history for this ecosystem."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    from modules.services.ontology_extraction_service import OntologyExtractionService

    service = OntologyExtractionService(db, ecosystem_id)
    logs = service.get_extraction_history(
        source_type=source_type,
        status=status,
        limit=limit
    )

    return ExtractionHistoryResponse(
        logs=[ExtractionLogResponse(**log) for log in logs],
        count=len(logs)
    )


# =============================================================================
# ADMIN ENDPOINTS (Superuser Only)
# =============================================================================

@router.get("/admin/all-stats", response_model=PlatformOntologyStatsResponse)
def get_platform_ontology_stats(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_superuser),
):
    """Get ontology statistics for all ecosystems (superuser only)."""
    ecosystems = db.query(Ecosystem).all()
    results = []

    total_entities = 0
    total_relationships = 0
    ecosystems_with_ontology = 0

    for eco in ecosystems:
        service = OntologyService(db, eco.id)
        stats = service.get_stats()

        if stats.get("ontology_enabled"):
            ecosystems_with_ontology += 1
            total_entities += stats.get("total_entities", 0)
            total_relationships += stats.get("total_relationships", 0)

        results.append({
            "ecosystem_id": eco.id,
            "ecosystem_slug": eco.slug,
            "ecosystem_name": eco.name,
            **stats
        })

    return PlatformOntologyStatsResponse(
        ecosystems=results,
        total_ecosystems_with_ontology=ecosystems_with_ontology,
        total_entities_platform=total_entities,
        total_relationships_platform=total_relationships
    )


@router.post("/admin/invalidate-cache/{target_ecosystem_id}")
def invalidate_ontology_cache(
    target_ecosystem_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_superuser),
):
    """Invalidate ontology cache for an ecosystem (superuser only)."""
    # Verify ecosystem exists
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == target_ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail=f"Ecosystem {target_ecosystem_id} not found")

    service = OntologyService(db, target_ecosystem_id)
    service.invalidate_all_cache()

    return {
        "message": f"Cache invalidated for ecosystem {target_ecosystem_id}",
        "ecosystem_slug": ecosystem.slug
    }
