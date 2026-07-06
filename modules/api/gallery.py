"""
Gallery API - Image gallery management endpoints.

Provides endpoints for viewing, uploading, and managing images stored in
ecosystem file storage. Images are stored in FileRecord with content_type
starting with "image/".

Routes:
    GET /api/gallery - List all images for ecosystem
    POST /api/gallery - Upload image file
    GET /api/gallery/{file_id} - Get single image details
    PUT /api/gallery/{file_id} - Update image metadata
    DELETE /api/gallery/{file_id} - Delete image
    GET /api/gallery/{file_id}/download - Download image file
"""

import logging
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any
from fastapi import (
    APIRouter,
    UploadFile,
    File,
    Form,
    Depends,
    HTTPException,
    status,
    Query,
)
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_, func

from modules.database import get_db
from modules.models import FileRecord, Agent, User, UserEcosystemMembership
from modules.api.access import require_ecosystem_membership_or_superuser, require_ecosystem_membership
from modules.api.dependencies import get_request_ecosystem_id
from modules.api.auth import current_active_user as get_current_active_user
from modules.services.file_storage_service import FileStorageService
from modules.services.image_upload_service import ImageUploadService

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/gallery",
    tags=["gallery"],
)


class GalleryImageResponse(BaseModel):
    """Response model for gallery image."""
    id: int
    filename: str
    canonical_key: str
    content_type: str
    size_bytes: int
    created_at: datetime
    agent_id: Optional[int] = None
    agent_name: Optional[str] = None
    lf_kind: str
    dimensions: Optional[Dict[str, int]] = None  # {"width": 1920, "height": 1080}
    generation_prompt: Optional[str] = None  # If workflow-generated
    title: Optional[str] = None
    description: Optional[str] = None
    tags: Optional[List[str]] = None
    category: Optional[str] = None
    
    model_config = ConfigDict(from_attributes=True)


class GalleryImageUploadResponse(BaseModel):
    """Response model for image upload."""
    id: int
    filename: str
    canonical_key: str
    content_type: str
    size_bytes: int
    dimensions: Optional[Dict[str, int]] = None
    message: str
    
    model_config = ConfigDict(from_attributes=True)


class GalleryImageUpdateRequest(BaseModel):
    """Request model for updating image metadata."""
    title: Optional[str] = None
    description: Optional[str] = None
    tags: Optional[List[str]] = None
    category: Optional[str] = None
    agent_id: Optional[int] = None



def extract_image_dimensions(file_data: bytes, content_type: str) -> Optional[Dict[str, int]]:
    """
    Extract image dimensions from file data.
    
    Returns:
        Dict with "width" and "height" keys, or None if extraction fails
    """
    try:
        from PIL import Image
        import io
        
        image = Image.open(io.BytesIO(file_data))
        return {
            "width": image.width,
            "height": image.height
        }
    except ImportError:
        logger.warning("PIL/Pillow not available, cannot extract image dimensions")
        return None
    except Exception as e:
        logger.warning(f"Failed to extract image dimensions: {e}")
        return None


