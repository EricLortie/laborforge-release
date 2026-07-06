"""
File Processing Service

Provides file processing operations that integrate with the existing content flow.
Handles file extraction, vector embedding, and other processing pipelines.
"""

import asyncio
import logging
import os
import tempfile
from enum import Enum
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone
from sqlalchemy.orm import Session
from modules.models import FileRecord, FileProcessingJob, Task
from modules.scheduler import TaskStatus, TaskPriority, TaskType, TaskCategory
from modules.services.file_storage_service import FileStorageService
from modules.services.content_extraction_service import get_content_extraction_service
from modules.services.vector_embedding_service import get_vector_embedding_service
from modules.services.embedding_service import get_embedding_service
from modules.services.file_message_bus import file_message_bus, FileProcessingEvent
import uuid

logger = logging.getLogger(__name__)


class JobState(Enum):
    """Processing job lifecycle states (string-compatible)."""

    QUEUED = "queued"
    RUNNING = "running"
    RETRYING = "retrying"
    FAILED = "failed"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class FileProcessingService:
    """File processing service for content extraction and vector embedding"""
    
    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.storage_service = FileStorageService(db, ecosystem_id)
        self.content_extraction_service = get_content_extraction_service(ecosystem_id)
        self.vector_embedding_service = get_vector_embedding_service(ecosystem_id)
        self.max_retries = 3
    
    async def process_file(self, file_id: int, pipeline_name: str = "extract") -> bool:
        """Process a file through the specified pipeline"""
        try:
            # Get file record
            file_record = self.db.query(FileRecord).filter(
                FileRecord.id == file_id,
                FileRecord.ecosystem_id == self.ecosystem_id
            ).first()
            
            if not file_record:
                logger.error(f"File {file_id} not found")
                return False
            
            # Create processing job
            job = FileProcessingJob(
                file_id=file_id,
                pipeline_name=pipeline_name,
                status="queued",
                progress=0,
                idempotency_key=f"file_processing_{file_id}_{pipeline_name}_{uuid.uuid4().hex[:8]}"
            )
            
            self.db.add(job)
            self.db.commit()
            self.db.refresh(job)
            
            # Create AP Scheduler task for file processing
            task_id = await self._create_processing_task(file_id, pipeline_name, job.id)
            
            # Update job with task reference
            job.job_metadata = job.job_metadata or {}
            job.job_metadata['task_id'] = task_id
            self.db.commit()
            
            logger.info(f"Created file processing task {task_id} for file {file_id}, pipeline {pipeline_name}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to create processing job: {e}")
            return False
    
    async def _create_processing_task(self, file_id: int, pipeline_name: str, job_id: int) -> str:
        """Create an AP Scheduler task for file processing"""
        # Generate unique task ID
        task_id = f"file_processing_{file_id}_{pipeline_name}_{uuid.uuid4().hex[:8]}"
        
        # Create task in database
        task = Task(
            task_id=task_id,
            description=f"Process file {file_id} through {pipeline_name} pipeline",
            created_by="system",
            provider="file_processing",
            action_type="file_processing",
            scheduled_for=datetime.now(timezone.utc),
            status=TaskStatus.PENDING.value,
            requires_approval=False,
            confidence=1.0,
            priority=TaskPriority.NORMAL.value,
            task_type=TaskType.SYSTEM.value,
            task_category=TaskCategory.WORKFLOW.value,
            function_name=f"process_file_{pipeline_name}",
            function_params={
                "file_id": file_id,
                "pipeline_name": pipeline_name,
                "job_id": job_id,
                "ecosystem_id": self.ecosystem_id
            },
            ecosystem_id=self.ecosystem_id,
            input_data={
                "file_id": file_id,
                "pipeline_name": pipeline_name,
                "job_id": job_id
            }
        )
        
        self.db.add(task)
        self.db.commit()
        
        return task_id
    
    async def _process_job(self, job_id: int, pipeline_name: str):
        """Process a job - called by AP Scheduler task execution"""
        try:
            # Check if job should be retried
            job = self.db.query(FileProcessingJob).filter(
                FileProcessingJob.id == job_id
            ).first()
            
            if not job:
                logger.error(f"Job {job_id} not found")
                return
            
            # Check retry limit
            if job.retry_count and job.retry_count >= self.max_retries:
                await self._mark_job_failed(job_id, f"Max retries ({self.max_retries}) exceeded")
                return
            
            # Check if job is already running or completed
            if job.status in ["running", "completed"]:
                logger.warning(f"Job {job_id} is already in state {job.status}")
                return
            
            # Update status to running
            job.status = "running"
            job.started_at = datetime.now(timezone.utc)
            job.progress = 0
            self.db.commit()
            
            # Publish processing started event
            file_message_bus.publish_job_status_update(
                job_id, "running", 0, {"pipeline": pipeline_name}
            )
            
            try:
                if pipeline_name == "extract":
                    await self._extract_content(job_id)
                elif pipeline_name == "vector_embed":
                    await self._vector_embed(job_id)
                else:
                    raise ValueError(f"Unknown pipeline: {pipeline_name}")
                    
            except Exception as e:
                logger.error(f"Pipeline {pipeline_name} failed for job {job_id}: {e}")
                await self._mark_job_failed(job_id, str(e))
                
        except Exception as e:
            logger.error(f"Job processing failed: {e}")
            await self._mark_job_failed(job_id, str(e))

    async def _monitor_job_timeout(self, job_id: int, timeout_seconds: int = 300) -> None:
        """
        Best-effort timeout monitor for a running job.

        Notes:
        - This is primarily used by unit tests; production scheduling is handled by APScheduler/Celery.
        - Uses db.query(...).filter(...).update(...) for compatibility with mocked DB sessions.
        """
        await asyncio.sleep(timeout_seconds)
        job = self.get_job_status(job_id)
        if not job:
            return
        if getattr(job, "status", None) == JobState.RUNNING.value:
            # Mark timed out as failed
            try:
                self.db.query(FileProcessingJob).filter(FileProcessingJob.id == job_id).update(
                    {
                        "status": JobState.FAILED.value,
                        "error_message": f"Job timeout after {timeout_seconds}s",
                        "completed_at": datetime.now(timezone.utc),
                    }
                )
                self.db.commit()
            except Exception as e:
                logger.error("Failed to mark job %s timed out: %s", job_id, e)

    async def _handle_job_failure(self, job_id: int, error_message: str, pipeline_name: str) -> None:
        """
        Handle a pipeline failure with basic retry logic.
        """
        job = self.get_job_status(job_id)
        if not job:
            return
        retry_count = int(getattr(job, "retry_count", 0) or 0)
        if retry_count + 1 <= self.max_retries:
            # Move to retrying and schedule retry
            try:
                job.retry_count = retry_count + 1
                job.status = JobState.RETRYING.value
                job.error_message = error_message
                self.db.commit()
            except Exception as e:
                logger.error("Failed to update retry state for job %s: %s", job_id, e)
                return
            # Exponential backoff (60s, 120s, 240s...) with a sane cap
            delay = min(60 * (2 ** max(0, retry_count)), 900)
            await self._schedule_job_retry(job_id, delay)
        else:
            await self._mark_job_failed(job_id, error_message)

    async def _schedule_job_retry(self, job_id: int, delay_seconds: int) -> None:
        """
        Schedule a retry after a delay by resetting status to queued.

        Unit tests patch asyncio.sleep() and validate db.commit is called.
        """
        await asyncio.sleep(delay_seconds)
        job = self.get_job_status(job_id)
        if not job:
            return
        try:
            job.status = JobState.QUEUED.value
            job.started_at = None
            job.completed_at = None
            job.progress = 0
            self.db.commit()
            file_message_bus.publish_job_status_update(job_id, JobState.QUEUED.value, 0, {"retry": True})
        except Exception as e:
            logger.error("Failed to schedule retry for job %s: %s", job_id, e)
    
    async def _extract_content(self, job_id: int):
        """Extract text content from a file and persist it on the file record.

        ``content_extraction_service.extract_content`` reads from a filesystem
        path (extractors call ``os.path.getsize`` / open the path directly), so
        the downloaded bytes are spilled to a temp file — the same pattern used
        by :meth:`_vector_embed`. The extracted text is written to
        ``file_record.processing_metadata`` and ``processing_status`` is set to
        ``extracted`` so the result isn't silently discarded.
        """
        tmp_path = None
        try:
            job = self.db.query(FileProcessingJob).filter(
                FileProcessingJob.id == job_id
            ).first()

            if not job:
                return

            # Update progress
            job.progress = 25
            self.db.commit()

            # Get file record
            file_record = self.db.query(FileRecord).filter(
                FileRecord.id == job.file_id
            ).first()

            if not file_record:
                await self._mark_job_failed(job_id, "File record not found")
                return

            # Download file for processing
            file_data = await self.storage_service.download_file(file_record.id)
            if not file_data:
                await self._mark_job_failed(job_id, "Failed to download file")
                return

            # Update progress
            job.progress = 50
            self.db.commit()

            # extract_content reads from a path, so spill the downloaded bytes
            # to a temp file. Preserve the original extension — some extractors
            # inspect the suffix.
            suffix = os.path.splitext(file_record.original_filename or "")[1]
            raw = file_data.read() if hasattr(file_data, "read") else file_data
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                tmp.write(raw)
                tmp_path = tmp.name

            # Extract content
            extraction_result = await self.content_extraction_service.extract_content(
                tmp_path, file_record.content_type, {"ecosystem_id": self.ecosystem_id}
            )

            if not extraction_result.get('success'):
                await self._mark_job_failed(job_id, f"Content extraction failed: {extraction_result.get('error')}")
                return

            # Update progress
            job.progress = 75
            self.db.commit()

            # Persist the extracted text so the job result isn't discarded.
            text_content = extraction_result.get('text_content') or ""
            extraction_metadata = extraction_result.get('metadata', {})
            file_record.processing_status = "extracted"
            file_record.processing_error = None
            file_record.processing_metadata = {
                **(file_record.processing_metadata or {}),
                "extracted_text": text_content,
                "extracted_text_length": len(text_content),
                "extraction_metadata": extraction_metadata,
                "extracted_at": datetime.now(timezone.utc).isoformat(),
            }

            # Mark job as completed
            job.status = "completed"
            job.progress = 100
            job.completed_at = datetime.now(timezone.utc)
            self.db.commit()

            # Publish completion event
            file_message_bus.publish_processing_completion(
                job_id, True, {
                    "pipeline": "extract",
                    "extracted_text_length": len(text_content),
                    "metadata": extraction_metadata
                }
            )

            logger.info(f"Content extraction completed for file {file_record.id}")

        except Exception as e:
            logger.error(f"Content extraction failed: {e}")
            await self._mark_job_failed(job_id, str(e))
        finally:
            if tmp_path:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    async def _vector_embed(self, job_id: int):
        """Generate vector embeddings for file content.

        Routes through the platform's single embedding entry point
        (:class:`EmbeddingService`) rather than the mock
        ``VectorEmbeddingService.generate_embeddings`` path. The file bytes
        are downloaded, its text extracted and chunked, and each chunk is
        embedded through the real provider pipeline. A degraded pipeline
        (no embedding model configured / administratively disabled) fails
        the job with the structured reason instead of silently reporting
        success — the "stop eating silent errors" contract.
        """
        tmp_path = None
        try:
            job = self.db.query(FileProcessingJob).filter(
                FileProcessingJob.id == job_id
            ).first()

            if not job:
                return

            # Update progress
            job.progress = 25
            self.db.commit()

            # Get file record
            file_record = self.db.query(FileRecord).filter(
                FileRecord.id == job.file_id
            ).first()

            if not file_record:
                await self._mark_job_failed(job_id, "File record not found")
                return

            # Download the file bytes so its text can be extracted.
            file_data = await self.storage_service.download_file(file_record.id)
            if not file_data:
                await self._mark_job_failed(job_id, "Failed to download file")
                return

            # content_extraction_service.extract_content reads from a path,
            # so spill the downloaded bytes to a temp file. Preserve the
            # original extension — some extractors inspect the suffix.
            suffix = os.path.splitext(file_record.original_filename or "")[1]
            raw = file_data.read() if hasattr(file_data, "read") else file_data
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                tmp.write(raw)
                tmp_path = tmp.name

            extraction_result = await self.content_extraction_service.extract_content(
                tmp_path, file_record.content_type, {"ecosystem_id": self.ecosystem_id}
            )

            if not extraction_result.get('success'):
                await self._mark_job_failed(
                    job_id, f"Content extraction failed: {extraction_result.get('error')}"
                )
                return

            text_content = (extraction_result.get('text_content') or "").strip()
            if not text_content:
                await self._mark_job_failed(job_id, "No text content extracted from file")
                return

            # Update progress
            job.progress = 50
            self.db.commit()

            # Chunk the extracted text (TextChunker is real, not mocked),
            # then embed every chunk through the single embedding entry point.
            chunks = self.vector_embedding_service.text_chunker.chunk_text(
                text_content, strategy="smart"
            ) or [{"text": text_content}]

            embedding_service = get_embedding_service(self.db)
            vectors: List[List[float]] = []
            embedding_dim: Optional[int] = None
            for chunk in chunks:
                chunk_text = (chunk.get("text") or "").strip()
                if not chunk_text:
                    continue
                result = embedding_service.embed(
                    chunk_text,
                    ecosystem_id=self.ecosystem_id,
                    agent_id=file_record.agent_id,
                    operation="file_vector_embed",
                    request_metadata={"file_id": file_record.id, "job_id": job_id},
                )
                if result.degraded:
                    # Fail closed on a degraded pipeline — never report
                    # success for a job that produced no real embeddings.
                    await self._mark_job_failed(
                        job_id,
                        f"Vector embedding failed: pipeline degraded "
                        f"(reason={result.reason}): {result.error_detail}",
                    )
                    return
                vectors.append(result.vector)
                embedding_dim = result.dim

            if not vectors:
                await self._mark_job_failed(job_id, "No embeddings generated from file content")
                return

            # Update progress
            job.progress = 75
            self.db.commit()

            # Mark job as completed
            job.status = "completed"
            job.progress = 100
            job.completed_at = datetime.now(timezone.utc)
            self.db.commit()

            # Publish completion event
            file_message_bus.publish_processing_completion(
                job_id, True, {
                    "pipeline": "vector_embed",
                    "chunk_count": len(vectors),
                    "embedding_dimensions": embedding_dim,
                }
            )

            logger.info(f"Vector processing completed for file {file_record.id}")

        except Exception as e:
            logger.error(f"Vector embedding failed: {e}")
            await self._mark_job_failed(job_id, str(e))
        finally:
            if tmp_path:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    async def _mark_job_failed(self, job_id: int, error_message: str):
        """Mark a job as failed"""
        try:
            job = self.db.query(FileProcessingJob).filter(
                FileProcessingJob.id == job_id
            ).first()
            
            if job:
                job.status = "failed"
                job.error_message = error_message
                job.completed_at = datetime.now(timezone.utc)
                self.db.commit()
                
                # Publish failure event
                file_message_bus.publish_processing_completion(
                    job_id, False, {"error": error_message}
                )
                
        except Exception as e:
            logger.error(f"Failed to mark job {job_id} as failed: {e}")
    
    def get_job_status(self, job_id: int) -> Optional[FileProcessingJob]:
        """Get the status of a processing job"""
        return self.db.query(FileProcessingJob).filter(
            FileProcessingJob.id == job_id
        ).first()
    
    def list_jobs(self, file_id: Optional[int] = None, status: Optional[str] = None, limit: int = 100) -> List[FileProcessingJob]:
        """List processing jobs with optional filtering"""
        query = self.db.query(FileProcessingJob).join(FileRecord).filter(
            FileRecord.ecosystem_id == self.ecosystem_id
        )
        
        if file_id:
            query = query.filter(FileProcessingJob.file_id == file_id)
        
        if status:
            query = query.filter(FileProcessingJob.status == status)
        
        return query.order_by(FileProcessingJob.created_at.desc()).limit(limit).all()
    
    def get_task_by_job(self, job_id: int) -> Optional[Task]:
        """Get the AP Scheduler task associated with a processing job"""
        job = self.get_job_status(job_id)
        if job and job.job_metadata and 'task_id' in job.job_metadata:
            return self.db.query(Task).filter(Task.task_id == job.job_metadata['task_id']).first()
        return None
    
    def get_job_events(self, job_id: int) -> List[Dict[str, Any]]:
        """Get all events for a specific job from the message bus"""
        return file_message_bus.get_job_status_history(job_id)
    
    def get_recent_events(self, limit: int = 100) -> List[Dict[str, Any]]:
        """Get recent file processing events for this ecosystem"""
        return file_message_bus.get_recent_events(self.ecosystem_id, limit)
    
    def cancel_job(self, job_id: int) -> bool:
        """Cancel a running or queued job"""
        try:
            job = self.get_job_status(job_id)
            if not job:
                return False
            
            if job.status in ["running", "queued", "retrying"]:
                # Update job status
                job.status = "cancelled"
                job.completed_at = datetime.now(timezone.utc)
                job.error_message = "Job cancelled by user"
                self.db.commit()
                
                # Publish cancellation event
                file_message_bus.publish_processing_completion(
                    job_id, False, {"error": "Job cancelled by user"}
                )
                
                logger.info(f"Job {job_id} cancelled successfully")
                return True
            else:
                logger.warning(f"Cannot cancel job {job_id} in state {job.status}")
                return False
                
        except Exception as e:
            logger.error(f"Error cancelling job {job_id}: {e}")
            return False
    
    def retry_failed_job(self, job_id: int) -> bool:
        """Manually retry a failed job"""
        try:
            job = self.get_job_status(job_id)
            if not job:
                return False
            
            if job.status == "failed":
                # Reset retry count and status
                job.retry_count = 0
                job.status = "queued"
                job.error_message = None
                job.progress = 0
                job.started_at = None
                job.completed_at = None
                self.db.commit()
                
                # Publish retry event
                file_message_bus.publish_job_status_update(
                    job_id, "queued", 0, {"manual_retry": True}
                )
                
                logger.info(f"Job {job_id} manually retried")
                return True
            else:
                logger.warning(f"Cannot retry job {job_id} in state {job.status}")
                return False
                
        except Exception as e:
            logger.error(f"Error retrying job {job_id}: {e}")
            return False 