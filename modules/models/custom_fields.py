# modules/models/custom_fields.py
"""
Custom Fields Models

Dynamic, tenant-configurable fields for extending entities with custom metadata.
Supports:
- Schema-validated field definitions per entity type
- Cascading inheritance (ecosystem → admin → platform)
- Visibility and access control
- LLM extraction hints
- Ontology integration
- Agent self-fields
"""

from typing import Optional, List, Any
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
    UniqueConstraint,
)


class CustomFieldDefinition(Base):
    """
    Defines a custom field schema for an entity type.

    Configured via ecosystem.yaml custom_fields section.
    Supports inheritance via cascading config pattern:
    - ecosystem_id = NULL: Platform-wide field
    - ecosystem_id = 1 (admin): Admin ecosystem field (inherited by all)
    - ecosystem_id = N: Ecosystem-specific field

    Example YAML:
        custom_fields:
          conversation:
            - name: deal_stage
              type: select
              options: [discovery, qualification, proposal]
              extraction_hint: "Infer deal stage from conversation"
              auto_extract: true
              visibility: ecosystem
              writable_by: [admin, agent]
    """
    __tablename__ = "custom_field_definitions"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", "entity_type", "field_name", name="uq_custom_field_definition"),
        Index("ix_custom_field_def_entity", "entity_type", "ecosystem_id"),
        Index("ix_custom_field_def_active", "entity_type", "is_active"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, index=True)

    # Scope
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    # NULL = platform-wide field, ecosystem_id = ecosystem-specific

    entity_type = Column(String(50), nullable=False, index=True)
    # conversation, social_post, content, agent, user_profile, agent_memory,
    # task, campaign, workflow_execution, etc.

    # Field Definition
    field_name = Column(String(100), nullable=False)  # Slug: snake_case
    display_name = Column(String(200), nullable=False)  # Human label
    description = Column(Text)

    # Content-type membership (see CustomFieldSet). NULL = base field: always
    # applies to the entity_type. Non-NULL = the field only applies when the
    # record's discriminator matches the named set (a WordPress CPT/ACF-group
    # style content type). References CustomFieldSet.set_key within the same
    # (ecosystem_id, entity_type) scope; a plain string, not an FK, so field and
    # set definitions can seed in any order.
    field_set_key = Column(String(100), index=True)

    # Type & Validation
    field_type = Column(String(30), nullable=False)
    # text, textarea, number, boolean, date, datetime, select, multi_select,
    # reference, ontology_reference, json, array, number_range, file, currency

    value_schema = Column(JSONB, default=dict)
    # JSON Schema for validation:
    # {
    #   "type": "string",
    #   "enum": ["a", "b", "c"],
    #   "minLength": 1,
    #   "maxLength": 100,
    #   "pattern": "^[A-Z]+"
    # }

    default_value = Column(JSONB)
    is_required = Column(Boolean, default=False)

    # Reference fields
    reference_type = Column(String(50))  # For type=reference: team, agent, user, content_series
    ontology_type = Column(String(100))  # For type=ontology_reference: Person, Organization, etc.

    # Access Control
    visibility = Column(String(20), default="ecosystem", nullable=False)
    # public, authenticated, ecosystem, team, admin, private, system

    value_visibility = Column(String(20))  # Override for value access (defaults to visibility)

    writable_by = Column(JSONB, default=lambda: ["admin"])
    # ["owner", "admin", "agent", "self", "system", "role:sales"]

    # Audit & Immutability
    audit_changes = Column(Boolean, default=False)  # Log all value changes
    immutable_after_hours = Column(Integer)  # Can't change after N hours (NULL = always mutable)

    # LLM Extraction
    extraction_hint = Column(Text)  # Prompt hint for LLM extraction from conversations
    auto_extract = Column(Boolean, default=False)  # Extract automatically during conversation

    # Ontology Integration
    auto_link_ontology = Column(Boolean, default=False)  # Auto-link when ontology extracts matching entity

    # Agent Self-Fields
    track_in_memory = Column(Boolean, default=False)  # Log changes to agent memory
    memory_importance = Column(Float, default=0.5)  # Memory importance score for changes

    # Indexing
    is_searchable = Column(Boolean, default=False)  # Include in vector search
    is_filterable = Column(Boolean, default=True)   # Include in query filters

    # UI Configuration
    ui_config = Column(JSONB, default=dict)
    # {
    #   "input_type": "text" | "textarea" | "select" | "date" | "number",
    #   "placeholder": "Enter value...",
    #   "help_text": "Additional context",
    #   "width": "full" | "half" | "third",
    #   "section": "basic" | "advanced",
    #   "display_in_list": true,
    #   "display_in_detail": true,
    #   "readonly": false,
    #   "conditional": { "field": "other_field", "value": "x" },
    #   "options": [{"value": "a", "label": "Option A", "color": "#fff"}]
    # }

    # Ordering & Status
    sort_order = Column(Integer, default=0)
    is_active = Column(Boolean, default=True, index=True)

    # Federation
    federation_sync = Column(Boolean, default=False)  # Sync definition to federated peers
    federation_value_sync = Column(String(20))  # none, with_consent, always

    # Versioning for schema evolution
    version = Column(Integer, default=1)
    migration_config = Column(JSONB)  # Transform rules from previous versions

    # Audit
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now())
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))

    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="custom_field_definitions")
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    values = relationship("CustomFieldValue", back_populates="definition", cascade="all, delete-orphan")
    audit_logs = relationship("CustomFieldAuditLog", back_populates="definition", cascade="all, delete-orphan")

    def __repr__(self):
        return f"<CustomFieldDefinition(entity={self.entity_type}, field={self.field_name}, eco={self.ecosystem_id})>"

    @property
    def effective_value_visibility(self) -> str:
        """Get effective value visibility (falls back to field visibility)."""
        return self.value_visibility or self.visibility

    @property
    def effective_writable_by(self) -> List[str]:
        """Get effective write permissions."""
        return self.writable_by or ["admin"]


