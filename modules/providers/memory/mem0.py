"""
Mem0 Memory Provider

Integrates with Mem0's intelligent memory layer for enhanced agentic memory.
Supports both Mem0 Cloud and self-hosted deployments.

Mem0 handles its own memory extraction, so when this provider is active,
LaborForge's memory_extractor.py is bypassed.
"""

import logging
import time
import uuid
from typing import Dict, Any, Optional, List, Tuple
from datetime import datetime, timezone

from modules.providers.memory.base import (
    BaseMemoryProvider,
    MemoryItem,
    SearchResult,
)

logger = logging.getLogger(__name__)


class Mem0Provider(BaseMemoryProvider):
    """
    Mem0 memory provider for intelligent memory management.

    Mem0 provides:
    - Automatic memory extraction and consolidation
    - Cross-session memory persistence
    - Intelligent retrieval based on context

    Note: Mem0 handles its own embedding generation, so the embedding_model
    parameter is passed to Mem0's configuration if self-hosted.
    """

    def _initialize_client(self) -> None:
        """Initialize the Mem0 client."""
        try:
            from mem0 import Memory
        except ImportError:
            raise ImportError(
                "Mem0 package not installed. Install with: pip install mem0ai"
            )

        # Get configuration
        api_key = self.connection_config.get("api_key")
        base_url = self.connection_config.get("base_url", "https://api.mem0.ai")
        self_hosted = self.connection_config.get("self_hosted", False)

        if not api_key and not self_hosted:
            raise ValueError(
                "Mem0Provider requires 'api_key' in connection_config "
                "for cloud mode, or 'self_hosted: true' for local deployment"
            )

        # Build Mem0 config
        config = {}

        if self_hosted:
            # Self-hosted configuration
            config = {
                "llm": self.connection_config.get("llm_config", {}),
                "embedder": self.connection_config.get("embedder_config", {}),
                "vector_store": self.connection_config.get("vector_store_config", {}),
            }

            # Use provided embedding model if specified
            if self.embedding_model and "embedder" not in config:
                provider, model = self._parse_model_string(self.embedding_model)
                config["embedder"] = {
                    "provider": provider,
                    "config": {"model": model}
                }

            self._client = Memory.from_config(config)
        else:
            # Cloud configuration
            self._client = Memory(api_key=api_key)

        self._base_url = base_url
        self._self_hosted = self_hosted

        logger.info(
            f"Mem0Provider initialized for ecosystem {self.ecosystem_id} "
            f"(self_hosted={self_hosted})"
        )

    # -------------------------------------------------------------------------
    # Namespace Utilities
    # -------------------------------------------------------------------------

    def _namespace_to_user_id(self, namespace: Tuple[int, str, int, str]) -> str:
        """
        Convert LaborForge namespace to Mem0 user_id format.

        Mem0 uses user_id as the primary key for memory isolation.
        We encode ecosystem, entity type, and entity id into this.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)

        Returns:
            Mem0 user_id string (e.g., "eco_1_user_123")
        """
        eco_id, entity_type, entity_id, category = namespace
        return f"eco_{eco_id}_{entity_type}_{entity_id}"

    def _namespace_to_metadata(self, namespace: Tuple[int, str, int, str]) -> Dict:
        """
        Extract metadata from namespace for Mem0.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)

        Returns:
            Metadata dict for Mem0
        """
        eco_id, entity_type, entity_id, category = namespace
        return {
            "ecosystem_id": eco_id,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "category": category,
        }

    def _parse_model_string(self, model_string: str) -> Tuple[str, str]:
        """Parse 'provider:model' format."""
        if ":" in model_string:
            parts = model_string.split(":", 1)
            return parts[0], parts[1]
        return "openai", model_string

    # -------------------------------------------------------------------------
    # Core CRUD Operations
    # -------------------------------------------------------------------------

    def put(
        self,
        namespace: Tuple[int, str, int, str],
        memory_id: str,
        value: Dict[str, Any],
        **kwargs
    ) -> None:
        """
        Save a memory to Mem0.

        Note: Mem0 manages its own IDs, so memory_id is stored as metadata.
        Mem0 may consolidate or merge this with existing memories.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            memory_id: Unique memory identifier (stored as metadata)
            value: Memory data dict with 'text' or 'content' field
            **kwargs: Additional metadata
        """
        user_id = self._namespace_to_user_id(namespace)
        content = value.get("text") or value.get("content", "")

        if not content:
            logger.warning(f"Empty content for memory {memory_id}, skipping")
            return

        # Build metadata
        metadata = self._namespace_to_metadata(namespace)
        metadata["laborforge_memory_id"] = memory_id
        metadata["importance"] = value.get("importance", 0.5)

        if kwargs.get("source_conversation_id"):
            metadata["source_conversation_id"] = kwargs["source_conversation_id"]
        if kwargs.get("source_message_id"):
            metadata["source_message_id"] = kwargs["source_message_id"]

        try:
            # Add memory to Mem0
            # Mem0 will handle extraction and consolidation automatically
            result = self._client.add(
                content,
                user_id=user_id,
                metadata=metadata
            )

            logger.debug(
                f"Mem0 memory added for user {user_id}: {result}"
            )

        except Exception as e:
            logger.error(f"Failed to add memory to Mem0: {e}")
            raise

    def get(
        self,
        namespace: Tuple[int, str, int, str],
        memory_id: str
    ) -> Optional[MemoryItem]:
        """
        Retrieve a specific memory by ID.

        Note: Mem0 doesn't support direct ID lookup in the same way,
        so we search for memories with matching laborforge_memory_id.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            memory_id: Memory identifier

        Returns:
            MemoryItem if found, None otherwise
        """
        user_id = self._namespace_to_user_id(namespace)

        try:
            # Get all memories for this user
            memories = self._client.get_all(user_id=user_id)

            # Find the one with matching laborforge_memory_id
            for mem in memories:
                mem_metadata = mem.get("metadata", {})
                if mem_metadata.get("laborforge_memory_id") == memory_id:
                    return MemoryItem(
                        memory_id=memory_id,
                        content=mem.get("memory", ""),
                        category=namespace[3],
                        importance=mem_metadata.get("importance", 0.5),
                        created_at=self._parse_timestamp(mem.get("created_at")),
                        updated_at=self._parse_timestamp(mem.get("updated_at")),
                        structured_data=mem_metadata,
                        source_conversation_id=mem_metadata.get("source_conversation_id"),
                        source_message_id=mem_metadata.get("source_message_id"),
                    )

            return None

        except Exception as e:
            logger.error(f"Failed to get memory from Mem0: {e}")
            return None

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
        user_id = self._namespace_to_user_id(namespace)

        try:
            # Get all memories to find the Mem0 ID
            memories = self._client.get_all(user_id=user_id)

            for mem in memories:
                mem_metadata = mem.get("metadata", {})
                if mem_metadata.get("laborforge_memory_id") == memory_id:
                    mem0_id = mem.get("id")
                    if mem0_id:
                        self._client.delete(mem0_id)
                        logger.info(f"Deleted Mem0 memory {mem0_id}")
                        return True

            return False

        except Exception as e:
            logger.error(f"Failed to delete memory from Mem0: {e}")
            return False

    def list(
        self,
        namespace: Tuple[int, str, int, str],
        limit: int = 100
    ) -> List[MemoryItem]:
        """
        List all memories in a namespace.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            limit: Maximum results

        Returns:
            List of MemoryItem
        """
        user_id = self._namespace_to_user_id(namespace)
        category = namespace[3]

        try:
            memories = self._client.get_all(user_id=user_id)

            # Filter by category and convert
            items = []
            for mem in memories:
                mem_metadata = mem.get("metadata", {})

                # Filter by category if specified
                if mem_metadata.get("category") != category:
                    continue

                items.append(MemoryItem(
                    memory_id=mem_metadata.get("laborforge_memory_id", mem.get("id", "")),
                    content=mem.get("memory", ""),
                    category=category,
                    importance=mem_metadata.get("importance", 0.5),
                    created_at=self._parse_timestamp(mem.get("created_at")),
                    updated_at=self._parse_timestamp(mem.get("updated_at")),
                    structured_data=mem_metadata,
                    source_conversation_id=mem_metadata.get("source_conversation_id"),
                    source_message_id=mem_metadata.get("source_message_id"),
                ))

                if len(items) >= limit:
                    break

            return items

        except Exception as e:
            logger.error(f"Failed to list memories from Mem0: {e}")
            return []

    # -------------------------------------------------------------------------
    # Search Operations
    # -------------------------------------------------------------------------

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
        Semantic search for memories using Mem0's search.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            query: Natural language query
            limit: Maximum results
            cross_category: If True, search across all categories
            filter: Additional filters (passed to Mem0)
            viewer_agent_id: Accepted for interface parity with the native
                provider. Mem0 is an external store that does not model the
                platform's per-memory ``visibility`` band, so the fail-closed
                ceiling (audit V4) is a no-op here — the parameter is ignored.

        Returns:
            List of SearchResult sorted by relevance
        """
        user_id = self._namespace_to_user_id(namespace)
        category = namespace[3]

        try:
            # Mem0 search
            results = self._client.search(
                query,
                user_id=user_id,
                limit=limit * 2  # Fetch extra for category filtering
            )

            # Convert and filter results
            search_results = []
            for r in results:
                mem_metadata = r.get("metadata", {})

                # Filter by category unless cross_category
                if not cross_category and mem_metadata.get("category") != category:
                    continue

                search_results.append(SearchResult(
                    memory_id=mem_metadata.get("laborforge_memory_id", r.get("id", "")),
                    content=r.get("memory", ""),
                    score=r.get("score", 0.0),
                    category=mem_metadata.get("category", category),
                    importance=mem_metadata.get("importance", 0.5),
                    created_at=r.get("created_at", ""),
                    structured_data=mem_metadata,
                    source_conversation_id=mem_metadata.get("source_conversation_id"),
                    source_message_id=mem_metadata.get("source_message_id"),
                ))

                if len(search_results) >= limit:
                    break

            return search_results

        except Exception as e:
            logger.error(f"Failed to search memories in Mem0: {e}")
            return []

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

        Uses Mem0's search and filters by similarity threshold. When any
        param is None, the value is resolved from cascading_config
        (`agent_memory.limits.*`); caller overrides win.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            content: Text content to find similarities for
            similarity_threshold: Minimum similarity score (None → config)
            limit_days: Only check memories from last N days (not fully supported by Mem0)
            max_results: Maximum number of memories to check (None → config)

        Returns:
            List of similar memories with similarity scores
        """
        # Mem0 provider doesn't carry a DB session (talks to Mem0's external
        # service). Use the process-cached admin-ecosystem resolver instead;
        # tunables are admin-set, not per-tenant for this provider.
        from modules.runtime_tuning import cached_admin_runtime_config

        if similarity_threshold is None or max_results is None:
            _mem_cfg = cached_admin_runtime_config(
                "agent_memory",
                default={"limits": {"similarity_threshold": 0.85, "similar_search_max_results": 50}},
            )
            _limits = _mem_cfg.get("limits", {}) if isinstance(_mem_cfg, dict) else {}
            if similarity_threshold is None:
                _v = _limits.get("similarity_threshold")
                similarity_threshold = (
                    float(_v)
                    if isinstance(_v, (int, float)) and not isinstance(_v, bool) and 0.0 < float(_v) <= 1.0
                    else 0.85
                )
            if max_results is None:
                _v = _limits.get("similar_search_max_results")
                max_results = (
                    int(_v) if isinstance(_v, int) and not isinstance(_v, bool) and _v > 0 else 50
                )

        # Use search and filter by threshold. `limit_days` is unused here —
        # Mem0's filter API doesn't expose a created_at range; the native
        # path applies it via SQL.
        results = self.search(
            namespace,
            query=content,
            limit=max_results,
            cross_category=False
        )

        # Filter by similarity threshold
        return [
            r for r in results
            if r.score >= similarity_threshold
        ]

    # -------------------------------------------------------------------------
    # Maintenance Operations
    # -------------------------------------------------------------------------

    def prune_low_importance(
        self,
        namespace: Tuple[int, str, int, str],
        importance_threshold: float = 0.3,
        age_days: int = 180
    ) -> int:
        """
        Remove old, low-importance memories.

        Note: Mem0 handles its own memory management. This method
        manually removes memories below the importance threshold.

        Args:
            namespace: (ecosystem_id, entity_type, entity_id, category)
            importance_threshold: Delete memories below this score
            age_days: Only delete memories older than this

        Returns:
            Number of memories deleted
        """
        user_id = self._namespace_to_user_id(namespace)
        category = namespace[3]
        deleted_count = 0

        try:
            memories = self._client.get_all(user_id=user_id)

            for mem in memories:
                mem_metadata = mem.get("metadata", {})

                # Check category
                if mem_metadata.get("category") != category:
                    continue

                # Check importance
                importance = mem_metadata.get("importance", 0.5)
                if importance < importance_threshold:
                    mem0_id = mem.get("id")
                    if mem0_id:
                        self._client.delete(mem0_id)
                        deleted_count += 1

            if deleted_count > 0:
                logger.info(
                    f"Pruned {deleted_count} low-importance memories from Mem0"
                )

            return deleted_count

        except Exception as e:
            logger.error(f"Failed to prune memories in Mem0: {e}")
            return 0

    def health_check(self) -> Dict[str, Any]:
        """
        Check provider health.

        Returns:
            Health status dict
        """
        start_time = time.time()

        try:
            # Simple connectivity test - get memories for ecosystem
            user_id = f"eco_{self.ecosystem_id}_health_check"
            self._client.get_all(user_id=user_id)

            latency_ms = int((time.time() - start_time) * 1000)

            return {
                "status": "healthy",
                "provider": "mem0",
                "latency_ms": latency_ms,
                "details": {
                    "ecosystem_id": self.ecosystem_id,
                    "self_hosted": self._self_hosted,
                    "base_url": self._base_url,
                },
            }

        except Exception as e:
            latency_ms = int((time.time() - start_time) * 1000)
            logger.error(f"Mem0 health check failed: {e}")

            return {
                "status": "unhealthy",
                "provider": "mem0",
                "latency_ms": latency_ms,
                "error": str(e),
                "details": {
                    "ecosystem_id": self.ecosystem_id,
                    "self_hosted": self._self_hosted,
                },
            }

    # -------------------------------------------------------------------------
    # Capabilities
    # -------------------------------------------------------------------------

    def get_capabilities(self) -> Dict[str, bool]:
        """
        Mem0 provider capabilities.

        Note: embedding_ownership is False because Mem0 handles its own
        memory extraction and embedding generation.

        Returns:
            Capability dict
        """
        return {
            "memory_tiers": False,       # Mem0 manages its own tiers
            "memory_links": False,       # Not supported
            "temporal_context": False,   # Limited support
            "content_hash_dedup": True,  # Mem0 deduplicates
            "cross_category_search": True,
            "importance_boost": False,   # Mem0 manages relevance
            "embedding_ownership": False,  # Mem0 handles extraction
        }

    # -------------------------------------------------------------------------
    # Utility Methods
    # -------------------------------------------------------------------------

    def _parse_timestamp(self, value: Any) -> Optional[datetime]:
        """Parse timestamp from various formats."""
        if value is None:
            return None

        if isinstance(value, datetime):
            return value

        if isinstance(value, str):
            try:
                return datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                return None

        if isinstance(value, (int, float)):
            try:
                return datetime.fromtimestamp(value, tz=timezone.utc)
            except (ValueError, OSError):
                return None

        return None
