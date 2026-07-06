"""
Base Memory Provider Interface

Defines the interface that all memory providers must implement.
Based on LangGraph BaseStore pattern and existing LaborForgeMemoryStore.
"""

from abc import ABC, abstractmethod
from typing import Dict, Any, Optional, List, Tuple
from dataclasses import dataclass, field
from datetime import datetime
import logging

logger = logging.getLogger(__name__)


@dataclass
class MemoryItem:
    """Represents a single memory item."""
    memory_id: str
    content: str
    category: str
    importance: float = 0.5
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    structured_data: Dict[str, Any] = field(default_factory=dict)
    source_conversation_id: Optional[int] = None
    source_message_id: Optional[int] = None
    accessed_count: int = 0
    last_accessed_at: Optional[datetime] = None


@dataclass
class SearchResult:
    """Represents a memory search result with similarity score."""
    memory_id: str
    content: str
    score: float
    category: str
    importance: float
    created_at: str
    structured_data: Dict[str, Any] = field(default_factory=dict)
    source_conversation_id: Optional[int] = None
    source_message_id: Optional[int] = None
    accessed_count: int = 0


@dataclass
class SearchDiagnostics:
    """Search results plus an honesty signal about retrieval health.

    Returned by :meth:`BaseMemoryProvider.search_with_diagnostics`. When
    ``degraded`` is True the query embedding failed and the search silently
    fell back to lexical-only (or returned nothing), so an empty
    ``results`` must NOT be read as "nothing is stored" — it may mean
    "semantic search is broken right now". Mirrors the RAG
    ``SearchResponse.degraded`` pattern (PR #741). ``degradation_reason``
    carries the human summary; ``mode`` is the retrieval mode actually used
    ('hybrid' | 'dense' | 'lexical').
    """
    results: List[SearchResult] = field(default_factory=list)
    degraded: bool = False
    degradation_reason: Optional[str] = None
    mode: Optional[str] = None


