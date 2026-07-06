"""
Batch Importers API
API endpoints for batch import functionality.
"""

import logging
import asyncio
from typing import Dict, Any, List, Optional
from fastapi import APIRouter, HTTPException, Depends, UploadFile, File, Form
from pydantic import BaseModel
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.batch_importers.factory import BatchImporterFactory
from modules.api.auth import get_current_user
from modules.models import User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/batch-importers", tags=["batch-importers"])

# Pydantic models
class BatchImporterInfo(BaseModel):
    name: str
    display_name: str
    description: str
    type: str
    features: List[str]
    complexity: str
    performance: str
    supported_formats: List[str]

class BatchImporterConfig(BaseModel):
    importer_name: str
    config: Dict[str, Any]

class BatchImportRequest(BaseModel):
    importer_name: str
    sources: List[str]
    collection_name: str = "default"
    config: Optional[Dict[str, Any]] = None

class BatchImportResponse(BaseModel):
    batch_id: str
    importer_name: str
    collection_name: str
    total_sources: int
    success_count: int
    error_count: int
    total_documents: int
    total_chunks: int
    processing_time_ms: float
    results: List[Dict[str, Any]]
    errors: List[Dict[str, Any]]

class SourceInfo(BaseModel):
    filename: str
    file_path: str
    file_size_bytes: int
    file_size_mb: float
    extension: str
    mime_type: Optional[str]
    is_valid: bool
    error: Optional[str] = None

