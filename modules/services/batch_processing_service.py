"""
Batch Processing Service

Orchestrates comprehensive file processing workflows including content extraction,
vector embedding, file transformation, and batch operations with job management.
"""

import asyncio
import logging
import json
import uuid
from typing import Dict, Any, List, Optional, Tuple, Union
from datetime import datetime, timezone, timedelta
from pathlib import Path
import tempfile
import os

from modules.services.file_performance_monitor import file_performance_monitor, OperationType
from modules.services.file_cache_service import get_file_cache_service
from modules.services.file_message_bus import file_message_bus, FileProcessingEvent
from modules.services.content_extraction_service import get_content_extraction_service
from modules.services.vector_embedding_service import get_vector_embedding_service
from modules.services.file_transformation_service import get_file_transformation_service
from modules.services.file_storage_service import FileStorageService

logger = logging.getLogger(__name__)

class ProcessingWorkflow:
    """Defines a processing workflow with multiple stages"""
    
    def __init__(self, name: str, stages: List[Dict[str, Any]]):
        self.name = name
        self.stages = stages
        self.total_stages = len(stages)
    
    def get_stage(self, stage_index: int) -> Optional[Dict[str, Any]]:
        """Get stage configuration by index"""
        if 0 <= stage_index < len(self.stages):
            return self.stages[stage_index]
        return None
    
    def get_next_stage(self, current_stage: int) -> Optional[Dict[str, Any]]:
        """Get next stage configuration"""
        return self.get_stage(current_stage + 1)
    
    def is_final_stage(self, stage_index: int) -> bool:
        """Check if stage is the final stage"""
        return stage_index >= self.total_stages - 1

class BatchProcessingJob:
    """Represents a batch processing job"""
    
    def __init__(self, job_id: str, workflow: ProcessingWorkflow, files: List[Dict[str, Any]], 
                 ecosystem_id: int, user_id: int):
        self.job_id = job_id
        self.workflow = workflow
        self.files = files
        self.ecosystem_id = ecosystem_id
        self.user_id = user_id
        
        # Job state
        self.status = "queued"  # queued, running, completed, failed, cancelled
        self.current_stage = 0
        self.stage_results = {}
        self.overall_progress = 0
        self.error_message = None
        self.start_time = None
        self.end_time = None
        
        # Job metadata
        self.created_at = datetime.now(timezone.utc)
        self.updated_at = datetime.now(timezone.utc)
        self.metadata = {}
    
    def update_status(self, status: str, progress: int = None, error: str = None):
        """Update job status and progress"""
        self.status = status
        if progress is not None:
            self.overall_progress = progress
        if error:
            self.error_message = error
        
        self.updated_at = datetime.now(timezone.utc)
        
        if status == "running" and not self.start_time:
            self.start_time = datetime.now(timezone.utc)
        elif status in ["completed", "failed", "cancelled"] and not self.end_time:
            self.end_time = datetime.now(timezone.utc)
    
    def add_stage_result(self, stage_index: int, result: Dict[str, Any]):
        """Add result for a processing stage"""
        self.stage_results[stage_index] = result
    
    def get_job_summary(self) -> Dict[str, Any]:
        """Get job summary for reporting"""
        return {
            "job_id": self.job_id,
            "workflow_name": self.workflow.name,
            "status": self.status,
            "current_stage": self.current_stage,
            "total_stages": self.workflow.total_stages,
            "overall_progress": self.overall_progress,
            "files_count": len(self.files),
            "error_message": self.error_message,
            "start_time": self.start_time.isoformat() if self.start_time else None,
            "end_time": self.end_time.isoformat() if self.end_time else None,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "ecosystem_id": self.ecosystem_id,
            "user_id": self.user_id
        }

