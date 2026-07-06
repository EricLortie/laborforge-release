# modules/models/ontology.py
"""
Ontology System Models

This module contains models for the LaborForge knowledge graph and ontology system:
- OntologyVersion: Versioned ontology schema per ecosystem
- OntologyEntity: Knowledge graph nodes conforming to ecosystem ontology
- OntologyRelationship: Knowledge graph edges between entities
- OntologyExtractionLog: Audit log for ontology extraction operations
- GlossaryTerm: Platform and ecosystem vocabulary definitions
- OntologySchemaProposal: Agent-proposed schema changes for ontology evolution
"""

from pgvector.sqlalchemy import Vector

from modules.models.base import (
    Base,
    Column,
    Integer,
    String,
    Float,
    Boolean,
    Text,
    ForeignKey,
    TIMESTAMP,
    func,
    Index,
    JSONB,
    relationship,
)


class OntologyVersion(Base):
    """
    Versioned ontology schema per ecosystem.
    Only one version can be active per ecosystem at a time.
    Stores entity types, relationship types, terminology mappings, and business rules.
    """
    __tablename__ = "ontology_versions"
    __table_args__ = (
        # Only one active version per ecosystem (partial unique index)
        Index(
            'ix_ontology_version_active_unique',
            'ecosystem_id',
            unique=True,
            postgresql_where="is_active = true"
        ),
        Index('ix_ontology_version_ecosystem_active', 'ecosystem_id', 'is_active'),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    version = Column(String(50), nullable=False)  # Semantic version "1.2.0"
    base_template = Column(String(100), nullable=True)  # "business", "creative", "community", null=custom

    # The ontology definition as JSON
    # Schema structure:
    # {
    #   "entity_types": [{"name": "...", "properties": [...], "extends": "..."}],
    #   "relationship_types": [{"name": "...", "domain": "...", "range": "..."}],
    #   "terminology": {"alias": "canonical"},
    #   "business_rules": [{"name": "...", "condition": "...", "implication": "..."}],
    #   "extraction_config": {"min_confidence": 0.7, ...}
    # }
    schema_json = Column(JSONB, nullable=False)

    # Lifecycle
    is_active = Column(Boolean, default=False, index=True)
    is_draft = Column(Boolean, default=True)

    # Audit
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    activated_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="ontology_versions")
    entities = relationship("OntologyEntity", back_populates="ontology_version", cascade="all, delete-orphan")
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    created_by_agent = relationship("Agent", foreign_keys=[created_by_agent_id])

    def __repr__(self):
        return f"<OntologyVersion(ecosystem_id={self.ecosystem_id}, version='{self.version}', active={self.is_active})>"