@router.get("/importers", response_model=Dict[str, BatchImporterInfo])
async def get_available_importers(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Get list of available batch importers."""
    try:
        importers = BatchImporterFactory.get_available_importers()
        return {"importers": importers}
    except Exception as e:
        logger.error(f"Error getting available importers: {e}")
        raise HTTPException(status_code=500, detail="Failed to get importers")

@router.get("/importers/{importer_name}/config")
async def get_importer_config(
    importer_name: str,
    ecosystem_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Get default configuration for a specific importer."""
    try:
        config = BatchImporterFactory.get_default_config(importer_name, ecosystem_id)
        return {
            "importer_name": importer_name,
            "config": config,
            "required_fields": BatchImporterFactory.validate_config(importer_name, config)
        }
    except Exception as e:
        logger.error(f"Error getting importer config for {importer_name}: {e}")
        raise HTTPException(status_code=500, detail="Failed to get importer config")

@router.post("/validate-source")
async def validate_source(
    source: str,
    importer_name: str,
    ecosystem_id: int,
    config: Optional[Dict[str, Any]] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Validate if a source can be processed by a specific importer."""
    try:
        # Get default config if not provided
        if config is None:
            config = BatchImporterFactory.get_default_config(importer_name, ecosystem_id)
        
        # Create importer instance
        importer = BatchImporterFactory.get_importer(importer_name, ecosystem_id, config)
        
        # Validate source
        is_valid = importer.validate_source(source)
        source_info = importer.get_source_info(source)
        
        return {
            "source": source,
            "importer_name": importer_name,
            "is_valid": is_valid,
            "source_info": source_info
        }
    except Exception as e:
        logger.error(f"Error validating source {source} with importer {importer_name}: {e}")
        raise HTTPException(status_code=500, detail="Failed to validate source")

@router.post("/import", response_model=BatchImportResponse)
async def batch_import(
    request: BatchImportRequest,
    ecosystem_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Perform batch import using specified importer."""
    try:
        # Get default config if not provided
        config = request.config or BatchImporterFactory.get_default_config(
            request.importer_name, ecosystem_id
        )
        
        # Create importer instance
        importer = BatchImporterFactory.get_importer(
            request.importer_name, ecosystem_id, config
        )
        
        # Validate configuration
        if not importer.validate_config():
            raise HTTPException(status_code=400, detail="Invalid importer configuration")
        
        # Validate collection name
        if not importer.validate_collection_name(request.collection_name):
            raise HTTPException(status_code=400, detail="Invalid collection name")
        
        # Process batch - handle both sync and async importers
        if hasattr(importer.process_batch, '__call__') and asyncio.iscoroutinefunction(importer.process_batch):
            results = await importer.process_batch(request.sources, request.collection_name)
        else:
            results = importer.process_batch(request.sources, request.collection_name)
        
        return BatchImportResponse(**results)
        
    except Exception as e:
        logger.error(f"Error performing batch import: {e}")
        raise HTTPException(status_code=500, detail="Failed to perform batch import")

@router.post("/scan-directory")
async def scan_directory(
    directory: str,
    importer_name: str,
    ecosystem_id: int,
    config: Optional[Dict[str, Any]] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Scan directory for valid sources using specified importer."""
    try:
        # Get default config if not provided
        if config is None:
            config = BatchImporterFactory.get_default_config(importer_name, ecosystem_id)
        
        # Create importer instance
        importer = BatchImporterFactory.get_importer(importer_name, ecosystem_id, config)
        
        # Scan directory (for document importer)
        if hasattr(importer, 'scan_directory'):
            sources = importer.scan_directory(directory)
        else:
            sources = []
        
        # Get info for each source
        sources_info = []
        for source in sources:
            source_info = importer.get_source_info(source)
            sources_info.append(SourceInfo(**source_info))
        
        return {
            "directory": directory,
            "importer_name": importer_name,
            "sources": sources,
            "sources_info": sources_info,
            "total_sources": len(sources)
        }
        
    except Exception as e:
        logger.error(f"Error scanning directory {directory}: {e}")
        raise HTTPException(status_code=500, detail="Failed to scan directory")

@router.get("/suggest-importer")
async def suggest_importer(
    source: str,
    ecosystem_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Suggest suitable importers for a given source."""
    try:
        suitable_importers = BatchImporterFactory.get_importer_for_source(source)
        
        # Get detailed info for each suitable importer
        importers_info = []
        for importer_name in suitable_importers:
            try:
                config = BatchImporterFactory.get_default_config(importer_name, ecosystem_id)
                importer = BatchImporterFactory.get_importer(importer_name, ecosystem_id, config)
                importer_info = importer.get_importer_info()
                importers_info.append(importer_info)
            except Exception as e:
                logger.warning(f"Error getting info for importer {importer_name}: {e}")
        
        return {
            "source": source,
            "suitable_importers": suitable_importers,
            "importers_info": importers_info
        }
        
    except Exception as e:
        logger.error(f"Error suggesting importer for {source}: {e}")
        raise HTTPException(status_code=500, detail="Failed to suggest importer")

@router.post("/upload-and-import")
async def upload_and_import(
    files: List[UploadFile] = File(...),
    importer_name: str = Form(...),
    collection_name: str = Form("default"),
    ecosystem_id: int = Form(...),
    config: Optional[str] = Form(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Upload files and perform batch import."""
    try:
        import json
        
        # Parse config if provided
        importer_config = None
        if config:
            try:
                importer_config = json.loads(config)
            except json.JSONDecodeError:
                raise HTTPException(status_code=400, detail="Invalid config JSON")
        
        # Get default config if not provided
        if importer_config is None:
            importer_config = BatchImporterFactory.get_default_config(importer_name, ecosystem_id)
        
        # Save uploaded files
        saved_files = []
        for file in files:
            # Create upload directory
            upload_dir = f"/app/data/uploads/ecosystem_{ecosystem_id}"
            os.makedirs(upload_dir, exist_ok=True)
            
            # Save file
            file_path = os.path.join(upload_dir, file.filename)
            with open(file_path, "wb") as f:
                content = await file.read()
                f.write(content)
            
            saved_files.append(file_path)
        
        # Create importer and process - handle both sync and async importers
        importer = BatchImporterFactory.get_importer(importer_name, ecosystem_id, importer_config)
        if hasattr(importer.process_batch, '__call__') and asyncio.iscoroutinefunction(importer.process_batch):
            results = await importer.process_batch(saved_files, collection_name)
        else:
            results = importer.process_batch(saved_files, collection_name)
        
        # Clean up uploaded files
        for file_path in saved_files:
            try:
                os.remove(file_path)
            except Exception as e:
                logger.warning(f"Failed to clean up file {file_path}: {e}")
        
        return BatchImportResponse(**results)
        
    except Exception as e:
        logger.error(f"Error in upload and import: {e}")
        raise HTTPException(status_code=500, detail="Failed to upload and import files")

@router.get("/status/{batch_id}")
async def get_batch_status(
    batch_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Get status of a batch import operation."""
    try:
        # This would typically query a database table for batch status
        # For now, return a placeholder response
        return {
            "batch_id": batch_id,
            "status": "completed",  # or "processing", "failed"
            "progress": 100,
            "message": "Batch import completed successfully"
        }
    except Exception as e:
        logger.error(f"Error getting batch status for {batch_id}: {e}")
        raise HTTPException(status_code=500, detail="Failed to get batch status") 