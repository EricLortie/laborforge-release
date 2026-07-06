"""
Pinecone Vector Database Provider

Implements vector operations using Pinecone's serverless vector database.
Uses namespaces for multi-tenancy within a single index.
"""

import logging
from typing import List, Dict, Any, Optional

from modules.providers.vector.base import BaseVectorProvider

logger = logging.getLogger(__name__)


class PineconeProvider(BaseVectorProvider):
    """
    Pinecone serverless vector database provider implementation.

    Uses Pinecone namespaces for ecosystem-level multi-tenancy,
    allowing multiple ecosystems to share a single Pinecone index.

    Connection Config:
        {
            "api_key": "your-pinecone-api-key",
            "index_host": "https://your-index-xxxxx.pinecone.io",
            "dimension": 1536,  # Must match embedding model dimension
            "metric": "cosine",  # cosine, euclidean, dotproduct
            "namespace_collections": True,  # Enable ecosystem namespacing
            "batch_size": 100
        }
    """

    def default_namespace_collections(self) -> bool:
        """Pinecone uses namespaces for multi-tenancy by default."""
        return True

    def _initialize_client(self):
        """Initialize Pinecone client."""
        try:
            from pinecone import Pinecone

            api_key = self.connection_config.get("api_key")
            if not api_key:
                raise ValueError("Pinecone API key is required")

            index_host = self.connection_config.get("index_host")
            if not index_host:
                raise ValueError("Pinecone index_host is required")

            # Initialize Pinecone client
            self._pinecone = Pinecone(api_key=api_key)

            # Get the index by host
            self.client = self._pinecone.Index(host=index_host)

            # Store dimension for validation
            self._dimension = self.connection_config.get("dimension", 1536)
            self._metric = self.connection_config.get("metric", "cosine")

            logger.info(
                f"Initialized Pinecone client for ecosystem {self.ecosystem_id}: "
                f"host={index_host}, dimension={self._dimension}"
            )

        except Exception as e:
            logger.error(f"Failed to initialize Pinecone client: {e}")
            raise

    def _get_namespace(self, collection_name: str) -> str:
        """
        Get the Pinecone namespace for a collection.

        Pinecone uses namespaces within an index for logical separation.
        """
        return self.to_physical_collection_name(collection_name)

    def create_collection(
        self,
        collection_name: str,
        embedding_dimension: int,
        distance_metric: str = "cosine",
    ) -> bool:
        """
        Create a new collection (namespace) in Pinecone.

        Note: Pinecone namespaces are created implicitly when vectors are upserted.
        This method validates configuration only.

        Args:
            collection_name: Logical collection name
            embedding_dimension: Must match index dimension
            distance_metric: Must match index metric (cosine, euclidean, dotproduct)

        Returns:
            True if validation passes
        """
        try:
            # Validate dimension matches
            if embedding_dimension != self._dimension:
                logger.warning(
                    f"Dimension mismatch: requested {embedding_dimension}, "
                    f"index has {self._dimension}. Using index dimension."
                )

            namespace = self._get_namespace(collection_name)

            logger.info(
                f"Pinecone namespace prepared: logical={collection_name} "
                f"physical={namespace}"
            )

            return True

        except Exception as e:
            logger.error(f"Failed to prepare Pinecone namespace {collection_name}: {e}")
            return False

    def delete_collection(self, collection_name: str) -> bool:
        """
        Delete a collection (namespace) from Pinecone.

        Deletes all vectors in the namespace.
        """
        try:
            namespace = self._get_namespace(collection_name)

            # Delete all vectors in namespace
            self.client.delete(delete_all=True, namespace=namespace)

            logger.info(
                f"Deleted Pinecone namespace: logical={collection_name} "
                f"physical={namespace}"
            )
            return True

        except Exception as e:
            logger.error(f"Failed to delete Pinecone namespace {collection_name}: {e}")
            return False

    def add_documents(
        self, collection_name: str, documents: List[Dict[str, Any]]
    ) -> List[str]:
        """
        Add documents to Pinecone namespace.

        Args:
            collection_name: Logical collection name
            documents: List of documents with id, content, embedding, metadata

        Returns:
            List of upserted document IDs
        """
        try:
            namespace = self._get_namespace(collection_name)
            batch_size = self.connection_config.get("batch_size", 100)

            vectors = []
            for doc in documents:
                vector = {
                    "id": str(doc["id"]),
                    "values": doc["embedding"],
                    "metadata": {
                        "content": doc.get("content", ""),
                        **doc.get("metadata", {}),
                    },
                }
                vectors.append(vector)

            # Upsert in batches
            vector_ids = []
            for i in range(0, len(vectors), batch_size):
                batch = vectors[i : i + batch_size]
                self.client.upsert(vectors=batch, namespace=namespace)
                vector_ids.extend([v["id"] for v in batch])

            logger.info(
                f"Added {len(vector_ids)} documents to Pinecone namespace: "
                f"logical={collection_name} physical={namespace}"
            )
            return vector_ids

        except Exception as e:
            logger.error(
                f"Failed to add documents to Pinecone namespace {collection_name}: {e}"
            )
            return []

    def search(
        self,
        collection_name: str,
        query: str,
        top_k: int = 5,
        filters: Optional[Dict[str, Any]] = None,
        metadata_filter: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Search documents in Pinecone namespace.

        Args:
            collection_name: Logical collection name
            query: Search query text
            top_k: Number of results to return
            filters: Legacy filter parameter (deprecated)
            metadata_filter: Metadata filter for scoping results

        Returns:
            List of search results
        """
        try:
            # Use metadata_filter if provided, fall back to filters
            effective_filter = metadata_filter or filters

            # Generate query embedding
            query_embedding = self.get_embedding(query)

            # Build Pinecone filter
            pinecone_filter = None
            if effective_filter:
                pinecone_filter = self._build_pinecone_filter(effective_filter)

            # Try namespaced first, then legacy
            last_err = None
            search_result = None

            for namespace in self.candidate_physical_collection_names(collection_name):
                try:
                    search_result = self.client.query(
                        vector=query_embedding,
                        top_k=top_k,
                        namespace=namespace,
                        filter=pinecone_filter,
                        include_metadata=True,
                    )
                    break
                except Exception as e:
                    last_err = e
                    continue

            if search_result is None:
                raise last_err or RuntimeError(
                    "Pinecone search failed for all candidate namespaces"
                )

            # Format results
            results = []
            for match in search_result.get("matches", []):
                metadata = match.get("metadata", {})
                content = metadata.pop("content", "")

                result = {
                    "id": match["id"],
                    "content": content,
                    "metadata": metadata,
                    "distance": 1 - match.get("score", 0),  # Convert similarity to distance
                    "similarity_score": match.get("score", 0),
                }
                results.append(result)

            logger.info(
                f"Search completed for logical collection {collection_name}, "
                f"found {len(results)} results"
            )
            return results

        except Exception as e:
            logger.error(f"Failed to search Pinecone namespace {collection_name}: {e}")
            return []

    def delete_documents(
        self, collection_name: str, document_ids: List[str]
    ) -> bool:
        """
        Delete documents from Pinecone namespace.

        Args:
            collection_name: Logical collection name
            document_ids: List of document IDs to delete

        Returns:
            True if deletion succeeded
        """
        try:
            namespace = self._get_namespace(collection_name)

            # Pinecone delete by IDs
            self.client.delete(ids=[str(id) for id in document_ids], namespace=namespace)

            logger.info(
                f"Deleted {len(document_ids)} documents from Pinecone namespace: "
                f"logical={collection_name} physical={namespace}"
            )
            return True

        except Exception as e:
            logger.error(
                f"Failed to delete documents from Pinecone namespace {collection_name}: {e}"
            )
            return False

    def get_collection_stats(self, collection_name: str) -> Dict[str, Any]:
        """
        Get collection statistics from Pinecone.

        Note: Pinecone describe_index_stats provides namespace-level stats.
        """
        try:
            namespace = self._get_namespace(collection_name)

            # Get index stats
            stats = self.client.describe_index_stats()

            # Extract namespace stats
            namespace_stats = stats.get("namespaces", {}).get(namespace, {})

            return {
                "collection_name": collection_name,
                "physical_namespace": namespace,
                "vectors_count": namespace_stats.get("vector_count", 0),
                "total_vectors": stats.get("total_vector_count", 0),
                "dimension": stats.get("dimension", self._dimension),
                "index_fullness": stats.get("index_fullness", 0),
            }

        except Exception as e:
            logger.error(
                f"Failed to get Pinecone namespace stats for {collection_name}: {e}"
            )
            return {}

    def health_check(self) -> Dict[str, Any]:
        """Check Pinecone service health."""
        try:
            # Get index stats as health indicator
            stats = self.client.describe_index_stats()

            health_info = {
                "status": "healthy",
                "provider": "pinecone",
                "ecosystem_id": self.ecosystem_id,
                "total_vectors": stats.get("total_vector_count", 0),
                "dimension": stats.get("dimension", self._dimension),
                "namespaces_count": len(stats.get("namespaces", {})),
                "index_fullness": stats.get("index_fullness", 0),
            }

            return health_info

        except Exception as e:
            logger.error(f"Pinecone health check failed: {e}")
            return {
                "status": "unhealthy",
                "provider": "pinecone",
                "ecosystem_id": self.ecosystem_id,
                "error": str(e),
            }

    def get_provider_info(self) -> Dict[str, Any]:
        """Get Pinecone provider information."""
        return {
            "name": "pinecone",
            "display_name": "Pinecone",
            "description": "Serverless vector database with low-latency similarity search",
            "type": "cloud",
            "features": [
                "serverless",
                "namespaces",
                "metadata_filtering",
                "sparse_vectors",
                "hybrid_search",
            ],
            "complexity": "low",
            "performance": "high",
            "cost": "medium",
        }

    def _build_pinecone_filter(
        self, filters: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        """
        Build Pinecone filter from generic filter dict.

        Pinecone filter syntax:
        - Simple equality: {"field": {"$eq": "value"}}
        - Not equal: {"field": {"$ne": "value"}}
        - In list: {"field": {"$in": ["a", "b"]}}
        - Not in list: {"field": {"$nin": ["a", "b"]}}
        - Greater than: {"field": {"$gt": 10}}
        - Less than: {"field": {"$lt": 10}}
        - Logical AND: {"$and": [{...}, {...}]}
        - Logical OR: {"$or": [{...}, {...}]}

        Args:
            filters: Generic filter dictionary

        Returns:
            Pinecone-compatible filter dictionary
        """
        if not filters:
            return None

        pinecone_filter = {}

        for key, value in filters.items():
            # Handle logical operators
            if key in ("$and", "$or"):
                pinecone_filter[key] = [
                    self._build_pinecone_filter(cond) for cond in value
                ]
            elif isinstance(value, dict):
                # Already has operators
                pinecone_filter[key] = value
            else:
                # Simple equality - convert to $eq
                pinecone_filter[key] = {"$eq": value}

        return pinecone_filter

    def _build_metadata_filter(
        self, metadata_filter: Optional[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        """
        Build a Pinecone-specific metadata filter.

        Overrides base class method.
        """
        return self._build_pinecone_filter(metadata_filter)

    def supports_hybrid_search(self) -> bool:
        """Pinecone supports hybrid search with sparse-dense vectors."""
        return True

    def supports_metadata_filtering(self) -> bool:
        """Pinecone supports rich metadata filtering."""
        return True