class OntologyEntity(Base):
    """
    Knowledge graph node conforming to ecosystem ontology.
    Represents extracted entities like People, Organizations, Projects, etc.
    Uses bi-temporal model: valid_from/valid_to for fact validity, recorded_at for when we learned it.
    """
    __tablename__ = "ontology_entities"
    __table_args__ = (
        # Fast entity lookup by type and name
        Index('ix_ontology_entity_lookup', 'ecosystem_id', 'entity_type', 'canonical_name'),
        # Active entities only (for common queries)
        Index('ix_ontology_entity_active', 'ecosystem_id', 'entity_type',
              postgresql_where="archived_at IS NULL AND valid_to IS NULL"),
        # Full-text search on name
        Index('ix_ontology_entity_name', 'ecosystem_id', 'name'),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    ontology_version_id = Column(Integer, ForeignKey("ontology_versions.id", ondelete="SET NULL"), nullable=True)

    # Entity identity
    entity_type = Column(String(100), nullable=False, index=True)  # "Client", "Project", "Person", etc.
    name = Column(String(500), nullable=False)
    canonical_name = Column(String(500), nullable=False, index=True)  # Lowercased, normalized for dedup
    description = Column(Text, nullable=True)

    # Flexible properties matching ontology schema
    # Example: {"industry": "technology", "contract_value": 50000, "status": "active"}
    properties = Column(JSONB, default=dict)

    # DEPRECATED — kept for backwards compat. The column was typed as
    # ``Text`` to hold a JSON-serialised vector, never indexed, never
    # populated in production. New code writes to ``embedding_1536`` /
    # ``embedding_1024`` below. Will be dropped in a follow-up migration
    # once all callers have moved off it.
    embedding = Column(Text, nullable=True)  # legacy JSON-encoded vector

    # Vector embeddings for semantic ontology lookup — per-dim columns
    # to support tenants using different embedding models. Same shape as
    # agent_memories and mcp_discovered_tools.
    # See docs/architecture/EMBEDDING_ARCHITECTURE_LAUNCH.md.
    embedding_1536 = Column(Vector(1536), nullable=True)
    embedding_1024 = Column(Vector(1024), nullable=True)
    embedding_dim = Column(Integer, nullable=True)
    embedding_model = Column(String(120), nullable=True)  # "provider:model" canonical form

    # Provenance tracking
    source_type = Column(String(50), nullable=False)  # "conversation", "document", "manual", "agent", "import"
    source_id = Column(String(200), nullable=True)  # Reference to source (conversation_id, document_id, etc.)
    source_context = Column(Text, nullable=True)  # The text that entity was extracted from
    extracted_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Confidence and validation
    confidence = Column(Float, default=1.0)  # 0.0-1.0, LLM extraction confidence
    is_verified = Column(Boolean, default=False)  # Human/admin verified
    verification_notes = Column(Text, nullable=True)

    # Bi-temporal model
    valid_from = Column(TIMESTAMP(timezone=True), server_default=func.now())  # When this fact became true
    valid_to = Column(TIMESTAMP(timezone=True), nullable=True)  # When this fact stopped being true (NULL = still valid)
    recorded_at = Column(TIMESTAMP(timezone=True), server_default=func.now())  # When we learned this

    # Lifecycle
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    archived_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="ontology_entities")
    ontology_version = relationship("OntologyVersion", back_populates="entities")
    extracted_by_agent = relationship("Agent", foreign_keys=[extracted_by_agent_id])

    outgoing_relationships = relationship(
        "OntologyRelationship",
        foreign_keys="OntologyRelationship.source_entity_id",
        back_populates="source_entity",
        cascade="all, delete-orphan"
    )
    incoming_relationships = relationship(
        "OntologyRelationship",
        foreign_keys="OntologyRelationship.target_entity_id",
        back_populates="target_entity",
        cascade="all, delete-orphan"
    )

    @property
    def is_active(self) -> bool:
        """Check if entity is currently active (not archived and temporally valid)."""
        return self.archived_at is None and self.valid_to is None

    def __repr__(self):
        return f"<OntologyEntity(id={self.id}, type='{self.entity_type}', name='{self.name}')>"


