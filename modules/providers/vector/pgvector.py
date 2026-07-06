"""
PGVector Provider
Implements vector operations using PostgreSQL with pgvector extension.
"""

import json
import logging
import os
from typing import List, Dict, Any, Optional
import psycopg2
from psycopg2.extras import RealDictCursor, Json
from psycopg2 import sql
import numpy as np

from modules.providers.vector.base import BaseVectorProvider

logger = logging.getLogger(__name__)


class VectorStorageError(RuntimeError):
    """Raised when vector storage fails with an actionable provider error."""


def _normalize_embedding_vector(value: Any, *, vector_id: str) -> List[float]:
    """Return a plain Python float list suitable for pgvector bindings."""
    if isinstance(value, np.ndarray):
        value = value.tolist()
    if not isinstance(value, list):
        raise VectorStorageError(
            f"Document {vector_id!r} has invalid embedding type {type(value).__name__}"
        )
    if not value:
        raise VectorStorageError(f"Document {vector_id!r} has an empty embedding")

    normalized: List[float] = []
    for idx, item in enumerate(value):
        try:
            normalized.append(float(item))
        except (TypeError, ValueError) as exc:
            raise VectorStorageError(
                f"Document {vector_id!r} embedding contains non-numeric value at index {idx}"
            ) from exc
    return normalized