class CustomFieldSet(Base):
    """
    A content type: a named group of custom fields that applies to an entity
    only when a discriminator field on the record matches.

    This is the schema keystone that turns a generic entity (a ``social_post``)
    into a typed content object (a ``release`` post, a ``product`` post) — the
    WordPress Custom-Post-Type + ACF-field-group model, agent-native and
    governed by the same visibility / writable_by / audit machinery as loose
    fields.

    Resolution: a record's active content type is the set whose
    ``discriminator_value`` equals the record's value for ``discriminator_field``
    (itself an ordinary base custom field, e.g. ``kind``). The applicable fields
    for a record are the base fields (``field_set_key IS NULL``) plus the fields
    tagged with the active set's ``set_key``.

    ``config`` carries the higher layers (view/collection/on_publish) as opaque
    JSON — declared now, inert until the render/query/behavior layers land.

    Cascades like CustomFieldDefinition: ecosystem_id NULL = platform-wide,
    admin (1) = inherited by all, N = ecosystem-specific.
    """
    __tablename__ = "custom_field_sets"
    __table_args__ = (
        UniqueConstraint("ecosystem_id", "entity_type", "set_key", name="uq_custom_field_set"),
        Index("ix_custom_field_set_entity", "entity_type", "ecosystem_id"),
        Index("ix_custom_field_set_active", "entity_type", "is_active"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, index=True)

    # Scope (mirrors CustomFieldDefinition)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)
    entity_type = Column(String(50), nullable=False, index=True)

    # Identity
    set_key = Column(String(100), nullable=False)   # slug, e.g. "release"
    label = Column(String(200), nullable=False)     # human label
    description = Column(Text)

    # Discriminator: which base field selects this type, and the value that does.
    discriminator_field = Column(String(100), nullable=False, default="kind")
    discriminator_value = Column(String(200), nullable=False)  # e.g. "release"

    # Higher layers (inert until render/query/behavior land):
    #   {"view": "release-card",
    #    "collection": {"sort": ["version desc"], "filter": {...}},
    #    "on_publish": [{"tool": "social.syndicate"}, {"plugin": "..."}]}
    config = Column(JSONB, default=dict)

    sort_order = Column(Integer, default=0)
    is_active = Column(Boolean, default=True, index=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now())

    ecosystem = relationship("Ecosystem")

    def __repr__(self):
        return f"<CustomFieldSet(entity={self.entity_type}, key={self.set_key}, eco={self.ecosystem_id})>"


class CustomFieldValue(Base):
    """
    Stores custom field values for entities.

    This table provides:
    - Cross-entity queries ("all conversations with deal_stage=closed_won")
    - Audit trail of changes
    - Efficient filtering without scanning entity metadata

    This table is the SOURCE OF TRUTH and the only place values are read back
    from. For entity types whose registry entry declares a real generic JSONB
    column (see ENTITY_TYPE_REGISTRY.metadata_column), values are ALSO mirrored
    into entity.<column>["custom"] as an optional read optimization; most types
    are table-only and skip that mirror.
    """
    __tablename__ = "custom_field_values"
    __table_args__ = (
        UniqueConstraint("definition_id", "entity_type", "entity_id", name="uq_custom_field_value"),
        Index("ix_custom_field_value_entity", "entity_type", "entity_id"),
        Index("ix_custom_field_value_lookup", "definition_id", "entity_type"),
        # Partial index for common queries
        Index("ix_custom_field_value_active", "entity_type", "entity_id",
              postgresql_where="archived_at IS NULL"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, index=True)
    definition_id = Column(Integer, ForeignKey("custom_field_definitions.id", ondelete="CASCADE"), nullable=False, index=True)

    # Polymorphic reference to entity
    entity_type = Column(String(50), nullable=False)  # conversation, agent, social_post, etc.
    entity_id = Column(Integer, nullable=False)

    # Value (JSONB for flexibility - handles all field types)
    value = Column(JSONB, nullable=False)

    # Lifecycle
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now())
    archived_at = Column(TIMESTAMP(timezone=True))  # Soft delete

    # Attribution
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    created_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"))
    updated_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    updated_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"))

    # Relationships
    definition = relationship("CustomFieldDefinition", back_populates="values")
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    created_by_agent = relationship("Agent", foreign_keys=[created_by_agent_id])
    updated_by_user = relationship("User", foreign_keys=[updated_by_user_id])
    updated_by_agent = relationship("Agent", foreign_keys=[updated_by_agent_id])

    def __repr__(self):
        return f"<CustomFieldValue(def={self.definition_id}, entity={self.entity_type}:{self.entity_id})>"


class CustomFieldAuditLog(Base):
    """
    Audit log for custom field value changes.

    Created when audit_changes=True on the field definition.
    Enables compliance, debugging, and change tracking.
    """
    __tablename__ = "custom_field_audit_logs"
    __table_args__ = (
        Index("ix_custom_field_audit_entity", "entity_type", "entity_id"),
        Index("ix_custom_field_audit_time", "created_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, index=True)
    definition_id = Column(Integer, ForeignKey("custom_field_definitions.id", ondelete="CASCADE"), nullable=False, index=True)

    # Entity reference
    entity_type = Column(String(50), nullable=False)
    entity_id = Column(Integer, nullable=False)

    # Change details
    action = Column(String(20), nullable=False)  # set, update, clear, archive
    old_value = Column(JSONB)
    new_value = Column(JSONB)

    # Context
    change_reason = Column(Text)  # Optional reason for change
    change_source = Column(String(50))  # api, mcp_tool, llm_extraction, system, migration

    # Attribution
    actor_type = Column(String(20), nullable=False)  # user, agent, system
    actor_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    actor_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"))

    # Timestamp
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    definition = relationship("CustomFieldDefinition", back_populates="audit_logs")
    actor_user = relationship("User", foreign_keys=[actor_user_id])
    actor_agent = relationship("Agent", foreign_keys=[actor_agent_id])

    def __repr__(self):
        return f"<CustomFieldAuditLog(def={self.definition_id}, action={self.action}, entity={self.entity_type}:{self.entity_id})>"


class CustomFieldExtractionTracking(Base):
    """
    Tracks custom field extraction status for conversations.

    Similar to MemoryExtractionTracking, this enables:
    - Batch processing of conversations needing field extraction
    - Tracking extraction progress
    - Deduplication of extraction work

    The extraction job processes conversations with status="pending" or
    those that have accumulated enough new messages since last extraction.
    """
    __tablename__ = "custom_field_extraction_tracking"
    __table_args__ = (
        UniqueConstraint("conversation_id", name="uq_custom_field_extraction_conversation"),
        Index("ix_custom_field_extraction_status", "extraction_status", "next_extraction_at"),
        Index("ix_custom_field_extraction_ecosystem", "ecosystem_id", "extraction_status"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, index=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, unique=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Status tracking
    extraction_status = Column(String(20), default="pending", nullable=False)
    # pending, in_progress, completed, failed, disabled

    # Progress tracking
    last_extraction_at = Column(TIMESTAMP(timezone=True))
    last_extracted_message_id = Column(Integer)  # Track which messages have been processed
    messages_since_extraction = Column(Integer, default=0)

    # Scheduling
    next_extraction_at = Column(TIMESTAMP(timezone=True))  # Allow scheduled extractions
    extraction_priority = Column(Integer, default=5)  # 1=highest, 10=lowest

    # Results tracking
    total_extractions = Column(Integer, default=0)
    fields_extracted = Column(Integer, default=0)
    last_error = Column(Text)
    error_count = Column(Integer, default=0)

    # Configuration (can override ecosystem defaults)
    min_messages_between_extractions = Column(Integer)  # NULL = use ecosystem default
    extraction_enabled = Column(Boolean, default=True)

    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now())

    # Relationships
    conversation = relationship("Conversation")
    ecosystem = relationship("Ecosystem")

    def __repr__(self):
        return f"<CustomFieldExtractionTracking(conv={self.conversation_id}, status={self.extraction_status})>"