class OntologyRelationship(Base):
    """
    Knowledge graph edge between entities.
    Represents typed relationships like "manages", "contracted_with", "works_for", etc.
    Supports temporal validity for tracking relationship changes over time.
    """
    __tablename__ = "ontology_relationships"
    __table_args__ = (
        # Fast relationship traversal
        Index('ix_ontology_rel_source', 'source_entity_id', 'relationship_type'),
        Index('ix_ontology_rel_target', 'target_entity_id', 'relationship_type'),
        Index('ix_ontology_rel_ecosystem_type', 'ecosystem_id', 'relationship_type'),
        # Prevent exact duplicates (only one active relationship of same type between entities)
        Index(
            'ix_ontology_rel_unique_active',
            'ecosystem_id', 'source_entity_id', 'target_entity_id', 'relationship_type',
            unique=True,
            postgresql_where="valid_to IS NULL"
        ),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Relationship endpoints
    source_entity_id = Column(Integer, ForeignKey("ontology_entities.id", ondelete="CASCADE"), nullable=False, index=True)
    target_entity_id = Column(Integer, ForeignKey("ontology_entities.id", ondelete="CASCADE"), nullable=False, index=True)

    # Relationship type from ontology schema
    relationship_type = Column(String(100), nullable=False, index=True)  # "manages", "contracted_with", etc.

    # Optional properties on the relationship
    # Example: {"start_date": "2024-01-01", "role": "lead", "percentage": 50}
    properties = Column(JSONB, default=dict)

    # Provenance
    source_type = Column(String(50), nullable=False)  # "conversation", "document", "manual", "agent", "import"
    source_id = Column(String(200), nullable=True)
    extracted_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Confidence
    confidence = Column(Float, default=1.0)
    is_verified = Column(Boolean, default=False)

    # Temporal validity
    valid_from = Column(TIMESTAMP(timezone=True), server_default=func.now())
    valid_to = Column(TIMESTAMP(timezone=True), nullable=True)
    recorded_at = Column(TIMESTAMP(timezone=True), server_default=func.now())

    # Lifecycle
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    source_entity = relationship("OntologyEntity", foreign_keys=[source_entity_id], back_populates="outgoing_relationships")
    target_entity = relationship("OntologyEntity", foreign_keys=[target_entity_id], back_populates="incoming_relationships")
    extracted_by_agent = relationship("Agent", foreign_keys=[extracted_by_agent_id])

    @property
    def is_active(self) -> bool:
        """Check if relationship is currently active (temporally valid)."""
        return self.valid_to is None

    def __repr__(self):
        return f"<OntologyRelationship(id={self.id}, type='{self.relationship_type}', {self.source_entity_id}->{self.target_entity_id})>"


class OntologyExtractionLog(Base):
    """
    Audit log for ontology extraction operations.
    Tracks what was extracted, from where, by whom, and performance metrics.
    Used for debugging, analytics, and job monitoring.
    """
    __tablename__ = "ontology_extraction_logs"
    __table_args__ = (
        Index('ix_ontology_extraction_ecosystem_time', 'ecosystem_id', 'started_at'),
        Index('ix_ontology_extraction_status', 'ecosystem_id', 'status'),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # What triggered extraction
    trigger_type = Column(String(50), nullable=False)  # "scheduled_job", "conversation", "manual", "document_upload"
    trigger_id = Column(String(200), nullable=True)  # job_id, conversation_id, etc.

    # Source analyzed
    source_type = Column(String(50), nullable=False)  # "conversation", "document", "text"
    source_id = Column(String(200), nullable=True)
    source_text_length = Column(Integer, nullable=True)

    # Agent that performed extraction
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)

    # Results
    entities_found = Column(Integer, default=0)
    entities_created = Column(Integer, default=0)
    entities_updated = Column(Integer, default=0)
    entities_skipped = Column(Integer, default=0)  # Duplicates or below confidence threshold
    entities_with_context = Column(Integer, default=0)  # Entities with source_context populated (chunk coverage)
    relationships_found = Column(Integer, default=0)
    relationships_created = Column(Integer, default=0)
    relationships_inferred = Column(Integer, default=0)  # Relationships inferred via transitive/inverse rules

    # Performance metrics
    extraction_duration_ms = Column(Integer, nullable=True)
    llm_tokens_used = Column(Integer, nullable=True)
    llm_model_used = Column(String(100), nullable=True)

    # Status
    status = Column(String(50), default="pending")  # "pending", "running", "completed", "failed"
    error_message = Column(Text, nullable=True)

    # Timestamps
    started_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    agent = relationship("Agent", foreign_keys=[agent_id])

    def __repr__(self):
        return f"<OntologyExtractionLog(id={self.id}, status='{self.status}', entities_created={self.entities_created})>"


class GlossaryTerm(Base):
    """
    Platform and ecosystem vocabulary definitions.

    Provides technical manual / glossary style term definitions for agents.
    Supports cascading resolution: ecosystem terms override platform terms.

    Multi-tenant design:
    - ecosystem_id=NULL: Platform-wide term available to all ecosystems
    - ecosystem_id=N: Ecosystem-specific term (overrides platform if same term)

    Hierarchy support:
    - broader_term_id: Parent term (e.g., "client" is broader than "enterprise_client")
    - Enables SKOS-style broader/narrower relationships

    Usage:
    - Agents can look up unfamiliar terms mid-conversation
    - Consistent definitions across all agents in an ecosystem
    - Ontologist can extract and define new terms from content
    - New ecosystems inherit platform vocabulary automatically
    """
    __tablename__ = "glossary_terms"
    __table_args__ = (
        # Fast lookup by term (case-insensitive via canonical)
        Index('ix_glossary_term_lookup', 'ecosystem_id', 'canonical_term'),
        # Unique term per ecosystem (NULL ecosystem = platform-wide)
        Index(
            'ix_glossary_term_unique',
            'ecosystem_id', 'canonical_term',
            unique=True,
            postgresql_where="archived_at IS NULL"
        ),
        # Platform-wide terms (ecosystem_id IS NULL)
        Index(
            'ix_glossary_platform_terms',
            'canonical_term',
            postgresql_where="ecosystem_id IS NULL AND archived_at IS NULL"
        ),
        # Full-text search on definition
        Index('ix_glossary_term_domain', 'domain'),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, index=True)

    # Multi-tenant: NULL = platform-wide, integer = ecosystem-specific
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)

    # Term identity
    term = Column(String(200), nullable=False)  # Display form: "Client", "MCP Server"
    canonical_term = Column(String(200), nullable=False, index=True)  # Lowercase for lookup: "client", "mcp server"

    # Core definition
    definition = Column(Text, nullable=False)  # Clear, concise definition
    short_definition = Column(String(500), nullable=True)  # One-liner for quick lookups

    # Synonyms / aliases (stored as JSON array)
    # ["customer", "buyer", "account"]
    aliases = Column(JSONB, default=list)

    # Categorization
    domain = Column(String(100), nullable=True, index=True)  # "business", "technical", "platform", "legal"
    tags = Column(JSONB, default=list)  # Additional categorization tags

    # Usage context
    example = Column(Text, nullable=True)  # Example sentence showing usage
    notes = Column(Text, nullable=True)  # Additional notes, caveats, context

    # Hierarchy (SKOS-style broader/narrower)
    broader_term_id = Column(Integer, ForeignKey("glossary_terms.id", ondelete="SET NULL"), nullable=True)

    # Related concepts (link to OntologyEntity if deeper relationships needed)
    related_entity_id = Column(Integer, ForeignKey("ontology_entities.id", ondelete="SET NULL"), nullable=True)

    # Status lifecycle
    status = Column(String(50), default="approved", index=True)  # "draft", "approved", "deprecated"
    deprecated_reason = Column(Text, nullable=True)  # Why deprecated, what to use instead
    superseded_by_id = Column(Integer, ForeignKey("glossary_terms.id", ondelete="SET NULL"), nullable=True)

    # Provenance
    source_type = Column(String(50), default="manual")  # "manual", "extracted", "imported", "system"
    source_id = Column(String(200), nullable=True)  # Reference to source
    added_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    added_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    archived_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    broader_term = relationship("GlossaryTerm", foreign_keys=[broader_term_id], remote_side="GlossaryTerm.id")
    superseded_by = relationship("GlossaryTerm", foreign_keys=[superseded_by_id], remote_side="GlossaryTerm.id")
    related_entity = relationship("OntologyEntity", foreign_keys=[related_entity_id])
    added_by_agent = relationship("Agent", foreign_keys=[added_by_agent_id])
    added_by_user = relationship("User", foreign_keys=[added_by_user_id])

    @property
    def is_platform_term(self) -> bool:
        """Check if this is a platform-wide term (available to all ecosystems)."""
        return self.ecosystem_id is None

    @property
    def is_active(self) -> bool:
        """Check if term is currently active (not archived or deprecated)."""
        return self.archived_at is None and self.status != "deprecated"

    def __repr__(self):
        scope = "platform" if self.ecosystem_id is None else f"eco:{self.ecosystem_id}"
        return f"<GlossaryTerm(id={self.id}, term='{self.term}', scope={scope})>"


