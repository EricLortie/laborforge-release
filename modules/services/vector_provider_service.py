"""
Vector Provider Service
Centralized service for vector provider management and lookup.

This service consolidates all vector provider lookup logic that was previously
duplicated across multiple modules.
"""

import logging
from typing import Optional, Dict, Any, List
from sqlalchemy.orm import Session
from datetime import datetime, timezone
from functools import lru_cache
from threading import Lock

from modules.models import EcosystemVectorProvider, EcosystemVectorCollection, ProviderModel
from modules.providers.vector_factory import VectorProviderFactory
from modules.constants import ADMIN_ECOSYSTEM_ID

# Hardcoded fallback thresholds for known embedding models.
# These are used when ProviderModel catalog doesn't have the model yet.
# Based on 2025-2026 research: text-embedding-3-* models produce lower scores than ada-002.
# See: https://github.com/microsoft/kernel-memory/discussions/542
MODEL_THRESHOLD_DEFAULTS = {
    # OpenAI models (via any provider route)
    "text-embedding-3-small": 0.45,
    "text-embedding-3-large": 0.40,
    "text-embedding-ada-002": 0.70,
    # Voyage AI (higher quality, can use higher threshold)
    "voyage-3": 0.55,
    "voyage-3-large": 0.55,
    "voyage-3-lite": 0.50,
    # Cohere
    "embed-english-v3.0": 0.50,
    "embed-multilingual-v3.0": 0.50,
    # Sentence transformers / local
    "all-MiniLM-L6-v2": 0.50,
    "all-mpnet-base-v2": 0.50,
    "e5-large-v2": 0.50,
    "bge-large-en-v1.5": 0.50,
}

# Default threshold when model is unknown
DEFAULT_SIMILARITY_THRESHOLD = 0.50

logger = logging.getLogger(__name__)

# Global provider instance cache with thread safety
# Key: (ecosystem_id, provider_name, model_name)
# Value: provider instance
_provider_cache = {}
_provider_cache_lock = Lock()

# Global embedding-dimension cache with thread safety.
# Key: (ecosystem_id, embedding_model)   Value: dimension (int)
#
# Embedding dimension is intrinsic to (ecosystem, model) and never changes at
# runtime, so it is safe to cache process-wide. This MUST be module-level, not a
# per-instance dict: a fresh VectorProviderService is constructed for EVERY
# document, so an instance cache made the "at most once per (ecosystem, model)
# pair per process" dim-probe promised in _get_embedding_dimension actually fire
# once PER DOCUMENT — re-embedding a probe token through the backbone on every
# doc. Under a vectorization burst (reset convergence) that both saturated the
# embedding provider and became a transient failure point: a probe that lost the
# race for the busy backbone returned no dimension, get_or_create_collection then
# returned None, and the whole document failed ("Failed to get or create
# collection"). Caching across instances collapses N probes back to 1.
_dimension_cache_global = {}
_dimension_cache_lock = Lock()