@router.get("", response_model=List[GalleryImageResponse])
def list_gallery_images(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
    agent_id: Optional[int] = Query(None, description="Filter by agent ID"),
    lf_kind: Optional[str] = Query(None, description="Filter by image kind (generated, avatar, logo, gallery, etc.)"),
    search: Optional[str] = Query(None, description="Search by filename"),
    category: Optional[str] = Query(None, description="Filter by category"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    """
    List all images for the ecosystem.
    
    Filters FileRecord by content_type starting with "image/".
    """
    require_ecosystem_membership(db, user, ecosystem_id)
    
    # Base query: images in this ecosystem
    # Include all images: gallery uploads, workflow-generated, ecosystem branding (logo/cover), avatars, etc.
    query = db.query(FileRecord).filter(
        FileRecord.lf_ecosystem_id == ecosystem_id,
        FileRecord.content_type.like("image/%")
    )
    
    # Apply filters
    if agent_id is not None:
        if agent_id == 0:
            # Filter for ecosystem-level images (no agent)
            query = query.filter(FileRecord.lf_agent_id.is_(None))
        else:
            # Filter for specific agent
            query = query.filter(FileRecord.lf_agent_id == agent_id)
    
    if lf_kind:
        query = query.filter(FileRecord.lf_kind == lf_kind)
    
    if search:
        query = query.filter(
            FileRecord.original_filename.ilike(f"%{search}%")
        )
    
    if category:
        # Category might be stored in processing_metadata
        query = query.filter(
            FileRecord.processing_metadata["category"].astext == category
        )
    
    # Order by most recent first
    query = query.order_by(FileRecord.created_at.desc())
    
    # Apply pagination
    total = query.count()
    images = query.offset(offset).limit(limit).all()
    
    # Build response with agent names and metadata
    result = []
    for img in images:
        agent_name = None
        if img.lf_agent_id:
            agent = db.query(Agent).filter(Agent.id == img.lf_agent_id).first()
            agent_name = agent.name if agent else None
        
        # Extract dimensions from processing_metadata
        dimensions = None
        if img.processing_metadata and isinstance(img.processing_metadata, dict):
            if "dimensions" in img.processing_metadata:
                dimensions = img.processing_metadata["dimensions"]
            elif "width" in img.processing_metadata and "height" in img.processing_metadata:
                dimensions = {
                    "width": img.processing_metadata["width"],
                    "height": img.processing_metadata["height"]
                }
        
        # Extract generation prompt if available
        generation_prompt = None
        if img.processing_metadata and isinstance(img.processing_metadata, dict):
            generation_prompt = img.processing_metadata.get("generation_prompt")
        
        # Extract title, description, tags, category from metadata
        title = None
        description = None
        tags = None
        category_value = None
        if img.processing_metadata and isinstance(img.processing_metadata, dict):
            title = img.processing_metadata.get("title")
            description = img.processing_metadata.get("description")
            tags = img.processing_metadata.get("tags")
            category_value = img.processing_metadata.get("category")
        
        result.append(GalleryImageResponse(
            id=img.id,
            filename=img.original_filename,
            canonical_key=img.canonical_key,
            content_type=img.content_type,
            size_bytes=img.size_bytes,
            created_at=img.created_at,
            agent_id=img.lf_agent_id,
            agent_name=agent_name,
            lf_kind=img.lf_kind,
            dimensions=dimensions,
            generation_prompt=generation_prompt,
            title=title,
            description=description,
            tags=tags,
            category=category_value
        ))
    
    return result


@router.post("", response_model=GalleryImageUploadResponse)
async def upload_gallery_image(
    file: UploadFile = File(...),
    agent_id: Optional[int] = Form(None),
    category: Optional[str] = Form(None),
    title: Optional[str] = Form(None),
    description: Optional[str] = Form(None),
    tags: Optional[str] = Form(None),  # Comma-separated string
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """
    Upload an image file to the gallery.
    
    Accepts image files (jpg, png, gif, webp, svg) and stores them
    using FileStorageService with lf_kind="gallery".
    """
    require_ecosystem_membership(db, user, ecosystem_id)
    
    # Validate file type
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid file type. Only image files are allowed. Got: {file.content_type}"
        )
    
    # Validate agent if provided
    if agent_id:
        agent = db.query(Agent).filter(
            Agent.id == agent_id,
            Agent.ecosystem_id == ecosystem_id
        ).first()
        if not agent:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Agent not found in this ecosystem"
            )
    
    # Read file data for dimension extraction
    file_data = await file.read()
    file.file.seek(0)  # Reset file pointer for upload service

    # Extract image dimensions for response
    dimensions = extract_image_dimensions(file_data, file.content_type)

    # Use ImageUploadService which generates web-optimized variants (thumb, small, medium, large)
    # This ensures gallery images have responsive variants like ecosystem branding images
    upload_service = ImageUploadService(db, ecosystem_id)

    upload_result = await upload_service.upload_image(
        file=file,
        entity_type="gallery",
        entity_id=ecosystem_id,  # Use ecosystem_id as entity_id for gallery uploads
        image_type="gallery",
        max_size_mb=20,
        user_id=user.id,
        agent_id=agent_id,
    )

    if not upload_result.get('success'):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"File upload failed: {upload_result.get('error', 'Unknown error')}"
        )

    # Update processing_metadata with additional metadata (title, description, tags, category)
    file_record = db.query(FileRecord).filter(
        FileRecord.id == upload_result['file_id']
    ).first()

    if file_record:
        if not file_record.processing_metadata:
            file_record.processing_metadata = {}

        processing_metadata = file_record.processing_metadata.copy()
        if dimensions:
            processing_metadata["dimensions"] = dimensions
        if category:
            processing_metadata["category"] = category
        if title:
            processing_metadata["title"] = title
        if description:
            processing_metadata["description"] = description
        if tags:
            tag_list = [tag.strip() for tag in tags.split(",") if tag.strip()]
            if tag_list:
                processing_metadata["tags"] = tag_list

        file_record.processing_metadata = processing_metadata
        db.commit()
        db.refresh(file_record)
    
    return GalleryImageUploadResponse(
        id=upload_result['file_id'],
        filename=file.filename,
        canonical_key=upload_result['canonical_key'],
        content_type=file.content_type,
        size_bytes=upload_result['size_bytes'],
        dimensions=dimensions,
        message="Image uploaded successfully"
    )


