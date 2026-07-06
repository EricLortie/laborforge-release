"""
Base Vector Provider Interface
Defines the interface that all vector DB providers must implement.
"""

from abc import ABC, abstractmethod
from typing import Dict, List, Optional, Any, Tuple
import numpy as np
import logging
import hashlib
import re

from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


def _estimate_token_count(text: str) -> int:
    """
    Estimate token count for embedding cost tracking.

    Uses a simple heuristic: ~1.3 tokens per word for English text.
    This is conservative for billing purposes.
    """
    if not text:
        return 0
    word_count = len(text.split())
    # Add overhead for special characters and subword tokenization
    return int(word_count * 1.3)

class BaseVectorProvider(ABC):
    """Base class for vector DB providers."""
    
    def __init__(self, ecosystem_id: int, connection_config: Dict[str, Any]):
        self.ecosystem_id = ecosystem_id
        self.connection_config = connection_config
        self.client = None
        self._call_counter = {}  # Track calls to prevent infinite loops
        self._initialize_client()

    # ---------------------------------------------------------------------
    # Collection name mapping (logical <-> physical)
    #
    # Goal:
    # - Keep DB `EcosystemVectorCollection.collection_name` as a stable, logical name
    # - Ensure providers that share a physical backend (e.g., Qdrant/PGVector) do not
    #   collide across ecosystems by default
    # - Keep behavior configurable + extensible per provider, without hardcoding
    #   provider-specific assumptions into callers
    # ---------------------------------------------------------------------

    def default_namespace_collections(self) -> bool:
        """
        Default provider behavior for namespacing physical collection identifiers.

        Providers that are intrinsically per-ecosystem (e.g., Chroma with per-ecosystem
        persist directories) should return False. Shared backends should typically return True.
        """
        return False

    def namespace_collections_enabled(self) -> bool:
        val = self.connection_config.get("namespace_collections", None)
        if val is None:
            return self.default_namespace_collections()
        return bool(val)

    def allow_legacy_unprefixed_collections(self) -> bool:
        """
        Backward-compat: allow read operations to fall back to legacy un-namespaced collection
        names if the namespaced physical collection does not exist.
        """
        val = self.connection_config.get("allow_legacy_unprefixed_collections", None)
        if val is None:
            return False
        return bool(val)

    def collection_namespace_prefix(self) -> str:
        """
        Resolve a prefix for physical collection identifiers.

        - Can be overridden by config (multi-tenant installs may want different prefix formats)
        - Defaults to ecosystem-based prefix when namespacing is enabled
        """
        if not self.namespace_collections_enabled():
            return ""
        configured = self.connection_config.get("collection_namespace_prefix")
        if isinstance(configured, str) and configured.strip():
            return configured.strip()
        return f"eco_{self.ecosystem_id}__"

    def _stable_shorten(self, name: str, max_len: int) -> str:
        if len(name) <= max_len:
            return name
        digest = hashlib.sha1(name.encode("utf-8")).hexdigest()[:10]
        keep = max(0, max_len - (len(digest) + 2))
        return f"{name[:keep]}__{digest}"

    def sanitize_collection_name(self, name: str, *, max_len: int = 128) -> str:
        """
        Sanitize a collection name for use as a physical identifier.

        NOTE: This is intentionally conservative. Provider implementations can further
        constrain/transform names to meet backend-specific rules.
        """
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Collection name must be a non-empty string")

        # Replace unsafe characters with underscore; keep letters/digits/underscore/dash/double-underscore separators.
        cleaned = re.sub(r"[^A-Za-z0-9_\-]+", "_", name.strip())
        cleaned = re.sub(r"_+", "_", cleaned).strip("_")
        if not cleaned:
            raise ValueError("Collection name became empty after sanitization")
        return self._stable_shorten(cleaned, max_len=max_len)

    def to_physical_collection_name(self, logical_name: str) -> str:
        logical = self.sanitize_collection_name(logical_name, max_len=128)
        prefix = self.collection_namespace_prefix()
        if not prefix:
            return logical
        # Prefix may itself contain separators; sanitize only the logical portion to preserve caller intent.
        physical = f"{prefix}{logical}"
        return self._stable_shorten(physical, max_len=128)

    def candidate_physical_collection_names(self, logical_name: str) -> List[str]:
        """
        Return ordered candidate physical names for a logical collection name.
        Used to provide a graceful legacy fallback for existing unprefixed collections.
        """
        names = [self.to_physical_collection_name(logical_name)]
        legacy = self.sanitize_collection_name(logical_name, max_len=128)
        if self.allow_legacy_unprefixed_collections() and legacy not in names:
            names.append(legacy)
        return names
    
    @abstractmethod
    def _initialize_client(self):
        """Initialize the vector DB client."""
        pass
    
    @abstractmethod
    def create_collection(
        self, 
        collection_name: str, 
        embedding_dimension: int,
        distance_metric: str = "cosine"
    ) -> bool:
        """Create a new collection."""
        pass
    
    @abstractmethod
    def delete_collection(self, collection_name: str) -> bool:
        """Delete a collection."""
        pass
    
    @abstractmethod
    def add_documents(
        self, 
        collection_name: str, 
        documents: List[Dict[str, Any]]
    ) -> List[str]:
        """Add documents to collection."""
        pass
    
    @abstractmethod
    def search(
        self,
        collection_name: str,
        query: str,
        top_k: int = 5,
        filters: Optional[Dict[str, Any]] = None,
        metadata_filter: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        """Search for similar documents.

        Args:
            collection_name: Name of the collection to search
            query: Search query text
            top_k: Number of results to return
            filters: Legacy filter parameter (deprecated, use metadata_filter)
            metadata_filter: Metadata filter for scoping results. Supports:
                - Simple equality: {"field": "value"}
                - Operators: {"field": {"$eq": val, "$ne": val, "$in": [vals], "$nin": [vals]}}
                - Logical: {"$or": [{...}, {...}], "$and": [{...}, {...}]}

        Returns:
            List of search results with id, content, metadata, similarity_score
        """
        pass

    def _build_metadata_filter(self, metadata_filter: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """
        Build a provider-specific metadata filter from the common format.

        Override in subclasses to translate to provider-specific syntax.
        Default implementation returns the filter as-is (works for ChromaDB).
        """
        return metadata_filter
    
    @abstractmethod
    def delete_documents(
        self, 
        collection_name: str, 
        document_ids: List[str]
    ) -> bool:
        """Delete documents from collection."""
        pass
    
    @abstractmethod
    def get_collection_stats(self, collection_name: str) -> Dict[str, Any]:
        """Get collection statistics."""
        pass

    def fetch_documents(
        self,
        collection_name: str,
        vector_ids: List[str],
    ) -> List[Dict[str, Any]]:
        """Fetch stored documents (with embeddings) by vector id.

        Returns a list of ``{"id", "content", "metadata", "embedding"}`` dicts in
        the same shape ``add_documents`` accepts, so a caller can relocate vectors
        between collections WITHOUT re-embedding. Providers that cannot read stored
        embeddings back raise ``NotImplementedError``.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} does not support fetch_documents (read-back of stored embeddings)"
        )

    def move_documents(
        self,
        source_collection_name: str,
        target_collection_name: str,
        vector_ids: List[str],
    ) -> int:
        """Relocate vectors from one collection to another, preserving the stored
        embeddings (no re-embedding).

        Default implementation composes fetch -> add -> delete using the existing
        primitives. Backends that share one physical store (e.g. PGVector tables)
        should override this with an atomic, lossless backend-native move.

        Returns the number of vectors moved.
        """
        if not vector_ids:
            return 0
        docs = self.fetch_documents(source_collection_name, list(vector_ids))
        if not docs:
            return 0
        added = self.add_documents(target_collection_name, docs)
        if not added:
            raise RuntimeError(
                f"move_documents: add_documents returned no ids for target "
                f"'{target_collection_name}'; refusing to delete from source"
            )
        moved_ids = [d["id"] for d in docs if d.get("id")]
        self.delete_documents(source_collection_name, moved_ids)
        return len(moved_ids)

    def calculate_similarity_score(self, distance: float, distance_metric: str = "cosine") -> float:
        """
        Convert a distance score to a similarity score based on the distance metric.
        
        Args:
            distance: Raw distance score from the vector database
            distance_metric: The distance metric used (cosine, euclidean, manhattan, etc.)
            
        Returns:
            float: Similarity score between 0.0 and 1.0, where 1.0 is most similar
        """
        try:
            if not isinstance(distance, (int, float)):
                logger.warning(f"Invalid distance value: {distance} (type: {type(distance)})")
                return 0.5  # Default middle value
            
            # Handle different distance metrics
            if distance_metric.lower() == "cosine":
                # ChromaDB returns squared L2 distances (can be very large: 400-800+)
                # Not standard cosine distance (0-2 range)
                # Convert to similarity using inverse formula with normalization
                # Lower distance = higher similarity
                if distance <= 0:
                    return 1.0  # Perfect match
                else:
                    # Normalize: distances 400-500 → ~0.5, distances 600-700 → ~0.4, etc.
                    # Use inverse relationship: similarity = 1 / (1 + normalized_distance)
                    normalized_distance = distance / 1000.0  # Scale down large numbers
                    similarity = 1.0 / (1.0 + normalized_distance)
                    return max(0.0, min(1.0, similarity))  # Clamp to [0, 1]
                    
            elif distance_metric.lower() == "euclidean":
                # Euclidean distance: 0 = identical, larger = more different
                # Convert to similarity: similarity = 1 / (1 + distance)
                if distance <= 0:
                    return 1.0  # Perfect match
                else:
                    return 1.0 / (1.0 + distance)
                    
            elif distance_metric.lower() == "manhattan":
                # Manhattan/L1 distance: 0 = identical, larger = more different
                # Convert to similarity: similarity = 1 / (1 + distance)
                if distance <= 0:
                    return 1.0  # Perfect match
                else:
                    return 1.0 / (1.0 + distance)
                    
            elif distance_metric.lower() == "dotproduct":
                # Dot product: higher = more similar (but unbounded)
                # Normalize to 0-1 range using a reasonable upper bound
                if distance <= 0:
                    return 0.0
                else:
                    # Assume reasonable upper bound of 10, normalize to 0-1
                    return min(1.0, distance / 10.0)
                    
            else:
                # Unknown distance metric, use a generic approach
                logger.warning(f"Unknown distance metric '{distance_metric}', using generic conversion")
                if distance <= 0:
                    return 1.0
                elif distance <= 1:
                    return 1.0 - distance
                else:
                    return 1.0 / (1.0 + distance)
                    
        except Exception as e:
            logger.error(f"Error calculating similarity score: {e}")
            return 0.5  # Safe fallback
    
    def get_similarity_threshold_guidance(self, distance_metric: str = "cosine") -> Dict[str, Any]:
        """
        Get guidance on appropriate similarity thresholds for this distance metric.
        
        Returns:
            Dict with threshold recommendations and score interpretation
        """
        if distance_metric.lower() == "cosine":
            return {
                "excellent": 0.9,    # 0.9-1.0: Very high similarity
                "good": 0.7,         # 0.7-0.9: Good similarity
                "fair": 0.5,         # 0.5-0.7: Fair similarity
                "poor": 0.3,         # 0.3-0.5: Poor similarity
                "description": "Cosine similarity: 1.0 = identical, 0.0 = opposite"
            }
        elif distance_metric.lower() == "euclidean":
            return {
                "excellent": 0.8,    # 0.8-1.0: Very high similarity
                "good": 0.6,         # 0.6-0.8: Good similarity
                "fair": 0.4,         # 0.4-0.6: Fair similarity
                "poor": 0.2,         # 0.2-0.4: Poor similarity
                "description": "Euclidean similarity: 1.0 = identical, 0.0 = very different"
            }
        else:
            return {
                "excellent": 0.8,
                "good": 0.6,
                "fair": 0.4,
                "poor": 0.2,
                "description": f"Generic similarity for {distance_metric} metric"
            }
    
    @abstractmethod
    def health_check(self) -> Dict[str, Any]:
        """Check provider health."""
        pass
    
    def get_embedding(
        self,
        text: str,
        request_metadata: Optional[Dict[str, Any]] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        workflow_execution_id: Optional[int] = None,
        skill_execution_id: Optional[int] = None,
    ) -> List[float]:
        """Get embedding for text using configured model."""
        try:
            # Debug: Track calls to prevent infinite loops
            import threading
            thread_id = threading.get_ident()
            
            # Create a hash of the text to track calls
            import hashlib
            text_hash = hashlib.sha256(text.encode()).hexdigest()
            
            # Check if we've called this too many times.
            #
            # This counter exists to catch real runaway loops, NOT to police legitimate
            # retry traffic. The previous threshold of 3 fired false positives during
            # seed-time vectorization (multiple chunks with rate-limit retries crossed
            # the threshold and ended up successfully embedded anyway). The audit on the
            # May 2026 reset found 6 chunks tripping this with vectors stored fine after
            # the raise was caught upstream.
            #
            # We now log a warning at 5 (loud enough to surface in diagnostics) and only
            # raise at 25, which is well past any legitimate retry budget.
            _WARN_THRESHOLD = 5
            _RAISE_THRESHOLD = 25
            if text_hash in self._call_counter:
                self._call_counter[text_hash] += 1
                count = self._call_counter[text_hash]
                if count == _WARN_THRESHOLD:
                    logger.warning(
                        "High call count for text hash %s... (called %d times). "
                        "This is usually transient retries; if it climbs past %d a runaway loop is likely.",
                        text_hash[:8],
                        count,
                        _RAISE_THRESHOLD,
                    )
                if count > _RAISE_THRESHOLD:
                    logger.error(
                        "Infinite loop detected for text hash %s... (called %d times, threshold %d)",
                        text_hash[:8],
                        count,
                        _RAISE_THRESHOLD,
                    )
                    raise ValueError("Potential infinite loop detected for embedding generation")
            else:
                self._call_counter[text_hash] = 1
            
            logger.debug(f"[Thread {thread_id}] get_embedding called with text length: {len(text)}, first 50 chars: {text[:50]}... (call #{self._call_counter[text_hash]})")
            
            # Get embedding model from connection config, fallback to user settings
            embedding_model = self.connection_config.get('embedding_model')
            if not embedding_model:
                # Try to get from user settings via API instead of hardcoded YAML
                embedding_model = self._get_embedding_model_from_settings()
                if not embedding_model:
                    raise ValueError("No embedding model configured. Please set the embedding model in the frontend settings.")
            
            logger.info(f"Generating embedding using model: {embedding_model}")
            
            # Try to find and use an appropriate embedding provider
            embedding = self._get_embedding_from_providers(
                text,
                embedding_model,
                request_metadata=request_metadata,
                agent_id=agent_id,
                conversation_id=conversation_id,
                workflow_execution_id=workflow_execution_id,
                skill_execution_id=skill_execution_id,
            )
            if embedding:
                # Validate and normalize the embedding
                normalized_embedding = self._validate_and_normalize_embedding(embedding, text)
                if normalized_embedding:
                    logger.debug(f"[Thread {thread_id}] Successfully generated embedding: type={type(normalized_embedding)}, length={len(normalized_embedding)}")
                    return normalized_embedding
                else:
                    logger.error(f"Embedding validation failed for text: {text[:100]}...")
                    raise ValueError("Generated embedding failed validation")
            
            # No local fallback - tenants must use their own API endpoints
            logger.error(f"No suitable embedding provider found for model: {embedding_model}. Tenants must configure their own API endpoints.")
            raise ValueError(f"No suitable embedding provider found for model: {embedding_model}. Configure API keys for external providers.")
                
        except Exception as e:
            logger.error(f"Error generating embedding: {e}")
            raise
    
    def _validate_and_normalize_embedding(self, embedding: Any, text: str) -> Optional[List[float]]:
        """Validate and normalize embedding to ensure it's a proper vector."""
        try:
            logger.debug(f"Validating embedding: type={type(embedding)}, value={embedding}")
            
            # Handle different input types
            if isinstance(embedding, (int, float)):
                logger.warning(f"Single value embedding detected: {embedding}. This suggests the model is not configured for embeddings.")
                return None
                
            elif isinstance(embedding, list):
                if len(embedding) == 0:
                    logger.error("Empty embedding list")
                    return None
                    
                # Check if it's a list of numbers
                if all(isinstance(x, (int, float)) for x in embedding):
                    # Ensure all values are floats
                    normalized = [float(x) for x in embedding]
                    
                    # Validate dimension (should be > 1 for proper embeddings)
                    if len(normalized) == 1:
                        logger.error(f"Single-dimension embedding detected: {normalized}. This suggests the model is not configured for embeddings.")
                        return None
                    
                    # Log embedding stats for debugging
                    logger.debug(f"Embedding validation passed: dimension={len(normalized)}, min={min(normalized):.4f}, max={max(normalized):.4f}, mean={sum(normalized)/len(normalized):.4f}")
                    return normalized
                else:
                    logger.error(f"Embedding list contains non-numeric values: {embedding}")
                    return None
                    
            elif isinstance(embedding, np.ndarray):
                # Convert numpy array to list
                return self._validate_and_normalize_embedding(embedding.tolist(), text)
                
            else:
                logger.error(f"Unexpected embedding type: {type(embedding)}")
                return None
                
        except Exception as e:
            logger.error(f"Error validating embedding: {e}")
            return None
    
    def _get_embedding_model_from_settings(self) -> Optional[str]:
        """Get embedding model from ecosystem settings JSON (Model Configuration tab)."""
        try:
            from modules.models import Ecosystem
            from modules.database import SessionLocal
            
            db = SessionLocal()
            try:
                # First try to get from current ecosystem settings JSON
                ecosystem = db.query(Ecosystem).filter(Ecosystem.id == self.ecosystem_id).first()
                if ecosystem and ecosystem.settings:
                    # Check capability_models.embedding first (has provider:model format)
                    model = ecosystem.settings.get('capability_models', {}).get('embedding')
                    if model:
                        return model
                    
                    # Fall back to model_config.embedding.model (may need provider prefix added)
                    model = ecosystem.settings.get('model_config', {}).get('embedding', {}).get('model')
                    if model:
                        # If model doesn't have provider prefix, try to add it
                        if ':' not in model:
                            provider = ecosystem.settings.get('model_config', {}).get('embedding', {}).get('provider')
                            if provider:
                                return f"{provider}:{model}"
                        return model
                
                # Fallback to system ecosystem settings
                if self.ecosystem_id != ADMIN_ECOSYSTEM_ID:
                    system_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
                    if system_ecosystem and system_ecosystem.settings:
                        # Check capability_models.embedding first
                        model = system_ecosystem.settings.get('capability_models', {}).get('embedding')
                        if model:
                            return model
                        
                        # Fall back to model_config.embedding.model
                        model = system_ecosystem.settings.get('model_config', {}).get('embedding', {}).get('model')
                        if model:
                            # If model doesn't have provider prefix, try to add it
                            if ':' not in model:
                                provider = system_ecosystem.settings.get('model_config', {}).get('embedding', {}).get('provider')
                                if provider:
                                    return f"{provider}:{model}"
                            return model
                
                return None
            finally:
                db.close()
                
        except Exception as e:
            logger.debug(f"Error getting embedding model from ecosystem settings: {e}")
            return None
    
    def _get_embedding_model_from_database(self) -> Optional[str]:
        """Get embedding model directly from database."""
        try:
            from modules.database import SessionLocal
            from modules.models import Ecosystem
            
            db = SessionLocal()
            try:
                # Get the admin ecosystem (ecosystem 1) settings
                admin_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
                if admin_ecosystem and admin_ecosystem.settings:
                    return admin_ecosystem.settings.get('default_model_embedding')
                return None
            finally:
                db.close()
        except Exception as e:
            logger.debug(f"Error getting embedding model from database: {e}")
            return None
    
    def _get_embedding_from_providers(
        self,
        text: str,
        model_name: str,
        request_metadata: Optional[Dict[str, Any]] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        workflow_execution_id: Optional[int] = None,
        skill_execution_id: Optional[int] = None,
    ) -> Optional[List[float]]:
        """
        Generate an embedding by trusting the configured provider:model selection.

        IMPORTANT:
        - Do NOT hardcode provider allowlists here.
        - Do NOT gate on capability detection here (it can be stale/incorrect).
        - Route through the unified client so provider/model request parameters
          from cascaded `model_config` (for example embedding dimensions) are
          preserved for every RAG embedding call.
        """
        provider_name = self._extract_provider_from_model(model_name)
        if not provider_name:
            raise ValueError(f"Embedding model must be in format 'provider:model' (got '{model_name}')")

        clean_model_name = model_name.split(":", 1)[1] if ":" in model_name else model_name

        logger.info("=== EMBEDDING GENERATION ATTEMPT ===")
        logger.info("Ecosystem: %s", self.ecosystem_id)
        logger.info("Provider: %s", provider_name)
        logger.info("Model: %s", clean_model_name)
        logger.info("Text length: %s", len(text))

        # Build a minimal cfg structure for the factory so it injects credentials + endpoints properly,
        # while forcing the embedding model to the user-selected model (not whatever is in provider defaults).
        from modules.providers.factory import get_llm_client

        cfg = {
            "providers": {
                provider_name: {
                    "embedding_model": clean_model_name,
                }
            },
            "providers_config": {
                provider_name: {
                    "enabled": True,
                }
            },
        }

        # Pass the resolved `agent_id` (instead of the previous hardcoded
        # None) so the unified client's own metering path records the
        # provider_call_attempt + UnifiedCostRecord with primary attribution.
        # Without this, every RAG / vector-search embedding through this
        # entry point wrote `agent_id=None` even when the caller had it.
        client = get_llm_client(
            provider_name,
            cfg,
            ecosystem_id=self.ecosystem_id,
            agent_id=agent_id,
            use_litellm=True,
        )
        if not hasattr(client, "embeddings"):
            raise RuntimeError(f"Provider '{provider_name}' client does not implement embeddings()")

        # Wrap in call_context so the litellm cost callback also sees the
        # attribution. The unified provider's embeddings() method already
        # opens its own call_context for the inner litellm.embedding() call,
        # but any other litellm.completion call that fanned out from this
        # block (e.g. a follow-on classifier) would otherwise lose
        # attribution. Setting it here is belt-and-suspenders.
        from modules.providers.litellm_cost_callback import call_context

        # The unified provider resolves the embedding model internally from
        # ecosystem config (model_config.embedding); embedding routing is an
        # ecosystem-level decision and is intentionally NOT caller-overridable
        # (see LiteLLMUnifiedProvider.embeddings). We therefore pass only the
        # attribution context the provider records (conversation / workflow /
        # skill / request_metadata) and NOT ``model`` — passing ``model`` made
        # this primary call raise TypeError on EVERY RAG embed (the unified
        # provider has no ``model`` kwarg), silently dropping to the bare
        # ``embeddings(text)`` fallback below, which loses cost attribution and
        # doubled the call attempts. The try/except is kept only as a defensive
        # last resort for a provider whose embeddings() rejects these kwargs.
        with call_context(
            ecosystem_id=self.ecosystem_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            workflow_execution_id=workflow_execution_id,
            skill_execution_id=skill_execution_id,
            operation=(request_metadata or {}).get("operation") or "vector.embedding",
            extra_metadata=request_metadata if isinstance(request_metadata, dict) else None,
        ):
            try:
                embedding = client.embeddings(
                    text,
                    conversation_id=conversation_id,
                    workflow_execution_id=workflow_execution_id,
                    skill_execution_id=skill_execution_id,
                    request_metadata=request_metadata,
                )
            except TypeError:
                embedding = client.embeddings(text)

        if not embedding:
            raise RuntimeError(f"Empty embedding returned (provider='{provider_name}' model='{clean_model_name}')")

        # Native provider clients do not record their own usage. LiteLLMUnifiedProvider does,
        # so avoid double-attributing RAG embedding costs when the unified path is active.
        if not bool(getattr(client, "records_own_embedding_usage", False)):
            self._record_embedding_cost(
                text=text,
                provider=provider_name,
                model_name=clean_model_name,
                agent_id=agent_id,
                conversation_id=conversation_id,
                workflow_execution_id=workflow_execution_id,
                skill_execution_id=skill_execution_id,
                request_metadata=request_metadata,
            )

        return embedding
    
    def _record_embedding_cost(
        self,
        text: str,
        provider: str,
        model_name: str,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        workflow_execution_id: Optional[int] = None,
        skill_execution_id: Optional[int] = None,
        request_metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """
        Record embedding cost to the unified cost service.

        This is called after each successful embedding generation to track costs
        that were previously invisible (RAG processing, memory search, etc.).

        Cost tracking is non-blocking - failures are logged but don't interrupt
        the embedding operation.
        """
        try:
            from modules.services.unified_cost_service import (
                UnifiedCostService,
                UsageRecord,
                MODALITY_EMBEDDING,
            )
            from modules.database import SessionLocal

            # Estimate token count for cost calculation
            token_count = _estimate_token_count(text)

            db = SessionLocal()
            try:
                cost_service = UnifiedCostService(db)
                metadata = {
                    "source": "vector_provider",
                    "text_length": len(text),
                    "estimated_tokens": token_count,
                }
                if isinstance(request_metadata, dict):
                    metadata.update(request_metadata)

                cost_service.record_usage(UsageRecord(
                    provider=provider,
                    model_name=model_name,
                    modality=MODALITY_EMBEDDING,
                    ecosystem_id=self.ecosystem_id,
                    input_tokens=token_count,
                    output_tokens=0,  # Embeddings don't have output tokens
                    agent_id=agent_id,
                    conversation_id=conversation_id,
                    workflow_execution_id=workflow_execution_id,
                    skill_execution_id=skill_execution_id,
                    request_metadata=metadata,
                ))
                db.commit()
                logger.debug(
                    f"Recorded embedding cost: provider={provider}, model={model_name}, "
                    f"tokens={token_count}, ecosystem_id={self.ecosystem_id}"
                )
            finally:
                db.close()

        except Exception as e:
            # Non-blocking: cost tracking failure shouldn't interrupt embedding operations
            logger.warning(f"Failed to record embedding cost: {e}")

    def _extract_provider_from_model(self, model_name: str) -> Optional[str]:
        """Extract provider name from model name (e.g., 'huggingface:intfloat/e5-large-v2' -> 'huggingface')."""
        try:
            # Provider prefix is REQUIRED for embeddings so we can route to the correct provider.
            # DO NOT hardcode provider allowlists here: providers are dynamic and configured via registry/settings.
            if ':' in model_name:
                provider_name = model_name.split(':', 1)[0].strip()
                return provider_name or None
            
            # If no provider prefix, require explicit provider specification
            logger.warning(
                "Model '%s' must include a provider prefix in the form 'provider:model'",
                model_name,
            )
            return None
            
        except Exception as e:
            logger.error(f"Error extracting provider from model name: {e}")
            return None
    
    def get_embeddings_batch(self, texts: List[str]) -> List[List[float]]:
        """Get embeddings for multiple texts."""
        try:
            # Get embedding model from connection config, fallback to user settings
            embedding_model = self.connection_config.get('embedding_model')
            if not embedding_model:
                # Try to get from user settings via API instead of hardcoded YAML
                embedding_model = self._get_embedding_model_from_settings()
                if not embedding_model:
                    raise ValueError("No embedding model configured. Please set the embedding model in the frontend settings.")
            
            logger.info(f"Generating batch embeddings using model: {embedding_model}")

            # Provider-agnostic: use the same routing as single embeddings.
            # (If a provider offers true batch APIs in the future, we can add that behind the provider client
            # without hardcoding providers here.)
            return [self.get_embedding(text) for text in texts]
            
            # No local fallback - tenants must use their own API endpoints
            logger.error(f"No suitable embedding provider found for model: {embedding_model}. Tenants must configure their own API endpoints.")
            raise ValueError(f"No suitable embedding provider found for model: {embedding_model}. Configure API keys for external providers.")
                
        except Exception as e:
            logger.error(f"Error generating embeddings batch: {e}")
            raise
    
    # (Legacy batch embedding helpers removed; batch embeddings delegate to get_embedding() per text.)
    
    def validate_connection(self) -> bool:
        """Validate connection to the vector DB."""
        try:
            health = self.health_check()
            return health.get('status') == 'healthy'
        except Exception as e:
            logger.error(f"Connection validation failed: {e}")
            return False
    
    def get_provider_info(self) -> Dict[str, Any]:
        """Get provider information."""
        return {
            "provider_name": self.__class__.__name__,
            "ecosystem_id": self.ecosystem_id,
            "connection_config": self.connection_config,
            "health_status": self.health_check()
        }

    # -------------------------------------------------------------------------
    # RAG Enhancement Capability Methods
    # -------------------------------------------------------------------------

    def supports_hybrid_search(self) -> bool:
        """
        Check if the provider natively supports hybrid search.

        Hybrid search combines vector similarity with keyword/BM25 search.
        Most providers don't support this natively, so we default to False
        and use PostgreSQL FTS as a fallback.

        Returns:
            True if native hybrid search is supported
        """
        return False

    def supports_bm25_index(self) -> bool:
        """
        Check if the provider supports BM25 indexing.

        BM25 is a ranking function used in full-text search.
        Most vector DBs don't support BM25 natively.

        Returns:
            True if BM25 indexing is supported
        """
        return False

    def supports_reranking(self) -> bool:
        """
        Check if the provider supports native reranking.

        Some providers (like Pinecone with Cohere) support integrated reranking.
        Default is False; we use LLM-based reranking as fallback.

        Returns:
            True if native reranking is supported
        """
        return False

    def supports_metadata_filtering(self) -> bool:
        """
        Check if the provider supports metadata filtering in queries.

        Most vector DBs support this, so default is True.

        Returns:
            True if metadata filtering is supported
        """
        return True

    def get_rag_capabilities(self) -> Dict[str, Any]:
        """
        Get a summary of RAG-related capabilities for this provider.

        Returns:
            Dict with capability flags and information
        """
        return {
            "hybrid_search": self.supports_hybrid_search(),
            "bm25_index": self.supports_bm25_index(),
            "reranking": self.supports_reranking(),
            "metadata_filtering": self.supports_metadata_filtering(),
            "provider_name": self.__class__.__name__,
        }

    def hybrid_search(
        self,
        collection_name: str,
        query: str,
        top_k: int = 5,
        alpha: float = 0.7,
        filters: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Perform hybrid search combining vector and keyword search.

        This is a provider-specific implementation. Override in subclasses
        for providers that support native hybrid search.

        Args:
            collection_name: Name of the collection to search
            query: Search query
            top_k: Number of results to return
            alpha: Weight for vector search (1-alpha for keyword)
            filters: Optional metadata filters

        Returns:
            List of search results with combined scores

        Raises:
            NotImplementedError: If provider doesn't support native hybrid search
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} does not support native hybrid search. "
            "Use RAGEnhancementService for hybrid search with PostgreSQL FTS fallback."
        ) 