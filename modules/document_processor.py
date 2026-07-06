"""
Document Processing Pipeline
Handles basic document storage and metadata extraction using storage providers.
Vector processing happens downstream in scheduled tasks.
"""

import os
import hashlib
import logging
from typing import Dict, Any, Optional, Tuple, BinaryIO
from datetime import datetime
import mimetypes
from pathlib import Path

from sqlalchemy.orm import Session
from pydantic import BaseModel

from modules.models import EcosystemDocument
from modules.services.file_storage_service import FileStorageService

logger = logging.getLogger(__name__)

class DocumentMetadata(BaseModel):
    """Document metadata extracted during processing."""
    title: Optional[str] = None
    author: Optional[str] = None
    source_url: Optional[str] = None
    tags: list[str] = []
    mime_type: str
    file_size_bytes: int
    content_length: int

class DocumentProcessor:
    """Handles basic document storage and metadata extraction using storage providers."""
    
    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.storage_service = FileStorageService(db, ecosystem_id)
        self.supported_extensions = {
            '.txt', '.md', '.pdf', '.docx', '.doc', '.rtf',
            '.html', '.htm', '.json', '.csv', '.xml'
        }
    
    async def process_document(
        self, 
        file_data: BinaryIO,
        filename: str,
        content_type: str = None,
        collection_name: str = "default",
        agent_id: Optional[int] = None,
        user_id: Optional[int] = None,
        provider_name: str = None,
        metadata: Optional[Dict[str, str]] = None
    ) -> Tuple[bool, Dict[str, Any]]:
        """Process a document for storage using configured storage providers."""
        
        logger.info(f"=== DOCUMENT STORAGE START ===")
        logger.info(f"File: {filename}, Collection: {collection_name}, Ecosystem: {self.ecosystem_id}")
        
        try:
            # Step 1: Validate file
            logger.info("Step 1: Validating file...")
            if not self._validate_file(filename):
                logger.error(f"File validation failed for {filename}")
                return False, {"error": "Invalid file type or corrupted file"}
            
            logger.info("File validation passed")
            
            # Step 2: Extract basic metadata
            logger.info("Step 2: Extracting metadata...")
            doc_metadata = self._extract_metadata(filename, file_data)
            if not doc_metadata:
                logger.error(f"Metadata extraction failed for {filename}")
                return False, {"error": "Failed to extract metadata from file"}
            
            logger.info(f"Metadata extracted: {doc_metadata}")
            
            # Step 3: File is already stored by FileStorageService, return metadata for downstream processing
            logger.info("Step 3: File already stored, returning metadata for vector processing...")
            
            logger.info(f"=== DOCUMENT PROCESSING SUCCESS ===")
            logger.info(f"Metadata extracted successfully for {filename}")
            
            # Return metadata instead of creating document record
            return True, {
                "metadata": doc_metadata,
                "message": "Document metadata extracted successfully. Vector processing will be handled by scheduled tasks."
            }
            
        except Exception as e:
            logger.error(f"=== DOCUMENT STORAGE FAILED ===")
            logger.error(f"Error processing document {filename}: {e}")
            logger.error(f"Exception type: {type(e).__name__}")
            logger.error(f"Exception details: {str(e)}")
            return False, f"Document storage failed: {str(e)}"
    
    def _validate_file(self, filename: str) -> bool:
        """Validate file type and basic properties."""
        try:
            # Check file extension
            file_ext = Path(filename).suffix.lower()
            if file_ext not in self.supported_extensions:
                logger.warning(f"Unsupported file extension: {file_ext}")
                return False
            
            # Check filename length
            if len(filename) > 255:
                logger.warning(f"Filename too long: {len(filename)} characters")
                return False
            
            # Check for invalid characters
            invalid_chars = ['<', '>', ':', '"', '|', '?', '*', '\\', '/']
            if any(char in filename for char in invalid_chars):
                logger.warning(f"Filename contains invalid characters: {filename}")
                return False
            
            logger.info(f"File validation passed: {filename}")
            return True
            
        except Exception as e:
            logger.error(f"File validation error: {e}")
            return False
    
    def _extract_metadata(self, filename: str, file_data: BinaryIO) -> Optional[DocumentMetadata]:
        """Extract basic metadata from file."""
        try:
            # Get file size by reading to end and resetting position
            file_data.seek(0, 2)  # Seek to end
            file_size = file_data.tell()
            file_data.seek(0)  # Reset to beginning
            
            # Get MIME type
            mime_type, _ = mimetypes.guess_type(filename)
            if not mime_type:
                mime_type = "application/octet-stream"
            
            # Extract basic metadata based on file type
            title = self._extract_title(filename)
            author = None  # Would need content analysis to extract author
            source_url = None  # No source URL for uploaded files
            tags = []  # No tags for basic uploads
            
            # For now, just use file size as content length
            # In a real implementation, you might want to extract actual text content
            content_length = file_size  # Placeholder
            
            metadata = DocumentMetadata(
                title=title,
                author=author,
                source_url=source_url,
                tags=tags,
                mime_type=mime_type,
                file_size_bytes=file_size,
                content_length=content_length
            )
            
            logger.info(f"Metadata extracted: {metadata}")
            return metadata
            
        except Exception as e:
            logger.error(f"Metadata extraction error: {e}")
            return None
    
    def _extract_title(self, filename: str) -> Optional[str]:
        """Extract title from filename."""
        try:
            # Remove extension and replace underscores/hyphens with spaces
            name_without_ext = Path(filename).stem
            title = name_without_ext.replace('_', ' ').replace('-', ' ')
            
            # Capitalize first letter of each word
            title = ' '.join(word.capitalize() for word in title.split())
            
            return title if title else None
            
        except Exception as e:
            logger.warning(f"Title extraction failed: {e}")
            return None
    
    def _create_document_record(
        self, 
        filename: str, 
        storage_result: Dict[str, Any],
        metadata: DocumentMetadata,
        collection_name: str,
        agent_id: Optional[int] = None
    ) -> Optional[EcosystemDocument]:
        """Create document record in database."""
        try:
            # Use existing vector provider service to get or create collection
            from modules.services.vector_provider_service import VectorProviderService
            vector_service = VectorProviderService(self.db, self.ecosystem_id)
            
            # Get or create collection using existing service
            collection = vector_service.get_or_create_collection(collection_name or "default")
            if not collection:
                logger.error(f"Failed to get or create collection '{collection_name or 'default'}'")
                return None

            # Ensure collection has a persisted ID before creating EcosystemDocument (collection_id is NOT NULL).
            # Some code paths may return a pending collection object; flush before proceeding.
            if getattr(collection, "id", None) is None:
                try:
                    self.db.flush()
                except Exception:
                    pass
            if getattr(collection, "id", None) is None:
                logger.error(
                    "Collection has no id after flush; refusing to create EcosystemDocument. collection_name=%s ecosystem_id=%s",
                    collection_name or "default",
                    self.ecosystem_id,
                )
                return None
            
            document = EcosystemDocument(
                ecosystem_id=self.ecosystem_id,
                collection_id=collection.id,  # Use the existing/created collection
                filename=filename,
                file_path=storage_result.get('canonical_key', ''),  # Use storage provider's canonical key
                file_size_bytes=metadata.file_size_bytes,
                mime_type=metadata.mime_type,
                processing_status='stored',  # Just stored, not processed yet
                title=metadata.title,
                author=metadata.author,
                source_url=metadata.source_url,
                tags=metadata.tags,
                uploaded_at=datetime.now(),
                # Vector processing fields - will be updated downstream
                vector_processed=False,
                vector_processing_status='pending',
                chunk_count=0,
                total_tokens=0
            )
            
            self.db.add(document)
            self.db.flush()  # Get the ID
            logger.info(f"Document record created: {document.id} with collection {collection.id}")

            # Emit timeline event in a separate session to avoid committing the caller's transaction.
            try:
                from modules.database import SessionLocal
                from modules.timeline.event_aggregator import emit_timeline_event

                timeline_db = SessionLocal()
                try:
                    emit_timeline_event(
                        event_type="document_uploaded",
                        ecosystem_id=document.ecosystem_id,
                        agent_id=agent_id,
                        title=f"Document: {document.filename}" if document.filename else "Document",
                        summary="Document stored; vector processing pending",
                        source_type="document",
                        source_id=document.id,
                        metadata={
                            "document_id": document.id,
                            "filename": document.filename,
                            "collection_id": document.collection_id,
                            "agent_id": agent_id,
                            "processing_status": document.processing_status,
                            "vector_processing_status": document.vector_processing_status,
                        },
                        status="completed",
                        include_snapshot=False,
                        db=timeline_db,
                    )
                finally:
                    timeline_db.close()
            except Exception as e:
                logger.debug(f"Could not emit document timeline event: {e}")

            return document
            
        except Exception as e:
            logger.error(f"Error creating document record: {e}")
            return None 