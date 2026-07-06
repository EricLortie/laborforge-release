# modules/models/vector_db.py
"""
Vector Database & RAG Models

Provides models for vector database management and RAG (Retrieval Augmented Generation):
- EcosystemVectorProvider: ChromaDB/Qdrant/Pinecone configuration per ecosystem
- EcosystemVectorCollection: Named vector collections for document storage
- EcosystemDocument: Uploaded documents for RAG
- EcosystemDocumentChunk: Chunked document fragments with embeddings
- VectorDBAnalytics: Vector database usage metrics
- VectorAuditLog: Vector operations audit trail
"""

from datetime import date
from decimal import Decimal
from sqlalchemy import (
    Column, Integer, String, Text, Boolean, Float, Date,
    ForeignKey, Index, TIMESTAMP, BigInteger, JSON
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from sqlalchemy.types import DECIMAL

from modules.models.base import Base


class EcosystemVectorProvider(Base):
    """Ecosystem-level vector DB provider configuration."""
    __tablename__ = "ecosystem_vector_providers"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_name = Column(String(50), nullable=False)
    is_active = Column(Boolean, default=True)
    is_default = Column(Boolean, default=False)
    connection_config = Column(JSONB, nullable=False)
    embedding_model = Column(String(100), nullable=True)
    chunk_size = Column(Integer, default=1000)
    chunk_overlap = Column(Integer, default=200)
    max_tokens_per_chunk = Column(Integer, default=4000)
    batch_size = Column(Integer, default=100)
    max_concurrent_requests = Column(Integer, default=10)
    encryption_enabled = Column(Boolean, default=True)
    access_control_enabled = Column(Boolean, default=True)

    # Similarity threshold for vector search (ecosystem override)
    similarity_threshold = Column(Float, nullable=True)

    # Public provider sharing
    is_public = Column(Boolean, default=False)
    shared_from_ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    shared_from_ecosystem = relationship("Ecosystem", foreign_keys=[shared_from_ecosystem_id])
    collections = relationship("EcosystemVectorCollection", back_populates="provider")

    class Config:
        from_attributes = True


class EcosystemVectorCollection(Base):
    """Vector collections per ecosystem."""
    __tablename__ = "ecosystem_vector_collections"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_id = Column(Integer, ForeignKey("ecosystem_vector_providers.id"), nullable=False)
    collection_name = Column(String(100), nullable=False)
    description = Column(Text)
    embedding_dimension = Column(Integer, nullable=False)
    distance_metric = Column(String(20), default='cosine')
    index_type = Column(String(30), default='hnsw')
    metadata_schema = Column(JSONB, default={})
    document_count = Column(Integer, default=0)
    total_tokens = Column(Integer, default=0)
    storage_size_bytes = Column(BigInteger, default=0)

    # Dynamic collection management
    collection_metadata = Column(JSONB, default={})
    auto_created = Column(Boolean, default=False)
    created_for_model = Column(String(100), nullable=True)
    created_for_provider = Column(String(50), nullable=True)

    # Agent association
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    is_agent_specific = Column(Boolean, default=False, nullable=False)

    # Tiered collection system
    # Tier determines visibility scope: platform, public, ecosystem, team, agent, conversation, private
    search_tier = Column(String(20), default="ecosystem", nullable=False, index=True)
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=True, index=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True, index=True)

    # Private collection ownership
    is_private = Column(Boolean, default=False, nullable=False)
    private_owner_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    private_owner_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    provider = relationship("EcosystemVectorProvider", foreign_keys=[provider_id], back_populates="collections")
    agent = relationship("Agent", foreign_keys=[agent_id])
    documents = relationship("EcosystemDocument", back_populates="collection")
    team = relationship("Team", foreign_keys=[team_id])
    conversation = relationship("Conversation", foreign_keys=[conversation_id])
    private_owner_user = relationship("User", foreign_keys=[private_owner_user_id])
    private_owner_agent = relationship("Agent", foreign_keys=[private_owner_agent_id])

    class Config:
        from_attributes = True


