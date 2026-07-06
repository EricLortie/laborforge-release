"""
Weaviate Vector Database Provider

Implements vector operations using Weaviate vector search engine.
Uses separate collections per ecosystem for multi-tenancy.
"""

import logging
from typing import List, Dict, Any, Optional
import uuid

from modules.providers.vector.base import BaseVectorProvider

logger = logging.getLogger(__name__)


class WeaviateProvider(BaseVectorProvider):
    """
    Weaviate vector database provider implementation.

    Uses separate Weaviate collections (classes) per ecosystem
    for multi-tenancy and data isolation.

    Connection Config:
        {
            "url": "http://localhost:8080",  # Weaviate URL
            "api_key": "your-api-key",  # Optional for authenticated instances
            "grpc_port": 50051,  # gRPC port for faster operations
            "dimension": 1536,
            "distance": "cosine",  # cosine, l2, dot, hamming, manhattan
            "namespace_collections": True,
            "batch_size": 100
        }
    """

    def default_namespace_collections(self) -> bool:
        """Weaviate uses separate collections per ecosystem by default."""
        return True

    def _initialize_client(self):
        """Initialize Weaviate client."""
        try:
            import weaviate
            from weaviate.classes.init import Auth

            url = self.connection_config.get("url", "http://localhost:8080")
            api_key = self.connection_config.get("api_key")
            grpc_port = self.connection_config.get("grpc_port", 50051)

            # Parse URL components
            from urllib.parse import urlparse

            parsed = urlparse(url)
            host = parsed.hostname or "localhost"
            http_port = parsed.port or 8080
            http_secure = parsed.scheme == "https"

            # Build connection parameters
            if api_key:
                auth = Auth.api_key(api_key)
                self.client = weaviate.connect_to_custom(
                    http_host=host,
                    http_port=http_port,
                    http_secure=http_secure,
                    grpc_host=host,
                    grpc_port=grpc_port,
                    grpc_secure=http_secure,
                    auth_credentials=auth,
                )
            else:
                self.client = weaviate.connect_to_custom(
                    http_host=host,
                    http_port=http_port,
                    http_secure=http_secure,
                    grpc_host=host,
                    grpc_port=grpc_port,
                    grpc_secure=http_secure,
                )

            # Store configuration
            self._dimension = self.connection_config.get("dimension", 1536)
            self._distance = self.connection_config.get("distance", "cosine")

            logger.info(
                f"Initialized Weaviate client for ecosystem {self.ecosystem_id}: "
                f"url={url}, dimension={self._dimension}"
            )

        except Exception as e:
            logger.error(f"Failed to initialize Weaviate client: {e}")
            raise

    def _get_class_name(self, collection_name: str) -> str:
        """
        Get the Weaviate class name for a collection.

        Weaviate class names must start with uppercase and be valid identifiers.
        """
        physical = self.to_physical_collection_name(collection_name)
        # Convert to valid class name (PascalCase, alphanumeric)
        class_name = "".join(word.capitalize() for word in physical.split("_"))
        # Ensure starts with letter
        if class_name and not class_name[0].isalpha():
            class_name = "C" + class_name
        return class_name

    def create_collection(
        self,
        collection_name: str,
        embedding_dimension: int,
        distance_metric: str = "cosine",
    ) -> bool:
        """
        Create a new collection (class) in Weaviate.
        """
        try:
            from weaviate.classes.config import Configure, Property, DataType

            class_name = self._get_class_name(collection_name)

            # Map distance metric
            distance_map = {
                "cosine": Configure.VectorIndex.hnsw(
                    distance_metric="cosine"
                ),
                "l2": Configure.VectorIndex.hnsw(distance_metric="l2-squared"),
                "euclidean": Configure.VectorIndex.hnsw(distance_metric="l2-squared"),
                "dot": Configure.VectorIndex.hnsw(distance_metric="dot"),
                "ip": Configure.VectorIndex.hnsw(distance_metric="dot"),
            }
            vector_index_config = distance_map.get(
                distance_metric.lower(),
                Configure.VectorIndex.hnsw(distance_metric="cosine"),
            )

            # Check if collection exists
            if not self.client.collections.exists(class_name):
                # Create collection with schema
                self.client.collections.create(
                    name=class_name,
                    description=f"Collection for {collection_name}",
                    vectorizer_config=Configure.Vectorizer.none(),  # We provide embeddings
                    vector_index_config=vector_index_config,
                    properties=[
                        Property(
                            name="content",
                            data_type=DataType.TEXT,
                            description="Document content",
                        ),
                        Property(
                            name="doc_id",
                            data_type=DataType.TEXT,
                            description="Document ID",
                        ),
                        Property(
                            name="metadata",
                            data_type=DataType.OBJECT,
                            description="Document metadata",
                        ),
                    ],
                )

                logger.info(
                    f"Created Weaviate collection: logical={collection_name} "
                    f"class={class_name}"
                )
            else:
                logger.info(
                    f"Weaviate collection already exists: logical={collection_name} "
                    f"class={class_name}"
                )

            return True

        except Exception as e:
            logger.error(f"Failed to create Weaviate collection {collection_name}: {e}")
            return False

    def delete_collection(self, collection_name: str) -> bool:
        """
        Delete a collection (class) from Weaviate.
        """
        try:
            class_name = self._get_class_name(collection_name)

            if self.client.collections.exists(class_name):
                self.client.collections.delete(class_name)
                logger.info(
                    f"Deleted Weaviate collection: logical={collection_name} "
                    f"class={class_name}"
                )

            return True

        except Exception as e:
            logger.error(f"Failed to delete Weaviate collection {collection_name}: {e}")
            return False

    def add_documents(
        self, collection_name: str, documents: List[Dict[str, Any]]
    ) -> List[str]:
        """
        Add documents to Weaviate collection.
        """
        try:
            from weaviate.classes.data import DataObject

            class_name = self._get_class_name(collection_name)
            batch_size = self.connection_config.get("batch_size", 100)

            collection = self.client.collections.get(class_name)

            # Prepare data objects
            objects = []
            vector_ids = []

            for doc in documents:
                doc_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, str(doc["id"])))
                vector_ids.append(doc_uuid)

                obj = DataObject(
                    properties={
                        "content": doc.get("content", ""),
                        "doc_id": str(doc["id"]),
                        "metadata": doc.get("metadata", {}),
                    },
                    vector=doc["embedding"],
                    uuid=doc_uuid,
                )
                objects.append(obj)

            # Insert in batches
            for i in range(0, len(objects), batch_size):
                batch = objects[i : i + batch_size]
                collection.data.insert_many(batch)

            logger.info(
                f"Added {len(vector_ids)} documents to Weaviate collection: "
                f"logical={collection_name} class={class_name}"
            )
            return vector_ids

        except Exception as e:
            logger.error(
                f"Failed to add documents to Weaviate collection {collection_name}: {e}"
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
        Search documents in Weaviate collection.
        """
        try:
            from weaviate.classes.query import MetadataQuery

            effective_filter = metadata_filter or filters

            # Generate query embedding
            query_embedding = self.get_embedding(query)

            # Try candidate class names
            last_err = None
            results = []

            for physical_name in self.candidate_physical_collection_names(collection_name):
                try:
                    class_name = self._get_class_name(physical_name.replace(
                        self.collection_namespace_prefix(), ""
                    ))

                    if not self.client.collections.exists(class_name):
                        continue

                    collection = self.client.collections.get(class_name)

                    # Build filter
                    weaviate_filter = None
                    if effective_filter:
                        weaviate_filter = self._build_weaviate_filter(effective_filter)

                    # Perform search
                    response = collection.query.near_vector(
                        near_vector=query_embedding,
                        limit=top_k,
                        filters=weaviate_filter,
                        return_metadata=MetadataQuery(distance=True),
                    )

                    # Format results
                    for obj in response.objects:
                        result = {
                            "id": obj.properties.get("doc_id", str(obj.uuid)),
                            "content": obj.properties.get("content", ""),
                            "metadata": obj.properties.get("metadata", {}),
                            "distance": obj.metadata.distance if obj.metadata else 0,
                            "similarity_score": 1 - (obj.metadata.distance if obj.metadata else 0),
                        }
                        results.append(result)

                    break

                except Exception as e:
                    last_err = e
                    continue

            if not results and last_err:
                raise last_err

            logger.info(
                f"Search completed for logical collection {collection_name}, "
                f"found {len(results)} results"
            )
            return results

        except Exception as e:
            logger.error(f"Failed to search Weaviate collection {collection_name}: {e}")
            return []

    def delete_documents(
        self, collection_name: str, document_ids: List[str]
    ) -> bool:
        """
        Delete documents from Weaviate collection.
        """
        try:
            from weaviate.classes.query import Filter

            class_name = self._get_class_name(collection_name)
            collection = self.client.collections.get(class_name)

            # Delete by doc_id
            for doc_id in document_ids:
                collection.data.delete_many(
                    where=Filter.by_property("doc_id").equal(str(doc_id))
                )

            logger.info(
                f"Deleted {len(document_ids)} documents from Weaviate collection: "
                f"logical={collection_name} class={class_name}"
            )
            return True

        except Exception as e:
            logger.error(
                f"Failed to delete documents from Weaviate collection {collection_name}: {e}"
            )
            return False

    def get_collection_stats(self, collection_name: str) -> Dict[str, Any]:
        """
        Get collection statistics from Weaviate.
        """
        try:
            last_err = None

            for physical_name in self.candidate_physical_collection_names(collection_name):
                try:
                    class_name = self._get_class_name(physical_name.replace(
                        self.collection_namespace_prefix(), ""
                    ))

                    if not self.client.collections.exists(class_name):
                        continue

                    collection = self.client.collections.get(class_name)

                    # Get aggregate count
                    response = collection.aggregate.over_all(total_count=True)

                    return {
                        "collection_name": collection_name,
                        "class_name": class_name,
                        "total_count": response.total_count,
                    }

                except Exception as e:
                    last_err = e
                    continue

            if last_err:
                raise last_err

            return {}

        except Exception as e:
            logger.error(
                f"Failed to get Weaviate collection stats for {collection_name}: {e}"
            )
            return {}

    def health_check(self) -> Dict[str, Any]:
        """Check Weaviate service health."""
        try:
            # Check if client is connected
            if not self.client.is_ready():
                return {
                    "status": "unhealthy",
                    "provider": "weaviate",
                    "ecosystem_id": self.ecosystem_id,
                    "error": "Client not ready",
                }

            # Get cluster info
            meta = self.client.get_meta()

            # List collections
            collections = list(self.client.collections.list_all().keys())

            health_info = {
                "status": "healthy",
                "provider": "weaviate",
                "ecosystem_id": self.ecosystem_id,
                "version": meta.get("version", "unknown"),
                "collections_count": len(collections),
                "collections": collections[:10],  # Limit for readability
            }

            return health_info

        except Exception as e:
            logger.error(f"Weaviate health check failed: {e}")
            return {
                "status": "unhealthy",
                "provider": "weaviate",
                "ecosystem_id": self.ecosystem_id,
                "error": str(e),
            }

    def get_provider_info(self) -> Dict[str, Any]:
        """Get Weaviate provider information."""
        return {
            "name": "weaviate",
            "display_name": "Weaviate",
            "description": "Open-source vector search engine with built-in modules",
            "type": "self-hosted",
            "features": [
                "hybrid_search",
                "graphql_api",
                "modules",
                "multi_tenancy",
                "replication",
                "backups",
            ],
            "complexity": "medium",
            "performance": "high",
            "cost": "low",
        }

    def _build_weaviate_filter(
        self, filters: Dict[str, Any]
    ) -> Optional[Any]:
        """
        Build Weaviate filter from generic filter dict.

        Args:
            filters: Generic filter dictionary

        Returns:
            Weaviate Filter object
        """
        from weaviate.classes.query import Filter

        if not filters:
            return None

        conditions = []

        for key, value in filters.items():
            if key == "$and":
                sub_filters = [self._build_weaviate_filter(cond) for cond in value]
                sub_filters = [f for f in sub_filters if f is not None]
                if sub_filters:
                    result = sub_filters[0]
                    for f in sub_filters[1:]:
                        result = result & f
                    conditions.append(result)
            elif key == "$or":
                sub_filters = [self._build_weaviate_filter(cond) for cond in value]
                sub_filters = [f for f in sub_filters if f is not None]
                if sub_filters:
                    result = sub_filters[0]
                    for f in sub_filters[1:]:
                        result = result | f
                    conditions.append(result)
            elif isinstance(value, dict):
                # Handle operators
                for operator, op_value in value.items():
                    prop = Filter.by_property(f"metadata.{key}")
                    if operator == "$eq":
                        conditions.append(prop.equal(op_value))
                    elif operator == "$ne":
                        conditions.append(prop.not_equal(op_value))
                    elif operator == "$gt":
                        conditions.append(prop.greater_than(op_value))
                    elif operator == "$gte":
                        conditions.append(prop.greater_or_equal(op_value))
                    elif operator == "$lt":
                        conditions.append(prop.less_than(op_value))
                    elif operator == "$lte":
                        conditions.append(prop.less_or_equal(op_value))
                    elif operator == "$in":
                        conditions.append(prop.contains_any(op_value))
            else:
                # Simple equality
                conditions.append(
                    Filter.by_property(f"metadata.{key}").equal(value)
                )

        if not conditions:
            return None

        # Combine with AND
        result = conditions[0]
        for cond in conditions[1:]:
            result = result & cond

        return result

    def _build_metadata_filter(
        self, metadata_filter: Optional[Dict[str, Any]]
    ) -> Optional[Any]:
        """
        Build a Weaviate-specific metadata filter.

        Overrides base class method.
        """
        return self._build_weaviate_filter(metadata_filter)

    def supports_hybrid_search(self) -> bool:
        """Weaviate supports native hybrid search."""
        return True

    def supports_bm25_index(self) -> bool:
        """Weaviate supports BM25 indexing."""
        return True

    def supports_metadata_filtering(self) -> bool:
        """Weaviate supports metadata filtering."""
        return True

    def close(self):
        """Close Weaviate connection."""
        if self.client:
            self.client.close()
            logger.info(f"Weaviate client for ecosystem {self.ecosystem_id} closed")