class VectorProviderService:
    """Centralized service for vector provider management."""
    
    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id

    def _get_cached_dimension(self, embedding_model: str) -> Optional[int]:
        """Read the process-wide cached embedding dimension for this (ecosystem, model)."""
        with _dimension_cache_lock:
            return _dimension_cache_global.get((self.ecosystem_id, embedding_model))

    def _set_cached_dimension(self, embedding_model: str, dimension: int) -> None:
        """Populate the process-wide embedding-dimension cache (idempotent; the
        value is deterministic per (ecosystem, model), so a benign double-write
        from two threads that both missed the cache is harmless)."""
        with _dimension_cache_lock:
            _dimension_cache_global[(self.ecosystem_id, embedding_model)] = dimension

    def _get_configured_embedding_dimension(self, embedding_model: str) -> Optional[int]:
        """Return explicit configured embedding dimensions for this model, if any."""
        try:
            from modules.cascading_config import CascadingConfigManager

            settings = CascadingConfigManager(self.db).get_all_settings_for_ecosystem(self.ecosystem_id)
            model_config = settings.get("model_config", {}) if isinstance(settings, dict) else {}
            embedding_config = model_config.get("embedding") or model_config.get("embeddings") or {}
            if not isinstance(embedding_config, dict):
                return None

            provider = embedding_config.get("provider")
            model = embedding_config.get("model")
            if not provider or not model:
                return None

            configured_model = f"{provider}:{model}"
            if configured_model != embedding_model:
                return None

            configured_dimensions = (
                embedding_config.get("dimensions")
                if embedding_config.get("dimensions") is not None
                else embedding_config.get("dimension")
            )
            if configured_dimensions is None:
                return None

            dimension = int(configured_dimensions)
            if dimension <= 0:
                return None

            return dimension
        except (TypeError, ValueError):
            logger.warning(
                "Invalid configured embedding dimension for model %s in ecosystem %s",
                embedding_model,
                self.ecosystem_id,
            )
            return None
        except Exception as e:
            logger.warning(
                "Failed to read configured embedding dimension for model %s in ecosystem %s: %s",
                embedding_model,
                self.ecosystem_id,
                e,
            )
            return None
    
    def _get_cached_provider_instance(self, provider_name: str, model_name: str = None):
        """
        Get or create a cached provider instance for dimension detection.
        
        Caches instances globally to avoid repeated initialization overhead.
        Thread-safe with lock protection.
        """
        cache_key = (self.ecosystem_id, provider_name, model_name or 'default')
        
        # Check cache first (without lock for performance)
        if cache_key in _provider_cache:
            logger.debug(f"Using cached provider instance for {provider_name}")
            return _provider_cache[cache_key]
        
        # Need to create new instance - acquire lock
        with _provider_cache_lock:
            # Double-check after acquiring lock
            if cache_key in _provider_cache:
                return _provider_cache[cache_key]
            
            # Create new instance
            try:
                from modules.providers.factory import get_llm_client
                from modules.cascading_config import CascadingConfigManager
                
                config_manager = CascadingConfigManager(self.db)
                provider_config = config_manager.get_provider_config(self.ecosystem_id, provider_name)

                # Normalize config keys for client constructors.
                # Some configs (esp. YAML-seeded provider configs) use default_* keys, while
                # factory clients expect {chat_model, embedding_model, reasoning_model}.
                if isinstance(provider_config, dict):
                    try:
                        provider_config = dict(provider_config)
                        if model_name:
                            # For embedding dimension probing we must force the *target* embedding model,
                            # not the provider's default.
                            provider_config["embedding_model"] = model_name
                        else:
                            provider_config["embedding_model"] = provider_config.get("embedding_model") or provider_config.get("default_embedding_model")

                        provider_config["chat_model"] = provider_config.get("chat_model") or provider_config.get("default_chat_model")
                        provider_config["reasoning_model"] = provider_config.get("reasoning_model") or provider_config.get("default_reasoning_model")
                    except Exception:
                        # Best-effort; do not fail provider creation due to normalization.
                        pass
                
                # Create a complete config for the provider
                # Handle different config structures - some have config_data.base_url, others have direct base_url
                endpoint = None
                if provider_config:
                    if isinstance(provider_config, dict):
                        endpoint = (
                            provider_config.get('config_data', {}).get('base_url') or
                            provider_config.get('base_url') or
                            provider_config.get('connection_config', {}).get('base_url')
                        )

                cfg = {
                    "providers_config": {
                        provider_name: {
                            "enabled": True,
                            "endpoint": endpoint
                        }
                    },
                    "providers": {
                        provider_name: provider_config or {}
                    }
                }
                
                # IMPORTANT: For embeddings/dimension detection we want the direct provider client,
                # not a LiteLLM wrapper, so we can call the provider-native embeddings API.
                provider = get_llm_client(provider_name, cfg, self.ecosystem_id, use_litellm=False)
                
                if provider:
                    # Cache the instance
                    _provider_cache[cache_key] = provider
                    logger.info(f"Cached new provider instance for {provider_name} (cache size: {len(_provider_cache)})")
                    return provider
                else:
                    logger.error(f"Failed to create provider instance for {provider_name}")
                    raise RuntimeError(f"Failed to create provider instance for {provider_name}")
                    
            except Exception as e:
                logger.error(f"Error creating provider instance for {provider_name}: {e}")
                raise
    
    def get_default_provider(self) -> Optional[EcosystemVectorProvider]:
        """Get the default vector provider for the ecosystem."""
        try:
            provider = self.db.query(EcosystemVectorProvider).filter(
                EcosystemVectorProvider.ecosystem_id == self.ecosystem_id,
                EcosystemVectorProvider.is_default == True
            ).first()
            
            if provider:
                logger.debug(f"Found default vector provider: {provider.provider_name} (ID: {provider.id})")
                return provider
            
            logger.warning(f"No default vector provider found for ecosystem {self.ecosystem_id}")
            return None
            
        except Exception as e:
            logger.error(f"Error getting default vector provider: {e}")
            return None
    
    def get_active_provider(self) -> Optional[EcosystemVectorProvider]:
        """Get the active provider with inheritance from public providers."""
        try:
            # 1. Check ecosystem-specific default provider
            provider = self.get_default_provider()
            if provider:
                return provider
            
            # 2. Check any active provider in this ecosystem
            provider = self.db.query(EcosystemVectorProvider).filter(
                EcosystemVectorProvider.ecosystem_id == self.ecosystem_id,
                EcosystemVectorProvider.is_active == True
            ).first()
            
            if provider:
                logger.info(f"Using fallback active provider: {provider.provider_name} (ID: {provider.id})")
                return provider
            
            # 3. Check public providers from Admin Ecosystem (inheritance)
            if self.ecosystem_id != ADMIN_ECOSYSTEM_ID:  # Don't inherit from ourselves
                public_provider = self.db.query(EcosystemVectorProvider).filter(
                    EcosystemVectorProvider.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                    EcosystemVectorProvider.is_public == True,
                    EcosystemVectorProvider.is_active == True
                ).first()

                if public_provider:
                    logger.info(f"Using public provider {public_provider.provider_name} from Admin Ecosystem")
                    return public_provider
            
            logger.error(f"No active vector provider found for ecosystem {self.ecosystem_id}")
            return None
            
        except Exception as e:
            logger.error(f"Error getting active vector provider: {e}")
            return None
    
    def get_provider_instance(self, provider: EcosystemVectorProvider) -> Optional[Any]:
        """Get a vector provider instance from the factory."""
        try:
            if not provider.connection_config:
                logger.error(f"Provider {provider.provider_name} has no connection configuration")
                return None
            
            vector_provider = VectorProviderFactory.get_provider(
                provider.provider_name,
                self.ecosystem_id,
                provider.connection_config
            )
            
            return vector_provider
            
        except Exception as e:
            logger.error(f"Error creating vector provider instance: {e}")
            return None
    
    def get_or_create_collection(
        self,
        collection_name: str = None,
        embedding_model: str = None,
        provider_name: str = None,
        agent_id: Optional[int] = None
        # NOTE: conversation_id parameter removed in 2-tier collection refactoring.
        # Chat uploads now use agent collections with conversation_id in document metadata.
    ) -> Optional[EcosystemVectorCollection]:
        """Get existing collection or create new one with correct dimensions.

        With 2-tier architecture, there are only two collection types:
        - Ecosystem: agent_id=None (shared content)
        - Agent: agent_id=<id> (agent knowledge + chat uploads with conversation_id in metadata)
        """
        try:
            # Defensive: callers sometimes pass optional ids through JSON or query params where
            # missing values can become the literal string "None". Never allow that to reach
            # SQLAlchemy integer comparisons/inserts (Postgres will raise InvalidTextRepresentation).
            def _coerce_optional_int(value: Any, label: str) -> Optional[int]:
                if value is None:
                    return None
                if isinstance(value, bool):
                    return int(value)
                if isinstance(value, int):
                    return value
                if isinstance(value, str):
                    raw = value.strip()
                    lowered = raw.lower()
                    if lowered in ("", "none", "null", "undefined"):
                        return None
                    try:
                        return int(raw)
                    except Exception:
                        logger.warning("Invalid %s value '%s' (expected int/None); treating as None", label, value)
                        return None
                try:
                    return int(value)
                except Exception:
                    logger.warning("Invalid %s value '%s' (expected int/None); treating as None", label, value)
                    return None

            agent_id = _coerce_optional_int(agent_id, "agent_id")

            # Get provider
            provider = self.get_active_provider()
            if not provider:
                logger.error(f"No vector provider available for ecosystem {self.ecosystem_id}")
                return None
            
            # If no collection name specified, generate one
            if not collection_name:
                # Generate a dynamic collection name based on embedding model and agent
                # NOTE: conversation_id no longer creates separate collections (2-tier architecture)
                collection_name = self._generate_collection_name(embedding_model, agent_id)
                logger.info(f"Generated dynamic collection name: {collection_name} for embedding model: {embedding_model}, agent: {agent_id}")
            
            # Check if collection exists and has compatible dimensions
            logger.info(f"Looking for existing collection: {collection_name} in ecosystem {self.ecosystem_id}")
            
            # Debug: List all existing collections for this ecosystem
            all_collections = self.db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.ecosystem_id == self.ecosystem_id
            ).all()
            logger.info(f"Existing collections in ecosystem {self.ecosystem_id}:")
            for col in all_collections:
                logger.info(f"  - {col.collection_name} (dimension: {col.embedding_dimension}, ID: {col.id})")
            
            # Look for collection with matching name and context.
            #
            # 2-tier architecture: Collections are scoped by agent_id only.
            # - Ecosystem collection: agent_id=None
            # - Agent collection: agent_id=<id>
            # Conversation-specific content uses metadata filtering on EcosystemDocument,
            # not separate collections.
            query = self.db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.ecosystem_id == self.ecosystem_id,
                EcosystemVectorCollection.collection_name == collection_name,
            )

            if agent_id is not None:
                query = query.filter(EcosystemVectorCollection.agent_id == agent_id)
            else:
                query = query.filter(EcosystemVectorCollection.agent_id.is_(None))

            matches = query.order_by(EcosystemVectorCollection.id.asc()).all()
            collection = matches[0] if matches else None

            # Best-effort cleanup: if we have duplicate rows for the same logical collection,
            # keep the first and remove empty duplicates.
            if len(matches) > 1:
                try:
                    duplicates = matches[1:]
                    deletable = [
                        c for c in duplicates
                        if (getattr(c, "document_count", 0) or 0) == 0 and (getattr(c, "total_tokens", 0) or 0) == 0
                    ]
                    if deletable:
                        for c in deletable:
                            self.db.delete(c)
                        self.db.commit()
                        logger.warning(
                            "Deleted %d duplicate vector collection rows for %s (ecosystem_id=%s)",
                            len(deletable),
                            collection_name,
                            self.ecosystem_id,
                        )
                except Exception:
                    self.db.rollback()
            
            if collection:
                logger.info(f"=== COLLECTION VALIDATION DEBUG ===")
                logger.info(f"Found existing collection: {collection.collection_name}")
                logger.info(f"Existing collection dimension: {collection.embedding_dimension}")
                logger.info(f"Embedding model: {embedding_model}")
                
                # Validate that the existing collection has the correct dimensions
                expected_dimension = self._get_embedding_dimension(embedding_model)
                logger.info(f"Expected dimension: {expected_dimension}")
                
                if expected_dimension and collection.embedding_dimension != expected_dimension:
                    logger.warning(f"=== DIMENSION MISMATCH DETECTED ===")
                    logger.warning(f"Collection {collection.collection_name} has dimension {collection.embedding_dimension} but model {embedding_model} requires {expected_dimension}")
                    logger.warning(f"Deleting incompatible collection and creating new one")
                    logger.info(f"=== COLLECTION VALIDATION DEBUG END ===")
                    
                    # Delete the incompatible collection from both database and ChromaDB
                    try:
                        # Delete from ChromaDB
                        vector_provider = self._get_vector_provider()
                        if vector_provider:
                            logger.info(f"=== DELETING INCOMPATIBLE CHROMADB COLLECTION ===")
                            logger.info(f"Collection name: {collection.collection_name}")
                            logger.info(f"Database dimension: {collection.embedding_dimension}")
                            logger.info(f"Expected dimension: {expected_dimension}")
                            
                            vector_provider.delete_collection(collection.collection_name)
                            logger.info(f"Deleted incompatible collection {collection.collection_name} from ChromaDB")
                        else:
                            logger.error(f"Could not get vector provider to delete ChromaDB collection")
                        
                        # Delete from database
                        logger.info(f"=== DELETING INCOMPATIBLE DATABASE COLLECTION ===")
                        logger.info(f"Collection ID: {collection.id}")
                        logger.info(f"Collection name: {collection.collection_name}")
                        
                        self.db.delete(collection)
                        self.db.commit()
                        logger.info(f"Deleted incompatible collection {collection.collection_name} from database")
                        
                        # Create a new collection with correct dimensions
                        logger.info(f"=== CREATING NEW COLLECTION WITH CORRECT DIMENSIONS ===")
                        logger.info(f"Collection name: {collection_name}")
                        logger.info(f"Expected dimension: {expected_dimension}")
                        logger.info(f"Embedding model: {embedding_model}")
                        
                        collection = self._create_collection_dynamically(collection_name, embedding_model, provider, agent_id)
                        if collection:
                            logger.info(f"=== NEW COLLECTION CREATION SUCCESS ===")
                            logger.info(f"Created new collection with correct dimensions: {collection.collection_name} (ID: {collection.id})")
                            logger.info(f"New collection dimension: {collection.embedding_dimension}")
                            return collection
                        else:
                            logger.error(f"=== NEW COLLECTION CREATION FAILED ===")
                            logger.error(f"Failed to create new collection after deleting incompatible one")
                            return None
                            
                    except Exception as e:
                        logger.error(f"=== INCOMPATIBLE COLLECTION HANDLING FAILED ===")
                        logger.error(f"Error handling incompatible collection: {e}")
                        logger.error(f"Exception type: {type(e).__name__}")
                        import traceback
                        logger.error(f"Traceback: {traceback.format_exc()}")
                        return None
                
                # Collection has correct dimensions, we can reuse it
                logger.info(f"Found existing collection: {collection.collection_name} (ID: {collection.id}, dimension: {collection.embedding_dimension})")
                return collection
            
            # Collection doesn't exist - create it with proper dimensions
            collection = self._create_collection_dynamically(collection_name, embedding_model, provider, agent_id)
            if collection:
                logger.info(f"Created new collection: {collection.collection_name} (ID: {collection.id})")
                return collection
            
            logger.error(f"Failed to create collection '{collection_name}' for ecosystem {self.ecosystem_id}")
            return None
            
        except Exception as e:
            logger.error(f"Error getting/creating collection: {e}")
            raise
    
    def get_or_create_ecosystem_collection_for_dimension(
        self,
        dimension: int,
        embedding_model: Optional[str] = None,
        provider: Optional[EcosystemVectorProvider] = None,
    ) -> Optional[EcosystemVectorCollection]:
        """Find or create the ecosystem-wide (``is_agent_specific=False``) collection
        for a KNOWN embedding dimension, WITHOUT probing the embedding provider.

        ``get_or_create_collection`` resolves the dimension by calling the embedding
        provider (``_get_embedding_dimension``), which fails when the embedding
        backbone is down or out of credits. The misrouted-vector remediation must run
        in exactly that situation — it relocates already-stored vectors and never
        re-embeds — so it needs to resolve the target collection purely from the
        dimension it already knows (the source collection's ``embedding_dimension``).

        The collection name follows the same ecosystem-tier convention as
        ``_generate_collection_name`` (``eco_{ecosystem_id}_{dim}d``), and
        ``_create_collection_dynamically`` extracts the dimension from that name
        rather than probing, so no embedding call is made.
        """
        if not isinstance(dimension, int) or dimension <= 0:
            logger.error("Invalid dimension %r for ecosystem collection resolution", dimension)
            return None

        if provider is None:
            provider = self.get_active_provider()
        if not provider:
            logger.error(f"No vector provider available for ecosystem {self.ecosystem_id}")
            return None

        collection_name = f"eco_{self.ecosystem_id}_{dimension}d"

        existing = (
            self.db.query(EcosystemVectorCollection)
            .filter(
                EcosystemVectorCollection.ecosystem_id == self.ecosystem_id,
                EcosystemVectorCollection.collection_name == collection_name,
                EcosystemVectorCollection.agent_id.is_(None),
            )
            .order_by(EcosystemVectorCollection.id.asc())
            .first()
        )
        if existing:
            return existing

        # Not present yet — create the row + physical collection from the known
        # dimension (parsed out of collection_name, no embedding probe).
        return self._create_collection_dynamically(
            collection_name,
            embedding_model=embedding_model,
            provider=provider,
            agent_id=None,
        )

    def _get_vector_provider(self):
        """Get the vector provider instance for this ecosystem."""
        try:
            provider_record = self.get_active_provider()
            if not provider_record:
                logger.error(f"No vector provider found for ecosystem {self.ecosystem_id}")
                return None
            
            return self.get_provider_instance(provider_record)
        except Exception as e:
            logger.error(f"Error getting vector provider: {e}")
            return None
    
    def _get_embedding_dimension(self, embedding_model: str) -> Optional[int]:
        """Get the embedding dimension for a given model by actually testing it."""
        try:
            if not embedding_model:
                logger.error("No embedding model provided for dimension detection")
                return None

            configured_dimension = self._get_configured_embedding_dimension(embedding_model)
            if configured_dimension:
                self._set_cached_dimension(embedding_model, configured_dimension)
                logger.info(
                    "Using configured embedding dimension %s for %s in ecosystem %s",
                    configured_dimension,
                    embedding_model,
                    self.ecosystem_id,
                )
                return configured_dimension

            # Check cache first (process-wide; survives the per-document service churn)
            cached_dimension = self._get_cached_dimension(embedding_model)
            if cached_dimension is not None:
                logger.info(f"Using cached dimension {cached_dimension} for {embedding_model}")
                return cached_dimension
            
            # Extract provider and model name.
            # embedding_model format is typically "provider:model" (e.g., "openrouter:qwen/...").
            if ':' in embedding_model:
                provider_name, model_name = embedding_model.split(':', 1)
            else:
                provider_name, model_name = 'huggingface', embedding_model
            
            logger.info(f"=== DIMENSION DETECTION DEBUG ===")
            logger.info(f"Full embedding model: {embedding_model}")
            logger.info(f"Provider name: {provider_name}")
            logger.info(f"Model name: {model_name}")
            logger.info(f"Ecosystem ID: {self.ecosystem_id}")
            
            # Try to get the provider instance to test the model (using cache)
            try:
                provider = self._get_cached_provider_instance(provider_name, model_name)

                if provider:
                    logger.info(f"Successfully created provider instance: {type(provider)}")
                    logger.info(f"Provider has get_embedding_dimension: {hasattr(provider, 'get_embedding_dimension')}")

                    if hasattr(provider, 'get_embedding_dimension'):
                        # Ensure the provider is configured to use the target embedding model for probing.
                        # Many provider clients use self.embedding_model internally.
                        try:
                            if hasattr(provider, "embedding_model") and model_name:
                                setattr(provider, "embedding_model", model_name)
                        except Exception:
                            pass

                        logger.info(f"Calling get_embedding_dimension with model: {model_name}")
                        dimension = provider.get_embedding_dimension(model_name)
                        logger.info(f"Dimension detection result: {dimension}")

                        if dimension:
                            # Cache the result
                            self._set_cached_dimension(embedding_model, dimension)
                            logger.info(f"Successfully detected embedding dimension {dimension} for {embedding_model}")
                            logger.info(f"=== DIMENSION DETECTION SUCCESS ===")
                            return dimension
                        else:
                            logger.info(
                                "Legacy provider.get_embedding_dimension returned None for %s; "
                                "falling back to EmbeddingService probe.",
                                embedding_model,
                            )
                    else:
                        logger.info(
                            "Provider %s lacks get_embedding_dimension; falling back to "
                            "EmbeddingService probe for %s.",
                            provider_name, embedding_model,
                        )
                else:
                    logger.info(
                        "Provider instance unavailable for %s; falling back to "
                        "EmbeddingService probe for %s.",
                        provider_name, embedding_model,
                    )

                # Fallback: ask EmbeddingService for a single embedding and
                # use its actual length. This works for any model where the
                # platform has a configured embedding pipeline (which is the
                # exact condition under which we need the dim downstream),
                # and it's the most robust dim source — the value comes from
                # the live model, not a stale catalog.
                #
                # The probe text is a single short token so the embedding
                # call is cheap (~1.5s on bge-m3 / Ollama, <100ms on cloud
                # providers). Result is cached so this fires at most once
                # per (ecosystem, model) pair per process.
                from modules.services.embedding_service import EmbeddingService
                emb_result = EmbeddingService(self.db).embed(
                    "dim-probe",
                    ecosystem_id=self.ecosystem_id,
                    operation="dim_probe",
                )
                if emb_result.ok and emb_result.dim:
                    self._set_cached_dimension(embedding_model, emb_result.dim)
                    logger.info(
                        "EmbeddingService probe detected dimension %d for %s "
                        "(via %s); cached.",
                        emb_result.dim, embedding_model, emb_result.model,
                    )
                    logger.info("=== DIMENSION DETECTION SUCCESS (via EmbeddingService probe) ===")
                    return emb_result.dim

                logger.warning(
                    "EmbeddingService probe also could not determine dim for %s "
                    "(degraded=%s, reason=%s).",
                    embedding_model, emb_result.degraded, emb_result.reason,
                )
                logger.info("=== DIMENSION DETECTION FAILED ===")
                return None
                    
            except ImportError as e:
                logger.warning(f"ProviderFactory not available, cannot detect dimensions for {embedding_model}: {e}")
                logger.info(f"=== DIMENSION DETECTION FAILED ===")
                return None
            except Exception as e:
                logger.warning(
                    "Error probing embedding dimension via provider %s for model %s: %s",
                    provider_name,
                    model_name,
                    e,
                )
                logger.info(f"=== DIMENSION DETECTION FAILED ===")
                try:
                    from modules.providers.llm_errors import (
                        LLMBudgetError,
                        LLMAuthenticationError,
                        LLMRateLimitedError,
                        LLMTransientError,
                    )
                    from modules.services.provider_health_service import ProviderHealthService

                    error_type = None
                    retry_after_s = getattr(e, "retry_after_s", None)

                    if isinstance(e, LLMBudgetError):
                        error_type = "budget"
                    elif isinstance(e, LLMAuthenticationError):
                        error_type = "auth"
                    elif isinstance(e, LLMRateLimitedError):
                        error_type = "rate_limited"
                    elif isinstance(e, LLMTransientError):
                        error_type = "transient"
                    else:
                        message = str(e)
                        from modules.providers.credit_exhaustion_signals import (
                            error_message_indicates_provider_credit_exhaustion,
                        )

                        if error_message_indicates_provider_credit_exhaustion(message):
                            error_type = "budget"
                        elif any(token in message for token in ("authentication", "unauthorized", "forbidden", "401", "403", "api key")):
                            error_type = "auth"
                        elif any(token in message for token in ("rate limit", "too many requests", "429")):
                            error_type = "rate_limited"
                        elif any(token in message for token in ("timeout", "connection", "service unavailable", "502", "503", "504")):
                            error_type = "transient"

                    if error_type and provider_name:
                        ProviderHealthService(self.db).record_call(
                            provider=provider_name,
                            model=model_name,
                            ecosystem_id=self.ecosystem_id,
                            success=False,
                            error_type=error_type,
                            error_message=str(e)[:500],
                            retry_after_s=retry_after_s,
                        )
                except Exception:
                    logger.debug("Failed to record dimension-detection provider error", exc_info=True)
                raise
            
        except Exception as e:
            logger.error(f"Error getting embedding dimension for {embedding_model}: {e}")
            logger.info(f"=== DIMENSION DETECTION FAILED ===")
            raise
    
    def _generate_collection_name(self, embedding_model: str = None, agent_id: Optional[int] = None) -> str:
        """Generate a collection name based on embedding dimensions and optionally agent ID.

        2-tier architecture naming:
        - Ecosystem: eco_{ecosystem_id}_{dim}d
        - Agent: eco_{ecosystem_id}_agent_{agent_id}_{dim}d

        NOTE: conversation_id no longer creates separate collections. Chat uploads use
        agent collections with conversation_id stored in document metadata for filtering.
        """
        try:
            if not embedding_model:
                # Use default embedding model from ecosystem settings.
                # Do NOT hardcode a fallback model; if it's not configured, we must fail clearly.
                from modules.cascading_config import CascadingConfigManager
                config_manager = CascadingConfigManager(self.db)
                embedding_model = config_manager.get_vector_setting(
                    self.ecosystem_id, 'default_embedding_model', None
                )

            if not embedding_model:
                raise ValueError(
                    "No default embedding model configured for this ecosystem. "
                    "Configure it in Settings → Model Configuration → Embedding."
                )

            # Get the embedding dimension for this model
            dimension = self._get_embedding_dimension(embedding_model)

            if dimension is None:
                # If we can't detect dimensions, we can't create a proper collection name
                logger.error(f"Cannot generate collection name: unable to detect dimensions for {embedding_model}")
                raise ValueError(f"Cannot detect embedding dimensions for model {embedding_model}. Please ensure the model is properly configured and accessible.")

            if agent_id:
                # Agent-specific collection: eco_{ecosystem_id}_agent_{agent_id}_{dim}d
                collection_name = f"eco_{self.ecosystem_id}_agent_{agent_id}_{dimension}d"
                logger.info(f"Generated agent collection name '{collection_name}' for dimension {dimension} and agent {agent_id}")
            else:
                # Ecosystem-level collection: eco_{ecosystem_id}_{dim}d
                collection_name = f"eco_{self.ecosystem_id}_{dimension}d"
                logger.info(f"Generated ecosystem collection name '{collection_name}' for dimension {dimension}")

            return collection_name

        except Exception as e:
            logger.error(f"Error generating collection name: {e}")
            raise  # Re-raise the exception instead of using hardcoded fallback
    
    def _create_collection_dynamically(
        self,
        collection_name: str,
        embedding_model: str = None,
        provider: EcosystemVectorProvider = None,
        agent_id: Optional[int] = None
        # NOTE: conversation_id parameter removed in 2-tier collection refactoring.
        # Chat uploads use agent collections with conversation_id in document metadata.
    ) -> Optional[EcosystemVectorCollection]:
        """Create a new collection with proper dimensions and configuration.

        2-tier architecture:
        - Ecosystem collections: agent_id=None
        - Agent collections: agent_id=<id>
        """
        try:
            from modules.provider_isolation import get_provider_isolation_profile

            if not provider:
                provider = self.get_active_provider()
                if not provider:
                    logger.error(f"No vector provider available for ecosystem {self.ecosystem_id}")
                    return None

            from modules.models import Ecosystem

            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == self.ecosystem_id).first()
            isolation_profile = get_provider_isolation_profile(ecosystem or "unknown", ecosystem_id=self.ecosystem_id)

            # Determine embedding dimensions
            if not embedding_model:
                from modules.cascading_config import CascadingConfigManager
                config_manager = CascadingConfigManager(self.db)
                embedding_model = config_manager.get_vector_setting(
                    self.ecosystem_id, 'default_embedding_model', None
                )

            if not embedding_model:
                raise ValueError(
                    "No default embedding model configured for this ecosystem. "
                    "Configure it in Settings → Model Configuration → Embedding."
                )

            # Extract dimensions from collection name
            # New format: eco_{ecosystem_id}_{dim}d or eco_{ecosystem_id}_agent_{agent_id}_{dim}d
            # Legacy format: collection_{dim}d or collection_{dim}d_agent_{id}
            import re
            dimension = None

            # Try new format first: eco_X_Y_Zd or eco_X_Zd
            new_format_match = re.search(r'(\d+)d$', collection_name)
            if new_format_match:
                dimension = int(new_format_match.group(1))
            # Try legacy format: collection_Xd...
            elif collection_name.startswith("collection_") and "d" in collection_name:
                try:
                    dimension_part = collection_name.split("_")[1]
                    dimension = int(dimension_part.replace("d", ""))
                except (ValueError, IndexError):
                    pass

            if dimension is None:
                logger.error(f"Cannot extract dimension from collection name: {collection_name}")
                raise ValueError(f"Invalid collection name format: {collection_name}")

            # Create collection record
            from modules.models import EcosystemVectorCollection
            collection = EcosystemVectorCollection(
                ecosystem_id=self.ecosystem_id,
                provider_id=provider.id,
                collection_name=collection_name,
                description=f"Auto-created collection for {embedding_model} (dimension: {dimension})",
                embedding_dimension=dimension,
                distance_metric='cosine',
                index_type='hnsw',
                metadata_schema={},
                document_count=0,
                total_tokens=0,
                storage_size_bytes=0,
                collection_metadata={
                    "auto_created": True,
                    "embedding_model": embedding_model,
                    "provider_name": provider.provider_name,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "data_plane": isolation_profile.data_plane,
                    "surface_scope": isolation_profile.surface,
                    "namespace_prefix": isolation_profile.vector_namespace,
                },
                auto_created=True,
                created_for_model=embedding_model,
                created_for_provider=provider.provider_name,
                agent_id=agent_id,
                is_agent_specific=agent_id is not None
            )
            
            self.db.add(collection)
            self.db.flush()  # Get the ID
            
            # Create the collection in the actual vector database
            vector_provider = self.get_provider_instance(provider)
            if vector_provider:
                logger.info(f"=== VECTOR PROVIDER COLLECTION CREATION ===")
                logger.info(f"Provider: {provider.provider_name}")
                logger.info(f"Collection name: {collection_name}")
                logger.info(f"Dimension: {dimension}")
                logger.info(f"Provider instance: {type(vector_provider)}")
                
                success = vector_provider.create_collection(collection_name, dimension, 'cosine')
                if not success:
                    logger.error(f"=== VECTOR PROVIDER COLLECTION CREATION FAILED ===")
                    logger.error(f"Failed to create collection '{collection_name}' in vector database")
                    logger.error(f"Provider: {provider.provider_name}")
                    logger.error(f"Dimension: {dimension}")
                    self.db.rollback()
                    return None
                else:
                    logger.info(f"=== VECTOR PROVIDER COLLECTION CREATION SUCCESS ===")
                    logger.info(f"Successfully created collection '{collection_name}' in vector database")
            
            logger.info(f"Successfully created collection '{collection_name}' with dimension {dimension}")

            # Emit timeline event (best-effort). This will also commit the collection row.
            try:
                from modules.timeline.emitters import emit_vector_event
                emit_vector_event(
                    db=self.db,
                    ecosystem_id=self.ecosystem_id,
                    agent_id=agent_id,
                    operation_type="collection_created",
                    metadata={
                        "ecosystem_id": self.ecosystem_id,
                        "agent_id": agent_id,
                        "collection_id": collection.id,
                        "collection_name": collection.collection_name,
                        "embedding_dimension": collection.embedding_dimension,
                        "provider_name": provider.provider_name if provider else None,
                        "created_for_model": embedding_model,
                        "status": "completed",
                    },
                    duration_ms=None,
                    include_snapshot=False,
                )
            except Exception as e:
                logger.debug("Could not emit timeline event for collection creation: %s", e)

            return collection
            
        except Exception as e:
            logger.error(f"Error creating collection dynamically: {e}")
            self.db.rollback()
            return None
    
    def list_providers(self) -> List[Dict[str, Any]]:
        """List all vector providers for the ecosystem."""
        try:
            providers = self.db.query(EcosystemVectorProvider).filter(
                EcosystemVectorProvider.ecosystem_id == self.ecosystem_id
            ).all()
            
            return [
                {
                    "id": p.id,
                    "provider_name": p.provider_name,
                    "is_default": p.is_default,
                    "is_active": p.is_active,
                    "is_public": p.is_public,
                    "has_config": bool(p.connection_config),
                    "embedding_model": p.embedding_model,
                    "chunk_size": p.chunk_size,
                    "chunk_overlap": p.chunk_overlap
                }
                for p in providers
            ]
            
        except Exception as e:
            logger.error(f"Error listing vector providers: {e}")
            return []
    
    def set_default_provider(self, provider_id: int) -> bool:
        """Set a provider as the default for the ecosystem."""
        try:
            # Clear existing default
            self.db.query(EcosystemVectorProvider).filter(
                EcosystemVectorProvider.ecosystem_id == self.ecosystem_id,
                EcosystemVectorProvider.is_default == True
            ).update({"is_default": False})
            
            # Set new default
            provider = self.db.query(EcosystemVectorProvider).filter(
                EcosystemVectorProvider.id == provider_id,
                EcosystemVectorProvider.ecosystem_id == self.ecosystem_id
            ).first()
            
            if not provider:
                logger.error(f"Provider {provider_id} not found in ecosystem {self.ecosystem_id}")
                return False
            
            provider.is_default = True
            self.db.commit()
            
            logger.info(f"Set {provider.provider_name} as default vector provider for ecosystem {self.ecosystem_id}")
            return True
            
        except Exception as e:
            logger.error(f"Error setting default provider: {e}")
            self.db.rollback()
            return False
    
    def set_public_provider(self, provider_id: int, is_public: bool) -> bool:
        """Set a provider as public (shareable with other ecosystems). Only for Admin Ecosystem."""
        try:
            if self.ecosystem_id != ADMIN_ECOSYSTEM_ID:
                logger.error("Only Admin Ecosystem can set providers as public")
                return False
            
            provider = self.db.query(EcosystemVectorProvider).filter(
                EcosystemVectorProvider.id == provider_id,
                EcosystemVectorProvider.ecosystem_id == self.ecosystem_id
            ).first()
            
            if not provider:
                logger.error(f"Provider {provider_id} not found in ecosystem {self.ecosystem_id}")
                return False
            
            provider.is_public = is_public
            self.db.commit()
            
            status = "public" if is_public else "private"
            logger.info(f"Set {provider.provider_name} as {status} vector provider for ecosystem {self.ecosystem_id}")
            return True
            
        except Exception as e:
            logger.error(f"Error setting public provider: {e}")
            self.db.rollback()
            return False

    def get_effective_similarity_threshold(
        self,
        provider: Optional[EcosystemVectorProvider] = None,
        embedding_model: Optional[str] = None
    ) -> float:
        """
        Get the effective similarity threshold for vector search.

        Resolution order (first non-null wins):
        1. Ecosystem provider override (EcosystemVectorProvider.similarity_threshold)
        2. Model catalog default (ProviderModel.recommended_similarity_threshold)
        3. Hardcoded model defaults (MODEL_THRESHOLD_DEFAULTS)
        4. Global fallback (DEFAULT_SIMILARITY_THRESHOLD = 0.50)

        Args:
            provider: Optional provider instance. If None, will fetch active provider.
            embedding_model: Optional model name override. If None, uses provider's model.

        Returns:
            Similarity threshold as float (0.0 to 1.0)
        """
        try:
            # Get provider if not provided
            if provider is None:
                provider = self.get_active_provider()

            # 1. Check ecosystem provider override
            if provider and provider.similarity_threshold is not None:
                logger.debug(
                    f"Using ecosystem override threshold {provider.similarity_threshold} "
                    f"for provider {provider.provider_name}"
                )
                return provider.similarity_threshold

            # Determine embedding model to lookup
            model_name = embedding_model or (provider.embedding_model if provider else None)

            if model_name:
                # Extract just the model part if it's in provider:model format
                if ':' in model_name:
                    _, clean_model = model_name.split(':', 1)
                else:
                    clean_model = model_name

                # 2. Check ProviderModel catalog for recommended threshold
                try:
                    # Try exact match first
                    provider_model = self.db.query(ProviderModel).filter(
                        ProviderModel.model_name == clean_model,
                        ProviderModel.recommended_similarity_threshold.isnot(None)
                    ).first()

                    # If not found, try partial match (model name might be nested like openai/text-embedding-3-small)
                    if not provider_model and '/' in clean_model:
                        base_model = clean_model.split('/')[-1]
                        provider_model = self.db.query(ProviderModel).filter(
                            ProviderModel.model_name.ilike(f"%{base_model}%"),
                            ProviderModel.recommended_similarity_threshold.isnot(None)
                        ).first()

                    if provider_model and provider_model.recommended_similarity_threshold:
                        logger.debug(
                            f"Using catalog threshold {provider_model.recommended_similarity_threshold} "
                            f"for model {clean_model}"
                        )
                        return float(provider_model.recommended_similarity_threshold)
                except Exception as e:
                    logger.warning(f"Error querying ProviderModel for threshold: {e}")

                # 3. Check hardcoded defaults
                # Try exact match
                if clean_model in MODEL_THRESHOLD_DEFAULTS:
                    threshold = MODEL_THRESHOLD_DEFAULTS[clean_model]
                    logger.debug(f"Using hardcoded threshold {threshold} for model {clean_model}")
                    return threshold

                # Try partial match for nested model names (e.g., openai/text-embedding-3-small)
                if '/' in clean_model:
                    base_model = clean_model.split('/')[-1]
                    if base_model in MODEL_THRESHOLD_DEFAULTS:
                        threshold = MODEL_THRESHOLD_DEFAULTS[base_model]
                        logger.debug(f"Using hardcoded threshold {threshold} for base model {base_model}")
                        return threshold

            # 4. Global fallback
            logger.debug(
                f"Using default threshold {DEFAULT_SIMILARITY_THRESHOLD} "
                f"(no override, catalog entry, or known model)"
            )
            return DEFAULT_SIMILARITY_THRESHOLD

        except Exception as e:
            logger.error(f"Error getting effective similarity threshold: {e}")
            return DEFAULT_SIMILARITY_THRESHOLD