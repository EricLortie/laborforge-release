"""
RAG Task Service

Handles creation, management, and monitoring of RAG background processing tasks.
This service bridges the content upload workflow with the background task scheduler.
"""

import uuid
import logging
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List
from sqlalchemy import text
from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.models import Task, Content
from modules.scheduler import get_unified_task_scheduler
from modules.cascading_config import CascadingConfigManager

# Set up logger
logger = logging.getLogger(__name__)

STALE_RAG_ACTIVE_SECONDS = 1800


def _is_stale_active_rag_task(task: Task) -> bool:
    """Return True when a queued/processing RAG task is old enough to replace."""
    if task.status not in {"scheduled", "pending", "queued", "running", "processing"}:
        return False
    updated_at = task.updated_at or task.created_at
    if not updated_at:
        return False
    if updated_at.tzinfo is None:
        updated_at = updated_at.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - updated_at).total_seconds() > STALE_RAG_ACTIVE_SECONDS


class RAGTaskService:
    """Service for managing RAG background processing tasks."""
    
    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.scheduler = get_unified_task_scheduler()
        # Pass db to avoid connection leaks in long-running processes
        self.config_manager = CascadingConfigManager(self.db)

    def _get_embedding_model_from_config(self) -> str:
        """
        Get the embedding model from the new model_config structure.
        Falls back to the legacy default_embedding_model field for backward compatibility.
        """
        try:
            # Use existing config_manager instead of creating new one
            return self.config_manager.get_vector_setting(self.ecosystem_id, "default_embedding_model", None)
        except Exception as e:
            logger.warning(f"Error getting embedding model from config: {e}")
            return None
    
    def create_document_processing_task(
        self,
        content_id: int,
        chunking_strategy: str = "smart",
        chunk_size: Optional[int] = None,
        chunk_overlap: Optional[int] = None,
        created_by_user_id: Optional[int] = None,
        created_by_agent_id: Optional[int] = None,
        priority: str = "normal",
        stagger_delay: int = 0,
    ) -> Task:
        """Create a background task for document processing."""
        
        logger.info(f"=== RAG TASK CREATION START ===")
        logger.info(f"Content ID: {content_id}, Ecosystem: {self.ecosystem_id}")
        logger.info(f"Chunk size: {chunk_size}, Chunk overlap: {chunk_overlap}, Priority: {priority}")
        
        # Get ecosystem defaults for embedding model and provider
        embedding_model = self._get_embedding_model_from_config()
        
        if not embedding_model:
            logger.error(f"No default embedding model configured for ecosystem {self.ecosystem_id}")
            raise ValueError("No default embedding model configured. Please configure an embedding model in Settings → Model Configuration → Embedding")
        
        # Get default vector provider
        from modules.models import EcosystemVectorProvider
        from modules.services.vector_provider_service import VectorProviderService
        
        # Use centralized service for provider lookup
        vector_service = VectorProviderService(self.db, self.ecosystem_id)
        provider = vector_service.get_active_provider()
        
        if not provider:
            logger.error(f"No active vector provider found for ecosystem {self.ecosystem_id}")
            raise ValueError("No vector provider configured. Please configure a vector provider in Settings → Vector Database")
        
        logger.info(f"Using vector provider: {provider.provider_name} (ID: {provider.id}, Default: {provider.is_default})")
        
        # Collection creation is now handled by DocumentProcessor during document processing
        # No need to pre-create collections here - just pass the task parameters
        logger.info(f"Collection will be created dynamically by DocumentProcessor during processing")
        
        # Get content record to validate
        content = self.db.query(Content).filter(Content.id == content_id).first()
        if not content:
            logger.error(f"Content {content_id} not found in database")
            raise ValueError(f"Content not found: {content_id}")
        
        logger.info(f"Content validation passed: {content.filename} (ID: {content.id})")

        existing_task_row = self.db.execute(
            text(
                """
                SELECT id
                FROM tasks
                WHERE ecosystem_id = :ecosystem_id
                  AND function_name = 'rag_document_processing'
                  AND input_data->>'content_id' = :content_id
                  AND status IN ('scheduled', 'pending', 'queued', 'running', 'processing')
                ORDER BY created_at DESC
                LIMIT 1
                """
            ),
            {"ecosystem_id": self.ecosystem_id, "content_id": str(content_id)},
        ).first()
        if existing_task_row:
            existing_task = self.db.query(Task).filter(Task.id == int(existing_task_row.id)).first()
            if existing_task:
                if _is_stale_active_rag_task(existing_task):
                    existing_task.status = "failed"
                    existing_task.error = "Recovered: stale active RAG task replaced by a new processing task"
                    existing_task.last_error = existing_task.error
                    existing_task.updated_at = datetime.now(timezone.utc)
                    self.db.commit()
                    logger.info(
                        "Replacing stale RAG task %s for content_id=%s",
                        existing_task.task_id,
                        content_id,
                    )
                else:
                    logger.info(
                        "Reusing existing RAG task %s for content_id=%s instead of creating a duplicate",
                        existing_task.task_id,
                        content_id,
                    )
                    return existing_task
        if (
            getattr(content, "vector_processing_status", None) == "completed"
            and getattr(content, "vector_document_id", None)
        ):
            completed_task_row = self.db.execute(
                text(
                    """
                    SELECT id
                    FROM tasks
                    WHERE ecosystem_id = :ecosystem_id
                      AND function_name = 'rag_document_processing'
                      AND input_data->>'content_id' = :content_id
                      AND status = 'completed'
                    ORDER BY updated_at DESC
                    LIMIT 1
                    """
                ),
                {"ecosystem_id": self.ecosystem_id, "content_id": str(content_id)},
            ).first()
            if completed_task_row:
                completed_task = self.db.query(Task).filter(Task.id == int(completed_task_row.id)).first()
                if completed_task:
                    logger.info(
                        "Content %s is already vectorized; returning completed RAG task %s",
                        content_id,
                        completed_task.task_id,
                    )
                    return completed_task
            raise ValueError(f"Content {content_id} is already vectorized")
        
        # Check if content is eligible for RAG processing
        from modules.services.content_rag_eligibility import ContentRAGEligibilityService
        eligibility_service = ContentRAGEligibilityService(self.ecosystem_id, self.db)
        
        is_eligible, reason = eligibility_service.is_eligible_for_rag(
            content_id=content_id,
            filename=content.filename,
            mime_type=getattr(content, 'content_type', None)
        )
        
        if not is_eligible:
            logger.info(f"Content {content_id} ({content.filename}) is not eligible for RAG processing: {reason}")
            # Update content status to indicate it was skipped
            content.vector_processing_status = "not_eligible"
            content.vector_processing_error = f"Skipped: {reason}"
            self.db.commit()
            raise ValueError(f"Content is not eligible for RAG processing: {reason}")
        
        logger.info(f"Content {content_id} is eligible for RAG processing: {reason}")
        
        # Generate unique task ID
        task_id = f"rag_doc_{content_id}_{uuid.uuid4().hex[:8]}"
        logger.info(f"Generated task ID: {task_id}")
        
        # Create task record with descriptive name including document title
        task = Task(
            task_id=task_id,
            ecosystem_id=self.ecosystem_id,
            created_by=f"user:{created_by_user_id}" if created_by_user_id else "system",
            provider=provider.provider_name,
            action_type="rag_document_processing",
            description=f"Vectorize '{content.filename}' using {chunking_strategy} strategy",
            input_data={
                "content_id": content_id,
                "chunking_strategy": chunking_strategy,
                "chunk_size": chunk_size,
                "chunk_overlap": chunk_overlap,
                "agent_id": created_by_agent_id,
                "collection_name": None  # Collections are now auto-created
            },
            scheduled_for=datetime.now(timezone.utc),
            status="scheduled",
            priority=priority,
            task_type="rag",
            task_category="document_processing",
            function_name="rag_document_processing",  # This is required for the scheduler to find the right handler
            created_by_user_id=created_by_user_id,
            created_by_agent_id=created_by_agent_id,
            target_agent_id=created_by_agent_id
        )
        
        logger.info(f"Task object created, saving to database...")
        
        # Save to database
        self.db.add(task)
        self.db.commit()
        self.db.refresh(task)
        
        logger.info(f"Task saved to database with ID: {task.id}")
        
        # Queue task in Celery (distributed task queue)
        # This will NOT block the API - task runs in dedicated worker process
        logger.info(f"Queueing task in Celery for background processing...")
        
        from modules.tasks.rag_tasks import process_document_for_rag

        # Use apply_async with countdown for staggered execution to avoid rate limiting
        celery_task = process_document_for_rag.apply_async(
            kwargs={
                "content_id": content_id,
                "ecosystem_id": self.ecosystem_id,
                "task_id": task_id,
                "collection_name": None,  # Auto-created
                "chunking_strategy": chunking_strategy,
                "chunk_size": chunk_size,
                "chunk_overlap": chunk_overlap,
                "agent_id": created_by_agent_id,
            },
            countdown=stagger_delay,
        )
        
        # Store Celery task ID for status tracking
        task.celery_task_id = celery_task.id
        task.status = "queued"
        self.db.commit()
        
        logger.info(f"=== RAG TASK CREATION SUCCESS ===")
        logger.info(f"Task ID: {task_id}, Database ID: {task.id}, Celery Task ID: {celery_task.id}")
        logger.info(f"Task queued in Celery - API will remain responsive during processing")
        
        return task
    
    def create_collection_maintenance_task(
        self,
        collection_name: str,
        created_by_user_id: Optional[int] = None,
        created_by_agent_id: Optional[int] = None,
        priority: str = "low"
    ) -> Task:
        """Create a background task for collection maintenance."""
        
        task_id = f"rag_maint_{collection_name}_{uuid.uuid4().hex[:8]}"
        
        task = Task(
            task_id=task_id,
            ecosystem_id=self.ecosystem_id,
            created_by="rag_system",
            provider="rag_background",
            action_type="collection_maintenance",
            description=f"Maintain vector collection: {collection_name}",
            input_data={
                "collection_name": collection_name,
                "maintenance_type": "routine"
            },
            scheduled_for=datetime.now(timezone.utc),
            status="pending",
            requires_approval=False,
            confidence=0.8,
            priority=priority,
            task_type="system",
            task_category="rag",
            function_name="rag_collection_maintenance",
            function_params={
                "collection_name": collection_name
            },
            created_by_user_id=created_by_user_id,
            created_by_agent_id=created_by_agent_id,
            rag_metadata={
                "collection_name": collection_name,
                "maintenance_type": "routine"
            },
            rag_progress=0,
            rag_retry_count=0,
            rag_max_retries=2
        )
        
        self.db.add(task)
        self.db.commit()
        self.db.refresh(task)
        
        self.scheduler.add_task(task)
        
        return task
    
    def create_index_rebuild_task(
        self,
        collection_name: str,
        created_by_user_id: Optional[int] = None,
        created_by_agent_id: Optional[int] = None,
        priority: str = "high"
    ) -> Task:
        """Create a background task for index rebuild."""
        
        task_id = f"rag_rebuild_{collection_name}_{uuid.uuid4().hex[:8]}"
        
        task = Task(
            task_id=task_id,
            ecosystem_id=self.ecosystem_id,
            created_by="rag_system",
            provider="rag_background",
            action_type="index_rebuild",
            description=f"Rebuild vector index for collection: {collection_name}",
            input_data={
                "collection_name": collection_name,
                "rebuild_type": "full"
            },
            scheduled_for=datetime.now(timezone.utc),
            status="pending",
            requires_approval=False,
            confidence=0.9,
            priority=priority,
            task_type="system",
            task_category="rag",
            function_name="rag_index_rebuild",
            function_params={
                "collection_name": collection_name
            },
            created_by_user_id=created_by_user_id,
            created_by_agent_id=created_by_agent_id,
            rag_metadata={
                "collection_name": collection_name,
                "rebuild_type": "full"
            },
            rag_progress=0,
            rag_retry_count=0,
            rag_max_retries=3
        )
        
        self.db.add(task)
        self.db.commit()
        self.db.refresh(task)
        
        self.scheduler.add_task(task)
        
        return task
    
    def get_rag_tasks(
        self,
        status: Optional[str] = None,
        content_id: Optional[int] = None,
        collection_name: Optional[str] = None,
        limit: int = 100
    ) -> List[Task]:
        """Get RAG tasks with optional filtering."""
        
        query = self.db.query(Task).filter(Task.ecosystem_id == self.ecosystem_id)
        
        if status:
            query = query.filter(Task.status == status)
        
        if content_id:
            # Use raw SQL for JSONB query to avoid SQLAlchemy version compatibility issues
            from sqlalchemy import text
            sql = text("""
                SELECT * FROM tasks 
                WHERE ecosystem_id = :ecosystem_id 
                AND input_data->>'content_id' = :content_id
                ORDER BY created_at DESC
                LIMIT :limit
            """)
            
            result = self.db.execute(sql, {
                "ecosystem_id": self.ecosystem_id,
                "content_id": str(content_id),
                "limit": limit
            })
            
            # Convert raw results back to Task objects
            tasks = []
            for row in result:
                task = Task()
                for column in Task.__table__.columns:
                    if hasattr(row, column.name):
                        setattr(task, column.name, getattr(row, column.name))
                tasks.append(task)
            
            return tasks
        
        if collection_name:
            # Use raw SQL for JSONB query to avoid SQLAlchemy version compatibility issues
            from sqlalchemy import text
            sql = text("""
                SELECT * FROM tasks 
                WHERE ecosystem_id = :ecosystem_id 
                AND input_data->>'collection_name' = :collection_name
                ORDER BY created_at DESC
                LIMIT :limit
            """)
            
            result = self.db.execute(sql, {
                "ecosystem_id": self.ecosystem_id,
                "collection_name": collection_name,
                "limit": limit
            })
            
            # Convert raw results back to Task objects
            tasks = []
            for row in result:
                task = Task()
                for column in Task.__table__.columns:
                    if hasattr(row, column.name):
                        setattr(task, column.name, getattr(row, column.name))
                tasks.append(task)
            
            return tasks
        
        return query.order_by(Task.created_at.desc()).limit(limit).all()
    
    def get_task_status(self, task_id: str) -> Optional[Dict[str, Any]]:
        """Get detailed status of a RAG task."""
        
        task = self.db.query(Task).filter(
            Task.task_id == task_id,
            Task.ecosystem_id == self.ecosystem_id
        ).first()
        
        if not task:
            return None
        
        return {
            "task_id": task.task_id,
            "status": task.status,
            "progress": task.rag_progress,
            "result_summary": task.rag_result_summary,
            "error": task.error,
            "retry_count": task.rag_retry_count,
            "max_retries": task.rag_max_retries,
            "metadata": task.rag_metadata,
            "created_at": task.created_at.isoformat() if task.created_at else None,
            "last_run": task.last_run.isoformat() if task.last_run else None,
            "next_run": task.next_run.isoformat() if task.next_run else None
        }
    
    def cancel_task(self, task_id: str) -> bool:
        """Cancel a pending or running RAG task."""
        
        task = self.db.query(Task).filter(
            Task.task_id == task_id,
            Task.ecosystem_id == self.ecosystem_id
        ).first()
        
        if not task:
            return False
        
        # Only allow cancellation of pending or running tasks
        if task.status not in ["pending", "processing"]:
            return False
        
        # Cancel the task
        task.status = "cancelled"
        task.updated_at = datetime.now(timezone.utc)
        self.db.commit()
        
        # Remove from scheduler
        try:
            self.scheduler.remove_task(task_id)
        except Exception:
            pass  # Task might not be in scheduler yet
        
        return True
    
    def retry_failed_task(self, task_id: str) -> bool:
        """Retry a failed RAG task."""
        
        task = self.db.query(Task).filter(
            Task.task_id == task_id,
            Task.ecosystem_id == self.ecosystem_id
        ).first()
        
        if not task or task.status != "failed":
            return False
        
        # Reset task for retry
        task.status = "pending"
        task.rag_progress = 0
        task.rag_retry_count = 0
        task.error = None
        task.updated_at = datetime.now(timezone.utc)
        task.scheduled_for = datetime.now(timezone.utc)
        
        self.db.commit()
        
        # Reschedule task
        self.scheduler.add_task(task)
        
        return True 