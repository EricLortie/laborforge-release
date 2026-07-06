"""
Reset Logger Service

Saves reset script output as a markdown document in ecosystem 1's storage,
where it will be automatically vectorized for agent access.

New in v0.32.5
"""

import io
import logging
from datetime import datetime, timezone
from typing import Dict, Any, Optional
from sqlalchemy.orm import Session

from modules.services.file_storage_service import FileStorageService
from modules.services.rag_task_service import RAGTaskService
from modules.models import Content as ContentModel
from modules.log_handlers_utils import get_logger

logger = get_logger("services.reset_logger")


class ResetLoggerService:
    """Service for saving reset logs as documents in ecosystem storage."""
    
    def __init__(self, db: Session, ecosystem_id: int = 1):
        """
        Initialize the reset logger service.
        
        Args:
            db: Database session
            ecosystem_id: Target ecosystem (default: 1 = Admin)
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.storage_service = FileStorageService(db, ecosystem_id)
        self.rag_service = RAGTaskService(db, ecosystem_id)
    
    async def save_reset_log(
        self,
        log_content: str,
        reset_timestamp: Optional[datetime] = None,
        include_metadata: bool = True
    ) -> Dict[str, Any]:
        """
        Save reset log as a markdown document.
        
        Args:
            log_content: The reset script output to save
            reset_timestamp: When the reset occurred (default: now)
            include_metadata: Whether to add metadata header to the document
        
        Returns:
            Dictionary with:
                - success: bool
                - content_id: int (if successful)
                - rag_task_id: str (if successful)
                - error: str (if failed)
        """
        try:
            reset_timestamp = reset_timestamp or datetime.now(timezone.utc)
            timestamp_str = reset_timestamp.strftime("%Y%m%d_%H%M%S")
            filename = f"reset_log_{timestamp_str}.md"
            
            # Build markdown document
            markdown_content = self._build_markdown_document(
                log_content,
                reset_timestamp,
                include_metadata
            )
            
            # Convert to file-like object
            file_data = io.BytesIO(markdown_content.encode('utf-8'))
            file_data.seek(0)
            
            logger.info(f"Uploading reset log to ecosystem {self.ecosystem_id}: {filename}")
            
            # Upload to storage provider
            upload_result = await self.storage_service.upload_file(
                file_data=file_data,
                filename=filename,
                content_type="text/markdown",
                agent_id=None,  # Ecosystem-level document
                user_id=None    # System-generated
            )
            
            if not upload_result.get('success'):
                error_msg = upload_result.get('error_message', 'Unknown error')
                logger.error(f"Failed to upload reset log: {error_msg}")
                return {
                    "success": False,
                    "error": f"Storage upload failed: {error_msg}"
                }
            
            logger.info(f"Reset log uploaded successfully using {upload_result.get('storage_provider')}")
            
            # Create content record
            content = ContentModel(
                agent_id=None,  # Ecosystem-level
                ecosystem_id=self.ecosystem_id,
                filename=filename,
                path=upload_result['canonical_key'],
                uploaded_at=reset_timestamp,
                vector_processing_status="pending"
            )
            
            self.db.add(content)
            self.db.commit()
            self.db.refresh(content)
            
            logger.info(f"Content record created: ID={content.id}")
            
            # Create RAG task for vectorization
            task = self.rag_service.create_document_processing_task(
                content_id=content.id,
                created_by_user_id=None,  # System-generated
                created_by_agent_id=None,
                priority="normal"
            )
            
            # Update content status
            content.vector_processing_status = "queued"
            self.db.commit()
            
            logger.info(f"RAG task created: {task.task_id}")
            logger.info("Reset log saved successfully: %s", filename)
            
            return {
                "success": True,
                "content_id": content.id,
                "rag_task_id": task.task_id,
                "filename": filename,
                "message": f"Reset log saved as {filename} and queued for vectorization"
            }
            
        except Exception as e:
            logger.error(f"Failed to save reset log: {e}", exc_info=True)
            self.db.rollback()
            return {
                "success": False,
                "error": str(e)
            }
    
    def _build_markdown_document(
        self,
        log_content: str,
        reset_timestamp: datetime,
        include_metadata: bool
    ) -> str:
        """
        Build markdown document with metadata header.
        
        Args:
            log_content: The raw log content
            reset_timestamp: When the reset occurred
            include_metadata: Whether to include metadata header
        
        Returns:
            Formatted markdown document
        """
        if not include_metadata:
            return log_content
        
        # Build metadata header
        header = f"""# LaborForge System Reset Log

**Reset Date**: {reset_timestamp.strftime("%Y-%m-%d %H:%M:%S UTC")}  
**Document Type**: System Reset Log  
**Generated By**: Reset (lf reset / scripts/seed/run_seed.py)  

---

## Summary

This document contains the complete output from a LaborForge system reset operation.
It includes:
- Database reset and schema migration
- Service startup and health checks
- Data seeding and initialization
- Configuration validation
- System status verification

This log is automatically vectorized and available for agent queries about system state,
configuration, and recent changes.

---

## Reset Output

"""
        
        return header + log_content
    
    def save_reset_log_sync(
        self,
        log_content: str,
        reset_timestamp: Optional[datetime] = None,
        include_metadata: bool = True
    ) -> Dict[str, Any]:
        """
        Synchronous wrapper for save_reset_log.
        
        For use in synchronous contexts (like reset scripts).
        """
        import asyncio

        # Run async function - check if we're already in an async context
        try:
            asyncio.get_running_loop()
            # We're in an async context - can't use asyncio.run() or run_until_complete()
            # This shouldn't normally happen for sync methods, but handle gracefully
            raise RuntimeError("Cannot call sync method from async context - use save_reset_log() directly")
        except RuntimeError as e:
            if "Cannot call sync method" in str(e):
                raise
            # No running event loop - safe to use asyncio.run()
            return asyncio.run(
                self.save_reset_log(log_content, reset_timestamp, include_metadata)
            )