class BatchProcessingService:
    """Main service for orchestrating batch file processing workflows"""
    
    def __init__(self, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id
        self.cache_service = get_file_cache_service(ecosystem_id)
        self.content_extraction_service = get_content_extraction_service(ecosystem_id)
        self.vector_embedding_service = get_vector_embedding_service(ecosystem_id)
        self.file_transformation_service = get_file_transformation_service(ecosystem_id)
        
        # Predefined workflows
        self.workflows = self._initialize_workflows()
        
        # Active jobs
        self.active_jobs: Dict[str, BatchProcessingJob] = {}
        
        # Job queue
        self.job_queue: List[BatchProcessingJob] = []
        
        # Processing configuration
        self.max_concurrent_jobs = 3
        self.job_timeout = timedelta(hours=2)
        self.retry_attempts = 3
    
    def _initialize_workflows(self) -> Dict[str, ProcessingWorkflow]:
        """Initialize predefined processing workflows"""
        workflows = {}
        
        # Content extraction workflow
        workflows["content_extraction"] = ProcessingWorkflow("content_extraction", [
            {
                "name": "extract_content",
                "service": "content_extraction",
                "description": "Extract text content from files",
                "timeout": 300,  # 5 minutes
                "retry_on_failure": True
            }
        ])
        
        # Vector embedding workflow
        workflows["vector_embedding"] = ProcessingWorkflow("vector_embedding", [
            {
                "name": "extract_content",
                "service": "content_extraction",
                "description": "Extract text content from files",
                "timeout": 300,
                "retry_on_failure": True
            },
            {
                "name": "generate_embeddings",
                "service": "vector_embedding",
                "description": "Generate vector embeddings from extracted content",
                "timeout": 600,  # 10 minutes
                "retry_on_failure": True
            },
            {
                "name": "store_embeddings",
                "service": "vector_embedding",
                "description": "Store embeddings in vector database",
                "timeout": 300,
                "retry_on_failure": True
            }
        ])
        
        # File transformation workflow
        workflows["file_transformation"] = ProcessingWorkflow("file_transformation", [
            {
                "name": "transform_file",
                "service": "file_transformation",
                "description": "Transform file format and properties",
                "timeout": 600,
                "retry_on_failure": True
            }
        ])
        
        # Comprehensive workflow
        workflows["comprehensive"] = ProcessingWorkflow("comprehensive", [
            {
                "name": "extract_content",
                "service": "content_extraction",
                "description": "Extract text content from files",
                "timeout": 300,
                "retry_on_failure": True
            },
            {
                "name": "generate_embeddings",
                "service": "vector_embedding",
                "description": "Generate vector embeddings from extracted content",
                "timeout": 600,
                "retry_on_failure": True
            },
            {
                "name": "store_embeddings",
                "service": "vector_embedding",
                "description": "Store embeddings in vector database",
                "timeout": 300,
                "retry_on_failure": True
            },
            {
                "name": "transform_file",
                "service": "file_transformation",
                "description": "Transform file format and properties",
                "timeout": 600,
                "retry_on_failure": True
            }
        ])
        
        return workflows
    
    async def create_batch_job(self, workflow_name: str, files: List[Dict[str, Any]], 
                              user_id: int, options: Optional[Dict[str, Any]] = None) -> str:
        """Create a new batch processing job"""
        
        if workflow_name not in self.workflows:
            raise ValueError(f"Unknown workflow: {workflow_name}")
        
        workflow = self.workflows[workflow_name]
        job_id = str(uuid.uuid4())
        
        # Create job
        job = BatchProcessingJob(job_id, workflow, files, self.ecosystem_id, user_id)
        if options:
            job.metadata.update(options)
        
        # Add to queue
        self.job_queue.append(job)
        
        # Publish job created event
        file_message_bus.publish_event(
            FileProcessingEvent.BATCH_JOB_CREATED,
            {
                "job_id": job_id,
                "workflow_name": workflow_name,
                "files_count": len(files),
                "user_id": user_id,
                "ecosystem_id": self.ecosystem_id
            },
            self.ecosystem_id
        )
        
        logger.info(f"Created batch job {job_id} for workflow {workflow_name} with {len(files)} files")
        
        # Start processing if possible
        await self._process_job_queue()
        
        return job_id
    
    async def _process_job_queue(self):
        """Process jobs in the queue"""
        # Check if we can start new jobs
        available_slots = self.max_concurrent_jobs - len(self.active_jobs)
        
        while available_slots > 0 and self.job_queue:
            job = self.job_queue.pop(0)
            self.active_jobs[job.job_id] = job
            
            # Start job processing
            asyncio.create_task(self._execute_job(job))
            
            available_slots -= 1
    
    async def _execute_job(self, job: BatchProcessingJob):
        """Execute a batch processing job"""
        try:
            job.update_status("running", progress=0)
            
            # Publish job started event
            file_message_bus.publish_event(
                FileProcessingEvent.BATCH_JOB_STARTED,
                {
                    "job_id": job.job_id,
                    "workflow_name": job.workflow.name,
                    "files_count": len(job.files)
                },
                self.ecosystem_id
            )
            
            # Process each stage
            for stage_index in range(job.workflow.total_stages):
                stage = job.workflow.get_stage(stage_index)
                if not stage:
                    continue
                
                job.current_stage = stage_index
                
                # Execute stage
                stage_result = await self._execute_stage(job, stage, stage_index)
                job.add_stage_result(stage_index, stage_result)
                
                # Update progress
                stage_progress = ((stage_index + 1) / job.workflow.total_stages) * 100
                job.update_status("running", progress=int(stage_progress))
                
                # Publish stage completion event
                file_message_bus.publish_event(
                    FileProcessingEvent.BATCH_JOB_STAGE_COMPLETED,
                    {
                        "job_id": job.job_id,
                        "stage_name": stage["name"],
                        "stage_index": stage_index,
                        "stage_result": stage_result,
                        "overall_progress": int(stage_progress)
                    },
                    self.ecosystem_id
                )
                
                # Check if stage failed
                if not stage_result.get("success", False):
                    job.update_status("failed", error=stage_result.get("error", "Stage failed"))
                    
                    # Publish job failed event
                    file_message_bus.publish_event(
                        FileProcessingEvent.BATCH_JOB_FAILED,
                        {
                            "job_id": job.job_id,
                            "stage_name": stage["name"],
                            "stage_index": stage_index,
                            "error": stage_result.get("error")
                        },
                        self.ecosystem_id
                    )
                    
                    return
            
            # Job completed successfully
            job.update_status("completed", progress=100)
            
            # Publish job completed event
            file_message_bus.publish_event(
                FileProcessingEvent.BATCH_JOB_COMPLETED,
                {
                    "job_id": job.job_id,
                    "workflow_name": job.workflow.name,
                    "total_stages": job.workflow.total_stages,
                    "files_count": len(job.files)
                },
                self.ecosystem_id
            )
            
            logger.info(f"Batch job {job.job_id} completed successfully")
            
        except Exception as e:
            job.update_status("failed", error=str(e))
            logger.error(f"Batch job {job.job_id} failed: {e}")
            
            # Publish job failed event
            file_message_bus.publish_event(
                FileProcessingEvent.BATCH_JOB_FAILED,
                {
                    "job_id": job.job_id,
                    "error": str(e)
                },
                self.ecosystem_id
            )
        
        finally:
            # Remove from active jobs
            if job.job_id in self.active_jobs:
                del self.active_jobs[job.job_id]
            
            # Process next job in queue
            await self._process_job_queue()
    
    async def _execute_stage(self, job: BatchProcessingJob, stage: Dict[str, Any], 
                            stage_index: int) -> Dict[str, Any]:
        """Execute a single processing stage"""
        
        stage_name = stage["name"]
        service_name = stage["service"]
        timeout = stage.get("timeout", 300)
        
        stage_result = {
            "stage_name": stage_name,
            "service": service_name,
            "stage_index": stage_index,
            "success": False,
            "error": None,
            "results": [],
            "processing_time": 0,
            "files_processed": 0,
            "files_failed": 0
        }
        
        start_time = datetime.now(timezone.utc)
        
        try:
            # Execute stage based on service
            if service_name == "content_extraction":
                stage_result = await self._execute_content_extraction_stage(job, stage, stage_index)
            elif service_name == "vector_embedding":
                stage_result = await self._execute_vector_embedding_stage(job, stage, stage_index)
            elif service_name == "file_transformation":
                stage_result = await self._execute_file_transformation_stage(job, stage, stage_index)
            else:
                raise ValueError(f"Unknown service: {service_name}")
            
            # Add timing information
            stage_result["processing_time"] = (datetime.now(timezone.utc) - start_time).total_seconds()
            
        except Exception as e:
            stage_result["error"] = str(e)
            stage_result["success"] = False
            logger.error(f"Stage {stage_name} failed: {e}")
        
        return stage_result
    
    async def _execute_content_extraction_stage(self, job: BatchProcessingJob, stage: Dict[str, Any], 
                                              stage_index: int) -> Dict[str, Any]:
        """Execute content extraction stage"""
        
        stage_result = {
            "stage_name": "extract_content",
            "service": "content_extraction",
            "stage_index": stage_index,
            "success": False,
            "error": None,
            "results": [],
            "files_processed": 0,
            "files_failed": 0
        }
        
        try:
            # Process each file
            for file_info in job.files:
                try:
                    file_path = file_info["file_path"]
                    mime_type = file_info["mime_type"]
                    metadata = file_info.get("metadata", {})
                    
                    # Extract content
                    extraction_result = await self.content_extraction_service.extract_content(
                        file_path, mime_type, metadata
                    )
                    
                    if extraction_result["success"]:
                        stage_result["results"].append(extraction_result)
                        stage_result["files_processed"] += 1
                    else:
                        stage_result["files_failed"] += 1
                        logger.warning(f"Content extraction failed for {file_path}: {extraction_result.get('error')}")
                
                except Exception as e:
                    stage_result["files_failed"] += 1
                    logger.error(f"Failed to process file {file_info.get('file_path', 'unknown')}: {e}")
            
            stage_result["success"] = stage_result["files_processed"] > 0
            
        except Exception as e:
            stage_result["error"] = str(e)
            stage_result["success"] = False
        
        return stage_result
    
    async def _execute_vector_embedding_stage(self, job: BatchProcessingJob, stage: Dict[str, Any], 
                                            stage_index: int) -> Dict[str, Any]:
        """Execute vector embedding stage"""
        
        stage_result = {
            "stage_name": stage["name"],
            "service": "vector_embedding",
            "stage_index": stage_index,
            "success": False,
            "error": None,
            "results": [],
            "files_processed": 0,
            "files_failed": 0
        }
        
        try:
            # Get previous stage results (content extraction)
            if stage_index > 0:
                previous_stage_result = job.stage_results.get(stage_index - 1, {})
                extraction_results = previous_stage_result.get("results", [])
            else:
                # If no previous stage, we need to extract content first
                extraction_results = []
                for file_info in job.files:
                    try:
                        file_path = file_info["file_path"]
                        mime_type = file_info["mime_type"]
                        metadata = file_info.get("metadata", {})
                        
                        extraction_result = await self.content_extraction_service.extract_content(
                            file_path, mime_type, metadata
                        )
                        
                        if extraction_result["success"]:
                            extraction_results.append(extraction_result)
                    
                    except Exception as e:
                        logger.error(f"Failed to extract content for {file_info.get('file_path', 'unknown')}: {e}")
            
            # Process each extraction result
            for extraction_result in extraction_results:
                try:
                    file_path = extraction_result.get("file_path", "")
                    mime_type = extraction_result.get("mime_type", "")
                    metadata = extraction_result.get("metadata", {})
                    
                    if stage["name"] == "generate_embeddings":
                        # Generate embeddings
                        embedding_result = await self.vector_embedding_service.process_file_for_embeddings(
                            file_path, mime_type, "semantic", metadata
                        )
                        
                        if embedding_result["success"]:
                            stage_result["results"].append(embedding_result)
                            stage_result["files_processed"] += 1
                        else:
                            stage_result["files_failed"] += 1
                    
                    elif stage["name"] == "store_embeddings":
                        # Store embeddings in vector database
                        # This would use the embedding results from the previous stage
                        if stage_index > 0:
                            previous_embedding_results = job.stage_results.get(stage_index - 1, {}).get("results", [])
                            
                            for embedding_result in previous_embedding_results:
                                if embedding_result["success"]:
                                    storage_success = await self.vector_embedding_service.store_embeddings_in_vector_db(
                                        embedding_result, "chroma"
                                    )
                                    
                                    if storage_success:
                                        stage_result["files_processed"] += 1
                                    else:
                                        stage_result["files_failed"] += 1
                
                except Exception as e:
                    stage_result["files_failed"] += 1
                    logger.error(f"Failed to process vector embedding for file: {e}")
            
            stage_result["success"] = stage_result["files_processed"] > 0
            
        except Exception as e:
            stage_result["error"] = str(e)
            stage_result["success"] = False
        
        return stage_result
    
    async def _execute_file_transformation_stage(self, job: BatchProcessingJob, stage: Dict[str, Any], 
                                               stage_index: int) -> Dict[str, Any]:
        """Execute file transformation stage"""
        
        stage_result = {
            "stage_name": "transform_file",
            "service": "file_transformation",
            "stage_index": stage_index,
            "success": False,
            "error": None,
            "results": [],
            "files_processed": 0,
            "files_failed": 0
        }
        
        try:
            # Process each file
            for file_info in job.files:
                try:
                    input_path = file_info["file_path"]
                    input_mime_type = file_info["mime_type"]
                    output_mime_type = file_info.get("output_mime_type", input_mime_type)
                    transformation_options = file_info.get("transformation_options", {})
                    
                    # Create output path
                    input_path_obj = Path(input_path)
                    output_filename = f"{input_path_obj.stem}_transformed{input_path_obj.suffix}"
                    output_path = str(input_path_obj.parent / output_filename)
                    
                    # Transform file
                    transformation_result = await self.file_transformation_service.transform_file(
                        input_path, output_path, input_mime_type, output_mime_type, transformation_options
                    )
                    
                    if transformation_result["success"]:
                        stage_result["results"].append(transformation_result)
                        stage_result["files_processed"] += 1
                    else:
                        stage_result["files_failed"] += 1
                
                except Exception as e:
                    stage_result["files_failed"] += 1
                    logger.error(f"Failed to transform file {file_info.get('file_path', 'unknown')}: {e}")
            
            stage_result["success"] = stage_result["files_processed"] > 0
            
        except Exception as e:
            stage_result["error"] = str(e)
            stage_result["success"] = False
        
        return stage_result
    
    async def get_job_status(self, job_id: str) -> Optional[Dict[str, Any]]:
        """Get status of a specific job"""
        # Check active jobs
        if job_id in self.active_jobs:
            return self.active_jobs[job_id].get_job_summary()
        
        # Check if job exists but is not active (completed/failed)
        # This would typically query a database
        return None
    
    async def cancel_job(self, job_id: str) -> bool:
        """Cancel a running job"""
        if job_id in self.active_jobs:
            job = self.active_jobs[job_id]
            job.update_status("cancelled")
            
            # Publish job cancelled event
            file_message_bus.publish_event(
                FileProcessingEvent.BATCH_JOB_CANCELLED,
                {
                    "job_id": job_id,
                    "workflow_name": job.workflow.name
                },
                self.ecosystem_id
            )
            
            # Remove from active jobs
            del self.active_jobs[job_id]
            
            # Process next job in queue
            await self._process_job_queue()
            
            logger.info(f"Cancelled batch job {job_id}")
            return True
        
        return False
    
    async def get_available_workflows(self) -> List[Dict[str, Any]]:
        """Get list of available processing workflows"""
        workflows = []
        
        for name, workflow in self.workflows.items():
            workflow_info = {
                "name": name,
                "display_name": workflow.name.replace("_", " ").title(),
                "description": f"Process files through {workflow.total_stages} stages",
                "total_stages": workflow.total_stages,
                "stages": workflow.stages
            }
            workflows.append(workflow_info)
        
        return workflows
    
    async def get_job_queue_status(self) -> Dict[str, Any]:
        """Get status of job queue and active jobs"""
        return {
            "ecosystem_id": self.ecosystem_id,
            "queue_length": len(self.job_queue),
            "active_jobs": len(self.active_jobs),
            "max_concurrent_jobs": self.max_concurrent_jobs,
            "available_slots": self.max_concurrent_jobs - len(self.active_jobs),
            "queued_jobs": [
                {
                    "job_id": job.job_id,
                    "workflow_name": job.workflow.name,
                    "files_count": len(job.files),
                    "created_at": job.created_at.isoformat()
                }
                for job in self.job_queue
            ],
            "active_job_details": [
                job.get_job_summary() for job in self.active_jobs.values()
            ]
        }
    
    async def cleanup_completed_jobs(self, max_age_hours: int = 24) -> int:
        """Clean up completed jobs older than specified age"""
        # This would typically clean up from a database
        # For now, we'll just log the operation
        logger.info(f"Cleanup completed jobs older than {max_age_hours} hours")
        return 0

# Global batch processing service instances (one per ecosystem)
_ecosystem_batch_services: Dict[int, BatchProcessingService] = {}

def get_batch_processing_service(ecosystem_id: int) -> BatchProcessingService:
    """Get or create batch processing service for ecosystem"""
    if ecosystem_id not in _ecosystem_batch_services:
        _ecosystem_batch_services[ecosystem_id] = BatchProcessingService(ecosystem_id)
    
    return _ecosystem_batch_services[ecosystem_id] 