class EcosystemDocument(Base):
    """Document storage and metadata."""
    __tablename__ = "ecosystem_documents"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    collection_id = Column(Integer, ForeignKey("ecosystem_vector_collections.id"), nullable=False)
    filename = Column(String(255), nullable=False)
    file_path = Column(String(500), nullable=False)
    file_size_bytes = Column(BigInteger, nullable=False)
    mime_type = Column(String(100))
    processing_status = Column(String(20), default='pending')
    chunk_count = Column(Integer, default=0)
    total_tokens = Column(Integer, default=0)
    embedding_model_used = Column(String(100))
    title = Column(String(255))
    author = Column(String(255))
    source_url = Column(String(500))
    tags = Column(JSONB, default=[])
    uploaded_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    processed_at = Column(TIMESTAMP(timezone=True))
    last_accessed_at = Column(TIMESTAMP(timezone=True))
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Vector processing status
    vector_processed = Column(Boolean, default=False)
    vector_processed_at = Column(TIMESTAMP(timezone=True))
    vector_processing_status = Column(String(50), default='pending')
    vector_collection_id = Column(Integer)
    vector_document_id = Column(String(255))

    # RAG metadata
    content_hash = Column(String(64))
    language = Column(String(10))
    reading_level = Column(String(20))
    content_type = Column(String(50))
    processing_errors = Column(JSONB, default=[])
    retry_count = Column(Integer, default=0)
    rag_metadata = Column(JSONB, default={})

    # Tiered collection system (replaces 2-tier)
    # search_tier: platform, public, ecosystem, team, agent, conversation, private
    search_tier = Column(String(20), default="ecosystem", nullable=False, index=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    visibility = Column(String(20), default="ecosystem", nullable=False, index=True)  # Kept for backward compatibility
    source_type = Column(String(30), default="knowledge_base", nullable=False)

    # Team scoping for team-tier content
    team_id = Column(Integer, ForeignKey("teams.id", ondelete="SET NULL"), nullable=True, index=True)

    # Private content support
    is_private = Column(Boolean, default=False, nullable=False)
    private_owner_type = Column(String(10), nullable=True)  # 'user' or 'agent'
    private_owner_id = Column(Integer, nullable=True, index=True)

    # Citation tracking
    citation_count = Column(Integer, default=0, nullable=False)
    last_cited_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Lifecycle marker. When the source Content row is soft-deleted, this
    # mirror is set so RAG retrieval can filter out chunks from deleted
    # sources at search time without join-to-content. Hard-purge on the
    # source Content cascades to delete this row entirely.
    deleted_at = Column(TIMESTAMP(timezone=True), nullable=True, index=True)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    collection = relationship("EcosystemVectorCollection", foreign_keys=[collection_id], back_populates="documents")
    chunks = relationship("EcosystemDocumentChunk", back_populates="document")
    conversation = relationship("Conversation", foreign_keys=[conversation_id])
    user = relationship("User", foreign_keys=[user_id])
    team = relationship("Team", foreign_keys=[team_id])

    class Config:
        from_attributes = True


class EcosystemDocumentChunk(Base):
    """Document chunks for vector storage."""
    __tablename__ = "ecosystem_document_chunks"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, index=True)
    document_id = Column(Integer, ForeignKey("ecosystem_documents.id"), nullable=False)
    collection_id = Column(Integer, ForeignKey("ecosystem_vector_collections.id"), nullable=False)
    chunk_index = Column(Integer, nullable=False)
    content = Column(Text, nullable=False)
    content_hash = Column(String(64), nullable=False)
    vector_id = Column(String(255))
    embedding_dimension = Column(Integer, nullable=False)
    start_token = Column(Integer)
    end_token = Column(Integer)
    chunk_type = Column(String(20), default='text')
    tokens_used = Column(Integer, default=0)
    embedding_cost = Column(DECIMAL(10,6), default=0)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Chunk metadata
    chunk_hash = Column(String(64))
    semantic_hash = Column(String(64))
    chunk_quality_score = Column(Float)
    chunk_metadata = Column(JSONB, default={})

    # Parent-child chunk architecture
    parent_chunk_id = Column(Integer, ForeignKey("ecosystem_document_chunks.id"), nullable=True, index=True)
    chunk_level = Column(String(20), default='leaf')

    # Relationships
    document = relationship("EcosystemDocument", back_populates="chunks")
    collection = relationship("EcosystemVectorCollection")
    parent_chunk = relationship(
        "EcosystemDocumentChunk",
        remote_side="EcosystemDocumentChunk.id",
        backref="child_chunks",
        foreign_keys=[parent_chunk_id]
    )

    class Config:
        from_attributes = True


