"""
Content Vector Service
Bridges Content and Vector systems for RAG integration.

This service handles the processing of content items through the vector pipeline,
creating the necessary EcosystemDocument records and managing the processing workflow.
"""

import os
import logging
from typing import Dict, Any, Optional, Tuple, List
from datetime import datetime, timezone
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy import func

from modules.models import Content, EcosystemDocument, EcosystemVectorCollection, EcosystemVectorProvider
from modules.document_processor import DocumentProcessor
from modules.providers.vector_factory import VectorProviderFactory
from modules.cascading_config import CascadingConfigManager

logger = logging.getLogger(__name__)


# Search tiers that genuinely scope a document to a single agent and therefore
# belong in that agent's private collection (is_agent_specific=True). Everything
# else is ecosystem-visible and must land in the shared ecosystem-wide collection
# so every agent's RAG search can retrieve it.
AGENT_PRIVATE_SEARCH_TIERS = frozenset({"agent", "private", "conversation"})


def resolve_content_collection_routing(content: Content) -> Tuple[Optional[int], str, str]:
    """Decide vector-collection routing from the CONTENT's declared visibility,
    NOT from which agent happens to ingest it.

    Returns ``(collection_agent_id, document_visibility, document_search_tier)``:
      - ``collection_agent_id``: value to pass to ``get_or_create_collection``.
          * ``None``  -> ecosystem-wide collection (``is_agent_specific=False``),
            visible to every agent in the ecosystem (and partner ecosystems).
          * ``<id>``  -> that agent's private collection (``is_agent_specific=True``).
      - ``document_visibility``: ``'agent'`` or ``'ecosystem'`` — the binary value
        understood by the conversation-scoped metadata filter in ``vector_search``.
      - ``document_search_tier``: the document's resolved tier, mirrored onto the
        ``EcosystemDocument`` row for finer-grained reporting/filtering.

    Root cause this fixes: ecosystem/platform/public documentation that an agent
    ingested was routed to that agent's private collection purely because
    ``content.agent_id`` was set, making it invisible to every *other* agent's RAG
    search — the chronic "RAG never finds anything" experience. The authoritative
    signal is ``Content.search_tier`` (its column comment says it "determines which
    collection the content is indexed in"), with ``is_private`` as an override.
    """
    agent_id = getattr(content, "agent_id", None)
    search_tier = (getattr(content, "search_tier", None) or "ecosystem").strip().lower()
    is_private = bool(getattr(content, "is_private", False))

    agent_scoped = is_private or search_tier in AGENT_PRIVATE_SEARCH_TIERS

    if agent_scoped and agent_id is not None:
        # Genuinely agent-private -> route to the owning agent's collection.
        doc_tier = "private" if is_private and search_tier not in AGENT_PRIVATE_SEARCH_TIERS else search_tier
        return agent_id, "agent", doc_tier

    # Ecosystem-visible (default 'ecosystem', plus 'platform'/'public'/'team', or
    # an agent-scoped tier that has no owning agent) -> shared ecosystem collection.
    return None, "ecosystem", search_tier


