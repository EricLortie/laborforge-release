"""
Vector Provider Factory
Dynamically creates instances of various vector database providers.
"""

import logging
from typing import Dict, Any, Optional
from modules.providers.vector.base import BaseVectorProvider
import os

logger = logging.getLogger(__name__)

class VectorProviderFactory:
    """Factory for creating vector database provider instances."""
    
    @staticmethod
    def get_provider(provider_name: str, ecosystem_id: int, connection_config: Dict[str, Any]) -> BaseVectorProvider:
        """Get a vector provider instance."""
        try:
            # Validate connection config first
            if not VectorProviderFactory.validate_connection_config(provider_name, connection_config):
                raise ValueError(f"Invalid connection configuration for provider {provider_name}")
            
            if provider_name == "chroma":
                from modules.providers.vector.chroma import ChromaProvider
                return ChromaProvider(ecosystem_id, connection_config)
            
            elif provider_name == "qdrant":
                from modules.providers.vector.qdrant import QdrantProvider
                return QdrantProvider(ecosystem_id, connection_config)
            
            elif provider_name == "pgvector":
                from modules.providers.vector.pgvector import PGVectorProvider
                return PGVectorProvider(ecosystem_id, connection_config)
            
            elif provider_name == "pinecone":
                from modules.providers.vector.pinecone import PineconeProvider
                return PineconeProvider(ecosystem_id, connection_config)

            elif provider_name == "weaviate":
                from modules.providers.vector.weaviate import WeaviateProvider
                return WeaviateProvider(ecosystem_id, connection_config)

            elif provider_name == "milvus":
                from modules.providers.vector.milvus import MilvusProvider
                return MilvusProvider(ecosystem_id, connection_config)
            
            else:
                raise ValueError(f"Unknown vector provider: {provider_name}")
                
        except Exception as e:
            logger.error(f"Failed to create vector provider {provider_name}: {e}")
            raise
    
    @staticmethod
    def get_available_providers() -> Dict[str, Dict[str, Any]]:
        """Get metadata for all available vector providers."""
        return {
            "chroma": {
                "name": "chroma",
                "display_name": "ChromaDB",
                "description": "Open-source embedding database with local storage",
                "type": "local",
                "features": ["local_storage", "simple_setup", "python_native"],
                "complexity": "low",
                "performance": "medium",
                "cost": "free",
                "status": "implemented",
                "recommended": True
            },
            "qdrant": {
                "name": "qdrant",
                "display_name": "Qdrant",
                "description": "High-performance vector database with advanced filtering",
                "type": "local",
                "features": ["advanced_filtering", "payload_search", "batch_operations"],
                "complexity": "medium",
                "performance": "high",
                "cost": "free",
                "status": "implemented",
                "recommended": True
            },
            "pgvector": {
                "name": "pgvector",
                "display_name": "PGVector",
                "description": "PostgreSQL with vector extension for ACID-compliant storage",
                "type": "local",
                "features": ["acid_compliance", "sql_queries", "transactional"],
                "complexity": "medium",
                "performance": "high",
                "cost": "low",
                "status": "implemented",
                "recommended": True
            },
            "pinecone": {
                "name": "pinecone",
                "display_name": "Pinecone",
                "description": "Serverless vector database with low-latency similarity search",
                "type": "cloud",
                "features": ["serverless", "namespaces", "metadata_filtering", "hybrid_search"],
                "complexity": "low",
                "performance": "high",
                "cost": "medium",
                "status": "implemented",
                "recommended": True
            },
            "weaviate": {
                "name": "weaviate",
                "display_name": "Weaviate",
                "description": "Open-source vector search engine with built-in modules",
                "type": "self-hosted",
                "features": ["hybrid_search", "graphql_api", "modules", "multi_tenancy", "backups"],
                "complexity": "medium",
                "performance": "high",
                "cost": "low",
                "status": "implemented",
                "recommended": True
            },
            "milvus": {
                "name": "milvus",
                "display_name": "Milvus",
                "description": "Distributed vector database for AI applications",
                "type": "distributed",
                "features": ["partitions", "gpu_acceleration", "hybrid_search", "streaming_insert", "multiple_index_types"],
                "complexity": "medium",
                "performance": "high",
                "cost": "low",
                "status": "implemented",
                "recommended": True
            }
        }
    
    @staticmethod
    def get_default_connection_config(provider_name: str, ecosystem_id: int) -> Dict[str, Any]:
        """Get default connection configuration for a provider."""
        # Resolve embedding model via cascading config (model_config.embedding preferred).
        from modules.cascading_config import CascadingConfigManager
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            cfg = CascadingConfigManager(db)
            default_embedding_model = cfg.get_vector_setting(ecosystem_id, "default_embedding_model", None)
            if not default_embedding_model:
                raise ValueError("No default embedding model configured in Settings → Model Configuration → Embedding.")
        finally:
            db.close()
        
        if provider_name == "chroma":
            # Include both local (persist_directory) and server (host/port) options
            # The ChromaProvider auto-detects mode based on env vars or config
            return {
                "persist_directory": f"/app/data/vector_db/chroma/ecosystem_{ecosystem_id}",
                "host": os.getenv("CHROMA_HOST"),  # If set, use server mode
                "port": int(os.getenv("CHROMA_PORT", "8000")) if os.getenv("CHROMA_HOST") else None,
                # embedding_model will be set from ecosystem default
                "chunk_size": 1000,
                "chunk_overlap": 200
            }
        
        elif provider_name == "qdrant":
            return {
                "host": os.getenv("QDRANT_HOST", "localhost"),
                "port": int(os.getenv("QDRANT_PORT", "6333")),
                "api_key": os.getenv("QDRANT_API_KEY"),
                "timeout": 60,
                "batch_size": 100,
                "embedding_model": default_embedding_model
            }
        
        elif provider_name == "pgvector":
            return {
                "host": os.getenv("POSTGRES_HOST", "localhost"),
                "port": int(os.getenv("POSTGRES_PORT", "5432")),
                "database": os.getenv("POSTGRES_DB", "app_db"),
                "user": os.getenv("POSTGRES_USER", "postgres"),
                "password": os.getenv("POSTGRES_PASSWORD", "postgres"),
                "embedding_dimension": 1536,
                "embedding_model": default_embedding_model
            }
        
        elif provider_name == "pinecone":
            return {
                "api_key": os.getenv("PINECONE_API_KEY"),
                "environment": os.getenv("PINECONE_ENVIRONMENT", "us-west1-gcp"),
                "index_name": f"ecosystem-{ecosystem_id}",
                "dimension": 1536,
                "embedding_model": default_embedding_model
            }
        
        elif provider_name == "weaviate":
            return {
                "url": os.getenv("WEAVIATE_URL", "http://localhost:8080"),
                "api_key": os.getenv("WEAVIATE_API_KEY"),
                "class_name": f"Document_{ecosystem_id}",
                "dimension": 1536,
                "embedding_model": default_embedding_model
            }
        
        elif provider_name == "milvus":
            return {
                "host": os.getenv("MILVUS_HOST", "localhost"),
                "port": int(os.getenv("MILVUS_PORT", "19530")),
                "collection_name": f"ecosystem_{ecosystem_id}",
                "dimension": 1536,
                "embedding_model": default_embedding_model
            }
        
        else:
            return {}
    
    @staticmethod
    def validate_connection_config(provider_name: str, connection_config: Dict[str, Any]) -> bool:
        """Validate connection configuration for a provider."""
        try:
            if provider_name == "chroma":
                # Chroma supports two modes: local (persist_directory) or server (host+port)
                # At least one mode must be configured
                has_local = bool(connection_config.get("persist_directory"))
                has_server = bool(connection_config.get("host")) and bool(connection_config.get("port"))
                # Also check env vars for server mode
                env_host = os.getenv("CHROMA_HOST")
                env_port = os.getenv("CHROMA_PORT")
                has_env_server = bool(env_host) and bool(env_port)

                if not (has_local or has_server or has_env_server):
                    logger.error("Chroma requires either persist_directory (local) or host+port (server)")
                    return False
                return True
            elif provider_name == "qdrant":
                required_fields = ["host", "port"]
            elif provider_name == "pgvector":
                required_fields = ["host", "port", "database", "user", "password"]
            elif provider_name == "pinecone":
                required_fields = ["api_key", "environment", "index_name"]
            elif provider_name == "weaviate":
                required_fields = ["url"]
            elif provider_name == "milvus":
                required_fields = ["host", "port"]
            else:
                return False
            
            # Check if all required fields are present
            for field in required_fields:
                if field not in connection_config:
                    return False
            
            return True
            
        except Exception as e:
            logger.error(f"Error validating connection config for {provider_name}: {e}")
            return False 