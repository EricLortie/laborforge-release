"""
Vector Provider System

Provides a pluggable vector database architecture for LaborForge,
enabling ecosystems to choose their own vector storage technology.

Supported Providers:
- ChromaDB: Local/server embedded database
- Qdrant: High-performance vector search
- PGVector: PostgreSQL extension
- Pinecone: Serverless cloud vector database
- Milvus: Distributed vector database
- Weaviate: AI-native vector search engine

Note: Providers are imported lazily via the factory to avoid
requiring all dependencies to be installed.
"""

from .base import BaseVectorProvider

__all__ = [
    'BaseVectorProvider',
]
