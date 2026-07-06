"""
Qdrant Vector Database Provider
Implements vector operations using Qdrant client.
"""

import logging
from typing import List, Dict, Any, Optional
from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance, VectorParams, PointStruct, 
    Filter, FieldCondition, MatchValue
)

from modules.providers.vector.base import BaseVectorProvider

logger = logging.getLogger(__name__)

class QdrantProvider(BaseVectorProvider):
    """Qdrant vector database provider implementation."""

    def default_namespace_collections(self) -> bool:
        # Qdrant is typically a shared backend; prevent cross-ecosystem collisions by default.
        return True
    
    def __init__(self, ecosystem_id: int, connection_config: Dict[str, Any]):
        super().__init__(ecosystem_id, connection_config)
        self.client = None
        self._initialize_client()
    
    def _initialize_client(self):
        """Initialize Qdrant client."""
        try:
            host = self.connection_config.get("host", "localhost")
            port = self.connection_config.get("port", 6333)
            api_key = self.connection_config.get("api_key")
            
            self.client = QdrantClient(
                host=host,
                port=port,
                api_key=api_key,
                timeout=self.connection_config.get("timeout", 60)
            )
            
            logger.info(f"Initialized Qdrant client for ecosystem {self.ecosystem_id}")
            
        except Exception as e:
            logger.error(f"Failed to initialize Qdrant client: {e}")
            raise
    
    def create_collection(self, collection_name: str, embedding_dimension: int, distance_metric: str = "cosine") -> bool:
        """Create a new collection in Qdrant."""
        try:
            physical_name = self.to_physical_collection_name(collection_name)
            # Map distance metric to Qdrant distance
            distance_map = {
                "cosine": Distance.COSINE,
                "euclidean": Distance.EUCLID,
                "dot": Distance.DOT
            }
            distance = distance_map.get(distance_metric, Distance.COSINE)
            
            # Create collection
            self.client.create_collection(
                collection_name=physical_name,
                vectors_config=VectorParams(
                    size=embedding_dimension,
                    distance=distance
                )
            )
            
            logger.info("Created Qdrant collection: logical=%s physical=%s", collection_name, physical_name)
            return True
            
        except Exception as e:
            logger.error("Failed to create Qdrant collection %s: %s", collection_name, e)
            return False
    
    def delete_collection(self, collection_name: str) -> bool:
        """Delete a collection from Qdrant."""
        try:
            physical_name = self.to_physical_collection_name(collection_name)
            self.client.delete_collection(collection_name=physical_name)
            logger.info("Deleted Qdrant collection: logical=%s physical=%s", collection_name, physical_name)
            return True
            
        except Exception as e:
            logger.error("Failed to delete Qdrant collection %s: %s", collection_name, e)
            return False
    
    def add_documents(self, collection_name: str, documents: List[Dict[str, Any]]) -> List[str]:
        """Add documents to Qdrant collection."""
        try:
            # Always write to the namespaced (primary) physical collection name.
            physical_name = self.to_physical_collection_name(collection_name)
            points = []
            for doc in documents:
                point = PointStruct(
                    id=doc["id"],
                    vector=doc["embedding"],
                    payload={
                        "content": doc["content"],
                        "metadata": doc.get("metadata", {})
                    }
                )
                points.append(point)
            
            # Upsert points in batches
            batch_size = self.connection_config.get("batch_size", 100)
            vector_ids = []
            
            for i in range(0, len(points), batch_size):
                batch = points[i:i + batch_size]
                self.client.upsert(
                    collection_name=physical_name,
                    points=batch
                )
                vector_ids.extend([p.id for p in batch])
            
            logger.info(
                "Added %s documents to Qdrant collection: logical=%s physical=%s",
                len(vector_ids),
                collection_name,
                physical_name,
            )
            return vector_ids
            
        except Exception as e:
            logger.error("Failed to add documents to Qdrant collection %s: %s", collection_name, e)
            return []
    
    def search(self, collection_name: str, query: str, top_k: int = 5, filters: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """Search documents in Qdrant collection."""
        try:
            # Generate query embedding
            query_embedding = self.get_embedding(query)
            
            # Build filter if provided
            search_filter = None
            if filters:
                search_filter = self._build_qdrant_filter(filters)
            
            # Perform search (try namespaced first, then legacy unprefixed if enabled)
            last_err: Exception | None = None
            search_result = None
            for physical_name in self.candidate_physical_collection_names(collection_name):
                try:
                    search_result = self.client.search(
                        collection_name=physical_name,
                        query_vector=query_embedding,
                        limit=top_k,
                        query_filter=search_filter,
                        with_payload=True,
                        with_vectors=False
                    )
                    break
                except Exception as e:
                    last_err = e
                    continue

            if search_result is None:
                raise last_err or RuntimeError("Qdrant search failed for all candidate collection names")
            
            # Format results
            results = []
            for hit in search_result:
                result = {
                    "id": hit.id,
                    "content": hit.payload.get("content", ""),
                    "metadata": hit.payload.get("metadata", {}),
                    "distance": hit.score,
                    "similarity_score": 1.0 - hit.score  # Convert distance to similarity
                }
                results.append(result)
            
            logger.info("Search completed for logical collection %s, found %s results", collection_name, len(results))
            return results
            
        except Exception as e:
            logger.error("Failed to search Qdrant collection %s: %s", collection_name, e)
            return []
    
    def delete_documents(self, collection_name: str, document_ids: List[str]) -> bool:
        """Delete documents from Qdrant collection."""
        try:
            physical_name = self.to_physical_collection_name(collection_name)
            self.client.delete(
                collection_name=physical_name,
                points_selector=document_ids
            )
            
            logger.info(
                "Deleted %s documents from Qdrant collection: logical=%s physical=%s",
                len(document_ids),
                collection_name,
                physical_name,
            )
            return True
            
        except Exception as e:
            logger.error("Failed to delete documents from Qdrant collection %s: %s", collection_name, e)
            return False
    
    def get_collection_stats(self, collection_name: str) -> Dict[str, Any]:
        """Get collection statistics from Qdrant."""
        try:
            # Try namespaced first, then legacy.
            last_err: Exception | None = None
            info = None
            physical_used = None
            for physical_name in self.candidate_physical_collection_names(collection_name):
                try:
                    info = self.client.get_collection(collection_name=physical_name)
                    physical_used = physical_name
                    break
                except Exception as e:
                    last_err = e
                    continue
            if info is None:
                raise last_err or RuntimeError("Qdrant get_collection failed for all candidate collection names")
            
            stats = {
                "collection_name": collection_name,
                "physical_collection_name": physical_used,
                "vectors_count": info.vectors_count,
                "points_count": info.points_count,
                "segments_count": info.segments_count,
                "config": {
                    "vector_size": info.config.params.vectors.size,
                    "distance": str(info.config.params.vectors.distance)
                }
            }
            
            return stats
            
        except Exception as e:
            logger.error(f"Failed to get Qdrant collection stats for {collection_name}: {e}")
            return {}
    
    def health_check(self) -> Dict[str, Any]:
        """Check Qdrant service health."""
        try:
            # Get collections info
            collections = self.client.get_collections()
            
            health_info = {
                "status": "healthy",
                "provider": "qdrant",
                "ecosystem_id": self.ecosystem_id,
                "collections_count": len(collections.collections),
                "collections": [col.name for col in collections.collections]
            }
            
            return health_info
            
        except Exception as e:
            logger.error(f"Qdrant health check failed: {e}")
            return {
                "status": "unhealthy",
                "provider": "qdrant",
                "ecosystem_id": self.ecosystem_id,
                "error": str(e)
            }
    
    def get_provider_info(self) -> Dict[str, Any]:
        """Get Qdrant provider information."""
        return {
            "name": "qdrant",
            "display_name": "Qdrant",
            "description": "High-performance vector database with advanced filtering",
            "type": "local",
            "features": ["advanced_filtering", "payload_search", "batch_operations"],
            "complexity": "medium",
            "performance": "high",
            "cost": "low"
        }
    
    def _build_qdrant_filter(self, filters: Dict[str, Any]) -> Filter:
        """Build Qdrant filter from generic filter dict."""
        conditions = []
        
        for key, value in filters.items():
            if isinstance(value, dict):
                # Handle operators like $ne, $in, etc.
                for operator, operator_value in value.items():
                    if operator == "$ne":
                        conditions.append(
                            FieldCondition(
                                key=key,
                                match=MatchValue(value=operator_value)
                            )
                        )
                    # Add more operators as needed
            else:
                # Simple equality match
                conditions.append(
                    FieldCondition(
                        key=key,
                        match=MatchValue(value=value)
                    )
                )
        
        return Filter(must=conditions) if conditions else None 