class PGVectorProvider(BaseVectorProvider):
    """PGVector provider implementation using PostgreSQL with pgvector extension."""

    def default_namespace_collections(self) -> bool:
        # Shared DB backend; prevent cross-ecosystem collisions by default.
        return True

    def _table_name_for_collection(self, logical_collection_name: str) -> str:
        """
        Map logical collection name -> safe physical table name.

        - Applies provider-layer namespacing (eco_{id}__) via BaseVectorProvider
        - Produces a Postgres-identifier-safe string
        """
        physical = self.to_physical_collection_name(logical_collection_name)
        safe = "".join(ch if (ch.isalnum() or ch == "_") else "_" for ch in physical)
        while "__" in safe:
            safe = safe.replace("__", "_")
        safe = safe.strip("_")
        if not safe:
            raise ValueError("Collection name became empty after PGVector table sanitization")
        return f"collection_{safe}"

    def _candidate_table_names(self, logical_collection_name: str) -> List[str]:
        primary = self._table_name_for_collection(logical_collection_name)
        if not self.allow_legacy_unprefixed_collections():
            return [primary]
        legacy = self.sanitize_collection_name(logical_collection_name, max_len=128)
        legacy_safe = "".join(ch if (ch.isalnum() or ch == "_") else "_" for ch in legacy).strip("_")
        legacy_table = f"collection_{legacy_safe}" if legacy_safe else primary
        if legacy_table == primary:
            return [primary]
        return [primary, legacy_table]
    
    def __init__(self, ecosystem_id: int, connection_config: Dict[str, Any]):
        super().__init__(ecosystem_id, connection_config)
        self.connection = None
        self._initialize_client()
    
    def _initialize_client(self):
        """Initialize PostgreSQL connection with pgvector.

        Connection parameters are resolved in order:
        1. Environment variables (PGVECTOR_HOST, PGVECTOR_PORT, etc.)
        2. connection_config from database
        3. Default values
        """
        try:
            # Extract connection parameters - env vars take precedence
            host = os.environ.get("PGVECTOR_HOST") or self.connection_config.get("host", "localhost")
            port = int(os.environ.get("PGVECTOR_PORT", 0) or self.connection_config.get("port", 5432))
            database = os.environ.get("PGVECTOR_DATABASE") or self.connection_config.get("database", "app_db")
            user = os.environ.get("PGVECTOR_USER") or self.connection_config.get("user", "postgres")
            password = os.environ.get("PGVECTOR_PASSWORD") or self.connection_config.get("password", "postgres")

            logger.info(f"PGVector connecting to {host}:{port}/{database} as {user}")
            
            # Create connection
            self.connection = psycopg2.connect(
                host=host,
                port=port,
                database=database,
                user=user,
                password=password
            )
            
            # Enable pgvector extension
            with self.connection.cursor() as cursor:
                cursor.execute("CREATE EXTENSION IF NOT EXISTS vector")
                self.connection.commit()
            
            logger.info(f"Initialized PGVector connection for ecosystem {self.ecosystem_id}")
            
        except Exception as e:
            logger.error(f"Failed to initialize PGVector connection: {e}")
            raise
    
    def create_collection(self, collection_name: str, embedding_dimension: int, distance_metric: str = "cosine") -> bool:
        """Create a new collection (table) in PostgreSQL with vector support."""
        try:
            # Map distance metric to pgvector operator
            distance_map = {
                "cosine": "cosine_distance",
                "euclidean": "euclidean_distance",
                "dot": "dot_product"
            }
            distance_operator = distance_map.get(distance_metric, "cosine_distance")
            
            # Create table with vector column (namespaced + safe identifier)
            table_name = self._table_name_for_collection(collection_name)
            
            with self.connection.cursor() as cursor:
                # Create table
                if not isinstance(embedding_dimension, int) or embedding_dimension <= 0:
                    raise ValueError("embedding_dimension must be a positive integer")
                cursor.execute(
                    sql.SQL(
                        """
                        CREATE TABLE IF NOT EXISTS {table} (
                            id SERIAL PRIMARY KEY,
                            vector_id VARCHAR(255) UNIQUE NOT NULL,
                            content TEXT NOT NULL,
                            metadata JSONB DEFAULT '{{}}'::jsonb,
                            embedding vector({dim}),
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                        )
                        """
                    ).format(
                        table=sql.Identifier(table_name),
                        dim=sql.SQL(str(int(embedding_dimension))),
                    )
                )
                
                # Create index for vector similarity search
                index_name = f"idx_{table_name}_embedding"
                cursor.execute(
                    sql.SQL(
                        """
                        CREATE INDEX IF NOT EXISTS {idx}
                        ON {table}
                        USING ivfflat (embedding vector_cosine_ops)
                        WITH (lists = 100)
                        """
                    ).format(idx=sql.Identifier(index_name), table=sql.Identifier(table_name))
                )
                
                self.connection.commit()
            
            logger.info(f"Created PGVector collection: {collection_name}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to create PGVector collection {collection_name}: {e}")
            return False
    
    def delete_collection(self, collection_name: str) -> bool:
        """Delete a collection (table) from PostgreSQL."""
        try:
            table_name = self._table_name_for_collection(collection_name)
            
            with self.connection.cursor() as cursor:
                cursor.execute(sql.SQL("DROP TABLE IF EXISTS {table}").format(table=sql.Identifier(table_name)))
                self.connection.commit()
            
            logger.info(f"Deleted PGVector collection: {collection_name}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to delete PGVector collection {collection_name}: {e}")
            return False
    
    def add_documents(self, collection_name: str, documents: List[Dict[str, Any]]) -> List[str]:
        """Add documents to PGVector collection."""
        try:
            # Always write to namespaced (primary) table.
            self.last_error = None
            table_name = self._table_name_for_collection(collection_name)
            vector_ids = []
            
            with self.connection.cursor() as cursor:
                for doc in documents:
                    # Convert embedding to PostgreSQL vector format (list, not bytes)
                    vector_id = doc["id"]
                    embedding_list = _normalize_embedding_vector(
                        doc["embedding"],
                        vector_id=vector_id,
                    )

                    cursor.execute(
                        sql.SQL(
                            """
                            INSERT INTO {table} (vector_id, content, metadata, embedding)
                            VALUES (%s, %s, %s, %s::vector)
                            ON CONFLICT (vector_id) DO UPDATE SET
                            content = EXCLUDED.content,
                            metadata = EXCLUDED.metadata,
                            embedding = EXCLUDED.embedding
                            """
                        ).format(table=sql.Identifier(table_name)),
                        (
                            vector_id,
                            doc["content"],
                            Json(doc.get("metadata", {})),  # Use psycopg2 Json adapter for JSONB
                            str(embedding_list),  # pgvector expects string like '[1.0, 2.0, ...]'
                        ),
                    )
                    
                    vector_ids.append(vector_id)
                
                self.connection.commit()
            
            logger.info(f"Added {len(vector_ids)} documents to PGVector collection {collection_name}")
            return vector_ids
            
        except Exception as e:
            self.last_error = str(e)
            try:
                self.connection.rollback()
            except Exception:
                logger.debug("Failed to rollback PGVector transaction after add_documents error", exc_info=True)
            logger.error(
                "Failed to add documents to PGVector collection %s (table=%s, documents=%s): %s",
                collection_name,
                self._table_name_for_collection(collection_name),
                len(documents),
                e,
                exc_info=True,
            )
            return []
    
    def search(
        self,
        collection_name: str,
        query: str,
        top_k: int = 5,
        filters: Optional[Dict[str, Any]] = None,
        metadata_filter: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        """Search documents in PGVector collection with metadata filtering.

        Args:
            collection_name: Name of the collection to search
            query: Search query text
            top_k: Number of results to return
            filters: Legacy filter parameter (deprecated)
            metadata_filter: New metadata filter supporting complex queries:
                - Simple: {"conversation_id": 123}
                - $or: {"$or": [{"conversation_id": 123}, {"visibility": "ecosystem"}]}
                - $in: {"visibility": {"$in": ["agent", "ecosystem"]}}
        """
        try:
            # Generate query embedding and convert to pgvector format
            query_embedding = self.get_embedding(query)
            if isinstance(query_embedding, np.ndarray):
                query_embedding = query_embedding.tolist()
            query_vector_str = str(query_embedding)  # pgvector expects '[1.0, 2.0, ...]'

            # Build WHERE clause for metadata filter
            active_filter = metadata_filter or filters
            where_fragments, filter_params = self._build_pgvector_filter(active_filter)

            where_clause = sql.SQL("")
            if where_fragments:
                joined = where_fragments[0]
                for frag in where_fragments[1:]:
                    joined = joined + sql.SQL(" AND ") + frag
                where_clause = sql.SQL("WHERE ") + joined

            # Perform similarity search with namespaced-first, legacy fallback.
            with self.connection.cursor(cursor_factory=RealDictCursor) as cursor:
                last_err: Exception | None = None
                rows = None
                for table_name in self._candidate_table_names(collection_name):
                    try:
                        query_sql = sql.SQL(
                            """
                            SELECT vector_id, content, metadata,
                                   1 - (embedding <=> %s::vector) as similarity_score
                            FROM {table}
                            {where_clause}
                            ORDER BY embedding <=> %s::vector
                            LIMIT %s
                            """
                        ).format(table=sql.Identifier(table_name), where_clause=where_clause)

                        exec_params = [query_vector_str, *filter_params, query_vector_str, top_k]
                        cursor.execute(query_sql, exec_params)
                        rows = cursor.fetchall()
                        break
                    except Exception as e:
                        last_err = e
                        continue

                if rows is None:
                    raise last_err or RuntimeError("PGVector search failed for all candidate collection tables")

                results = []
                for row in rows:
                    results.append(
                        {
                            "id": row["vector_id"],
                            "content": row["content"],
                            "metadata": row["metadata"],
                            "similarity_score": float(row["similarity_score"]),
                        }
                    )
            
            logger.info(f"Search completed for collection {collection_name}, found {len(results)} results")
            return results
            
        except Exception as e:
            # Record the failure on the instance (same idiom as
            # add_documents) so callers can distinguish "no matches"
            # from "search infrastructure failed" — e.g. an exhausted
            # embedding provider used to surface as an empty result set.
            # Return [] is kept for backward compatibility with callers
            # that don't check last_error.
            self.last_error = str(e)
            logger.error(f"Failed to search PGVector collection {collection_name}: {e}")
            return []

    def delete_documents(self, collection_name: str, document_ids: List[str]) -> bool:
        """Delete documents from PGVector collection."""
        try:
            table_name = self._table_name_for_collection(collection_name)
            
            with self.connection.cursor() as cursor:
                # Use parameterized query to avoid SQL injection
                placeholders = ','.join(['%s'] * len(document_ids))
                cursor.execute(
                    sql.SQL("DELETE FROM {table} WHERE vector_id IN (" + placeholders + ")").format(
                        table=sql.Identifier(table_name)
                    ),
                    document_ids,
                )
                
                self.connection.commit()
            
            logger.info(f"Deleted {len(document_ids)} documents from PGVector collection {collection_name}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to delete documents from PGVector collection {collection_name}: {e}")
            return False

    def fetch_documents(self, collection_name: str, vector_ids: List[str]) -> List[Dict[str, Any]]:
        """Fetch stored rows (with embeddings) by vector id from a PGVector collection."""
        if not vector_ids:
            return []
        table_name = self._table_name_for_collection(collection_name)
        out: List[Dict[str, Any]] = []
        with self.connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                sql.SQL(
                    "SELECT vector_id, content, metadata, embedding FROM {table} WHERE vector_id = ANY(%s)"
                ).format(table=sql.Identifier(table_name)),
                (list(vector_ids),),
            )
            for row in cursor.fetchall():
                emb = row["embedding"]
                # pgvector returns the vector column as a text literal '[1,2,3]' unless the
                # psycopg2 adapter is registered; normalize to a plain float list either way.
                if isinstance(emb, str):
                    emb = json.loads(emb)
                out.append(
                    {
                        "id": row["vector_id"],
                        "content": row["content"],
                        "metadata": row["metadata"] or {},
                        "embedding": list(emb) if emb is not None else None,
                    }
                )
        return out

    def move_documents(
        self,
        source_collection_name: str,
        target_collection_name: str,
        vector_ids: List[str],
    ) -> int:
        """Atomically relocate rows between PGVector collection tables.

        Each PGVector collection is its own table, so a move is a backend-native
        ``INSERT ... SELECT`` (copying the native ``vector`` column, no re-embedding)
        followed by a ``DELETE`` from the source — both in one transaction.
        """
        if not vector_ids:
            return 0
        src_table = self._table_name_for_collection(source_collection_name)
        tgt_table = self._table_name_for_collection(target_collection_name)
        if src_table == tgt_table:
            return 0
        ids = list(vector_ids)
        try:
            with self.connection.cursor() as cursor:
                cursor.execute(
                    sql.SQL(
                        """
                        INSERT INTO {tgt} (vector_id, content, metadata, embedding)
                        SELECT vector_id, content, metadata, embedding
                        FROM {src}
                        WHERE vector_id = ANY(%s)
                        ON CONFLICT (vector_id) DO UPDATE SET
                            content = EXCLUDED.content,
                            metadata = EXCLUDED.metadata,
                            embedding = EXCLUDED.embedding
                        """
                    ).format(tgt=sql.Identifier(tgt_table), src=sql.Identifier(src_table)),
                    (ids,),
                )
                moved = cursor.rowcount
                cursor.execute(
                    sql.SQL("DELETE FROM {src} WHERE vector_id = ANY(%s)").format(
                        src=sql.Identifier(src_table)
                    ),
                    (ids,),
                )
                self.connection.commit()
            logger.info(
                "PGVector moved %s vectors from %s to %s",
                moved, source_collection_name, target_collection_name,
            )
            return int(moved or 0)
        except Exception as e:
            self.last_error = str(e)
            try:
                self.connection.rollback()
            except Exception:
                logger.debug("Failed to rollback PGVector transaction after move_documents error", exc_info=True)
            logger.error(
                "Failed to move documents in PGVector from %s to %s: %s",
                source_collection_name, target_collection_name, e, exc_info=True,
            )
            raise

    def get_collection_stats(self, collection_name: str) -> Dict[str, Any]:
        """Get collection statistics from PGVector."""
        try:
            table_name = self._table_name_for_collection(collection_name)
            
            with self.connection.cursor() as cursor:
                # Get row count
                cursor.execute(sql.SQL("SELECT COUNT(*) FROM {table}").format(table=sql.Identifier(table_name)))
                row_count = cursor.fetchone()[0]
                
                # Get table size
                cursor.execute("SELECT pg_size_pretty(pg_total_relation_size(%s))", (table_name,))
                table_size = cursor.fetchone()[0]
                
                # Get index info
                cursor.execute(
                    """
                    SELECT indexname, indexdef
                    FROM pg_indexes
                    WHERE tablename = %s
                    """,
                    (table_name,),
                )
                indexes = cursor.fetchall()
            
            stats = {
                "collection_name": collection_name,
                "vectors_count": row_count,
                "table_size": table_size,
                "indexes": [idx[0] for idx in indexes],
                "config": {
                    "provider": "pgvector",
                    "database": self.connection_config.get("database")
                }
            }
            
            return stats
            
        except Exception as e:
            logger.error(f"Failed to get PGVector collection stats for {collection_name}: {e}")
            return {}
    
    def health_check(self) -> Dict[str, Any]:
        """Check PGVector service health."""
        try:
            with self.connection.cursor() as cursor:
                # Check if pgvector extension is available
                cursor.execute("SELECT * FROM pg_extension WHERE extname = 'vector'")
                extension_exists = cursor.fetchone() is not None
                
                # Get database info
                cursor.execute("SELECT current_database(), version()")
                db_info = cursor.fetchone()
                
                # Count collections (tables with vector columns)
                cursor.execute("""
                    SELECT COUNT(*) FROM information_schema.tables 
                    WHERE table_name LIKE 'collection_%'
                """)
                collections_count = cursor.fetchone()[0]
                
                health_info = {
                    "status": "healthy" if extension_exists else "unhealthy",
                    "provider": "pgvector",
                    "ecosystem_id": self.ecosystem_id,
                    "collections_count": collections_count,
                    "database": db_info[0] if db_info else "unknown",
                    "extension_available": extension_exists
                }
                
                if not extension_exists:
                    health_info["error"] = "pgvector extension not available"
                
                return health_info
                
        except Exception as e:
            logger.error(f"PGVector health check failed: {e}")
            return {
                "status": "unhealthy",
                "provider": "pgvector",
                "ecosystem_id": self.ecosystem_id,
                "error": str(e)
            }
    
    def get_provider_info(self) -> Dict[str, Any]:
        """Get PGVector provider information."""
        return {
            "name": "pgvector",
            "display_name": "PGVector",
            "description": "PostgreSQL with vector extension for ACID-compliant vector storage",
            "type": "local",
            "features": ["acid_compliance", "sql_queries", "transactional"],
            "complexity": "medium",
            "performance": "high",
            "cost": "low"
        }

    def _build_pgvector_filter(
        self,
        metadata_filter: Optional[Dict[str, Any]]
    ) -> tuple[list[sql.SQL], list[Any]]:
        """
        Build PostgreSQL JSONB WHERE clauses from metadata filter.

        Args:
            metadata_filter: Filter in common format:
                - Simple: {"field": value}
                - Operators: {"field": {"$eq": val, "$in": [vals], "$ne": val}}
                - Logical: {"$or": [{...}, {...}], "$and": [{...}, {...}]}

        Returns:
            Tuple of (where_fragments, params) for use in SQL query
        """
        where_fragments: list[sql.SQL] = []
        filter_params: list[Any] = []

        if not metadata_filter:
            return where_fragments, filter_params

        self._build_filter_recursive(metadata_filter, where_fragments, filter_params)
        return where_fragments, filter_params

    def _build_filter_recursive(
        self,
        filter_dict: Dict[str, Any],
        where_fragments: list[sql.SQL],
        filter_params: list[Any],
        is_nested: bool = False
    ) -> Optional[sql.SQL]:
        """Recursively build filter clauses."""
        if not isinstance(filter_dict, dict):
            return None

        conditions: list[sql.SQL] = []

        for key, value in filter_dict.items():
            if key == "$or":
                # OR condition - combine sub-conditions with OR
                if isinstance(value, list) and value:
                    or_parts = []
                    for sub_filter in value:
                        sub_frags: list[sql.SQL] = []
                        sub_params: list[Any] = []
                        sub_sql = self._build_filter_recursive(sub_filter, sub_frags, sub_params, is_nested=True)
                        if sub_frags:
                            or_parts.append(sub_frags[0] if len(sub_frags) == 1 else sql.SQL(" AND ").join(sub_frags))
                            filter_params.extend(sub_params)
                    if or_parts:
                        conditions.append(sql.SQL("(") + sql.SQL(" OR ").join(or_parts) + sql.SQL(")"))

            elif key == "$and":
                # AND condition - combine sub-conditions with AND
                if isinstance(value, list) and value:
                    for sub_filter in value:
                        self._build_filter_recursive(sub_filter, conditions, filter_params, is_nested=True)

            elif key.startswith("$"):
                # Skip top-level operators that aren't handled
                continue

            elif isinstance(value, dict):
                # Field with operator(s): {"visibility": {"$in": ["agent", "ecosystem"]}}
                for operator, operator_value in value.items():
                    if operator == "$eq":
                        conditions.append(sql.SQL("metadata->>%s = %s"))
                        filter_params.extend([key, str(operator_value)])
                    elif operator == "$ne":
                        conditions.append(sql.SQL("metadata->>%s != %s"))
                        filter_params.extend([key, str(operator_value)])
                    elif operator == "$in":
                        if isinstance(operator_value, list) and operator_value:
                            placeholders = sql.SQL(", ").join([sql.SQL("%s")] * len(operator_value))
                            conditions.append(sql.SQL("metadata->>%s IN (") + placeholders + sql.SQL(")"))
                            filter_params.append(key)
                            filter_params.extend([str(v) for v in operator_value])
                    elif operator == "$nin":
                        if isinstance(operator_value, list) and operator_value:
                            placeholders = sql.SQL(", ").join([sql.SQL("%s")] * len(operator_value))
                            conditions.append(sql.SQL("metadata->>%s NOT IN (") + placeholders + sql.SQL(")"))
                            filter_params.append(key)
                            filter_params.extend([str(v) for v in operator_value])
                    elif operator == "$gt":
                        conditions.append(sql.SQL("(metadata->>%s)::numeric > %s"))
                        filter_params.extend([key, operator_value])
                    elif operator == "$gte":
                        conditions.append(sql.SQL("(metadata->>%s)::numeric >= %s"))
                        filter_params.extend([key, operator_value])
                    elif operator == "$lt":
                        conditions.append(sql.SQL("(metadata->>%s)::numeric < %s"))
                        filter_params.extend([key, operator_value])
                    elif operator == "$lte":
                        conditions.append(sql.SQL("(metadata->>%s)::numeric <= %s"))
                        filter_params.extend([key, operator_value])
            else:
                # Simple equality: {"conversation_id": 123}
                conditions.append(sql.SQL("metadata->>%s = %s"))
                filter_params.extend([key, str(value)])

        # Add conditions to where_fragments
        where_fragments.extend(conditions)
        return None

    def __del__(self):
        """Clean up database connection."""
        if hasattr(self, 'connection') and self.connection:
            self.connection.close() 