class OntologySchemaProposal(Base):
    """
    Agent-proposed schema changes for ontology evolution.

    Enables agents (primarily Ontologist) to propose schema changes that
    require approval before being applied. Follows the request-approval
    pattern used by MCP server installation requests.

    Proposal types:
    - entity_type: Propose a new entity type with properties
    - relationship_type: Propose a new relationship type
    - terminology: Propose terminology mappings
    - inference_rule: Propose new inference rules
    - bundle: Multiple related proposals grouped together

    Workflow:
    1. Agent proposes change with evidence and confidence score
    2. Task created for approver (Admin or designated role)
    3. Approver reviews with natural language reasoning
    4. If approved, change applied to ontology schema
    5. Schema versioned automatically on change
    """
    __tablename__ = "ontology_schema_proposals"
    __table_args__ = (
        Index('ix_schema_proposal_ecosystem', 'ecosystem_id', 'status'),
        Index('ix_schema_proposal_proposer', 'proposed_by_agent_id'),
        Index('ix_schema_proposal_pending', 'ecosystem_id',
              postgresql_where="status = 'pending'"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, index=True)

    # Scope - NULL ecosystem_id means platform-wide proposal
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)

    # Proposal identity
    proposal_type = Column(String(50), nullable=False, index=True)
    # Types: "entity_type", "relationship_type", "terminology", "inference_rule", "bundle"

    title = Column(String(300), nullable=False)  # Human-readable title
    description = Column(Text, nullable=True)  # Detailed explanation

    # The proposed change as JSON
    # Structure varies by proposal_type:
    # entity_type: {"name": "...", "description": "...", "properties": [...], "extends": "..."}
    # relationship_type: {"name": "...", "domain": "...", "range": "...", "description": "..."}
    # terminology: {"mappings": {"alias": "canonical", ...}, "preserve_source_term": true}
    # inference_rule: {"type": "transitive|inverse", "rule": {...}}
    # bundle: {"proposals": [<nested proposal objects>]}
    proposal_content = Column(JSONB, nullable=False)

    # Confidence and evidence
    confidence = Column(Float, nullable=False)  # 0.0-1.0, proposer's confidence
    evidence = Column(JSONB, default=list)  # List of evidence strings/references
    similar_existing = Column(JSONB, default=list)  # Similar existing types for dedup check

    # Status lifecycle
    status = Column(String(50), default="pending", index=True)
    # Statuses: "pending", "approved", "rejected", "withdrawn", "applied", "superseded"

    # Approval tracking
    task_id = Column(Integer, ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True)
    reviewed_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    reviewed_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    review_reasoning = Column(Text, nullable=True)  # Natural language decision reasoning
    reviewed_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Application tracking
    applied_at = Column(TIMESTAMP(timezone=True), nullable=True)
    applied_to_version_id = Column(Integer, ForeignKey("ontology_versions.id", ondelete="SET NULL"), nullable=True)
    rollback_version_id = Column(Integer, ForeignKey("ontology_versions.id", ondelete="SET NULL"), nullable=True)

    # Priority for review queue
    priority = Column(String(20), default="medium")  # "low", "medium", "high", "critical"

    # Provenance
    proposed_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)
    proposed_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id], back_populates="schema_proposals")
    task = relationship("Task", foreign_keys=[task_id])
    proposed_by_agent = relationship("Agent", foreign_keys=[proposed_by_agent_id])
    proposed_by_user = relationship("User", foreign_keys=[proposed_by_user_id])
    reviewed_by_agent = relationship("Agent", foreign_keys=[reviewed_by_agent_id])
    reviewed_by_user = relationship("User", foreign_keys=[reviewed_by_user_id])
    applied_to_version = relationship("OntologyVersion", foreign_keys=[applied_to_version_id])
    rollback_version = relationship("OntologyVersion", foreign_keys=[rollback_version_id])

    @property
    def is_platform_proposal(self) -> bool:
        """Check if this is a platform-wide proposal."""
        return self.ecosystem_id is None

    @property
    def is_pending(self) -> bool:
        """Check if proposal is still awaiting review."""
        return self.status == "pending"

    @property
    def is_approved(self) -> bool:
        """Check if proposal was approved (may or may not be applied yet)."""
        return self.status in ("approved", "applied")

    def __repr__(self):
        scope = "platform" if self.ecosystem_id is None else f"eco:{self.ecosystem_id}"
        return f"<OntologySchemaProposal(id={self.id}, type='{self.proposal_type}', status='{self.status}', scope={scope})>"


# Export all models
__all__ = [
    "OntologyVersion",
    "OntologyEntity",
    "OntologyRelationship",
    "OntologyExtractionLog",
    "GlossaryTerm",
    "OntologySchemaProposal",
]
