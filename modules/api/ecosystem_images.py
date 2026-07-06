"""
Ecosystem Images API - Upload and manage ecosystem logos and cover photos.

This module provides endpoints for uploading and managing ecosystem branding images
(logos and cover photos) using the centralized ImageUploadService.

Routes:
    POST /api/ecosystems/{ecosystem_id}/logo - Upload ecosystem logo
    DELETE /api/ecosystems/{ecosystem_id}/logo - Delete ecosystem logo
    POST /api/ecosystems/{ecosystem_id}/cover-photo - Upload ecosystem cover photo
    DELETE /api/ecosystems/{ecosystem_id}/cover-photo - Delete ecosystem cover photo
"""

from fastapi import APIRouter, Depends, File, UploadFile, HTTPException, status
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import Ecosystem, User, UserEcosystemMembership
from modules.constants import UserEcosystemRole
from modules.api.auth import current_active_user
from modules.services.image_upload_service import ImageUploadService
import logging

router = APIRouter()
logger = logging.getLogger("api.ecosystem_images")


def check_ecosystem_admin_access(
    ecosystem_id: int,
    user: User,
    db: Session
) -> Ecosystem:
    """
    Check if user has admin access to ecosystem.
    
    Args:
        ecosystem_id: ID of ecosystem
        user: Current user
        db: Database session
    
    Returns:
        Ecosystem if user has access
    
    Raises:
        HTTPException: If ecosystem not found or user lacks access
    """
    # Get ecosystem
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ecosystem not found"
        )
    
    # Superusers have access to all ecosystems
    if user.is_superuser:
        return ecosystem
    
    # Check if user is admin of this ecosystem
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id,
        UserEcosystemMembership.role.in_(UserEcosystemRole.admin_roles())
    ).first()
    
    if not membership:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only ecosystem admins can manage branding images"
        )
    
    return ecosystem


