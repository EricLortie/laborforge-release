"""
Pydantic schemas for ontology API.

Provides request/response models for knowledge graph operations
including entities, relationships, schema introspection, and statistics.
"""

from datetime import datetime
from typing import Optional, List, Dict, Any

from pydantic import BaseModel, Field, ConfigDict


# =============================================================================
# SCHEMA INTROSPECTION
# =============================================================================

class EntityTypePropertySchema(BaseModel):
    """Property definition within an entity type."""
    name: str
    type: str
    required: bool = False
    description: Optional[str] = None
    format: Optional[str] = None
    values: Optional[List[str]] = None  # For enum types
    default: Optional[Any] = None


class EntityTypeSchema(BaseModel):
    """Entity type definition from ontology schema."""
    name: str
    description: Optional[str] = None
    extends: Optional[str] = None
    properties: List[EntityTypePropertySchema] = Field(default_factory=list)


class RelationshipTypeSchema(BaseModel):
    """Relationship type definition from ontology schema."""
    name: str
    description: Optional[str] = None
    domain: str = "*"  # Source entity type constraint
    range: str = "*"   # Target entity type constraint


class TerminologyMappingSchema(BaseModel):
    """Terminology alias mapping."""
    canonical: str
    aliases: List[str] = Field(default_factory=list)


class BusinessRuleSchema(BaseModel):
    """Business rule definition."""
    name: str
    description: Optional[str] = None
    condition: Dict[str, Any] = Field(default_factory=dict)
    implication: Dict[str, Any] = Field(default_factory=dict)


class OntologySchemaResponse(BaseModel):
    """Complete ontology schema for an ecosystem."""
    ecosystem_id: int
    version: Optional[str] = None
    base_template: Optional[str] = None
    entity_types: List[EntityTypeSchema] = Field(default_factory=list)
    relationship_types: List[RelationshipTypeSchema] = Field(default_factory=list)
    terminology: Dict[str, Any] = Field(default_factory=dict)
    business_rules: List[BusinessRuleSchema] = Field(default_factory=list)
    extraction_config: Dict[str, Any] = Field(default_factory=dict)


# =============================================================================
# ENTITY OPERATIONS
# =============================================================================

class EntityBase(BaseModel):
    """Base fields for entity operations."""
    entity_type: str = Field(..., description="Entity type from ontology schema")
    name: str = Field(..., description="Entity name")
    properties: Dict[str, Any] = Field(default_factory=dict)
    description: Optional[str] = None


class EntityCreate(EntityBase):
    """Request body for creating an entity."""
    source_context: Optional[str] = Field(
        None,
        description="Text context where entity was found"
    )
    confidence: float = Field(
        1.0,
        ge=0.0,
        le=1.0,
        description="Confidence score"
    )


class EntityUpdate(BaseModel):
    """Request body for updating an entity."""
    properties: Optional[Dict[str, Any]] = None
    description: Optional[str] = None
    is_verified: Optional[bool] = None
    verification_notes: Optional[str] = None


class EntityResponse(BaseModel):
    """Entity details in API response."""
    id: int
    ecosystem_id: int
    ontology_version_id: Optional[int] = None
    entity_type: str
    name: str
    canonical_name: str
    description: Optional[str] = None
    properties: Dict[str, Any] = Field(default_factory=dict)
    source_type: str
    source_id: Optional[str] = None
    source_context: Optional[str] = None
    extracted_by_agent_id: Optional[int] = None
    confidence: float
    is_verified: bool
    verification_notes: Optional[str] = None
    valid_from: Optional[datetime] = None
    valid_to: Optional[datetime] = None
    recorded_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    archived_at: Optional[datetime] = None
    is_active: bool = True

    model_config = ConfigDict(from_attributes=True)


class EntitySearchResponse(BaseModel):
    """Response for entity search endpoint."""
    total: int
    skip: int
    limit: int
    results: List[EntityResponse]


class EntityListResponse(BaseModel):
    """Simplified response for entity list."""
    entities: List[EntityResponse]
    count: int


# =============================================================================
# RELATIONSHIP OPERATIONS
# =============================================================================

class RelationshipBase(BaseModel):
    """Base fields for relationship operations."""
    source_entity_id: int = Field(..., description="Source entity ID")
    target_entity_id: int = Field(..., description="Target entity ID")
    relationship_type: str = Field(..., description="Relationship type from schema")
    properties: Dict[str, Any] = Field(default_factory=dict)


class RelationshipCreate(RelationshipBase):
    """Request body for creating a relationship."""
    confidence: float = Field(
        1.0,
        ge=0.0,
        le=1.0,
        description="Confidence score"
    )