class VectorDBAnalytics(Base):
    """Vector DB usage analytics and performance tracking."""
    __tablename__ = "vector_db_analytics"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    collection_id = Column(Integer, ForeignKey("ecosystem_vector_collections.id"))
    agent_id = Column(Integer, ForeignKey("agents.id"))
    query_count = Column(Integer, default=0)
    successful_queries = Column(Integer, default=0)
    failed_queries = Column(Integer, default=0)
    avg_response_time_ms = Column(Integer)
    total_tokens_processed = Column(Integer, default=0)
    embedding_cost = Column(DECIMAL(10,6), default=0)
    query_cost = Column(DECIMAL(10,6), default=0)
    cache_hit_rate = Column(DECIMAL(5,2))
    avg_similarity_score = Column(DECIMAL(5,4))
    date = Column(Date, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    collection = relationship("EcosystemVectorCollection", foreign_keys=[collection_id])
    agent = relationship("Agent", foreign_keys=[agent_id])

    class Config:
        from_attributes = True


class VectorAuditLog(Base):
    """Audit logging for vector DB operations."""
    __tablename__ = "vector_audit_logs"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    operation = Column(String(50), nullable=False)
    details = Column(JSONB, nullable=True)
    ip_address = Column(String(45))
    user_agent = Column(String(500))
    timestamp = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    user = relationship("User", foreign_keys=[user_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    class Config:
        from_attributes = True


# =============================================================================
# TIERED RAG COLLECTIONS SYSTEM
# =============================================================================


class SearchTierConfig(Base):
    """Configuration for search tier behavior and access control."""
    __tablename__ = "search_tier_configs"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, index=True)
    tier_name = Column(String(30), unique=True, nullable=False, index=True)
    display_name = Column(String(100), nullable=False)
    description = Column(Text)

    # Collection naming pattern (e.g., "platform_knowledge", "eco_{ecosystem_id}")
    collection_pattern = Column(String(100), nullable=False)

    # Search behavior
    default_top_k = Column(Integer, default=5, nullable=False)
    similarity_threshold = Column(Float, default=0.5, nullable=False)
    include_in_default_search = Column(Boolean, default=True, nullable=False)

    # Result ranking
    tier_weight = Column(Float, default=1.0, nullable=False)  # Weight in result merging
    priority = Column(Integer, default=100, nullable=False)   # Lower = searched first

    # Access control requirements
    requires_authentication = Column(Boolean, default=True, nullable=False)
    requires_ecosystem_membership = Column(Boolean, default=False, nullable=False)
    requires_team_membership = Column(Boolean, default=False, nullable=False)
    requires_ownership = Column(Boolean, default=False, nullable=False)

    # Cache settings
    cache_ttl_seconds = Column(Integer, default=600, nullable=False)

    # Tier status
    is_active = Column(Boolean, default=True, nullable=False)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    class Config:
        from_attributes = True


class ContentSharing(Base):
    """Tracks explicit content sharing between agents/users/teams."""
    __tablename__ = "content_sharings"
    __table_args__ = (
        Index("ix_content_sharing_content_id", "content_id"),
        Index("ix_content_sharing_shared_with_agent", "shared_with_agent_id"),
        Index("ix_content_sharing_shared_with_user", "shared_with_user_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, index=True)
    content_id = Column(Integer, ForeignKey("content.id", ondelete="CASCADE"), nullable=False)

    # What is being shared (document-level)
    document_id = Column(Integer, ForeignKey("ecosystem_documents.id", ondelete="CASCADE"), nullable=True)

    # Who it's shared with (exactly one of these should be set)
    shared_with_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    shared_with_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=True)
    shared_with_team_id = Column(Integer, ForeignKey("teams.id", ondelete="CASCADE"), nullable=True)
    shared_with_ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=True, index=True)

    # Permission level
    permission_level = Column(String(20), default="read", nullable=False)  # read, comment, edit

    # Sharing metadata
    shared_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    shared_by_agent_id = Column(Integer, ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    shared_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True)
    share_message = Column(Text, nullable=True)  # Optional message when sharing

    # Access tracking
    access_count = Column(Integer, default=0, nullable=False)
    last_accessed_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Revocation
    is_revoked = Column(Boolean, default=False, nullable=False)
    revoked_at = Column(TIMESTAMP(timezone=True), nullable=True)
    revoked_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    content = relationship("Content", foreign_keys=[content_id])
    document = relationship("EcosystemDocument", foreign_keys=[document_id])
    shared_with_user = relationship("User", foreign_keys=[shared_with_user_id])
    shared_with_agent = relationship("Agent", foreign_keys=[shared_with_agent_id])
    shared_with_team = relationship("Team", foreign_keys=[shared_with_team_id])
    shared_with_ecosystem = relationship("Ecosystem", foreign_keys=[shared_with_ecosystem_id])
    shared_by_user = relationship("User", foreign_keys=[shared_by_user_id])
    shared_by_agent = relationship("Agent", foreign_keys=[shared_by_agent_id])
    revoked_by_user = relationship("User", foreign_keys=[revoked_by_user_id])

    class Config:
        from_attributes = True


class ChunkCitation(Base):
    """Tracks when chunks are cited/used by agents in responses."""
    __tablename__ = "chunk_citations"
    __table_args__ = (
        Index("ix_chunk_citation_chunk_id", "chunk_id"),
        Index("ix_chunk_citation_agent_id", "agent_id"),
        Index("ix_chunk_citation_conversation_id", "conversation_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, index=True)
    chunk_id = Column(Integer, ForeignKey("ecosystem_document_chunks.id", ondelete="CASCADE"), nullable=False)
    document_id = Column(Integer, ForeignKey("ecosystem_documents.id", ondelete="CASCADE"), nullable=False)
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False)
    message_id = Column(Integer, ForeignKey("messages.id", ondelete="CASCADE"), nullable=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False)

    # Citation type
    usage_type = Column(String(20), default="referenced", nullable=False)  # quoted, paraphrased, referenced

    # Quality signal
    was_helpful = Column(Boolean, nullable=True)  # User feedback on citation usefulness
    relevance_score = Column(Float, nullable=True)  # Model's confidence in relevance

    cited_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    chunk = relationship("EcosystemDocumentChunk", foreign_keys=[chunk_id])
    document = relationship("EcosystemDocument", foreign_keys=[document_id])
    conversation = relationship("Conversation", foreign_keys=[conversation_id])
    message = relationship("Message", foreign_keys=[message_id])
    agent = relationship("Agent", foreign_keys=[agent_id])

    class Config:
        from_attributes = True


class AgentSearchPreferences(Base):
    """Stores learned search preferences per agent for personalization."""
    __tablename__ = "agent_search_preferences"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, unique=True)

    # Learned preferences (updated periodically from citation history)
    preferred_categories = Column(JSONB, default={}, nullable=False)  # {category: weight}
    preferred_authors = Column(JSONB, default={}, nullable=False)     # {agent_id: weight}
    preferred_collections = Column(JSONB, default={}, nullable=False) # {collection_name: weight}

    # Content preferences
    avg_preferred_chunk_length = Column(Integer, nullable=True)
    preferred_content_types = Column(JSONB, default=[], nullable=False)  # ["documentation", "research"]

    # Search behavior
    default_tier_weights = Column(JSONB, nullable=True)  # Override default tier weights
    freshness_preference = Column(Float, default=0.2, nullable=False)  # 0-1, how much to weight recent content

    # Statistics
    total_searches = Column(Integer, default=0, nullable=False)
    total_citations = Column(Integer, default=0, nullable=False)
    last_updated_at = Column(TIMESTAMP(timezone=True), nullable=True)

    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    agent = relationship("Agent", foreign_keys=[agent_id])

    class Config:
        from_attributes = True