@router.get("/{file_id}", response_model=GalleryImageResponse)
def get_gallery_image(
    file_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """Get details for a single gallery image."""
    require_ecosystem_membership(db, user, ecosystem_id)
    
    image = db.query(FileRecord).filter(
        FileRecord.id == file_id,
        FileRecord.lf_ecosystem_id == ecosystem_id,
        FileRecord.content_type.like("image/%")
    ).first()
    
    if not image:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Image not found"
        )
    
    # Get agent name if applicable
    agent_name = None
    if image.lf_agent_id:
        agent = db.query(Agent).filter(Agent.id == image.lf_agent_id).first()
        agent_name = agent.name if agent else None
    
    # Extract metadata
    dimensions = None
    generation_prompt = None
    title = None
    description = None
    tags = None
    category_value = None
    
    if image.processing_metadata and isinstance(image.processing_metadata, dict):
        dimensions = image.processing_metadata.get("dimensions")
        if not dimensions and "width" in image.processing_metadata and "height" in image.processing_metadata:
            dimensions = {
                "width": image.processing_metadata["width"],
                "height": image.processing_metadata["height"]
            }
        generation_prompt = image.processing_metadata.get("generation_prompt")
        title = image.processing_metadata.get("title")
        description = image.processing_metadata.get("description")
        tags = image.processing_metadata.get("tags")
        category_value = image.processing_metadata.get("category")
    
    return GalleryImageResponse(
        id=image.id,
        filename=image.original_filename,
        canonical_key=image.canonical_key,
        content_type=image.content_type,
        size_bytes=image.size_bytes,
        created_at=image.created_at,
        agent_id=image.lf_agent_id,
        agent_name=agent_name,
        lf_kind=image.lf_kind,
        dimensions=dimensions,
        generation_prompt=generation_prompt,
        title=title,
        description=description,
        tags=tags,
        category=category_value
    )