class ContentVectorService:
    """Bridges Content and Vector systems for RAG integration."""
    
    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.document_processor = DocumentProcessor(db, ecosystem_id)
        self.config_manager = CascadingConfigManager(db)  # Reuse existing session to prevent pool exhaustion

    def _get_processing_filename(self, content: Content) -> str:
        """Normalize display paths into filename-safe values for document processing."""
        filename = content.filename or ""
        return filename.replace("/", "__").replace("\\", "__")
    
    def _get_embedding_model_from_config(self) -> str | None:
        """
        Get the embedding model from the new model_config structure.
        Falls back to the legacy default_embedding_model field for backward compatibility.
        """
        try:
            # First try to get from model_config
            model_config = self.config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
            if model_config and 'model_config' in model_config:
                embedding_config = model_config['model_config'].get('embedding', {})
                if embedding_config.get('provider') and embedding_config.get('model'):
                    return f"{embedding_config['provider']}:{embedding_config['model']}"
            
            # Fallback to legacy default_embedding_model field
            return self.config_manager.get_vector_setting(self.ecosystem_id, 'default_embedding_model', None)
        except Exception as e:
            logger.warning(f"Error getting embedding model from config: {e}")
            return None
    
    async def process_content_for_vector(
        self, 
        content_id: int, 
        collection_name: str = None,  # Allow None for dynamic collection creation
        processing_options: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Process a content item through the vector pipeline.
        
        Args:
            content_id: ID of the content item to process
            collection_name: Name of the vector collection to use (None for dynamic creation)
            processing_options: Optional processing configuration
            
        Returns:
            Dict with processing results or error information
        """
        logger.info(f"Starting vector processing for content {content_id} with collection_name={collection_name}")
        
        try:
            # 1. Get and validate content item
            logger.info(f"Step 1: Getting content item {content_id}")
            content = self._get_content_item(content_id)
            if not content:
                logger.error(f"Content item {content_id} not found or not accessible")
                return {"success": False, "error": "Content not found"}
            
            logger.info(f"Step 1: Content item found - {content.filename}")
            
            # 2. File validation - content.path is now a storage key, not a local path
            logger.info(f"Step 2: File validation - content.path is storage key: {content.path}")
            logger.info(f"Step 2: File validation passed - will validate during download")
            
            # 3. Update content status to processing
            logger.info(f"Step 3: Updating content status to 'processing'")
            self._update_content_status(content, 'processing')
            logger.info(f"Step 3: Content status updated to 'processing'")
            
            # 4. Process through vector pipeline
            logger.info(f"Step 4: Starting document processing")
            if collection_name:
                # Use the specified collection name
                logger.info(f"Using specified collection: {collection_name}")
                result = await self._process_document_with_collection(content, collection_name, processing_options)
            else:
                # Let DocumentProcessor handle collection creation dynamically
                logger.info(f"Using dynamic collection creation")
                result = await self._process_document_dynamically(content, processing_options)
            
            logger.info(f"Step 4: Document processing result: {result}")
            
            if result['success']:
                # 5. Get the collection that was created/used during processing
                logger.info(f"Step 5: Getting collection for document {result['document_id']}")
                collection = self._get_collection_by_document_id(result['document_id'])
                if not collection:
                    logger.error(f"Could not find collection for document {result['document_id']}")
                    return {
                        "success": False,
                        "error": "Document was processed but collection not found"
                    }
                
                logger.info(f"Step 5: Found collection {collection.collection_name} (ID: {collection.id})")
                
                # 6. Link content to vector document and collection
                logger.info(f"Step 6: Linking content to vector document and collection")
                self._link_content_to_vector(content, result['document_id'], collection.id)
                logger.info(f"Step 6: Content linked successfully")
                
                # 7. Update content status to completed
                logger.info(f"Step 7: Updating content status to 'completed'")
                self._update_content_status(content, 'completed', result['document_id'], collection.id)
                logger.info(f"Step 7: Content status updated to 'completed'")
                
                # Commit the content status update to the database
                self.db.commit()
                logger.info(f"Step 7: Content status update committed to database")

                # Emit timeline events for document/content processing milestones
                try:
                    from modules.timeline.emitters import emit_content_event, emit_document_event
                    from modules.models import EcosystemDocument

                    # Reload latest rows (committed)
                    self.db.refresh(content)
                    emit_content_event(self.db, content, event_type="content_vectorized", include_snapshot=False)

                    document = self.db.query(EcosystemDocument).filter(
                        EcosystemDocument.id == result["document_id"],
                        EcosystemDocument.ecosystem_id == self.ecosystem_id
                    ).first()
                    if document:
                        # Best-effort sequence of milestones
                        emit_document_event(self.db, document, event_type="document_processed", include_snapshot=False)
                        if result.get("chunks_created"):
                            emit_document_event(self.db, document, event_type="document_chunked", include_snapshot=False)
                        emit_document_event(self.db, document, event_type="document_indexed", include_snapshot=False)
                except Exception as e:
                    logger.debug("Could not emit timeline events for vector processing: %s", e)
                
                logger.info(f"Successfully processed content {content_id} for vector search")
                return {
                    "success": True,
                    "vector_document_id": result['document_id'],
                    "chunks_created": result['chunks_created'],
                    "total_tokens": result['total_tokens'],
                    "collection_name": collection.collection_name
                }
            else:
                # 8. Handle processing failure
                logger.error(f"Document processing failed: {result['error']}")
                self._update_content_status(content, 'failed', error=result['error'])
                
                # Commit the failed status update to the database
                self.db.commit()
                logger.info(f"Step 8: Failed status update committed to database")
                
                return result
                
        except Exception as e:
            logger.error(
                "Error processing content for vector (ecosystem_id=%s content_id=%s): %s",
                self.ecosystem_id,
                content_id,
                e,
                exc_info=True,
            )
            # Update content status to failed
            try:
                content = self._get_content_item(content_id)
                if content:
                    self._update_content_status(content, 'failed', error=str(e))
                    try:
                        self.db.commit()
                    except Exception:
                        self.db.rollback()
                        raise
            except Exception:
                pass  # Don't let error handling errors mask the original error
            
            return {"success": False, "error": str(e)}
    
    def get_vector_status(self, content_id: int) -> Dict[str, Any]:
        """Get the vector processing status of a content item."""
        try:
            content = self._get_content_item(content_id)
            if not content:
                return {"error": "Content not found"}
            
            return {
                "content_id": content_id,
                "vector_processing_status": content.vector_processing_status,
                "vector_document_id": content.vector_document_id,
                "vector_collection_id": content.vector_collection_id,
                "vector_processed_at": content.vector_processed_at.isoformat() if content.vector_processed_at else None,
                "vector_processing_error": content.vector_processing_error
            }
        except Exception as e:
            logger.error(f"Error getting vector status for content {content_id}: {e}")
            return {"error": str(e)}
    
    def link_content_to_vector(
        self, 
        content_id: int, 
        vector_document_id: int,
        collection_id: int
    ) -> bool:
        """Link a content item to an existing vector document."""
        try:
            content = self._get_content_item(content_id)
            if not content:
                logger.error(f"Content {content_id} not found for linking")
                return False
            
            content.vector_document_id = vector_document_id
            content.vector_collection_id = collection_id
            content.vector_processing_status = 'completed'
            content.vector_processed_at = datetime.now(timezone.utc)
            
            self.db.commit()
            logger.info(f"Linked content {content_id} to vector document {vector_document_id}")
            return True
            
        except Exception as e:
            logger.error(f"Error linking content {content_id} to vector: {e}")
            self.db.rollback()
            return False
    
    def _get_content_item(self, content_id: int) -> Optional[Content]:
        """Get a content item with proper ecosystem validation."""
        try:
            content = self.db.query(Content).filter(
                Content.id == content_id,
                Content.ecosystem_id == self.ecosystem_id
            ).first()
            
            if content:
                logger.info(f"Found content item {content_id}: {content.filename} in ecosystem {self.ecosystem_id}")
                return content
            else:
                # Check if content exists but in wrong ecosystem
                content_any_ecosystem = self.db.query(Content).filter(Content.id == content_id).first()
                if content_any_ecosystem:
                    logger.error(f"Content {content_id} exists but is in ecosystem {content_any_ecosystem.ecosystem_id}, not {self.ecosystem_id}")
                else:
                    logger.error(f"Content {content_id} not found in any ecosystem")
                return None
                
        except SQLAlchemyError as e:
            logger.error(f"Database error getting content {content_id}: {e}")
            return None
    
    def _get_or_create_collection(self, collection_name: str) -> Optional[EcosystemVectorCollection]:
        """Get or create a vector collection for the ecosystem."""
        # If no collection name specified, let the vector provider service generate a dynamic one
        if not collection_name:
            logger.info("No collection name specified, using vector provider service for dynamic collection creation")
            from modules.services.vector_provider_service import VectorProviderService
            vector_service = VectorProviderService(self.db, self.ecosystem_id)
            
            # Get the default embedding model to determine dimensions
            default_embedding_model = self._get_embedding_model_from_config()
            
            return vector_service.get_or_create_collection(
                collection_name=None,  # Let service generate dynamic name
                embedding_model=default_embedding_model,  # Pass the actual embedding model
                provider_name=None,
                agent_id=None  # This method doesn't have agent context
            )
            
        try:
            # First try to get existing collection
            collection = self.db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.ecosystem_id == self.ecosystem_id,
                EcosystemVectorCollection.collection_name == collection_name
            ).first()
            
            if collection:
                return collection
            
            # Get default provider for this ecosystem
            from modules.services.vector_provider_service import VectorProviderService
            vector_service = VectorProviderService(self.db, self.ecosystem_id)
            provider = vector_service.get_active_provider()
            
            if not provider:
                logger.error(f"No active vector provider found for ecosystem {self.ecosystem_id}")
                return None
            
            # Get cascading defaults for collection configuration
            default_embedding_model = self._get_embedding_model_from_config()
            default_chunk_size = self.config_manager.get_vector_setting(
                self.ecosystem_id, 'default_chunk_size', 1000
            )
            default_chunk_overlap = self.config_manager.get_vector_setting(
                self.ecosystem_id, 'default_chunk_overlap', 200
            )
            
            # Don't create collections with hardcoded dimensions
            # Let the document processor handle collection creation dynamically
            logger.warning(f"Cannot create collection '{collection_name}' - dimensions must be detected dynamically")
            return None
            
        except SQLAlchemyError as e:
            logger.error(f"Database error getting/creating collection '{collection_name}': {e}")
            self.db.rollback()
            return None
    
    def _get_collection_by_document_id(self, document_id: int) -> Optional[EcosystemVectorCollection]:
        """Get the collection for a given document ID."""
        try:
            document = self.db.query(EcosystemDocument).filter(
                EcosystemDocument.id == document_id,
                EcosystemDocument.ecosystem_id == self.ecosystem_id
            ).first()
            
            if document and document.collection_id:
                collection = self.db.query(EcosystemVectorCollection).filter(
                    EcosystemVectorCollection.id == document.collection_id,
                    EcosystemVectorCollection.ecosystem_id == self.ecosystem_id
                ).first()
                
                if collection:
                    logger.info(f"Found collection {collection.collection_name} for document {document_id}")
                    return collection
                else:
                    logger.warning(f"Collection {document.collection_id} not found for document {document_id}")
                    return None
            else:
                logger.warning(f"Document {document_id} has no collection_id")
                return None
                
        except SQLAlchemyError as e:
            logger.error(f"Database error getting collection for document {document_id}: {e}")
            return None
    
    async def _process_document_with_collection(
        self, 
        content: Content, 
        collection_name: str,
        processing_options: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Process a document using a specific collection name."""
        try:
            processing_filename = self._get_processing_filename(content)
            # Read file from storage provider instead of local filesystem
            from modules.services.file_storage_service import FileStorageService
            storage_service = FileStorageService(self.db, self.ecosystem_id)
            
            file_data = await storage_service.download_file_by_key(content.path)
            if not file_data:
                logger.error(f"Could not download file from storage provider: {content.path}")
                return {"success": False, "error": "File not found in storage provider"}
            
            result = await self.document_processor.process_document(
                file_data=file_data,
                filename=processing_filename,
                collection_name=collection_name,
                agent_id=processing_options.get('agent_id') if processing_options else None
            )
            
            if result[0]:  # DocumentProcessor returns (success, message)
                # Extract document ID from the database using the filename and ecosystem
                document_id = self._get_document_id_from_filename(processing_filename)
                
                if not document_id:
                    logger.error(f"Could not find document ID for processed file: {content.filename}")
                    return {
                        "success": False,
                        "error": "Document was processed but could not be linked"
                    }
                
                # Get the actual document record to extract real metadata
                document = self.db.query(EcosystemDocument).filter(
                    EcosystemDocument.id == document_id,
                    EcosystemDocument.ecosystem_id == self.ecosystem_id
                ).first()
                
                if not document:
                    logger.error(f"Could not find document record for ID: {document_id}")
                    return {
                        "success": False,
                        "error": "Document record not found after processing"
                    }
                
                logger.info(f"Successfully processed document {document_id} with {document.chunk_count} chunks and {document.total_tokens} tokens")
                
                return {
                    "success": True,
                    "document_id": document_id,
                    "chunks_created": document.chunk_count or 0,
                    "total_tokens": document.total_tokens or 0,
                    "collection_name": collection_name
                }
            else:
                return {
                    "success": False,
                    "error": result[1]  # Error message from DocumentProcessor
                }
                
        except Exception as e:
            logger.error(f"Error in document processing with collection {collection_name}: {e}")
            return {"success": False, "error": str(e)}
    
    async def _process_document_dynamically(
        self, 
        content: Content, 
        processing_options: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Process a document with dynamic collection creation."""
        try:
            processing_filename = self._get_processing_filename(content)
            # Read file from storage provider instead of local filesystem
            from modules.services.file_storage_service import FileStorageService
            storage_service = FileStorageService(self.db, self.ecosystem_id)
            
            file_data = await storage_service.download_file_by_key(content.path)
            if not file_data:
                logger.error(f"Could not download file from storage provider: {content.path}")
                return {"success": False, "error": "File not found in storage provider"}
            
            result = await self.document_processor.process_document(
                file_data=file_data,
                filename=processing_filename,
                collection_name=None,  # Let DocumentProcessor create collection dynamically
                agent_id=processing_options.get('agent_id') if processing_options else None
            )
            
            if result[0]:  # DocumentProcessor returns (success, data_dict)
                # Extract metadata from result
                metadata = result[1].get('metadata')
                if not metadata:
                    logger.error(f"No metadata returned from DocumentProcessor for {content.filename}")
                    return {
                        "success": False,
                        "error": "No metadata returned from DocumentProcessor"
                    }
                
                # Metadata may be a dict or an object (DocumentProcessor implementations vary).
                def _meta_get(key: str, default: Any = None) -> Any:
                    if isinstance(metadata, dict):
                        return metadata.get(key, default)
                    return getattr(metadata, key, default)

                # Create collection and document record here (do not swallow errors; surface root cause)
                try:
                    document = await self._create_document_with_collection(content, metadata)
                except Exception as e:
                    logger.error(
                        "Failed to create document record for content_id=%s filename=%s (metadata_type=%s): %s",
                        content.id,
                        content.filename,
                        type(metadata).__name__,
                        e,
                        exc_info=True,
                    )
                    return {"success": False, "error": f"Failed to create document record: {type(e).__name__}: {e}"}
                
                logger.info(f"Successfully created document {document.id}")
                # Commit the document record early so failures still surface file size / linkage in UI.
                # (Chunking/embedding may fail due to provider config; we still want the document row persisted.)
                try:
                    self.db.commit()
                    self.db.refresh(document)
                except Exception as e:
                    logger.warning("Failed to commit initial document record for content %s: %s", content.id, e)
                    self.db.rollback()
                    return {"success": False, "error": f"Failed to persist document record: {e}"}
                
                # Now process the document for chunking and embeddings
                logger.info(f"Step 5: Processing document content for chunking and embeddings")
                
                # Get chunking parameters from ecosystem settings
                runtime_chunking = self.config_manager.get_chunking_runtime_config(self.ecosystem_id)
                default_chunk_size = int(runtime_chunking.get("chunk_size", 1000))
                default_chunk_overlap = int(runtime_chunking.get("chunk_overlap", 200))
                min_chunk_size = int(runtime_chunking.get("min_chunk_size", 200))
                max_chunk_size = int(runtime_chunking.get("max_chunk_size", max(default_chunk_size * 2, default_chunk_size)))
                tokenizer_config = runtime_chunking.get("tokenizer") or {}
                
                # Create a temporary file path for content extraction (since we have file data)
                import tempfile
                import os
                
                mime_for_suffix = str(_meta_get("mime_type", "application/octet-stream") or "application/octet-stream")
                with tempfile.NamedTemporaryFile(delete=False, suffix=f".{mime_for_suffix.split('/')[-1]}") as temp_file:
                    # Write file data to temporary file
                    if hasattr(file_data, 'seek'):
                        file_data.seek(0)
                    temp_file.write(file_data.read())
                    temp_file_path = temp_file.name
                
                try:
                    # Extract text content based on file type
                    mime_type = str(_meta_get("mime_type", "application/pdf") or "application/pdf")
                    logger.info(f"Extracting text from file: {temp_file_path} (MIME type: {mime_type})")
                    
                    text_content = ""
                    
                    # Determine extraction method based on MIME type
                    if mime_type == 'application/pdf':
                        # PDF extraction
                        import pypdf
                        try:
                            with open(temp_file_path, 'rb') as pdf_file:
                                pdf_reader = pypdf.PdfReader(pdf_file)
                                for page_num, page in enumerate(pdf_reader.pages):
                                    page_text = page.extract_text()
                                    if page_text:
                                        text_content += page_text + "\n"
                        except Exception as e:
                            logger.error(f"PDF text extraction failed: {e}")
                            return {
                                "success": False,
                                "error": f"PDF text extraction failed: {e}"
                            }
                    
                    elif mime_type.startswith('text/') or mime_type in [
                        'application/x-yaml', 'application/yaml', 'text/yaml', 'text/x-yaml',
                        'application/json', 'application/xml',  # Structured text formats
                    ]:
                        # Plain text, markdown, YAML, etc.
                        try:
                            with open(temp_file_path, 'r', encoding='utf-8') as text_file:
                                text_content = text_file.read()
                        except UnicodeDecodeError:
                            # Try with different encoding
                            with open(temp_file_path, 'r', encoding='latin-1') as text_file:
                                text_content = text_file.read()
                        except Exception as e:
                            logger.error(f"Text file extraction failed: {e}")
                            return {
                                "success": False,
                                "error": f"Text extraction failed: {e}"
                            }
                    
                    elif mime_type == 'application/octet-stream':
                        # Unknown file type - try to parse as text with graceful fallback
                        logger.warning(f"Unknown file type (application/octet-stream), attempting text extraction")
                        try:
                            with open(temp_file_path, 'r', encoding='utf-8') as text_file:
                                text_content = text_file.read()
                            logger.info("Successfully extracted text from octet-stream file")
                        except UnicodeDecodeError:
                            # Try with different encoding
                            try:
                                with open(temp_file_path, 'r', encoding='latin-1') as text_file:
                                    text_content = text_file.read()
                                logger.info("Successfully extracted text from octet-stream file (latin-1 encoding)")
                            except Exception as e:
                                logger.error(f"Failed to extract text from octet-stream file: {e}")
                                return {
                                    "success": False,
                                    "error": f"Unknown file type and text extraction failed: {e}"
                                }
                        except Exception as e:
                            logger.error(f"Failed to extract text from octet-stream file: {e}")
                            return {
                                "success": False,
                                "error": f"Unknown file type and text extraction failed: {e}"
                            }
                    
                    else:
                        # Unsupported file type
                        logger.error(f"Unsupported file type for text extraction: {mime_type}")
                        return {
                            "success": False,
                            "error": f"Unsupported file type: {mime_type}"
                        }
                    
                    if not text_content.strip():
                        logger.error("No text content extracted from file")
                        return {
                            "success": False,
                            "error": "No text content extracted from file"
                        }
                    
                    logger.info(f"Successfully extracted {len(text_content)} characters from file (type: {mime_type})")
                    logger.info(f"Text content type: {type(text_content)}")
                    logger.info(f"Text content first 200 chars: {repr(text_content[:200]) if text_content else 'None'}")
                    
                    # Use enhanced TextChunker to chunk the content
                    from modules.services.vector_embedding_service import TextChunker
                    
                    # Get enhanced chunking configuration
                    chunking_config = self.config_manager.get_chunking_strategy_config(
                        self.ecosystem_id, 
                        processing_options.get('chunking_strategy', 'smart') if processing_options else 'smart'
                    )
                    
                    # Log chunking strategy and configuration for debugging
                    strategy = processing_options.get('chunking_strategy', 'smart') if processing_options else 'smart'
                    logger.info(f"Chunking strategy: {strategy}")
                    logger.info(f"Chunking configuration: {chunking_config}")
                    
                    # Add source information to chunking config for better strategy selection
                    if metadata:
                        # Handle both DocumentMetadata objects and dictionaries
                        if hasattr(metadata, 'mime_type'):
                            # DocumentMetadata object - access attributes directly
                            chunking_config.update({
                                'source_type': getattr(metadata, 'source_type', 'unknown'),
                                'mime_type': getattr(metadata, 'mime_type', ''),
                                'filename': getattr(metadata, 'filename', ''),
                                'ecosystem_id': self.ecosystem_id
                            })
                        else:
                            # Dictionary - use .get() method
                            chunking_config.update({
                                'source_type': metadata.get('source_type', 'unknown'),
                                'mime_type': metadata.get('mime_type', ''),
                                'filename': metadata.get('filename', ''),
                                'ecosystem_id': self.ecosystem_id
                            })
                        
                        logger.info(f"Source info - type: {chunking_config.get('source_type')}, MIME: {chunking_config.get('mime_type')}")
                    
                    # Also add MIME type detection from metadata if available
                    if not chunking_config.get('mime_type') and hasattr(metadata, 'mime_type'):
                        chunking_config['mime_type'] = metadata.mime_type
                        logger.info(f"Using MIME type from metadata: {metadata.mime_type}")
                    
                    # Determine source type from MIME type if not already set
                    if chunking_config.get('mime_type') and not chunking_config.get('source_type'):
                        mime_type = chunking_config['mime_type']
                        if mime_type == 'application/pdf':
                            chunking_config['source_type'] = 'pdf'
                        elif mime_type.startswith('text/'):
                            chunking_config['source_type'] = 'text'
                        elif mime_type in ['application/json', 'application/xml', 'text/csv']:
                            chunking_config['source_type'] = 'structured'
                        elif mime_type in ['application/vnd.openxmlformats-officedocument.presentationml.presentation']:
                            chunking_config['source_type'] = 'presentation'
                        logger.info(f"Detected source type from MIME: {chunking_config['source_type']}")
                    
                    # Add filename from content object if available
                    if not chunking_config.get('filename') and hasattr(content, 'filename'):
                        chunking_config['filename'] = content.filename
                        logger.info(f"Using filename from content: {content.filename}")
                    
                    # Determine source type from filename extension if MIME type not available
                    if not chunking_config.get('source_type') and chunking_config.get('filename'):
                        filename = chunking_config['filename']
                        if filename.lower().endswith('.pdf'):
                            chunking_config['source_type'] = 'pdf'
                        elif filename.lower().endswith(('.md', '.markdown')):
                            chunking_config['source_type'] = 'markdown'
                        elif filename.lower().endswith(('.html', '.htm')):
                            chunking_config['source_type'] = 'html'
                        elif filename.lower().endswith(('.py', '.js', '.java', '.cpp', '.c')):
                            chunking_config['source_type'] = 'code'
                        elif filename.lower().endswith(('.json', '.yaml', '.yml', '.xml')):
                            chunking_config['source_type'] = 'structured'
                        logger.info(f"Detected source type from filename: {chunking_config['source_type']}")
                    
                    text_chunker = TextChunker(
                        chunk_size=default_chunk_size,
                        chunk_overlap=default_chunk_overlap,
                        min_chunk_size=min_chunk_size,
                        max_chunk_size=max_chunk_size,
                        tokenizer_config=tokenizer_config,
                    )
                    
                    # Debug logging before chunking
                    logger.info(f"About to call chunk_text with:")
                    logger.info(f"  - text_content type: {type(text_content)}")
                    logger.info(f"  - text_content length: {len(text_content) if text_content else 'None'}")
                    logger.info(f"  - strategy: {strategy}")
                    logger.info(f"  - chunking_config: {chunking_config}")
                    
                    # Use smart strategy selection by default
                    chunks = text_chunker.chunk_text(text_content, strategy, **chunking_config)
                    if not chunks:
                        logger.error("No chunks generated from text content")
                        return {
                            "success": False,
                            "error": "No chunks generated from text content"
                        }
                    
                    logger.info(f"Generated {len(chunks)} chunks from document content")

                    # Persist chunking telemetry on the document row (rag_metadata).
                    try:
                        document = self.db.query(EcosystemDocument).filter(
                            EcosystemDocument.id == document.id,
                            EcosystemDocument.ecosystem_id == self.ecosystem_id,
                        ).first()
                        if document:
                            lengths = [int(c.get("length") or 0) for c in chunks]
                            total_tokens = int(sum(lengths))
                            under_min = int(sum(1 for n in lengths if n and n < min_chunk_size))
                            meta = getattr(document, 'rag_metadata', None) or {}
                            meta["chunking"] = {
                                "strategy": strategy,
                                "selected_strategy": strategy,
                                "selection_reason": getattr(text_chunker, "last_strategy_reason", None),
                                "chunk_size": default_chunk_size,
                                "chunk_overlap": default_chunk_overlap,
                                "min_chunk_size": min_chunk_size,
                                "max_chunk_size": max_chunk_size,
                                "token_counter": getattr(text_chunker, "_token_counter_mode", "unknown"),
                                "chunk_count": len(chunks),
                                "total_tokens": total_tokens,
                                "avg_tokens_per_chunk": (float(total_tokens) / float(len(chunks))) if chunks else 0.0,
                                "min_tokens_per_chunk": min(lengths) if lengths else 0,
                                "max_tokens_per_chunk": max(lengths) if lengths else 0,
                                "under_min_chunk_count": under_min,
                                "under_min_chunk_ratio": (float(under_min) / float(len(chunks))) if chunks else 0.0,
                            }
                            if hasattr(document, 'rag_metadata'):
                                document.rag_metadata = meta
                            self.db.commit()
                    except Exception as e:
                        logger.debug("Failed to persist chunking telemetry for document %s: %s", getattr(document, "id", None), e)
                    
                    # Generate embeddings for chunks using the vector provider
                    logger.info(f"Step 6: Generating embeddings for {len(chunks)} chunks")
                    
                    # Get the vector service and provider instance
                    from modules.services.vector_provider_service import VectorProviderService
                    vector_service = VectorProviderService(self.db, self.ecosystem_id)
                    
                    # Get the active provider for this ecosystem
                    provider = vector_service.get_active_provider()
                    if not provider:
                        logger.error("No active vector provider found for ecosystem")
                        return {
                            "success": False,
                            "error": "No active vector provider configured"
                        }
                    
                    vector_provider = vector_service.get_provider_instance(provider)
                    
                    if not vector_provider:
                        logger.error("Could not get vector provider instance for embedding generation")
                        return {
                            "success": False,
                            "error": "Could not get vector provider instance"
                        }

                    # Resolve embedding model once for this run (needed for threaded embedding manager).
                    embedding_model = None
                    try:
                        embedding_model = self._get_embedding_model_from_config()
                    except Exception as e:
                        logger.warning("Failed to resolve embedding model for ecosystem %s: %s", self.ecosystem_id, e)
                    
                    # Generate embeddings for each chunk.
                    #
                    # CRITICAL: `embeddings` and `successful_chunks` must stay in lockstep.
                    # Without that invariant, partial-failure runs leave `embeddings` shorter
                    # than the original `chunks` list, and _create_chunk_records' length check
                    # (`if len(chunks) != len(embeddings): return 0`) silently throws away every
                    # successful chunk too — the document ends up at chunk_count=0 with an empty
                    # processing_errors array. That's the exact silent-failure pattern the
                    # May 2026 reset audit caught for 5 large markdown files (10-31 KB), where
                    # one transient embedding failure per file killed the whole document.
                    embeddings = []
                    successful_chunks: List[Dict[str, Any]] = []
                    failed_chunk_count = 0
                    first_embedding_error: Optional[str] = None
                    first_embedding_error_type: Optional[str] = None
                    first_embedding_error_chunk_id: Optional[int] = None

                    # Check if threading is enabled (only during seeding)
                    use_threading = self._is_threading_enabled()

                    if use_threading:
                        logger.info(f"Generating embeddings for {len(chunks)} chunks with threading control")

                        # Import the thread manager
                        from modules.services.embedding_thread_manager import get_embedding_thread_manager
                        thread_manager = get_embedding_thread_manager()

                        # Filter out empty chunks before batch processing
                        valid_chunks = [
                            chunk for chunk in chunks
                            if chunk.get("text") and chunk.get("text", "").strip()
                        ]
                        if len(valid_chunks) < len(chunks):
                            logger.debug(f"Filtered {len(chunks) - len(valid_chunks)} empty chunks from batch")
                        chunks = valid_chunks

                        # Prepare texts and metadata for batch processing
                        chunk_texts = [chunk["text"] for chunk in chunks]
                        chunk_metadata_list = [
                            {
                                "chunk_id": chunk["chunk_id"],
                                "chunk_type": chunk.get("chunk_type", "text"),
                                "strategy_used": strategy,
                                "source": "content_vectorization",
                                "content_job_id": document.id,
                                "document_id": document.id,
                                "content_chunk_id": chunk["chunk_id"],
                                "conversation_id": document.conversation_id,
                                "user_id": document.user_id,
                            }
                            for chunk in chunks
                        ]

                        # Generate embeddings with concurrency control
                        embedding_vectors = await thread_manager.generate_embeddings_batch(
                            texts=chunk_texts,
                            model_name=embedding_model or "",
                            embedding_func=lambda text: vector_provider.get_embedding(
                                text,
                                request_metadata={
                                    "source": "content_vectorization",
                                    "content_job_id": document.id,
                                    "document_id": document.id,
                                },
                                conversation_id=document.conversation_id,
                            ),
                            metadata_list=chunk_metadata_list
                        )

                        # Process results and create chunk metadata
                        for i, (chunk, embedding_vector) in enumerate(zip(chunks, embedding_vectors)):
                            if embedding_vector:
                                # Enhance chunk metadata with strategy information and scoping fields
                                chunk_metadata = {
                                    "chunk_id": chunk["chunk_id"],
                                    "chunk_text": chunk["text"],
                                    "embedding_vector": embedding_vector,
                                    "vector_id": f"chunk_{document.id}_{chunk['chunk_id']}",
                                    "strategy_used": strategy,
                                    "chunk_type": chunk.get("chunk_type", "text"),
                                    # 2-tier collection system: scoping metadata for filtering
                                    "document_id": document.id,
                                    "conversation_id": document.conversation_id,
                                    "user_id": document.user_id,
                                    "visibility": document.visibility,
                                    "source_type": document.source_type
                                }

                                # Log vector ID generation for debugging
                                logger.debug(f"Generated vector_id: chunk_{document.id}_{chunk['chunk_id']} for chunk {chunk['chunk_id']}")

                                embeddings.append(chunk_metadata)
                                successful_chunks.append(chunk)
                            else:
                                failed_chunk_count += 1
                                # Thread manager returns falsy for failures; capture the first failure for error reporting.
                                if first_embedding_error is None:
                                    first_embedding_error = "Embedding provider returned no vector"
                                    first_embedding_error_type = "EmptyEmbedding"
                                    first_embedding_error_chunk_id = chunk.get("chunk_id")
                                logger.error("Failed to generate embedding for chunk %s (threaded): empty vector", chunk.get("chunk_id"))
                    else:
                        logger.info(f"Generating embeddings for {len(chunks)} chunks with standard processing")

                        # Standard sequential processing (normal operations)
                        for chunk in chunks:
                            try:
                                # Skip empty chunks - they can't be meaningfully embedded
                                chunk_text = chunk.get("text", "")
                                if not chunk_text or not chunk_text.strip():
                                    logger.debug(f"Skipping empty chunk {chunk.get('chunk_id', 'unknown')}")
                                    continue

                                # Generate embedding using the vector provider
                                embedding = vector_provider.get_embedding(
                                    chunk_text,
                                    request_metadata={
                                        "source": "content_vectorization",
                                        "content_job_id": document.id,
                                        "document_id": document.id,
                                        "content_chunk_id": chunk.get("chunk_id"),
                                        "strategy_used": strategy,
                                        "user_id": document.user_id,
                                    },
                                    conversation_id=document.conversation_id,
                                )
                                if embedding:
                                    # Enhance chunk metadata with strategy information and scoping fields
                                    chunk_metadata = {
                                        "chunk_id": chunk["chunk_id"],
                                        "chunk_text": chunk["text"],
                                        "embedding_vector": embedding,
                                        "vector_id": f"chunk_{document.id}_{chunk['chunk_id']}",
                                        "strategy_used": strategy,
                                        "chunk_type": chunk.get("chunk_type", "text"),
                                        # 2-tier collection system: scoping metadata for filtering
                                        "document_id": document.id,
                                        "conversation_id": document.conversation_id,
                                        "user_id": document.user_id,
                                        "visibility": document.visibility,
                                        "source_type": document.source_type
                                    }

                                    # Log vector ID generation for debugging
                                    logger.debug(f"Generated vector_id: chunk_{document.id}_{chunk['chunk_id']} for chunk {chunk['chunk_id']}")

                                    embeddings.append(chunk_metadata)
                                    successful_chunks.append(chunk)
                                else:
                                    failed_chunk_count += 1
                            except Exception as e:
                                failed_chunk_count += 1
                                if first_embedding_error is None:
                                    first_embedding_error = str(e)
                                    first_embedding_error_type = type(e).__name__
                                    first_embedding_error_chunk_id = chunk.get("chunk_id")
                                logger.error(
                                    "Failed to generate embedding for chunk %s (model from settings; see vector/base provider logs): %s",
                                    chunk.get("chunk_id"),
                                    e,
                                    exc_info=True,
                                )

                    # Align `chunks` with `embeddings` so _create_chunk_records' length check
                    # passes. Partial-failure runs now persist the successful chunks instead
                    # of throwing them all away.
                    if failed_chunk_count:
                        logger.warning(
                            "Embedding pipeline: %d/%d chunks failed for document %s; persisting %d successful chunks. "
                            "First failure: %s (chunk_id=%s) %s",
                            failed_chunk_count,
                            len(chunks),
                            document.id,
                            len(successful_chunks),
                            first_embedding_error_type,
                            first_embedding_error_chunk_id,
                            first_embedding_error,
                        )
                    chunks = successful_chunks
                    
                    if not embeddings:
                        logger.error("No embeddings generated for any chunks")
                        return {
                            "success": False,
                            "error": (
                                "Failed to generate embeddings for chunks"
                                + (
                                    f": {first_embedding_error_type} (chunk_id={first_embedding_error_chunk_id}) {first_embedding_error}"
                                    if first_embedding_error
                                    else ""
                                )
                            )
                        }
                    
                    logger.info(f"Generated embeddings for {len(embeddings)} chunks")
                    
                    # Store chunks in vector database
                    logger.info(f"Step 7: Storing chunks in vector database")
                    
                    # Prepare documents for vector storage
                    vector_docs = []
                    for embedding in embeddings:
                        # Metadata may be dict or object; normalize commonly used fields.
                        title_val = _meta_get("title", "") or ""
                        author_val = _meta_get("author", "") or ""
                        vector_doc = {
                            "id": embedding["vector_id"],
                            "content": embedding["chunk_text"],
                            "metadata": {
                                "document_id": document.id,
                                "chunk_index": embedding["chunk_id"],
                                "title": title_val,
                                "author": self._get_uploading_user_author(content.id) or author_val,
                                "source": content.filename or "",
                                "tags": "none",  # ChromaDB doesn't allow empty lists
                                "tokens_used": self._count_tokens(embedding["chunk_text"]),
                                "strategy_used": embedding["strategy_used"],
                                "chunk_type": embedding["chunk_type"]
                            },
                            "embedding": embedding["embedding_vector"]
                        }
                        vector_docs.append(vector_doc)
                    
                    # Add documents to vector database
                    collection_name = document.collection.collection_name
                    vector_ids = vector_provider.add_documents(collection_name, vector_docs)
                    
                    if not vector_ids:
                        storage_error = getattr(vector_provider, "last_error", None)
                        error_message = (
                            f"Failed to store chunks in vector database: {storage_error}"
                            if storage_error
                            else "Failed to store chunks in vector database"
                        )
                        logger.error(error_message)
                        return {
                            "success": False,
                            "error": error_message
                        }
                    
                    logger.info(f"Stored {len(vector_ids)} chunks in vector database")
                    
                    # Create EcosystemDocumentChunk records
                    logger.info(f"Step 8: Creating chunk records in database")
                    chunks_created = await self._create_chunk_records(
                        document, 
                        chunks, 
                        embeddings
                    )
                    
                    # Update document with chunk count and token count
                    document.chunk_count = chunks_created
                    document.total_tokens = sum(chunk.get("length", 0) for chunk in chunks)
                    # Transition vector_processing_status so post-seed audits and
                    # integrity checks see "completed" instead of permanent "pending".
                    # Without this the column stays at its create-time default forever,
                    # even when chunks/embeddings finished cleanly.
                    document.vector_processing_status = "completed"
                    document.vector_processed = True
                    document.vector_processed_at = datetime.now(timezone.utc)
                    document.processed_at = datetime.now(timezone.utc)
                    self.db.commit()

                    logger.info(f"Successfully processed document {document.id} with {chunks_created} chunks and {document.total_tokens} tokens")
                    
                    # Update collection statistics
                    if document.collection:
                        self._update_collection_statistics(document.collection.id)
                    
                    return {
                        "success": True,
                        "document_id": document.id,
                        "chunks_created": chunks_created,
                        "total_tokens": document.total_tokens,
                        "collection_name": document.collection.collection_name if document.collection else None
                    }
                    
                finally:
                    # Clean up temporary file
                    try:
                        os.unlink(temp_file_path)
                    except Exception as e:
                        logger.warning(f"Failed to clean up temporary file {temp_file_path}: {e}")
            else:
                return {
                    "success": False,
                    "error": result[1].get('error', 'Unknown error from DocumentProcessor')
                }
                
        except Exception as e:
            logger.error(f"Error in dynamic document processing: {e}")
            # If a document row was created earlier in this flow, mark it failed so the
            # post-seed audit (and integrity checks) can distinguish "still pending" from
            # "tried and failed silently". Best-effort — never let the status update mask
            # the original exception.
            try:
                doc_id = locals().get("document")
                doc_id = getattr(doc_id, "id", None) if doc_id is not None else None
                if doc_id is not None:
                    self.db.rollback()
                    failed_doc = self.db.query(EcosystemDocument).filter(
                        EcosystemDocument.id == doc_id
                    ).first()
                    if failed_doc is not None and (failed_doc.vector_processing_status or "").lower() not in {"completed"}:
                        failed_doc.vector_processing_status = "failed"
                        existing_errors = list(failed_doc.processing_errors or [])
                        existing_errors.append({
                            "stage": "vector_pipeline",
                            "error": str(e)[:500],
                            "error_type": type(e).__name__,
                            "at": datetime.now(timezone.utc).isoformat(),
                        })
                        failed_doc.processing_errors = existing_errors
                        self.db.commit()
            except Exception as status_err:
                logger.warning("Failed to mark EcosystemDocument failed after pipeline error: %s", status_err)
            return {"success": False, "error": str(e)}

    async def _process_document(
        self,
        content: Content,
        collection: Optional[EcosystemVectorCollection],  # Make optional
        processing_options: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Process a document through the vector pipeline."""
        try:
            processing_filename = self._get_processing_filename(content)
            # Read file from storage provider instead of local filesystem
            from modules.services.file_storage_service import FileStorageService
            storage_service = FileStorageService(self.db, self.ecosystem_id)
            
            file_data = await storage_service.download_file_by_key(content.path)
            if not file_data:
                logger.error(f"Could not download file from storage provider: {content.path}")
                return {"success": False, "error": "File not found in storage provider"}
            
            result = await self.document_processor.process_document(
                file_data=file_data,
                filename=processing_filename,
                collection_name=None,  # Let DocumentProcessor handle collection creation dynamically
                agent_id=processing_options.get('agent_id') if processing_options else None
            )
            
            if result[0]:  # DocumentProcessor returns (success, message)
                # Extract document ID from the database using the filename and ecosystem
                # This is more reliable than path matching
                document_id = self._get_document_id_from_filename(processing_filename)
                
                if not document_id:
                    logger.error(f"Could not find document ID for processed file: {content.filename}")
                    return {
                        "success": False,
                        "error": "Document was processed but could not be linked"
                    }
                
                # Get the actual document record to extract real metadata
                document = self.db.query(EcosystemDocument).filter(
                    EcosystemDocument.id == document_id,
                    EcosystemDocument.ecosystem_id == self.ecosystem_id
                ).first()
                
                if not document:
                    logger.error(f"Could not find document record for ID: {document_id}")
                    return {
                        "success": False,
                        "error": "Document record not found after processing"
                    }
                
                logger.info(f"Successfully processed document {document_id} with {document.chunk_count} chunks and {document.total_tokens} tokens")
                
                return {
                    "success": True,
                    "document_id": document_id,
                    "chunks_created": document.chunk_count or 0,
                    "total_tokens": document.total_tokens or 0,
                    "collection_name": None  # Will be determined later
                }
            else:
                return {
                    "success": False,
                    "error": result[1]  # Error message from DocumentProcessor
                }
                
        except Exception as e:
            logger.error(f"Error in document processing: {e}")
            return {"success": False, "error": str(e)}
    
    def _get_document_id_from_filename(self, filename: str) -> Optional[int]:
        """Get the EcosystemDocument ID for a given filename in the current ecosystem."""
        try:
            # Look for the most recently created document with this filename
            document = self.db.query(EcosystemDocument).filter(
                EcosystemDocument.filename == filename,
                EcosystemDocument.ecosystem_id == self.ecosystem_id
            ).order_by(EcosystemDocument.created_at.desc()).first()
            
            if document:
                logger.info(f"Found document ID {document.id} for filename {filename}")
                return document.id
            else:
                logger.warning(f"No document found for filename {filename} in ecosystem {self.ecosystem_id}")
                return None
            
        except SQLAlchemyError as e:
            logger.error(f"Database error getting document ID for filename {filename}: {e}")
            return None
    
    def _get_document_id_from_path(self, file_path: str) -> Optional[int]:
        """Get the EcosystemDocument ID for a given file path."""
        try:
            document = self.db.query(EcosystemDocument).filter(
                EcosystemDocument.file_path == file_path,
                EcosystemDocument.ecosystem_id == self.ecosystem_id
            ).first()
            
            return document.id if document else None
            
        except SQLAlchemyError as e:
            logger.error(f"Database error getting document ID for path {file_path}: {e}")
            return None
    
    def _update_content_status(
        self, 
        content: Content, 
        status: str, 
        vector_document_id: Optional[int] = None,
        collection_id: Optional[int] = None,
        error: Optional[str] = None
    ) -> None:
        """Update the vector processing status of a content item."""
        try:
            content.vector_processing_status = status
            
            if status == 'completed' and vector_document_id:
                content.vector_document_id = vector_document_id
                if collection_id:
                    content.vector_collection_id = collection_id
                content.vector_processed_at = datetime.now(timezone.utc)
                content.vector_processing_error = None
            elif status == 'failed' and error:
                content.vector_processing_error = error
                content.vector_processed_at = None
            
            # Don't commit here - let the caller handle commits
            # self.db.commit()
            
        except SQLAlchemyError as e:
            logger.error(f"Database error updating content status: {e}")
            # Don't rollback here - let the caller handle rollbacks
            # self.db.rollback()
            raise
    
    async def _create_document_with_collection(
        self,
        content: Content,
        metadata: Any,
        conversation_id: Optional[int] = None,
        user_id: Optional[int] = None,
        visibility: Optional[str] = None,
        source_type: str = "knowledge_base"
    ) -> EcosystemDocument:
        """Create a document record with a collection for vector processing.

        Args:
            content: Content record to create document for
            metadata: Document metadata (dict or object)
            conversation_id: Optional conversation ID for chat uploads (2-tier architecture)
            user_id: Optional user ID who uploaded the document
            visibility: Explicit document visibility override (ecosystem, agent,
                conversation). When None, it is derived from the content's declared
                tier via resolve_content_collection_routing().
            source_type: Document source type (chat_upload, knowledge_base, seeded)
        """
        # Metadata may be a dict or an object (DocumentProcessor implementations vary).
        def _meta_get(key: str, default: Any = None) -> Any:
            if isinstance(metadata, dict):
                return metadata.get(key, default)
            return getattr(metadata, key, default)

        logger.info(
            "Creating document record for content %s (%s) in ecosystem %s",
            content.id,
            content.filename,
            self.ecosystem_id,
        )

        try:
            # Route the collection by the CONTENT's declared visibility, not by
            # whichever agent happens to ingest it. Ecosystem-visible content lands
            # in the shared ecosystem-wide collection (agent_id=None); only genuinely
            # agent-private content goes to that agent's collection. This is the fix
            # for ecosystem docs being buried in an ingesting agent's private
            # collection where no other agent's RAG search can reach them.
            collection_agent_id, derived_visibility, derived_search_tier = (
                resolve_content_collection_routing(content)
            )
            # Explicit caller override wins; otherwise follow the content's tier.
            doc_visibility = visibility or derived_visibility

            # Use existing vector provider service to get or create collection
            from modules.services.vector_provider_service import VectorProviderService
            vector_service = VectorProviderService(self.db, self.ecosystem_id)

            # Get the active vector provider
            provider = vector_service.get_active_provider()
            if not provider:
                raise RuntimeError(f"No active vector provider found for ecosystem {self.ecosystem_id}")
            
            logger.info(f"Found active vector provider: {provider.provider_name} (ID: {provider.id})")
            
            # Let the vector provider service handle collection creation with proper naming
            # This will create collections like "collection_1024d" based on actual dimensions
            try:
                default_embedding_model = self._get_embedding_model_from_config()
                logger.info(f"Using embedding model: {default_embedding_model}")
            except Exception as e:
                logger.error(f"Failed to get embedding model: {e}", exc_info=True)
                raise
            
            try:
                logger.info(
                    f"Calling get_or_create_collection with provider={provider.provider_name}, "
                    f"routing_agent_id={collection_agent_id} (content.agent_id={content.agent_id}, "
                    f"search_tier={getattr(content, 'search_tier', None)!r}, visibility={doc_visibility!r})"
                )
                collection = vector_service.get_or_create_collection(
                    collection_name=None,  # Let service generate dynamic name
                    embedding_model=default_embedding_model,  # Pass the actual embedding model
                    provider_name=provider.provider_name,
                    agent_id=collection_agent_id  # Route by content visibility, not ingesting agent
                )
                logger.info(f"get_or_create_collection returned: {collection}")
            except Exception as e:
                logger.error(f"Failed to get or create collection: {e}", exc_info=True)
                raise
            
            if not collection:
                raise RuntimeError(f"Failed to get or create collection for ecosystem {self.ecosystem_id}")

            # Hard guard: collection_id is NOT NULL on ecosystem_documents. Ensure we never write a row
            # with a missing/unsaved collection.id (can happen if a caller passes "None" IDs or a
            # collection object wasn't flushed due to an earlier rollback).
            if getattr(collection, "id", None) is None:
                try:
                    self.db.flush()
                except Exception:
                    pass
            if getattr(collection, "id", None) is None:
                logger.error(
                    "Vector collection has no id after flush; refusing to create EcosystemDocument. "
                    "collection_name=%s ecosystem_id=%s agent_id=%s",
                    getattr(collection, "collection_name", None),
                    self.ecosystem_id,
                    content.agent_id,
                )
                raise RuntimeError("Vector collection has no id; cannot create EcosystemDocument")
            
            logger.info(f"Using collection: {collection.collection_name} (ID: {collection.id})")
            
            # Now create the document record
            from modules.models import EcosystemDocument
            # Prefer authoritative file size from FileRecord when available (DocumentProcessor size is best-effort
            # and can be wrong for some provider stream types).
            file_size_bytes: int | None = None
            try:
                from modules.models import FileRecord

                file_record = self.db.query(FileRecord).filter(
                    FileRecord.ecosystem_id == self.ecosystem_id,
                    FileRecord.canonical_key == content.path,
                ).first()
                if file_record and getattr(file_record, "size_bytes", None):
                    file_size_bytes = int(file_record.size_bytes)
            except Exception as e:
                logger.debug("Failed to resolve FileRecord size for content %s: %s", content.id, e)

            if file_size_bytes is None:
                if hasattr(metadata, "file_size_bytes"):
                    file_size_bytes = int(getattr(metadata, "file_size_bytes", 0) or 0)
                elif isinstance(metadata, dict):
                    file_size_bytes = int(metadata.get("file_size_bytes", 0) or 0)
                else:
                    file_size_bytes = 0

            mime_type_value = _meta_get("mime_type", None)
            logger.info(
                "Creating EcosystemDocument record with metadata: file_size_bytes=%s, mime_type=%s",
                file_size_bytes,
                mime_type_value,
            )

            title_value = _meta_get("title", None)
            author_value = _meta_get("author", None)
            source_url_value = _meta_get("source_url", None)
            tags_value = _meta_get("tags", None)

            # Defensive: ecosystem_documents.collection_id is NOT NULL. We already guard collection.id above,
            # but keep a final check here to avoid integrity errors causing noisy crashes if upstream code changes.
            if getattr(collection, "id", None) is None:
                raise RuntimeError("Vector collection has no id; cannot create EcosystemDocument")
            
            document = EcosystemDocument(
                ecosystem_id=self.ecosystem_id,
                collection_id=collection.id,
                filename=content.filename,
                file_path=content.path,  # Use the storage key from content
                file_size_bytes=file_size_bytes,
                mime_type=mime_type_value or "application/octet-stream",
                processing_status='stored',
                title=title_value,
                author=author_value,
                source_url=source_url_value,
                tags=tags_value,
                uploaded_at=content.uploaded_at,
                vector_processed=False,
                vector_processing_status='pending',
                chunk_count=0,
                total_tokens=0,
                # 2-tier collection system metadata
                conversation_id=conversation_id,
                user_id=user_id,
                visibility=doc_visibility,
                search_tier=derived_search_tier,
                source_type=source_type
            )
            
            self.db.add(document)
            try:
                self.db.flush()  # Get the ID
            except Exception as e:
                # Prefer surfacing a clear message for the common failure observed in reset logs:
                # null value in column "collection_id" violates not-null constraint.
                try:
                    from sqlalchemy.exc import IntegrityError
                    if isinstance(e, IntegrityError) and "ecosystem_documents" in str(getattr(e, "orig", e)):
                        raise RuntimeError(f"Failed to create vector document row (ecosystem_documents): {e}") from e
                except Exception:
                    pass
                raise
            logger.info(f"Successfully created document record: {document.id} for collection {collection.id}")
            
            return document

        except Exception as e:
            # Do not swallow; surface the real failure reason to callers and logs.
            logger.error(
                "Error creating document with collection for content_id=%s (ecosystem_id=%s): %s",
                content.id,
                self.ecosystem_id,
                e,
                exc_info=True,
            )
            raise
    
    def _get_uploading_user_author(self, content_id: int) -> Optional[str]:
        """Get the uploading user's name to use as author."""
        try:
            from modules.models import Task, User
            from sqlalchemy import text
            
            # Use raw SQL for JSONB query to avoid SQLAlchemy version compatibility issues
            sql = text("""
                SELECT created_by_user_id 
                FROM tasks 
                WHERE input_data->>'content_id' = :content_id 
                AND function_name = 'rag_document_processing'
                ORDER BY created_at DESC 
                LIMIT 1
            """)
            
            result = self.db.execute(sql, {"content_id": str(content_id)}).first()
            
            if result and result.created_by_user_id:
                # Get the user's name
                user = self.db.query(User).filter(User.id == result.created_by_user_id).first()
                if user:
                    return user.username or user.email or f"User {user.id}"
            
            return None
            
        except Exception as e:
            logger.warning(f"Could not get uploading user for content {content_id}: {e}")
            return None
    
    def _is_threading_enabled(self) -> bool:
        """
        Check if threading is enabled for embedding generation.
        
        This checks if the embedding thread manager has been configured,
        which only happens during seeding when use_threaded_embeddings=True.
        
        Returns:
            bool: True if threading is enabled, False otherwise
        """
        try:
            from modules.services.embedding_thread_manager import get_embedding_thread_manager
            thread_manager = get_embedding_thread_manager()
            
            # Check if the thread manager has been configured (not using defaults)
            # If max_concurrent is still 1 and we haven't seen any configuration logs,
            # it means threading wasn't explicitly enabled during seeding
            status = thread_manager.get_status()
            
            # Simple heuristic: if we have active requests or the manager was configured,
            # threading is enabled. Otherwise, use standard processing.
            return status["active_requests"] > 0 or hasattr(thread_manager, '_configured')
            
        except Exception as e:
            logger.debug(f"Error checking threading status: {e}")
            return False

    def _count_tokens(self, text: str) -> int:
        """Count tokens in text using tiktoken tokenizer."""
        try:
            import tiktoken
            # Use cl100k_base as default (used by GPT-4, Claude, etc.)
            tokenizer = tiktoken.get_encoding("cl100k_base")
            return len(tokenizer.encode(text))
        except ImportError:
            # Fallback to word count if tiktoken is not available
            logger.warning("tiktoken not available, falling back to word count for token estimation")
            return len(text.split())
        except Exception as e:
            logger.error(f"Error counting tokens: {e}, falling back to word count")
            return len(text.split())

    def _link_content_to_vector(
        self, 
        content: Content, 
        vector_document_id: int,
        collection_id: int
    ) -> None:
        """Link content to vector document and collection."""
        try:
            content.vector_document_id = vector_document_id
            content.vector_collection_id = collection_id
            # Don't commit here - let the caller handle commits
            # self.db.commit()
            
        except SQLAlchemyError as e:
            logger.error(f"Database error linking content to vector: {e}")
            # Don't rollback here - let the caller handle rollbacks
            # self.db.rollback()
            raise 
    
    async def _create_chunk_records(
        self,
        document: EcosystemDocument,
        chunks: List[Dict[str, Any]],
        embeddings: List[Dict[str, Any]]
    ) -> int:
        """Create EcosystemDocumentChunk records for the processed chunks."""
        try:
            from modules.models import EcosystemDocumentChunk
            import hashlib

            if not chunks or not embeddings:
                logger.warning("No chunks or embeddings provided for chunk record creation")
                return 0

            if len(chunks) != len(embeddings):
                logger.error(f"Mismatch between chunks ({len(chunks)}) and embeddings ({len(embeddings)})")
                return 0

            chunks_created = 0

            # For parent-child architecture: map local parent IDs to database IDs
            local_id_to_db_id: Dict[str, int] = {}
            chunk_records: List[EcosystemDocumentChunk] = []

            # First pass: create all chunk records (parent_chunk_id will be set in second pass)
            for i, (chunk, embedding) in enumerate(zip(chunks, embeddings)):
                # Create content hash for deduplication
                content_hash = hashlib.sha256(chunk["text"].encode()).hexdigest()

                # Extract parent-child metadata
                chunk_level = chunk.get("chunk_level")  # 'parent', 'child', 'leaf', or None
                parent_local_id = chunk.get("parent_chunk_local_id")  # e.g., 'parent_0'

                # Create chunk record
                chunk_record = EcosystemDocumentChunk(
                    document_id=document.id,
                    collection_id=document.collection_id,
                    chunk_index=i,
                    content=chunk["text"],
                    content_hash=content_hash,
                    vector_id=embedding.get("vector_id", f"chunk_{document.id}_{i}"),
                    embedding_dimension=document.collection.embedding_dimension if document.collection else 1024,
                    start_token=chunk.get("start", 0),
                    end_token=chunk.get("end", len(chunk["text"])),
                    chunk_type=chunk.get("chunk_type", "text"),
                    chunk_level=chunk_level,  # Store parent/child/leaf level
                    tokens_used=chunk.get("length", self._count_tokens(chunk["text"])),
                    embedding_cost=0.0,  # Will be calculated if using paid models
                    chunk_hash=content_hash,
                    semantic_hash=content_hash,  # Placeholder for semantic hashing
                    chunk_metadata={
                        "chunk_strategy": chunk.get("chunk_type", "smart"),
                        "original_length": chunk.get("length", 0),
                        "processing_timestamp": datetime.now(timezone.utc).isoformat(),
                        "parent_local_id": parent_local_id,  # Store for reference
                        # 2-tier collection system: scoping metadata for vector DB filtering
                        "document_id": document.id,
                        "conversation_id": document.conversation_id,
                        "user_id": document.user_id,
                        "visibility": document.visibility,
                        "source_type": document.source_type
                    }
                )

                # Log chunk ID generation for debugging
                logger.debug(f"Creating chunk record: document_id={document.id}, chunk_index={i}, level={chunk_level}, vector_id={chunk_record.vector_id}")

                self.db.add(chunk_record)
                self.db.flush()  # Get the database ID

                # Map local parent ID to database ID for parent/leaf chunks
                if parent_local_id and chunk_level in ('parent', 'leaf'):
                    local_id_to_db_id[parent_local_id] = chunk_record.id

                chunk_records.append((chunk_record, parent_local_id, chunk_level))
                chunks_created += 1

            # Second pass: set parent_chunk_id for child chunks
            for chunk_record, parent_local_id, chunk_level in chunk_records:
                if chunk_level == 'child' and parent_local_id:
                    parent_db_id = local_id_to_db_id.get(parent_local_id)
                    if parent_db_id:
                        chunk_record.parent_chunk_id = parent_db_id

            # Commit all chunk records
            self.db.commit()

            # Emit vector timeline event for chunk creation (best-effort)
            try:
                from modules.timeline.emitters import emit_vector_event
                emit_vector_event(
                    db=self.db,
                    ecosystem_id=self.ecosystem_id,
                    agent_id=getattr(document.collection, "agent_id", None) if getattr(document, "collection", None) else None,
                    operation_type="chunk_created",
                    metadata={
                        "ecosystem_id": self.ecosystem_id,
                        "document_id": document.id,
                        "collection_id": document.collection_id,
                        "chunks_created": chunks_created,
                        "status": "completed",
                    },
                    duration_ms=None,
                    include_snapshot=False,
                )
            except Exception as e:
                logger.debug("Could not emit vector timeline event for chunk creation: %s", e)
            
            logger.info(f"Created {chunks_created} chunk records for document {document.id}")
            return chunks_created
            
        except Exception as e:
            logger.error(f"Error creating chunk records: {e}")
            self.db.rollback()
            return 0 

    def _update_collection_statistics(self, collection_id: int):
        """Update collection statistics based on actual document and chunk data."""
        try:
            from modules.models import EcosystemVectorCollection, EcosystemDocument, EcosystemDocumentChunk
            
            # Get the collection
            collection = self.db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.id == collection_id
            ).first()
            
            if not collection:
                logger.warning(f"Collection {collection_id} not found for statistics update")
                return
            
            # Count documents in this collection
            document_count = self.db.query(EcosystemDocument).filter(
                EcosystemDocument.collection_id == collection_id
            ).count()
            
            # Sum total tokens from all documents in this collection
            total_tokens = self.db.query(EcosystemDocument).filter(
                EcosystemDocument.collection_id == collection_id
            ).with_entities(
                func.sum(EcosystemDocument.total_tokens)
            ).scalar() or 0
            
            # Calculate storage size (approximate based on tokens and dimensions)
            # Rough estimate: 4 bytes per float32 dimension + metadata overhead
            storage_size_bytes = 0
            if document_count > 0:
                # Get total chunks for this collection
                total_chunks = self.db.query(EcosystemDocumentChunk).join(
                    EcosystemDocument
                ).filter(
                    EcosystemDocument.collection_id == collection_id
                ).count()
                
                # Estimate storage: chunks * dimensions * 4 bytes + metadata
                storage_size_bytes = total_chunks * collection.embedding_dimension * 4 + (total_chunks * 100)  # 100 bytes metadata per chunk
            
            # Update collection statistics
            collection.document_count = document_count
            collection.total_tokens = total_tokens
            collection.storage_size_bytes = storage_size_bytes
            
            self.db.commit()
            
            logger.info(f"Updated collection {collection.collection_name} statistics: {document_count} docs, {total_tokens} tokens, {storage_size_bytes} bytes")
            
        except Exception as e:
            logger.error(f"Error updating collection statistics: {e}")
            self.db.rollback()