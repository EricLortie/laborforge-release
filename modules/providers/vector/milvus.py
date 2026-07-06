"""
Milvus Vector Database Provider

Implements vector operations using Milvus distributed vector database.
Uses partitions for multi-tenancy within collections.
"""

import logging
from typing import List, Dict, Any, Optional

from modules.providers.vector.base import BaseVectorProvider

logger = logging.getLogger(__name__)


class MilvusProvider(BaseVectorProvider):
    """
    Milvus vector database provider implementation.

    Uses Milvus partitions for ecosystem-level multi-tenancy,
    allowing multiple ecosystems to share a single collection.

    Connection Config:
        {
            "host": "localhost",
            "port": 19530,
            "user": "username",  # Optional
            "password": "password",  # Optional
            "secure": False,  # Use TLS
            "dimension": 1536,
            "index_type": "IVF_FLAT",  # IVF_FLAT, IVF_SQ8, HNSW, etc.
            "metric_type": "COSINE",  # COSINE, L2, IP
            "nlist": 1024,  # IVF parameter
            "nprobe": 10,  # Search parameter
            "namespace_collections": True,
            "batch_size": 100
        }
    """

    def default_namespace_collections(self) -> bool:
        """Milvus uses partitions for multi-tenancy by default."""
        return True

    def _initialize_client(self):
        """Initialize Milvus client."""
        try:
            from pymilvus import connections, utility

            host = self.connection_config.get("host", "localhost")
            port = self.connection_config.get("port", 19530)
            user = self.connection_config.get("user")
            password = self.connection_config.get("password")
            secure = self.connection_config.get("secure", False)

            # Create alias for this connection
            self._alias = f"eco_{self.ecosystem_id}"

            # Connection parameters
            conn_params = {
                "alias": self._alias,
                "host": host,
                "port": str(port),
                "secure": secure,
            }

            if user and password:
                conn_params["user"] = user
                conn_params["password"] = password

            # Connect to Milvus
            connections.connect(**conn_params)

            # Store configuration
            self._dimension = self.connection_config.get("dimension", 1536)
            self._index_type = self.connection_config.get("index_type", "IVF_FLAT")
            self._metric_type = self.connection_config.get("metric_type", "COSINE")
            self._nlist = self.connection_config.get("nlist", 1024)
            self._nprobe = self.connection_config.get("nprobe", 10)

            # Store client reference (connections module is the client in pymilvus)
            self.client = connections

            logger.info(
                f"Initialized Milvus client for ecosystem {self.ecosystem_id}: "
                f"host={host}:{port}, dimension={self._dimension}"
            )

        except Exception as e:
            logger.error(f"Failed to initialize Milvus client: {e}")
            raise

    def _get_partition_name(self) -> str:
        """Get the Milvus partition name for this ecosystem."""
        return f"eco_{self.ecosystem_id}"

    def create_collection(
        self,
        collection_name: str,
        embedding_dimension: int,
        distance_metric: str = "cosine",
    ) -> bool:
        """
        Create a new collection in Milvus.

        Creates the collection if it doesn't exist and adds a partition
        for this ecosystem.
        """
        try:
            from pymilvus import (
                Collection,
                CollectionSchema,
                FieldSchema,
                DataType,
                utility,
            )

            physical_name = self.to_physical_collection_name(collection_name)

            # Map distance metric
            metric_map = {
                "cosine": "COSINE",
                "euclidean": "L2",
                "l2": "L2",
                "dot": "IP",
                "ip": "IP",
            }
            metric_type = metric_map.get(distance_metric.lower(), self._metric_type)

            # Check if collection exists
            if not utility.has_collection(physical_name, using=self._alias):
                # Define schema
                fields = [
                    FieldSchema(
                        name="id", dtype=DataType.VARCHAR, is_primary=True, max_length=256
                    ),
                    FieldSchema(name="content", dtype=DataType.VARCHAR, max_length=65535),
                    FieldSchema(
                        name="embedding",
                        dtype=DataType.FLOAT_VECTOR,
                        dim=embedding_dimension,
                    ),
                    FieldSchema(name="metadata", dtype=DataType.JSON),
                ]

                schema = CollectionSchema(
                    fields=fields,
                    description=f"Collection for {collection_name}",
                )

                # Create collection
                collection = Collection(
                    name=physical_name, schema=schema, using=self._alias
                )

                # Create index
                index_params = {
                    "index_type": self._index_type,
                    "metric_type": metric_type,
                    "params": {"nlist": self._nlist},
                }

                if self._index_type == "HNSW":
                    index_params["params"] = {"M": 16, "efConstruction": 256}

                collection.create_index(
                    field_name="embedding", index_params=index_params
                )

                logger.info(
                    f"Created Milvus collection: logical={collection_name} "
                    f"physical={physical_name}"
                )
            else:
                collection = Collection(physical_name, using=self._alias)

            # Create partition for this ecosystem if it doesn't exist
            partition_name = self._get_partition_name()
            if not collection.has_partition(partition_name):
                collection.create_partition(partition_name)
                logger.info(f"Created partition {partition_name} in {physical_name}")

            return True

        except Exception as e:
            logger.error(f"Failed to create Milvus collection {collection_name}: {e}")
            return False

    def delete_collection(self, collection_name: str) -> bool:
        """
        Delete a collection from Milvus.

        This deletes the entire collection, not just the ecosystem's partition.
        """
        try:
            from pymilvus import utility

            physical_name = self.to_physical_collection_name(collection_name)

            if utility.has_collection(physical_name, using=self._alias):
                utility.drop_collection(physical_name, using=self._alias)
                logger.info(
                    f"Deleted Milvus collection: logical={collection_name} "
                    f"physical={physical_name}"
                )

            return True

        except Exception as e:
            logger.error(f"Failed to delete Milvus collection {collection_name}: {e}")
            return False

    def add_documents(
        self, collection_name: str, documents: List[Dict[str, Any]]
    ) -> List[str]:
        """
        Add documents to Milvus collection.

        Documents are inserted into the ecosystem's partition.
        """
        try:
            from pymilvus import Collection

            physical_name = self.to_physical_collection_name(collection_name)
            partition_name = self._get_partition_name()
            batch_size = self.connection_config.get("batch_size", 100)

            collection = Collection(physical_name, using=self._alias)
            collection.load()

            # Prepare data
            ids = []
            contents = []
            embeddings = []
            metadatas = []

            for doc in documents:
                ids.append(str(doc["id"]))
                contents.append(doc.get("content", "")[:65535])  # Truncate to max length
                embeddings.append(doc["embedding"])
                metadatas.append(doc.get("metadata", {}))

            # Insert in batches
            vector_ids = []
            for i in range(0, len(ids), batch_size):
                batch_ids = ids[i : i + batch_size]
                batch_contents = contents[i : i + batch_size]
                batch_embeddings = embeddings[i : i + batch_size]
                batch_metadatas = metadatas[i : i + batch_size]

                data = [batch_ids, batch_contents, batch_embeddings, batch_metadatas]

                collection.insert(data, partition_name=partition_name)
                vector_ids.extend(batch_ids)

            # Flush to persist
            collection.flush()

            logger.info(
                f"Added {len(vector_ids)} documents to Milvus collection: "
                f"logical={collection_name} partition={partition_name}"
            )
            return vector_ids

        except Exception as e:
            logger.error(
                f"Failed to add documents to Milvus collection {collection_name}: {e}"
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
        Search documents in Milvus collection.

        Searches within the ecosystem's partition.
        """
        try:
            from pymilvus import Collection

            effective_filter = metadata_filter or filters

            # Generate query embedding
            query_embedding = self.get_embedding(query)

            # Try candidate physical names
            last_err = None
            search_result = None

            for physical_name in self.candidate_physical_collection_names(collection_name):
                try:
                    from pymilvus import utility

                    if not utility.has_collection(physical_name, using=self._alias):
                        continue

                    collection = Collection(physical_name, using=self._alias)
                    collection.load()

                    # Build search parameters
                    search_params = {
                        "metric_type": self._metric_type,
                        "params": {"nprobe": self._nprobe},
                    }

                    if self._index_type == "HNSW":
                        search_params["params"] = {"ef": 64}

                    # Build filter expression
                    expr = None
                    if effective_filter:
                        expr = self._build_milvus_filter(effective_filter)

                    # Search in ecosystem partition
                    partition_name = self._get_partition_name()
                    partition_names = (
                        [partition_name]
                        if collection.has_partition(partition_name)
                        else None
                    )

                    search_result = collection.search(
                        data=[query_embedding],
                        anns_field="embedding",
                        param=search_params,
                        limit=top_k,
                        expr=expr,
                        output_fields=["id", "content", "metadata"],
                        partition_names=partition_names,
                    )
                    break

                except Exception as e:
                    last_err = e
                    continue

            if search_result is None:
                raise last_err or RuntimeError(
                    "Milvus search failed for all candidate collections"
                )

            # Format results
            results = []
            for hits in search_result:
                for hit in hits:
                    result = {
                        "id": hit.id,
                        "content": hit.entity.get("content", ""),
                        "metadata": hit.entity.get("metadata", {}),
                        "distance": hit.distance,
                        "similarity_score": self.calculate_similarity_score(
                            hit.distance, "cosine"
                        ),
                    }
                    results.append(result)

            logger.info(
                f"Search completed for logical collection {collection_name}, "
                f"found {len(results)} results"
            )
            return results

        except Exception as e:
            logger.error(f"Failed to search Milvus collection {collection_name}: {e}")
            return []

    def delete_documents(
        self, collection_name: str, document_ids: List[str]
    ) -> bool:
        """
        Delete documents from Milvus collection.
        """
        try:
            from pymilvus import Collection

            physical_name = self.to_physical_collection_name(collection_name)
            collection = Collection(physical_name, using=self._alias)
            collection.load()

            # Build delete expression
            id_list = ", ".join([f'"{id}"' for id in document_ids])
            expr = f"id in [{id_list}]"

            collection.delete(expr)

            logger.info(
                f"Deleted {len(document_ids)} documents from Milvus collection: "
                f"logical={collection_name} physical={physical_name}"
            )
            return True

        except Exception as e:
            logger.error(
                f"Failed to delete documents from Milvus collection {collection_name}: {e}"
            )
            return False

    def get_collection_stats(self, collection_name: str) -> Dict[str, Any]:
        """
        Get collection statistics from Milvus.
        """
        try:
            from pymilvus import Collection, utility

            last_err = None
            for physical_name in self.candidate_physical_collection_names(collection_name):
                try:
                    if not utility.has_collection(physical_name, using=self._alias):
                        continue

                    collection = Collection(physical_name, using=self._alias)

                    # Get partition stats
                    partition_name = self._get_partition_name()
                    partition_stats = None
                    if collection.has_partition(partition_name):
                        partition = collection.partition(partition_name)
                        partition_stats = {
                            "num_entities": partition.num_entities,
                        }

                    return {
                        "collection_name": collection_name,
                        "physical_collection_name": physical_name,
                        "num_entities": collection.num_entities,
                        "partition_name": partition_name,
                        "partition_stats": partition_stats,
                        "description": collection.description,
                    }

                except Exception as e:
                    last_err = e
                    continue

            if last_err:
                raise last_err

            return {}

        except Exception as e:
            logger.error(
                f"Failed to get Milvus collection stats for {collection_name}: {e}"
            )
            return {}

    def health_check(self) -> Dict[str, Any]:
        """Check Milvus service health."""
        try:
            from pymilvus import utility, connections

            # Check connection
            if not connections.has_connection(self._alias):
                return {
                    "status": "unhealthy",
                    "provider": "milvus",
                    "ecosystem_id": self.ecosystem_id,
                    "error": "Not connected",
                }

            # List collections as health indicator
            collections = utility.list_collections(using=self._alias)

            health_info = {
                "status": "healthy",
                "provider": "milvus",
                "ecosystem_id": self.ecosystem_id,
                "collections_count": len(collections),
                "collections": collections[:10],  # Limit for readability
            }

            return health_info

        except Exception as e:
            logger.error(f"Milvus health check failed: {e}")
            return {
                "status": "unhealthy",
                "provider": "milvus",
                "ecosystem_id": self.ecosystem_id,
                "error": str(e),
            }

    def get_provider_info(self) -> Dict[str, Any]:
        """Get Milvus provider information."""
        return {
            "name": "milvus",
            "display_name": "Milvus",
            "description": "Distributed vector database for AI applications",
            "type": "distributed",
            "features": [
                "partitions",
                "gpu_acceleration",
                "hybrid_search",
                "streaming_insert",
                "multiple_index_types",
            ],
            "complexity": "medium",
            "performance": "high",
            "cost": "low",
        }

    def _build_milvus_filter(self, filters: Dict[str, Any]) -> str:
        """
        Build Milvus filter expression from generic filter dict.

        Milvus uses SQL-like expressions:
        - metadata['field'] == 'value'
        - metadata['field'] > 10
        - metadata['field'] in ['a', 'b']

        Args:
            filters: Generic filter dictionary

        Returns:
            Milvus filter expression string
        """
        expressions = []

        for key, value in filters.items():
            if key.startswith("$"):
                # Handle logical operators
                if key == "$and":
                    sub_exprs = [self._build_milvus_filter(cond) for cond in value]
                    expressions.append(f"({' and '.join(sub_exprs)})")
                elif key == "$or":
                    sub_exprs = [self._build_milvus_filter(cond) for cond in value]
                    expressions.append(f"({' or '.join(sub_exprs)})")
            elif isinstance(value, dict):
                # Handle operators
                for operator, op_value in value.items():
                    if operator == "$eq":
                        expressions.append(f"metadata['{key}'] == {repr(op_value)}")
                    elif operator == "$ne":
                        expressions.append(f"metadata['{key}'] != {repr(op_value)}")
                    elif operator == "$gt":
                        expressions.append(f"metadata['{key}'] > {op_value}")
                    elif operator == "$gte":
                        expressions.append(f"metadata['{key}'] >= {op_value}")
                    elif operator == "$lt":
                        expressions.append(f"metadata['{key}'] < {op_value}")
                    elif operator == "$lte":
                        expressions.append(f"metadata['{key}'] <= {op_value}")
                    elif operator == "$in":
                        values = ", ".join([repr(v) for v in op_value])
                        expressions.append(f"metadata['{key}'] in [{values}]")
                    elif operator == "$nin":
                        values = ", ".join([repr(v) for v in op_value])
                        expressions.append(f"metadata['{key}'] not in [{values}]")
            else:
                # Simple equality
                expressions.append(f"metadata['{key}'] == {repr(value)}")

        return " and ".join(expressions) if expressions else ""

    def _build_metadata_filter(
        self, metadata_filter: Optional[Dict[str, Any]]
    ) -> Optional[str]:
        """
        Build a Milvus-specific metadata filter.

        Overrides base class method.
        """
        if not metadata_filter:
            return None
        return self._build_milvus_filter(metadata_filter)