class BaseMemoryProvider(ABC):
    """
    Base class for memory providers.

    Namespace format: (ecosystem_id, entity_type, entity_id, category)
    - entity_type: 'user', 'agent', 'ecosystem'
    - category: 'preferences', 'facts', 'context', 'goals', 'general'

    All methods receive namespace as a tuple for consistent addressing
    across different provider backends.
    """

    def __init__(
        self,
        ecosystem_id: int,
        connection_config: Dict[str, Any],
        embedding_model: Optional[str] = None,
    ):
        """
        Initialize memory provider.

        Args:
            ecosystem_id: Ecosystem ID for multi-tenant isolation
            connection_config: Provider-specific connection configuration
            embedding_model: Embedding model to use (e.g., "openai:text-embedding-3-small")
        """
        self.ecosystem_id = ecosystem_id
        self.connection_config = connection_config
        self.embedding_model = embedding_model
        self._initialize_client()

    @abstractmethod
    def _initialize_client(self) -> None:
        """Initialize the provider's client connection."""
        pass

    # -------------------------------------------------------------------------
    # Core CRUD Operations
    # -------------------------------------------------------------------------

    @abstractmethod
    def put(
        self,
        namespace: Tuple[int, str, int, str],
        memory_id: str,
        value: Dict[str, Any],
        **kwargs
    ) -> None:
        """
        Save or update a memory.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            memory_id: Unique memory identifier (UUID string)
            value: Memory data dict. Must contain 'text' or 'content' field.
                   Optional fields: 'importance' (0.0-1.0)
            **kwargs: Additional metadata (source_conversation_id, source_message_id, etc.)

        Example:
            provider.put(
                (1, "user", 123, "preferences"),
                "mem-uuid",
                {"text": "User prefers dark mode", "importance": 0.8}
            )
        """
        pass

    @abstractmethod
    def get(
        self,
        namespace: Tuple[int, str, int, str],
        memory_id: str
    ) -> Optional[MemoryItem]:
        """
        Retrieve a specific memory by ID.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            memory_id: Memory identifier

        Returns:
            MemoryItem if found, None otherwise
        """
        pass

    @abstractmethod
    def delete(
        self,
        namespace: Tuple[int, str, int, str],
        memory_id: str
    ) -> bool:
        """
        Delete a specific memory.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            memory_id: Memory identifier

        Returns:
            True if deleted, False if not found
        """
        pass

    @abstractmethod
    def list(
        self,
        namespace: Tuple[int, str, int, str],
        limit: int = 100
    ) -> List[MemoryItem]:
        """
        List all memories in a namespace (no search, just retrieval).

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            limit: Maximum results

        Returns:
            List of MemoryItem ordered by creation date (newest first)
        """
        pass

    # -------------------------------------------------------------------------
    # Search Operations
    # -------------------------------------------------------------------------

    @abstractmethod
    def search(
        self,
        namespace: Tuple[int, str, int, str],
        query: str,
        limit: int = 5,
        cross_category: bool = False,
        filter: Optional[Dict[str, Any]] = None,
        viewer_agent_id: Optional[int] = None,
    ) -> List[SearchResult]:
        """
        Semantic search for memories using vector similarity.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            query: Natural language query
            limit: Maximum results to return
            cross_category: If True, search across ALL categories for this entity
            filter: Additional filters (provider-specific)
            viewer_agent_id: Recalling agent. Exempts the viewer's own memories
                from the fail-closed default visibility ceiling so a private
                memory is still returned to its creator (audit finding V4).
                Providers that don't model per-memory visibility may ignore it.

        Returns:
            List of SearchResult sorted by relevance (highest score first)

        Example:
            # Search single category
            results = provider.search(
                (1, "user", 123, "preferences"),
                query="What does user like to eat?",
                limit=3
            )

            # Search across all categories
            results = provider.search(
                (1, "user", 123, "general"),
                query="What do I know about this user?",
                limit=5,
                cross_category=True
            )
        """
        pass

    def search_with_diagnostics(
        self,
        namespace: Tuple[int, str, int, str],
        query: str,
        limit: int = 5,
        cross_category: bool = False,
        viewer_agent_id: Optional[int] = None,
    ) -> SearchDiagnostics:
        """Semantic search that also reports whether retrieval was degraded.

        Like :meth:`search`, but the return value carries a ``degraded``
        flag + ``degradation_reason`` so callers can distinguish "no
        semantic match" from "the query embedding failed and we silently
        fell back to lexical-only / empty". See :class:`SearchDiagnostics`
        and the RAG ``SearchResponse.degraded`` precedent (PR #741).

        Default implementation wraps :meth:`search` and never reports
        degraded — providers that can't observe embedding health (external
        services that own their own embedding pipeline, e.g. Mem0) keep
        this graceful no-op so the caller still gets results. Providers
        that generate embeddings in-process (NativeMemoryProvider) override
        this to thread the real signal through.
        """
        return SearchDiagnostics(
            results=self.search(
                namespace,
                query,
                limit=limit,
                cross_category=cross_category,
                viewer_agent_id=viewer_agent_id,
            ),
            degraded=False,
            degradation_reason=None,
        )

    @abstractmethod
    def find_similar_memories(
        self,
        namespace: Tuple[int, str, int, str],
        content: str,
        similarity_threshold: Optional[float] = None,
        limit_days: Optional[int] = None,
        max_results: Optional[int] = None,
    ) -> List[SearchResult]:
        """
        Find semantically similar memories for deduplication.

        Optimized for checking if a memory already exists before saving.

        When any of ``similarity_threshold``, ``limit_days``, or ``max_results``
        is ``None``, the implementation should resolve from cascading_config
        (``agent_memory.limits.*``) so an operator can tune defaults per
        ecosystem. Caller-supplied overrides win.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            content: Text content to find similarities for
            similarity_threshold: Minimum similarity score (0.0-1.0). When None,
                resolved from `agent_memory.limits.similarity_threshold`.
            limit_days: Only check memories from last N days. When None,
                resolved from `agent_memory.limits.similar_search_days_window`.
            max_results: Maximum number of memories to check. When None,
                resolved from `agent_memory.limits.similar_search_max_results`.

        Returns:
            List of similar memories with similarity scores, sorted by score (highest first)
        """
        pass

    def compute_embedding(self, text: str) -> Optional[List[float]]:
        """Generate an embedding vector for arbitrary text.

        This is the single-call helper for callers that need a vector for
        more than one downstream operation in the same request — most
        notably the ``save_agent_memory`` MCP tool, which needs one vector
        for the find_similar_memories conflict check AND another for the
        storage embed. Pre-computing once and passing via
        ``precomputed_embedding=`` to both halves the embedding round-trip
        cost for high-importance writes.

        Default implementation returns None, indicating "this provider
        doesn't expose embedding generation as a primitive." Callers must
        treat None as "compute it inline yourself" (the find_similar +
        put paths will each generate their own).

        Implementations that wrap a store with a public embedding API
        (e.g. NativeMemoryProvider → LaborForgeMemoryStore) should
        override this to return the vector. Implementations that delegate
        to an external service (mem0 etc.) where the embedding isn't
        directly accessible can keep the default no-op.

        Args:
            text: The content to embed.

        Returns:
            Vector as ``List[float]`` (length depends on the configured
            embedding model — typically 1024 or 1536), or None when the
            provider can't precompute or the service is degraded.
        """
        return None

    # -------------------------------------------------------------------------
    # Maintenance Operations
    # -------------------------------------------------------------------------

    @abstractmethod
    def prune_low_importance(
        self,
        namespace: Tuple[int, str, int, str],
        importance_threshold: float = 0.3,
        age_days: int = 180
    ) -> int:
        """
        Remove old, low-importance memories to prevent bloat.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            importance_threshold: Delete memories below this score
            age_days: Only delete memories older than this

        Returns:
            Number of memories deleted
        """
        pass

    @abstractmethod
    def health_check(self) -> Dict[str, Any]:
        """
        Check provider health and connectivity.

        Returns:
            Dict with status and any error information:
            {
                "status": "healthy" | "unhealthy" | "degraded",
                "provider": "native" | "mem0" | "zep",
                "latency_ms": int,
                "error": Optional[str],
                "details": Dict[str, Any]
            }
        """
        pass

    # -------------------------------------------------------------------------
    # Capabilities
    # -------------------------------------------------------------------------

    def get_capabilities(self) -> Dict[str, bool]:
        """
        Declare what features this provider supports.

        Returns capabilities dict for graceful feature degradation.
        Callers should check capabilities before using advanced features.

        Returns:
            Dict of capability flags:
            - memory_tiers: Supports working/recent/archival/dormant tiers
            - memory_links: Supports MemoryLink relationships
            - temporal_context: Supports episodic memories with timestamps
            - content_hash_dedup: Provider handles content deduplication
            - cross_category_search: Can search across all categories
            - importance_boost: Supports importance score boosting on access
            - embedding_ownership: Provider generates its own embeddings
                                   (if False, LaborForge handles extraction)
        """
        return {
            "memory_tiers": False,
            "memory_links": False,
            "temporal_context": False,
            "content_hash_dedup": True,
            "cross_category_search": True,
            "importance_boost": True,
            "embedding_ownership": True,
        }

    # -------------------------------------------------------------------------
    # Utility Methods
    # -------------------------------------------------------------------------

    def get_provider_info(self) -> Dict[str, Any]:
        """Get provider information for debugging/monitoring."""
        return {
            "provider_name": self.__class__.__name__,
            "ecosystem_id": self.ecosystem_id,
            "embedding_model": self.embedding_model,
            "capabilities": self.get_capabilities(),
        }

    def validate_namespace(self, namespace: Tuple) -> bool:
        """
        Validate namespace format.

        Args:
            namespace: Should be (ecosystem_id, entity_type, entity_id, category)

        Returns:
            True if valid, raises ValueError otherwise
        """
        if not isinstance(namespace, tuple) or len(namespace) != 4:
            raise ValueError(
                f"Namespace must be tuple of (ecosystem_id, entity_type, entity_id, category), "
                f"got: {namespace}"
            )

        ecosystem_id, entity_type, entity_id, category = namespace

        if not isinstance(ecosystem_id, int):
            raise ValueError(f"ecosystem_id must be int, got: {type(ecosystem_id)}")

        valid_entity_types = {"user", "agent", "ecosystem"}
        if entity_type not in valid_entity_types:
            raise ValueError(
                f"entity_type must be one of {valid_entity_types}, got: {entity_type}"
            )

        if not isinstance(entity_id, int):
            raise ValueError(f"entity_id must be int, got: {type(entity_id)}")

        valid_categories = {"preferences", "facts", "context", "goals", "general"}
        if category not in valid_categories:
            logger.warning(
                f"Non-standard category '{category}' used. "
                f"Standard categories are: {valid_categories}"
            )

        return True