@router.post("/{ecosystem_id}/logo")
async def upload_ecosystem_logo(
    ecosystem_id: int,
    file: UploadFile = File(...),
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """
    Upload ecosystem logo image.
    
    Authorization:
    - Superusers can upload to any ecosystem
    - Ecosystem admins can upload to their own ecosystem
    
    Uses the centralized ImageUploadService for consistent handling.
    """
    try:
        # Check access
        ecosystem = check_ecosystem_admin_access(ecosystem_id, current_user, db)
        
        # Use ImageUploadService for upload
        image_service = ImageUploadService(db, ecosystem_id)
        
        upload_result = await image_service.upload_image(
            file=file,
            entity_type="ecosystem",
            entity_id=ecosystem_id,
            image_type="logo",
            max_size_mb=10,
            user_id=current_user.id
        )
        
        # Update ecosystem's logo_url in database
        ecosystem.logo_url = upload_result['url']
        db.commit()
        db.refresh(ecosystem)
        
        logger.info(
            f"Logo uploaded for ecosystem {ecosystem_id}",
            ecosystem_id=str(ecosystem_id),
            user_id=str(current_user.id)
        )
        
        return {
            "success": True,
            "logo_url": upload_result['url'],
            "message": "Ecosystem logo uploaded successfully"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Error uploading logo for ecosystem {ecosystem_id}: {str(e)}",
            ecosystem_id=str(ecosystem_id),
            user_id=str(current_user.id)
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Logo upload failed"
        )


@router.delete("/{ecosystem_id}/logo")
async def delete_ecosystem_logo(
    ecosystem_id: int,
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """
    Delete ecosystem logo.
    
    Authorization:
    - Superusers can delete from any ecosystem
    - Ecosystem admins can delete from their own ecosystem
    """
    try:
        # Check access
        ecosystem = check_ecosystem_admin_access(ecosystem_id, current_user, db)
        
        if not ecosystem.logo_url:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No logo to delete"
            )
        
        # Extract canonical key and delete file
        from modules.services.image_upload_service import ImageUploadService
        canonical_key = ImageUploadService.extract_canonical_key_from_url(ecosystem.logo_url)
        
        if canonical_key:
            image_service = ImageUploadService(db, ecosystem_id)
            await image_service.delete_image(
                canonical_key=canonical_key,
                entity_type="ecosystem",
                entity_id=ecosystem_id,
                user_id=current_user.id
            )
        
        # Clear logo URL
        ecosystem.logo_url = None
        db.commit()
        
        logger.info(
            f"Logo deleted for ecosystem {ecosystem_id}",
            ecosystem_id=str(ecosystem_id),
            user_id=str(current_user.id)
        )
        
        return {
            "success": True,
            "message": "Ecosystem logo deleted successfully"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Error deleting logo for ecosystem {ecosystem_id}: {str(e)}",
            ecosystem_id=str(ecosystem_id),
            user_id=str(current_user.id)
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Logo deletion failed"
        )


@router.post("/{ecosystem_id}/cover-photo")
async def upload_ecosystem_cover_photo(
    ecosystem_id: int,
    file: UploadFile = File(...),
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """
    Upload ecosystem cover photo/banner image.
    
    Authorization:
    - Superusers can upload to any ecosystem
    - Ecosystem admins can upload to their own ecosystem
    
    Uses the centralized ImageUploadService for consistent handling.
    """
    try:
        # Check access
        ecosystem = check_ecosystem_admin_access(ecosystem_id, current_user, db)
        
        # Use ImageUploadService for upload
        image_service = ImageUploadService(db, ecosystem_id)
        
        upload_result = await image_service.upload_image(
            file=file,
            entity_type="ecosystem",
            entity_id=ecosystem_id,
            image_type="cover",
            max_size_mb=20,
            user_id=current_user.id
        )
        
        # Update ecosystem's cover_photo_url in database
        ecosystem.cover_photo_url = upload_result['url']
        db.commit()
        db.refresh(ecosystem)
        
        logger.info(
            f"Cover photo uploaded for ecosystem {ecosystem_id}",
            ecosystem_id=str(ecosystem_id),
            user_id=str(current_user.id)
        )
        
        return {
            "success": True,
            "cover_photo_url": upload_result['url'],
            "message": "Ecosystem cover photo uploaded successfully"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Error uploading cover photo for ecosystem {ecosystem_id}: {str(e)}",
            ecosystem_id=str(ecosystem_id),
            user_id=str(current_user.id)
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Cover photo upload failed"
        )


@router.delete("/{ecosystem_id}/cover-photo")
async def delete_ecosystem_cover_photo(
    ecosystem_id: int,
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """
    Delete ecosystem cover photo.
    
    Authorization:
    - Superusers can delete from any ecosystem
    - Ecosystem admins can delete from their own ecosystem
    """
    try:
        # Check access
        ecosystem = check_ecosystem_admin_access(ecosystem_id, current_user, db)
        
        if not ecosystem.cover_photo_url:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No cover photo to delete"
            )
        
        # Extract canonical key and delete file
        from modules.services.image_upload_service import ImageUploadService
        canonical_key = ImageUploadService.extract_canonical_key_from_url(ecosystem.cover_photo_url)
        
        if canonical_key:
            image_service = ImageUploadService(db, ecosystem_id)
            await image_service.delete_image(
                canonical_key=canonical_key,
                entity_type="ecosystem",
                entity_id=ecosystem_id,
                user_id=current_user.id
            )
        
        # Clear cover photo URL
        ecosystem.cover_photo_url = None
        db.commit()
        
        logger.info(
            f"Cover photo deleted for ecosystem {ecosystem_id}",
            ecosystem_id=str(ecosystem_id),
            user_id=str(current_user.id)
        )
        
        return {
            "success": True,
            "message": "Ecosystem cover photo deleted successfully"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Error deleting cover photo for ecosystem {ecosystem_id}: {str(e)}",
            ecosystem_id=str(ecosystem_id),
            user_id=str(current_user.id)
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Cover photo deletion failed"
        )