class RelationshipResponse(BaseModel):
    """Relationship details in API response."""
    id: int
    ecosystem_id: int
    source_entity_id: int
    target_entity_id: int
    relationship_type: str
    properties: Dict[str, Any] = Field(default_factory=dict)
    source_type: str
    source_id: Optional[str] = None
    extracted_by_agent_id: Optional[int] = None
    confidence: float
    is_verified: bool
    valid_from: Optional[datetime] = None
    valid_to: Optional[datetime] = None
    recorded_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class RelationshipListResponse(BaseModel):
    """Response for relationship list endpoint."""
    relationships: List[RelationshipResponse]
    count: int


# =============================================================================
# GRAPH TRAVERSAL
# =============================================================================

class GraphNodeResponse(BaseModel):
    """Node in graph traversal response."""
    id: int
    entity_type: str
    name: str
    canonical_name: str
    properties: Dict[str, Any] = Field(default_factory=dict)
    is_verified: bool = False
    depth: int = 0  # Hop distance from root


class GraphEdgeResponse(BaseModel):
    """Edge in graph traversal response."""
    id: int
    source_entity_id: int
    target_entity_id: int
    relationship_type: str
    properties: Dict[str, Any] = Field(default_factory=dict)
    confidence: float = 1.0


class GraphTraversalResponse(BaseModel):
    """Response for graph traversal endpoint."""
    root_id: int
    max_hops: int
    nodes: List[GraphNodeResponse]
    edges: List[GraphEdgeResponse]
    node_count: int
    edge_count: int


# =============================================================================
# TERMINOLOGY
# =============================================================================

class TerminologyResolveRequest(BaseModel):
    """Request body for term resolution."""
    term: str = Field(..., description="Term to resolve")


class TerminologyResolveResponse(BaseModel):
    """Response for term resolution."""
    original_term: str
    canonical_term: str
    is_mapped: bool
    all_aliases: List[str] = Field(default_factory=list)


class TerminologyAddRequest(BaseModel):
    """Request body for adding terminology."""
    canonical_term: str = Field(..., description="The canonical/standard term")
    aliases: List[str] = Field(..., description="List of alternative terms")


class TerminologyAddResponse(BaseModel):
    """Response for adding terminology."""
    canonical_term: str
    aliases: List[str]
    message: str


# =============================================================================
# STATISTICS
# =============================================================================

class OntologyStatsResponse(BaseModel):
    """Ontology statistics for an ecosystem."""
    ecosystem_id: int
    ontology_enabled: bool = False
    ontology_version: Optional[str] = None
    base_template: Optional[str] = None
    total_entities: int = 0
    active_entities: int = 0
    archived_entities: int = 0
    verified_entities: int = 0
    total_relationships: int = 0
    active_relationships: int = 0
    entities_by_type: Dict[str, int] = Field(default_factory=dict)
    relationships_by_type: Dict[str, int] = Field(default_factory=dict)
    entity_types_defined: int = 0
    relationship_types_defined: int = 0
    extraction_config: Dict[str, Any] = Field(default_factory=dict)


class PlatformOntologyStatsResponse(BaseModel):
    """Ontology statistics for all ecosystems (admin only)."""
    ecosystems: List[Dict[str, Any]]
    total_ecosystems_with_ontology: int
    total_entities_platform: int
    total_relationships_platform: int


# =============================================================================
# EXTRACTION
# =============================================================================

class ExtractionResultResponse(BaseModel):
    """Result of an extraction operation."""
    success: bool
    source_type: str
    source_id: Optional[str] = None
    entities_created: int = 0
    entities_updated: int = 0
    entities_skipped: int = 0
    relationships_created: int = 0
    log_id: Optional[int] = None
    error: Optional[str] = None


class ExtractionLogResponse(BaseModel):
    """Extraction log entry."""
    id: int
    ecosystem_id: int
    trigger_type: str
    trigger_id: Optional[str] = None
    source_type: str
    source_id: Optional[str] = None
    source_text_length: Optional[int] = None
    agent_id: Optional[int] = None
    entities_found: int = 0
    entities_created: int = 0
    entities_updated: int = 0
    entities_skipped: int = 0
    relationships_found: int = 0
    relationships_created: int = 0
    extraction_duration_ms: Optional[int] = None
    llm_tokens_used: Optional[int] = None
    status: str
    error_message: Optional[str] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class ExtractionHistoryResponse(BaseModel):
    """Response for extraction history endpoint."""
    logs: List[ExtractionLogResponse]
    count: int