@router.put("/{file_id}", response_model=GalleryImageResponse)
def update_gallery_image(
    file_id: int,
    update_data: GalleryImageUpdateRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """Update image metadata (title, description, tags, category, agent)."""
    require_ecosystem_membership(db, user, ecosystem_id)
    
    image = db.query(FileRecord).filter(
        FileRecord.id == file_id,
        FileRecord.lf_ecosystem_id == ecosystem_id,
        FileRecord.content_type.like("image/%")
    ).first()
    
    if not image:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Image not found"
        )
    
    # Validate agent if provided
    if update_data.agent_id is not None:
        if update_data.agent_id == 0:
            # Set to ecosystem-level (no agent)
            image.lf_agent_id = None
            image.agent_id = None
        else:
            agent = db.query(Agent).filter(
                Agent.id == update_data.agent_id,
                Agent.ecosystem_id == ecosystem_id
            ).first()
            if not agent:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Agent not found in this ecosystem"
                )
            image.lf_agent_id = update_data.agent_id
            image.agent_id = update_data.agent_id
    
    # Update processing_metadata
    if not image.processing_metadata:
        image.processing_metadata = {}
    
    metadata = image.processing_metadata.copy()
    
    if update_data.title is not None:
        metadata["title"] = update_data.title
    if update_data.description is not None:
        metadata["description"] = update_data.description
    if update_data.tags is not None:
        metadata["tags"] = update_data.tags
    if update_data.category is not None:
        metadata["category"] = update_data.category
    
    image.processing_metadata = metadata
    image.updated_at = datetime.now(timezone.utc)
    
    db.commit()
    db.refresh(image)
    
    # Get agent name for response
    agent_name = None
    if image.lf_agent_id:
        agent = db.query(Agent).filter(Agent.id == image.lf_agent_id).first()
        agent_name = agent.name if agent else None
    
    # Extract metadata for response
    dimensions = None
    generation_prompt = None
    title = None
    description = None
    tags = None
    category_value = None
    
    if image.processing_metadata and isinstance(image.processing_metadata, dict):
        dimensions = image.processing_metadata.get("dimensions")
        if not dimensions and "width" in image.processing_metadata and "height" in image.processing_metadata:
            dimensions = {
                "width": image.processing_metadata["width"],
                "height": image.processing_metadata["height"]
            }
        generation_prompt = image.processing_metadata.get("generation_prompt")
        title = image.processing_metadata.get("title")
        description = image.processing_metadata.get("description")
        tags = image.processing_metadata.get("tags")
        category_value = image.processing_metadata.get("category")
    
    return GalleryImageResponse(
        id=image.id,
        filename=image.original_filename,
        canonical_key=image.canonical_key,
        content_type=image.content_type,
        size_bytes=image.size_bytes,
        created_at=image.created_at,
        agent_id=image.lf_agent_id,
        agent_name=agent_name,
        lf_kind=image.lf_kind,
        dimensions=dimensions,
        generation_prompt=generation_prompt,
        title=title,
        description=description,
        tags=tags,
        category=category_value
    )


@router.delete("/{file_id}")
async def delete_gallery_image(
    file_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """Delete an image from the gallery and storage."""
    require_ecosystem_membership(db, user, ecosystem_id)
    
    image = db.query(FileRecord).filter(
        FileRecord.id == file_id,
        FileRecord.lf_ecosystem_id == ecosystem_id,
        FileRecord.content_type.like("image/%")
    ).first()
    
    if not image:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Image not found"
        )
    
    # Delete from storage
    storage_service = FileStorageService(db, ecosystem_id)
    try:
        await storage_service.delete_file(image.canonical_key)
    except Exception as e:
        logger.warning(f"Failed to delete file from storage: {e}")
        # Continue with database deletion even if storage deletion fails
    
    # Delete database record
    db.delete(image)
    db.commit()
    
    return {"success": True, "message": "Image deleted successfully"}


@router.get("/{file_id}/download")
async def download_gallery_image(
    file_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """Download an image file."""
    require_ecosystem_membership(db, user, ecosystem_id)
    
    image = db.query(FileRecord).filter(
        FileRecord.id == file_id,
        FileRecord.lf_ecosystem_id == ecosystem_id,
        FileRecord.content_type.like("image/%")
    ).first()
    
    if not image:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Image not found"
        )
    
    # Download using FileStorageService
    storage_service = FileStorageService(db, ecosystem_id)
    file_data = await storage_service.download_file(file_id)
    
    if not file_data:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Image file not found in storage"
        )
    
    from fastapi.responses import StreamingResponse
    import io
    
    # Read file data
    content = file_data.read()
    
    return StreamingResponse(
        io.BytesIO(content),
        media_type=image.content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{image.original_filename}"'
        }
    )

