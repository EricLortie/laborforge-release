"""
Chroma Vector DB Provider
Implementation for ChromaDB vector database.

Supports two modes:
- Server mode (production): Uses HttpClient to connect to ChromaDB server container
- Local mode (development): Uses PersistentClient with file-based storage

Mode is auto-detected based on:
1. CHROMA_HOST environment variable (if set, use server mode)
2. host/port in connection_config (if set, use server mode)
3. Otherwise, use local mode with persist_directory
"""

import chromadb
from chromadb.config import Settings
from modules.providers.vector.base import BaseVectorProvider
import logging
import os
from typing import List, Dict, Any, Optional

logger = logging.getLogger(__name__)

class ChromaProvider(BaseVectorProvider):
    """Chroma vector DB provider supporting both server and local modes."""

    def _initialize_client(self):
        """Initialize Chroma client.

        Auto-detects mode based on configuration:
        - If CHROMA_HOST env var or host in config: use HttpClient (server mode)
        - Otherwise: use PersistentClient (local file mode)
        """
        try:
            # Check for server mode indicators
            chroma_host = os.environ.get("CHROMA_HOST") or self.connection_config.get("host")
            chroma_port = int(os.environ.get("CHROMA_PORT", 0) or self.connection_config.get("port", 0))

            if chroma_host and chroma_port:
                # Server mode - connect to ChromaDB server container
                self._initialize_http_client(chroma_host, chroma_port)
            else:
                # Local mode - use file-based persistent storage
                self._initialize_persistent_client()

        except Exception as e:
            logger.error(f"Failed to initialize Chroma client: {e}")
            raise

    def _initialize_http_client(self, host: str, port: int):
        """Initialize ChromaDB HttpClient for server mode."""
        logger.info(f"Initializing Chroma HttpClient for server mode: {host}:{port}")

        self.client = chromadb.HttpClient(
            host=host,
            port=port,
            settings=Settings(
                anonymized_telemetry=False,
            )
        )

        # Verify connection
        try:
            heartbeat = self.client.heartbeat()
            logger.info(f"Chroma server heartbeat: {heartbeat}")
        except Exception as e:
            logger.warning(f"Chroma server heartbeat check failed (may still work): {e}")

        logger.info(f"Initialized Chroma HttpClient for ecosystem {self.ecosystem_id} at {host}:{port}")
        self._mode = "server"

    def _initialize_persistent_client(self):
        """Initialize ChromaDB PersistentClient for local file mode."""
        persist_directory = self.connection_config.get(
            "persist_directory",
            f"/app/data/vector_db/chroma/ecosystem_{self.ecosystem_id}"
        )

        # Ensure directory exists
        os.makedirs(persist_directory, exist_ok=True)

        logger.info(f"Initializing Chroma PersistentClient at {persist_directory}")

        self.client = chromadb.PersistentClient(
            path=persist_directory,
            settings=Settings(
                anonymized_telemetry=False,
                allow_reset=True
            )
        )

        logger.info(f"Initialized Chroma PersistentClient for ecosystem {self.ecosystem_id}")
        self._mode = "local"
    
    def create_collection(self, collection_name: str, embedding_dimension: int, distance_metric: str = "cosine") -> bool:
        """Create Chroma collection."""
        logger.info(f"=== CHROMA CREATE COLLECTION START ===")
        logger.info(f"Collection name: {collection_name}")
        logger.info(f"Embedding dimension: {embedding_dimension}")
        logger.info(f"Distance metric: {distance_metric}")
        logger.info(f"Ecosystem ID: {self.ecosystem_id}")
        
        try:
            # Check if collection already exists
            existing_collections = self.client.list_collections()
            logger.info(f"Existing collections: {[col.name for col in existing_collections]}")
            
            if any(col.name == collection_name for col in existing_collections):
                logger.warning(f"Collection {collection_name} already exists")
                
                # Get the existing collection to check its dimension
                try:
                    existing_collection = self.client.get_collection(collection_name)
                    existing_metadata = existing_collection.metadata
                    logger.warning(f"Existing collection metadata: {existing_metadata}")
                    
                    # Check if dimensions match
                    existing_dim = existing_metadata.get("embedding_dimension")
                    if existing_dim and existing_dim != embedding_dimension:
                        logger.error(f"=== COLLECTION DIMENSION MISMATCH ===")
                        logger.error(f"Existing collection dimension: {existing_dim}")
                        logger.error(f"Requested dimension: {embedding_dimension}")
                        logger.error(f"This will cause issues when adding documents")
                        
                        # Check if collection has documents
                        try:
                            count = existing_collection.count()
                            logger.error(f"Existing collection document count: {count}")
                            
                            if count > 0:
                                logger.error(f"Collection has {count} documents with dimension {existing_dim}")
                                logger.error(f"Cannot safely recreate collection with different dimension")
                                return False
                            else:
                                logger.info(f"Collection is empty, can be safely recreated")
                        except Exception as e:
                            logger.warning(f"Could not check collection count: {e}")
                    else:
                        logger.info(f"Collection dimensions match: {embedding_dimension}")
                        
                except Exception as e:
                    logger.warning(f"Could not inspect existing collection: {e}")
                
                return True
            
            # Create collection with metadata (no embedding function - let first embedding determine dimension)
            logger.info(f"Creating new Chroma collection - dimension will be determined by first embedding")
            logger.info(f"Expected dimension: {embedding_dimension}")
            
            # Create collection without embedding function to let first embedding determine dimension
            # This prevents ChromaDB from using its default 384-dimension embedding function.
            # get_or_create: concurrent RAG tasks race past the existence check above,
            # and a plain create_collection then fails with UniqueConstraintError.
            self.client.get_or_create_collection(
                name=collection_name,
                metadata={
                    "ecosystem_id": self.ecosystem_id,
                    "embedding_dimension": embedding_dimension,
                    "distance_metric": distance_metric,
                    "provider": "chroma"
                }
            )
            
            logger.info(f"=== CHROMA CREATE COLLECTION SUCCESS ===")
            logger.info(f"Created Chroma collection: {collection_name} with dimension {embedding_dimension}")
            
            # Verify the collection was created correctly
            try:
                created_collection = self.client.get_collection(collection_name)
                created_metadata = created_collection.metadata
                logger.info(f"Verified collection metadata: {created_metadata}")
            except Exception as e:
                logger.warning(f"Could not verify created collection: {e}")
            
            return True
            
        except Exception as e:
            logger.error(f"=== CHROMA CREATE COLLECTION FAILED ===")
            logger.error(f"Failed to create Chroma collection {collection_name}: {e}")
            logger.error(f"Exception type: {type(e).__name__}")
            logger.error(f"Exception details: {str(e)}")
            return False
    
    def delete_collection(self, collection_name: str) -> bool:
        """Delete Chroma collection."""
        logger.info(f"=== CHROMA DELETE COLLECTION START ===")
        logger.info(f"Collection name: {collection_name}")
        
        try:
            # Check if collection exists first
            try:
                collection = self.client.get_collection(collection_name)
                count = collection.count()
                metadata = collection.metadata
                logger.info(f"Collection to delete has {count} documents")
                logger.info(f"Collection metadata: {metadata}")
            except Exception as e:
                logger.warning(f"Could not inspect collection before deletion: {e}")
            
            self.client.delete_collection(collection_name)
            logger.info(f"=== CHROMA DELETE COLLECTION SUCCESS ===")
            logger.info(f"Deleted Chroma collection: {collection_name}")
            return True
        except Exception as e:
            logger.error(f"=== CHROMA DELETE COLLECTION FAILED ===")
            logger.error(f"Failed to delete Chroma collection {collection_name}: {e}")
            logger.error(f"Exception type: {type(e).__name__}")
            return False
    
    def recreate_collection_with_dimension(self, collection_name: str, new_dimension: int, distance_metric: str = "cosine") -> bool:
        """Delete and recreate a collection with a new dimension."""
        logger.info(f"=== CHROMA RECREATE COLLECTION START ===")
        logger.info(f"Collection name: {collection_name}")
        logger.info(f"New dimension: {new_dimension}")
        
        try:
            # First delete the existing collection
            if not self.delete_collection(collection_name):
                logger.error(f"Failed to delete collection {collection_name}")
                return False
            
            # Then create it with the new dimension
            if not self.create_collection(collection_name, new_dimension, distance_metric):
                logger.error(f"Failed to recreate collection {collection_name}")
                return False
            
            logger.info(f"=== CHROMA RECREATE COLLECTION SUCCESS ===")
            logger.info(f"Successfully recreated collection {collection_name} with dimension {new_dimension}")
            return True
            
        except Exception as e:
            logger.error(f"=== CHROMA RECREATE COLLECTION FAILED ===")
            logger.error(f"Failed to recreate collection {collection_name}: {e}")
            return False
    
    def cleanup_orphaned_documents(self, collection_name: str) -> int:
        """
        Clean up orphaned documents (metadata without embeddings) from collection.
        
        Returns: Number of documents cleaned up
        """
        try:
            collection = self.client.get_collection(collection_name)
            
            # Get all documents
            all_docs = collection.get(include=["embeddings", "metadatas"])
            
            if not all_docs or "ids" not in all_docs:
                logger.info(f"No documents to clean up in {collection_name}")
                return 0
            
            # Find documents without embeddings
            orphaned_ids = []
            for i, doc_id in enumerate(all_docs["ids"]):
                embeddings = all_docs.get("embeddings", [])
                if i >= len(embeddings) or embeddings[i] is None:
                    orphaned_ids.append(doc_id)
            
            if orphaned_ids:
                logger.info(f"Found {len(orphaned_ids)} orphaned documents in {collection_name}, removing...")
                collection.delete(ids=orphaned_ids)
                logger.info(f"Cleaned up {len(orphaned_ids)} orphaned documents")
                return len(orphaned_ids)
            else:
                logger.info(f"No orphaned documents found in {collection_name}")
                return 0
                
        except Exception as e:
            logger.error(f"Error cleaning up orphaned documents: {e}")
            return 0
    
    def add_documents(self, collection_name: str, documents: List[Dict[str, Any]]) -> List[str]:
        """Add documents to Chroma collection."""
        logger.info(f"=== CHROMA ADD DOCUMENTS START ===")
        logger.info(f"Collection: {collection_name}, Documents: {len(documents)}")
        
        try:
            # Check if collection exists, create if it doesn't
            try:
                collection = self.client.get_collection(collection_name)
                logger.info(f"Got existing collection: {collection.name}")
                
                # === COMPREHENSIVE COLLECTION INSPECTION ===
                logger.info(f"=== COLLECTION INSPECTION START ===")
                logger.info(f"Collection name: {collection.name}")
                
                # Get collection metadata
                try:
                    collection_metadata = collection.metadata
                    logger.info(f"Collection metadata: {collection_metadata}")
                except Exception as e:
                    logger.warning(f"Could not get collection metadata: {e}")
                    collection_metadata = {}
                
                # Get collection count
                try:
                    collection_count = collection.count()
                    logger.info(f"Collection document count: {collection_count}")
                except Exception as e:
                    logger.warning(f"Could not get collection count: {e}")
                    collection_count = 0
                
                # Check if collection has any existing documents to determine dimension
                existing_dimension = None
                if collection_count > 0:
                    try:
                        # Get a sample document to check embedding dimension
                        # IMPORTANT: Must explicitly include embeddings in the query
                        sample_results = collection.get(limit=1, include=["embeddings"])
                        # Fix: Check length instead of boolean (numpy array ambiguity)
                        if sample_results and "embeddings" in sample_results and len(sample_results["embeddings"]) > 0:
                            # Verify the embedding itself is not None
                            if sample_results["embeddings"][0] is not None:
                                existing_dimension = len(sample_results["embeddings"][0])
                                logger.info(f"Existing collection embedding dimension: {existing_dimension}")
                            else:
                                logger.warning("Collection has documents but embeddings are None")
                        else:
                            logger.warning("Collection has documents but no embeddings found")
                            logger.warning(f"Sample results keys: {sample_results.keys() if sample_results else 'None'}")
                    except Exception as e:
                        logger.warning(f"Could not determine existing collection dimension: {e}")
                else:
                    logger.info("Collection is empty, no existing dimension to check")
                
                # Get embedding dimension from new documents
                new_dimension = None
                if documents and documents[0].get("embedding"):
                    new_dimension = len(documents[0]["embedding"])
                    logger.info(f"New documents embedding dimension: {new_dimension}")
                    
                    # Validate all documents have same dimension
                    for i, doc in enumerate(documents):
                        doc_embedding = doc.get("embedding")
                        if doc_embedding:
                            doc_dim = len(doc_embedding)
                            if doc_dim != new_dimension:
                                logger.error(f"Document {i} has inconsistent embedding dimension: {doc_dim} (expected {new_dimension})")
                        else:
                            logger.error(f"Document {i} has no embedding")
                else:
                    logger.error("No documents or no embedding in first document")
                
                # === DIMENSION VALIDATION ===
                logger.info(f"=== DIMENSION VALIDATION ===")
                logger.info(f"Existing collection dimension: {existing_dimension}")
                logger.info(f"New documents dimension: {new_dimension}")
                
                if existing_dimension is not None and new_dimension is not None:
                    if existing_dimension != new_dimension:
                        logger.error(f"=== DIMENSION MISMATCH DETECTED ===")
                        logger.error(f"Collection '{collection_name}' has dimension {existing_dimension}")
                        logger.error(f"New documents have dimension {new_dimension}")
                        logger.error(f"This will cause ChromaDB to fail with InvalidDimensionException")
                        
                        # Log collection details for debugging
                        logger.error(f"Collection metadata: {collection_metadata}")
                        logger.error(f"Collection count: {collection_count}")
                        
                        # Check database record for comparison
                        try:
                            from modules.database import SessionLocal
                            from modules.models import EcosystemVectorCollection
                            
                            db = SessionLocal()
                            try:
                                db_collection = db.query(EcosystemVectorCollection).filter(
                                    EcosystemVectorCollection.collection_name == collection_name,
                                    EcosystemVectorCollection.ecosystem_id == self.ecosystem_id
                                ).first()
                                
                                if db_collection:
                                    logger.error(f"Database collection record dimension: {db_collection.embedding_dimension}")
                                    logger.error(f"Database collection ID: {db_collection.id}")
                                    logger.error(f"Database collection provider: {db_collection.provider_id}")
                                    logger.error(f"Database collection metadata: {db_collection.collection_metadata}")
                                else:
                                    logger.error(f"No database record found for collection '{collection_name}'")
                            finally:
                                db.close()
                        except Exception as e:
                            logger.error(f"Could not check database collection record: {e}")
                        
                        # Auto-resolve by recreating collection with correct dimension
                        logger.info(f"=== AUTO-RESOLVING DIMENSION MISMATCH ===")
                        logger.info(f"Recreating collection '{collection_name}' with correct dimension: {new_dimension}")
                        
                        if self.recreate_collection_with_dimension(collection_name, new_dimension):
                            logger.info(f"✅ Successfully recreated collection with correct dimension")
                            # Get the recreated collection
                            collection = self.client.get_collection(collection_name)
                        else:
                            logger.error(f"❌ Failed to recreate collection with correct dimension")
                            return []
                    else:
                        logger.info(f"Dimension validation passed: {new_dimension}")
                else:
                    logger.warning("Could not validate dimensions - proceeding with caution")
                
                logger.info(f"=== COLLECTION INSPECTION END ===")
                
            except Exception as e:
                logger.info(f"Collection {collection_name} does not exist, will be created automatically by ChromaDB")
                # Get embedding dimension from first document
                embedding_dimension = None
                if documents and documents[0].get("embedding"):
                    embedding_dimension = len(documents[0]["embedding"])
                    logger.info(f"First document has embedding dimension: {embedding_dimension}")
                
                if not embedding_dimension:
                    logger.error("Cannot proceed: no embedding dimension available")
                    return []
                
                # Don't create collection upfront - let ChromaDB create it automatically
                # when the first document is added. This ensures the correct dimension is used.
                logger.info(f"Will let ChromaDB create collection '{collection_name}' with dimension {embedding_dimension} automatically")
                collection = None  # Will be created when we add documents
            
            # Prepare data for ChromaDB
            ids = []
            contents = []
            metadatas = []
            embeddings = []
            
            for i, doc in enumerate(documents):
                doc_id = doc.get("id")
                if not doc_id:
                    logger.warning(f"Document {i} missing ID, skipping: {doc}")
                    continue
                
                content = doc.get("content", "")
                metadata = doc.get("metadata", {})
                embedding = doc.get("embedding")
                
                logger.debug(f"Document {i}: id={doc_id}, content_length={len(content)}, metadata_keys={list(metadata.keys())}")
                
                # Validate embedding
                if not isinstance(embedding, list):
                    logger.error(f"Document {i} has invalid embedding type: {type(embedding)}")
                    continue
                
                if len(embedding) == 0:
                    logger.error(f"Document {i} has empty embedding")
                    continue
                
                ids.append(doc_id)
                contents.append(content)
                metadatas.append(metadata)
                embeddings.append(embedding)
            
            logger.info(f"Prepared {len(ids)} valid documents for ChromaDB")
            
            if not ids:
                logger.warning("No valid documents to add")
                return []
            
            # Add to ChromaDB
            logger.info(f"Adding {len(ids)} documents to ChromaDB collection {collection_name}")
            
            # If collection is None, get or create it (ChromaDB will create with correct dimension)
            if collection is None:
                logger.info(f"Getting or creating collection '{collection_name}' with automatic dimension detection")
                collection = self.client.get_or_create_collection(
                    name=collection_name,
                    metadata={
                        "ecosystem_id": self.ecosystem_id,
                        "embedding_dimension": embedding_dimension,
                        "distance_metric": "cosine",
                        "provider": "chroma"
                    }
                )
                logger.info(f"Collection created/retrieved: {collection.name}")
            
            collection.add(
                ids=ids,
                documents=contents,
                metadatas=metadatas,
                embeddings=embeddings
            )
            
            logger.info(f"=== CHROMA ADD DOCUMENTS SUCCESS ===")
            logger.info(f"Successfully added {len(ids)} documents to collection {collection_name}")
            logger.info(f"Document IDs: {ids}")
            
            return ids
            
        except Exception as e:
            logger.error(f"=== CHROMA ADD DOCUMENTS FAILED ===")
            logger.error(f"Chroma add documents failed: {e}")
            logger.error(f"Exception type: {type(e).__name__}")
            logger.error(f"Exception details: {str(e)}")
            return []
    
    def search(
        self,
        collection_name: str,
        query: str,
        top_k: int = 5,
        filters: Optional[Dict[str, Any]] = None,
        metadata_filter: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        """Search Chroma collection with optional metadata filtering.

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
            logger.debug(f"ChromaDB search: collection='{collection_name}', query='{query}', top_k={top_k}, filters={filters}, metadata_filter={metadata_filter}")

            collection = self.client.get_collection(collection_name)

            # Get embedding for query
            query_embedding = self.get_embedding(query)
            logger.debug(f"Generated query embedding: length={len(query_embedding)}")

            # Build where clause from metadata_filter or legacy filters
            where_filter = self._build_chroma_filter(metadata_filter or filters)
            if where_filter:
                logger.debug(f"Applied where filter: {where_filter}")

            results = collection.query(
                query_embeddings=[query_embedding],
                n_results=top_k,
                where=where_filter
            )
            
            logger.debug(f"ChromaDB raw results: {results}")
            
            # Log detailed information about what ChromaDB returned
            logger.info(f"=== CHROMADB SEARCH RESULTS ANALYSIS ===")
            logger.info(f"Results keys: {list(results.keys()) if results else 'No results'}")
            logger.info(f"IDs: {results.get('ids', 'No IDs')}")
            logger.info(f"Distances: {results.get('distances', 'No distances')}")
            logger.info(f"Documents count: {len(results.get('documents', [])) if results.get('documents') else 0}")
            logger.info(f"Metadatas count: {len(results.get('metadatas', [])) if results.get('metadatas') else 0}")
            
            # Get collection metadata to determine distance metric
            collection_metadata = collection.metadata if hasattr(collection, 'metadata') else {}
            distance_metric = collection_metadata.get('distance_metric', 'cosine')  # Default to cosine
            logger.info(f"Collection distance metric: {distance_metric}")
            
            # Format results
            formatted_results = []
            if results["ids"] and results["ids"][0]:
                for i, doc_id in enumerate(results["ids"][0]):
                    # Get distance value and calculate similarity score
                    distance_value = results["distances"][0][i] if results["distances"] and results["distances"][0] else 0.0
                    similarity_score = self.calculate_similarity_score(distance_value, distance_metric)
                    
                    logger.info(f"Result {i}: id={doc_id}, distance={distance_value}, distance_metric={distance_metric}, calculated_similarity={similarity_score}")
                    
                    formatted_result = {
                        "id": doc_id,
                        "content": results["documents"][0][i],
                        "metadata": results["metadatas"][0][i] if results["metadatas"] and results["metadatas"][0] else {},
                        "distance": distance_value,
                        "distance_metric": distance_metric,
                        "similarity_score": similarity_score
                    }
                    formatted_results.append(formatted_result)
                    logger.info(f"Formatted result {i}: id={doc_id}, content_length={len(formatted_result['content'])}, distance={formatted_result['distance']}, similarity={formatted_result['similarity_score']}")
            else:
                logger.warning("ChromaDB returned no results")
            
            logger.info(f"ChromaDB search completed: {len(formatted_results)} results")
            return formatted_results
            
        except Exception as e:
            logger.error(f"Chroma search failed: {e}")
            return []
    
    def delete_documents(self, collection_name: str, document_ids: List[str]) -> bool:
        """Delete documents from Chroma collection."""
        try:
            collection = self.client.get_collection(collection_name)
            collection.delete(ids=document_ids)
            
            logger.info(f"Deleted {len(document_ids)} documents from Chroma collection {collection_name}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to delete documents from Chroma: {e}")
            return False

    def fetch_documents(self, collection_name: str, vector_ids: List[str]) -> List[Dict[str, Any]]:
        """Fetch stored documents (with embeddings) by id from a Chroma collection.

        Powers the base-class ``move_documents`` so vectors can be relocated to
        another collection without re-embedding.
        """
        if not vector_ids:
            return []
        try:
            collection = self.client.get_collection(collection_name)
        except Exception as e:
            logger.error(f"fetch_documents: could not open Chroma collection {collection_name}: {e}")
            return []

        got = collection.get(ids=list(vector_ids), include=["embeddings", "documents", "metadatas"])
        ids = list(got.get("ids") or [])
        if not ids:
            return []

        embeddings = got.get("embeddings")
        documents = got.get("documents") or []
        metadatas = got.get("metadatas") or []

        out: List[Dict[str, Any]] = []
        for i, vid in enumerate(ids):
            emb = None
            # Embeddings come back as numpy arrays; guard with explicit length/None checks
            # (numpy arrays are ambiguous in boolean context).
            if embeddings is not None and i < len(embeddings) and embeddings[i] is not None:
                emb = list(embeddings[i])
            out.append(
                {
                    "id": vid,
                    "content": documents[i] if i < len(documents) else "",
                    "metadata": (metadatas[i] if i < len(metadatas) and metadatas[i] else {}),
                    "embedding": emb,
                }
            )
        return out

    def get_collection_stats(self, collection_name: str) -> Dict[str, Any]:
        """Get Chroma collection statistics."""
        try:
            collection = self.client.get_collection(collection_name)
            count = collection.count()
            
            # Calculate total tokens by summing metadata from all documents
            total_tokens = 0
            if count > 0:
                try:
                    # Get all documents to calculate total tokens
                    results = collection.get()
                    if results and results.get("metadatas"):
                        logger.debug(f"Collection {collection_name} has {len(results['metadatas'])} metadata entries")
                        for i, metadata in enumerate(results["metadatas"]):
                            if metadata:
                                # Check for tokens_used in metadata
                                if "tokens_used" in metadata:
                                    tokens = metadata.get("tokens_used", 0)
                                    if isinstance(tokens, (int, float)) and tokens > 0:
                                        total_tokens += int(tokens)
                                        logger.debug(f"Document {i}: tokens_used = {tokens}")
                                    else:
                                        logger.debug(f"Document {i}: invalid tokens_used = {tokens}")
                                else:
                                    logger.debug(f"Document {i}: no tokens_used field, metadata keys: {list(metadata.keys())}")
                            else:
                                logger.debug(f"Document {i}: no metadata")
                        
                        logger.info(f"Collection {collection_name}: calculated total_tokens = {total_tokens}")
                    else:
                        logger.warning(f"Collection {collection_name}: no metadata found in results")
                        
                    # If we still have 0 tokens, try to get them from the database chunks
                    if total_tokens == 0:
                        logger.info("No tokens found in metadata, checking database chunks...")
                        from modules.database import SessionLocal
                        from modules.models import EcosystemDocumentChunk
                        
                        db = SessionLocal()
                        try:
                            # Get all chunks for this collection and sum their tokens
                            # First get the collection ID from the database
                            from modules.models import EcosystemVectorCollection
                            collection_record = db.query(EcosystemVectorCollection).filter(
                                EcosystemVectorCollection.collection_name == collection_name,
                                EcosystemVectorCollection.ecosystem_id == self.ecosystem_id
                            ).first()
                            
                            if collection_record:
                                chunks = db.query(EcosystemDocumentChunk).filter(
                                    EcosystemDocumentChunk.collection_id == collection_record.id
                                ).all()
                                
                                if chunks:
                                    total_tokens = sum(chunk.tokens_used for chunk in chunks if chunk.tokens_used)
                                    logger.info(f"Calculated total_tokens from database chunks: {total_tokens}")
                                else:
                                    logger.warning("No chunks found in database for this collection")
                            else:
                                logger.warning(f"Collection record not found for {collection_name}")
                        except Exception as e:
                            logger.warning(f"Could not get chunks from database: {e}")
                        finally:
                            db.close()
                            
                except Exception as e:
                    logger.warning(f"Could not calculate total tokens for collection {collection_name}: {e}")
            
            return {
                "document_count": count,
                "collection_name": collection_name,
                "provider": "chroma",
                "ecosystem_id": self.ecosystem_id,
                "total_tokens": total_tokens
            }
            
        except Exception as e:
            logger.error(f"Failed to get Chroma collection stats: {e}")
            return {}
    
    def health_check(self) -> Dict[str, Any]:
        """Check Chroma health."""
        try:
            # Simple health check by listing collections
            collections = self.client.list_collections()

            return {
                "status": "healthy",
                "provider": "chroma",
                "ecosystem_id": self.ecosystem_id,
                "collections_count": len(collections),
                "collections": [col.name for col in collections]
            }

        except Exception as e:
            return {
                "status": "unhealthy",
                "provider": "chroma",
                "ecosystem_id": self.ecosystem_id,
                "error": str(e)
            }

    def _build_chroma_filter(self, metadata_filter: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """
        Build ChromaDB where clause from metadata filter.

        ChromaDB supports:
        - $eq, $ne, $gt, $gte, $lt, $lte for comparisons
        - $in, $nin for set membership
        - $and, $or for logical operations

        Args:
            metadata_filter: Filter in common format:
                - Simple: {"field": value}
                - Operators: {"field": {"$eq": val, "$in": [vals]}}
                - Logical: {"$or": [{...}, {...}]}

        Returns:
            ChromaDB-compatible where clause
        """
        if not metadata_filter:
            return None

        # ChromaDB's where clause format is mostly compatible with our common format
        # Just need to ensure all keys are properly formatted
        return self._transform_filter_recursive(metadata_filter)

    def _transform_filter_recursive(self, filter_dict: Dict[str, Any]) -> Dict[str, Any]:
        """Recursively transform filter to ensure ChromaDB compatibility."""
        if not isinstance(filter_dict, dict):
            return filter_dict

        result = {}
        for key, value in filter_dict.items():
            if key in ("$or", "$and"):
                # Logical operators - recursively process each condition
                if isinstance(value, list):
                    result[key] = [self._transform_filter_recursive(cond) for cond in value]
                else:
                    result[key] = value
            elif key.startswith("$"):
                # Operator ($eq, $ne, $in, $nin, etc.) - pass through
                result[key] = value
            elif isinstance(value, dict):
                # Field with operator(s)
                result[key] = self._transform_filter_recursive(value)
            else:
                # Simple equality - ChromaDB expects this format
                result[key] = value

        return result 