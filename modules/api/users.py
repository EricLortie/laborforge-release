from fastapi import APIRouter, Depends, HTTPException, status, Request, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from sqlalchemy import or_
import os
from pydantic import BaseModel, Field
from typing import Optional, List, Dict
from urllib.parse import urlparse
from datetime import datetime, timezone
from modules.security.passwords import hash_password, verify_password
from modules.database import get_db
from modules.models import User, UserSession, UserEcosystemMembership, UserProfileAuditLog, Agent, Ecosystem
from modules.services.file_storage_service import FileStorageService
from fastapi import UploadFile, File
import io
from modules.schemas import UserProfileUpdate
from modules.schemas.user import (
    UserProfileResponse,
    PublicUserProfile,
    PrimaryContactAgent,
    EcosystemMembershipInfo,
    MembershipRoleInfo,
    UserSearchResult,
    ProfileAuditLogEntry,
    ProfileAuditLogResponse,
    SetPrimaryContactAgentRequest,
    PublicEntityLink,
    EntityLinkPlatformInfo,
)
from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.log_handlers_utils import StructuredLogger, EventCategory
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.services.profile_audit_service import ProfileAuditService
from modules.services.profile_service import ProfileService
from modules.services.presence_service import PresenceService

# Password helpers (match auth.py behavior)
class PasswordContext:
    def hash(self, password: str) -> str:
        return hash_password(password)

    def verify(self, password: str, hashed_password: str) -> bool:
        return verify_password(password, hashed_password)


pwd_context = PasswordContext()

# Logger
logger = StructuredLogger(__name__)

router = APIRouter(tags=["users"])


@router.get("/me/federation-identity", include_in_schema=False)
async def my_federation_identity(
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    The authenticated user's own federation identity (Federation Identity tier 6
    / individual, lean): their did:web identifier, DID document, and the
    instance-issued role credentials across their ecosystem memberships.

    Self-service only — there is no public per-user DID/credential surface, to
    avoid leaking user enumeration. Portable/credible-exit user keys are a
    deferred fast-follow. See docs/architecture/FEDERATION_IDENTITY_STANDARD.md.
    """
    from modules.federation.identity.did_web import (
        build_user_did_document,
        federation_base_url,
        user_did,
    )
    from modules.federation.vc.role_credential import build_user_role_credential

    base = federation_base_url()
    role_credentials = []
    memberships = (
        db.query(UserEcosystemMembership)
        .filter(UserEcosystemMembership.user_id == current_user.id)
        .all()
    )
    for membership in memberships:
        vc = build_user_role_credential(
            db, base_url=base, user_id=current_user.id, ecosystem_id=membership.ecosystem_id
        )
        if vc:
            role_credentials.append(vc)

    return {
        "did": user_did(base, current_user.id),
        "did_document": build_user_did_document(base_url=base, user_id=current_user.id),
        "role_credentials": role_credentials,
    }


def _normalize_public_url(raw_url: Optional[str]) -> Optional[str]:
    """Normalize user-supplied URL fields to safe http(s) URLs or None."""
    if not raw_url or not isinstance(raw_url, str):
        return None
    value = raw_url.strip()
    if not value:
        return None

    if "://" not in value:
        value = f"https://{value}"

    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    return value


def _normalize_social_links(raw_links: Optional[Dict[str, str]]) -> Optional[Dict[str, str]]:
    """Normalize and filter social links for storage/output safety."""
    if not isinstance(raw_links, dict):
        return None

    normalized: Dict[str, str] = {}
    for platform, handle in raw_links.items():
        if not isinstance(platform, str) or not isinstance(handle, str):
            continue
        key = platform.strip().lower()
        value = handle.strip()
        if not key or not value:
            continue

        if value.startswith("http://") or value.startswith("https://"):
            safe_url = _normalize_public_url(value)
            if safe_url:
                normalized[key] = safe_url
            continue

        # Handle form (e.g., "@username") is allowed; UI adapter maps known platforms.
        normalized[key] = value

    return normalized or None


class PasswordChangeRequest(BaseModel):
    """Request model for password change."""
    current_password: str = Field(..., min_length=1, description="Current password")
    new_password: str = Field(..., min_length=8, description="New password (min 8 characters)")
    
    class Config:
        json_schema_extra = {
            "example": {
                "current_password": "current_password_here",
                "new_password": "NewSecurePassword123!"
            }
        }

@router.post("/change-password")
async def change_password(
    password_change: PasswordChangeRequest,
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """
    Change user password with security measures.
    
    Security Features:
    - Verifies current password before allowing change
    - Enforces minimum password length (8 characters)
    - Uses bcrypt for secure password hashing
    - Logs password changes for audit trail
    - Updates password_changed_at timestamp
    - Rate limiting should be applied at nginx level
    
    Post-Change Actions:
    - Frontend should log user out to force re-authentication
    - All active sessions should be invalidated (future enhancement)
    """
    try:
        # Get the user from the current session to ensure it's attached
        user = db.query(User).filter(User.id == current_user.id).first()
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found"
            )
        
        # Security Check 1: Verify current password
        if not pwd_context.verify(password_change.current_password, user.hashed_password):
            # Log failed attempt for security monitoring
            logger.warning(
                f"Failed password change attempt for user {user.id}",
                user_id=str(user.id),
                category=EventCategory.SECURITY
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Current password is incorrect"
            )
        
        # Security Check 2: Ensure new password is different
        if pwd_context.verify(password_change.new_password, user.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="New password must be different from current password"
            )
        
        # Security Check 3: Password strength validation (already enforced by min_length=8)
        # Additional checks could be added here:
        # - Check for common passwords
        # - Check password complexity (uppercase, lowercase, numbers, special chars)
        # - Check against user's personal information (username, email)
        
        # Hash the new password with bcrypt
        new_hashed_password = pwd_context.hash(password_change.new_password)
        
        # Update password and timestamp
        user.hashed_password = new_hashed_password
        user.password_changed_at = datetime.now(timezone.utc)
        
        try:
            db.commit()
            db.refresh(user)

            # SECURITY: Invalidate all other sessions for this user
            # This ensures any compromised sessions are terminated
            from modules.models import UserSession
            invalidated_count = (
                db.query(UserSession)
                .filter(
                    UserSession.user_id == user.id,
                    UserSession.is_active == True
                )
                .update({"is_active": False})
            )
            db.commit()

            # Log successful password change for audit trail
            logger.info(
                f"Password changed successfully for user {user.id}, invalidated {invalidated_count} sessions",
                user_id=str(user.id),
                category=EventCategory.SECURITY
            )

            return {
                "message": "Password changed successfully. Please log in again with your new password.",
                "password_changed_at": user.password_changed_at,
                "sessions_invalidated": invalidated_count
            }
            
        except Exception as e:
            db.rollback()
            logger.error(
                f"Database error during password change for user {user.id}: {str(e)}",
                user_id=str(user.id),
                category=EventCategory.SECURITY
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to update password. Please try again."
            )
            
    except HTTPException:
        # Re-raise HTTP exceptions as-is
        raise
    except Exception as e:
        # Log unexpected errors
        logger.error(
            f"Unexpected error during password change for user {current_user.id}: {str(e)}",
            user_id=str(current_user.id),
            category="security"
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred. Please try again."
        )


@router.get("/sessions")
async def get_user_sessions(
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """
    Get all active sessions for the current user.
    
    Returns:
    - List of active sessions with device info, location, last activity
    - Allows users to see where they're logged in
    - Security feature to detect unauthorized access
    """
    try:
        sessions = db.query(UserSession).filter(
            UserSession.user_id == current_user.id,
            UserSession.is_active == True
        ).order_by(UserSession.last_activity.desc()).all()
        
        return {
            "sessions": [
                {
                    "id": session.id,
                    "device_info": session.device_info,
                    "ip_address": session.ip_address,
                    "user_agent": session.user_agent,
                    "last_activity": session.last_activity,
                    "created_at": session.created_at,
                    "expires_at": session.expires_at
                }
                for session in sessions
            ],
            "total": len(sessions)
        }
    except Exception as e:
        logger.error(
            f"Error fetching sessions for user {current_user.id}: {str(e)}",
            user_id=str(current_user.id),
            category=EventCategory.SECURITY
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to fetch sessions"
        )


@router.delete("/sessions/{session_id}")
async def revoke_session(
    session_id: int,
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
    request: Request = None
):
    """
    Revoke/logout a specific session.
    
    Security Features:
    - Users can only revoke their own sessions
    - Logs session revocation for audit trail
    - Useful for logging out from other devices
    - Returns flag if current session was revoked (triggers logout)
    """
    try:
        session = db.query(UserSession).filter(
            UserSession.id == session_id,
            UserSession.user_id == current_user.id
        ).first()
        
        if not session:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Session not found"
            )
        
        # Check if this is the current session by comparing IP and user agent
        is_current_session = False
        if request:
            current_ip = request.client.host if request.client else None
            if "x-forwarded-for" in request.headers:
                current_ip = request.headers["x-forwarded-for"].split(",")[0].strip()
            elif "x-real-ip" in request.headers:
                current_ip = request.headers["x-real-ip"]
            
            current_user_agent = request.headers.get("user-agent", "")
            
            # Simple check: same IP and user agent
            if session.ip_address == current_ip and session.user_agent == current_user_agent:
                is_current_session = True
        
        # Mark session as inactive
        session.is_active = False
        db.commit()
        
        logger.info(
            f"Session {session_id} revoked by user {current_user.id} (current_session: {is_current_session})",
            user_id=str(current_user.id),
            category=EventCategory.SECURITY
        )
        
        return {
            "message": "Session revoked successfully",
            "session_id": session_id,
            "is_current_session": is_current_session
        }
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error(
            f"Error revoking session {session_id} for user {current_user.id}: {str(e)}",
            user_id=str(current_user.id),
            category=EventCategory.SECURITY
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to revoke session"
        )


@router.delete("/sessions")
async def revoke_all_sessions(
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """
    Revoke all sessions for the current user (except the current one).
    
    Security Features:
    - Logs out from all other devices
    - Useful after password change or suspected compromise
    - Logs action for audit trail
    """
    try:
        # Mark all user's sessions as inactive
        sessions = db.query(UserSession).filter(
            UserSession.user_id == current_user.id,
            UserSession.is_active == True
        ).all()
        
        revoked_count = 0
        for session in sessions:
            session.is_active = False
            revoked_count += 1
        
        db.commit()
        
        logger.info(
            f"All sessions revoked by user {current_user.id} (total: {revoked_count})",
            user_id=str(current_user.id),
            category=EventCategory.SECURITY
        )
        
        return {
            "message": f"Successfully revoked {revoked_count} session(s)",
            "revoked_count": revoked_count
        }
    except Exception as e:
        db.rollback()
        logger.error(
            f"Error revoking all sessions for user {current_user.id}: {str(e)}",
            user_id=str(current_user.id),
            category=EventCategory.SECURITY
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to revoke sessions"
        )


@router.post("/avatar")
async def upload_avatar(
    file: UploadFile = File(...),
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """
    Upload user avatar image.
    
    Uses the centralized ImageUploadService for consistent handling.
    """
    try:
        # Get user's primary ecosystem
        membership = db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == current_user.id
        ).first()
        
        if not membership:
            # Superusers may not have explicit memberships, but still need an ecosystem scope
            # for storage operations. Default to the system ecosystem (id=1).
            if current_user.is_superuser:
                membership = UserEcosystemMembership(user_id=current_user.id, ecosystem_id=ADMIN_ECOSYSTEM_ID, role="admin")
            else:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="User has no ecosystem membership"
                )
        
        # Use ImageUploadService for upload
        from modules.services.image_upload_service import ImageUploadService
        image_service = ImageUploadService(db, membership.ecosystem_id)
        
        upload_result = await image_service.upload_image(
            file=file,
            entity_type="user",
            entity_id=current_user.id,
            image_type="avatar",
            max_size_mb=5,
            user_id=current_user.id
        )
        
        # Update user's avatar_url in database
        user = db.query(User).filter(User.id == current_user.id).first()
        user.avatar_url = upload_result['url']
        db.commit()
        db.refresh(user)
        
        return {
            "success": True,
            "avatar_url": upload_result['url'],
            "message": "Avatar uploaded successfully"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Error uploading avatar for user {current_user.id}: {str(e)}",
            user_id=str(current_user.id),
            category=EventCategory.SYSTEM
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Avatar upload failed"
        )


@router.delete("/avatar")
async def delete_avatar(
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """
    Delete user avatar.
    
    Security:
    - Users can only delete their own avatar
    - Logs deletion for audit trail
    """
    try:
        user = db.query(User).filter(User.id == current_user.id).first()
        
        if not user.avatar_url:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No avatar to delete"
            )
        
        # Clear avatar URL
        user.avatar_url = None
        db.commit()
        
        logger.info(
            f"Avatar deleted for user {current_user.id}",
            user_id=str(current_user.id),
            category=EventCategory.SYSTEM
        )
        
        return {
            "message": "Avatar deleted successfully"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Error deleting avatar for user {current_user.id}: {str(e)}",
            user_id=str(current_user.id),
            category=EventCategory.SYSTEM
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete avatar"
        )


@router.get("/{user_id}/profile")
async def get_user_profile(
    user_id: int,
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """Get user profile information."""
    # Users can only access their own profile, unless they're superuser
    if current_user.id != user_id and not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to access this profile"
        )
    
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    
    return {
        "id": user.id,
        "email": user.email,
        "username": user.username,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "avatar_url": user.avatar_url,
        "bio": user.bio,
        "timezone": user.timezone,
        "language_preference": user.language_preference,
        "ui_theme": user.ui_theme,
        "notification_preferences": user.notification_preferences,
        "privacy_settings": user.privacy_settings,
        "last_login_at": user.last_login_at,
        "login_count": user.login_count,
        "created_at": user.created_at,
        "updated_at": user.updated_at,
        "is_superuser": user.is_superuser,
        "is_active": user.is_active,
        "location": user.location,
        "website_url": user.website_url,
        "social_links": user.social_links,
        "is_email_verified": user.is_email_verified,
        "is_verified": user.is_verified,
        "ap_federation_enabled": user.ap_federation_enabled,
        "ap_discoverable": user.ap_discoverable,
        "profile_completeness": user.profile_completeness,
    }

@router.put("/{user_id}/profile")
async def update_user_profile(
    user_id: int,
    profile_update: UserProfileUpdate,
    request: Request,
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """Update user profile information with audit logging."""
    # Users can only update their own profile, unless they're superuser
    if current_user.id != user_id and not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to update this profile"
        )

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    # Update fields if provided
    update_data = profile_update.model_dump(exclude_unset=True)
    if "website_url" in update_data:
        update_data["website_url"] = _normalize_public_url(update_data.get("website_url"))
    if "social_links" in update_data:
        update_data["social_links"] = _normalize_social_links(update_data.get("social_links"))

    # Log changes before applying (for audit)
    ProfileAuditService.log_changes(
        user=user,
        updates=update_data,
        changed_by_user_id=current_user.id,
        request=request,
        db=db,
    )

    for field, value in update_data.items():
        if hasattr(user, field):
            setattr(user, field, value)

    # Update profile completeness
    user.profile_completeness = ProfileService.calculate_profile_completeness(user)

    try:
        db.commit()
        db.refresh(user)

        # Sync to ActivityPub actor if federation is enabled
        if user.ap_federation_enabled:
            try:
                from modules.activitypub.actors import ActorService
                from modules.models import ActivityPubActor
                actor = db.query(ActivityPubActor).filter(
                    ActivityPubActor.actor_type == "user",
                    ActivityPubActor.actor_id == user.id,
                ).first()
                if actor:
                    actor_service = ActorService(db)
                    import asyncio
                    asyncio.create_task(actor_service.update_actor_profile(actor))
            except Exception as e:
                logger.warning(f"Failed to sync profile to ActivityPub actor: {e}")

    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update profile"
        )

    return {
        "id": user.id,
        "email": user.email,
        "username": user.username,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "avatar_url": user.avatar_url,
        "bio": user.bio,
        "timezone": user.timezone,
        "language_preference": user.language_preference,
        "ui_theme": user.ui_theme,
        "notification_preferences": user.notification_preferences,
        "privacy_settings": user.privacy_settings,
        "last_login_at": user.last_login_at,
        "login_count": user.login_count,
        "created_at": user.created_at,
        "updated_at": user.updated_at,
        "is_superuser": user.is_superuser,
        "is_active": user.is_active,
        "location": user.location,
        "website_url": user.website_url,
        "social_links": user.social_links,
        "is_email_verified": user.is_email_verified,
        "is_verified": user.is_verified,
        "ap_federation_enabled": user.ap_federation_enabled,
        "profile_completeness": user.profile_completeness,
    }

@router.post("/{user_id}/generate-api-key")
async def generate_api_key(
    user_id: int,
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """Generate a new API key for the user."""
    # Users can only generate API keys for themselves, unless they're superuser
    if current_user.id != user_id and not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to generate API key for this user"
        )
    
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    
    # Generate a fresh API key. Plaintext is returned to the caller exactly once
    # (here); only the hash is persisted, so a database leak cannot recover it.
    from modules.security.token_security import generate_user_api_key
    raw_api_key, api_key_hash = generate_user_api_key()

    user.api_key_hash = api_key_hash

    try:
        db.commit()
        db.refresh(user)
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate API key"
        )

    return {"api_key": raw_api_key}


@router.get("/uploads/{file_path:path}")
async def serve_uploaded_file(file_path: str):
    """
    Serve uploaded files (avatars, etc.) from the file storage.

    This endpoint serves files that have been uploaded to the local storage.
    For production, consider using nginx to serve static files directly.
    """
    # Base path for uploads (matches file_storage_providers.yaml)
    base_path = "/app/data/uploads"
    full_path = os.path.join(base_path, file_path)

    # Security: Prevent directory traversal
    if not os.path.abspath(full_path).startswith(os.path.abspath(base_path)):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied"
        )

    # Check if file exists
    if not os.path.exists(full_path):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found"
        )

    # Serve the file
    return FileResponse(full_path)


# =============================================================================
# PRIMARY CONTACT AGENT API
# =============================================================================


@router.put("/{user_id}/primary-contact-agent")
async def set_primary_contact_agent(
    user_id: int,
    request_data: SetPrimaryContactAgentRequest,
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Set the primary contact agent for a user's public profile.

    This agent will handle communications initiated from the user's public profile.
    The agent can be from any ecosystem (supports cross-ecosystem agent selection).
    """
    # Users can only set their own primary contact agent, unless they're superuser
    if current_user.id != user_id and not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to update this user's primary contact agent"
        )

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    # Verify the agent exists and is enabled
    agent = db.query(Agent).filter(
        Agent.id == request_data.agent_id,
        Agent.enabled == True,
    ).first()

    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent not found or not enabled"
        )

    # Get the agent's ecosystem
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()

    # Set the primary contact agent
    user.primary_contact_agent_id = agent.id

    try:
        db.commit()
        db.refresh(user)

        return {
            "success": True,
            "primary_contact_agent": {
                "id": agent.id,
                "slug": agent.slug,
                "name": agent.name,
                "avatar_url": agent.avatar_url,
                "ecosystem_slug": ecosystem.slug if ecosystem else None,
                "ecosystem_name": ecosystem.name if ecosystem else None,
            },
        }

    except Exception as e:
        db.rollback()
        logger.error(f"Failed to set primary contact agent: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update primary contact agent"
        )


@router.delete("/{user_id}/primary-contact-agent")
async def remove_primary_contact_agent(
    user_id: int,
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Remove the primary contact agent from a user's profile.
    """
    # Users can only update their own profile, unless they're superuser
    if current_user.id != user_id and not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to update this user's primary contact agent"
        )

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    user.primary_contact_agent_id = None

    try:
        db.commit()
        return {"success": True, "message": "Primary contact agent removed"}

    except Exception as e:
        db.rollback()
        logger.error(f"Failed to remove primary contact agent: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to remove primary contact agent"
        )


@router.get("/{user_id}/available-contact-agents")
async def get_available_contact_agents(
    user_id: int,
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Get list of agents available to be set as primary contact.

    Returns agents from all ecosystems the user is a member of,
    plus any system agents available for contact routing.
    """
    # Users can only view their own available agents, unless they're superuser
    if current_user.id != user_id and not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to view available agents for this user"
        )

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    # Get ecosystems the user is a member of
    memberships = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user_id
    ).all()

    ecosystem_ids = [m.ecosystem_id for m in memberships]

    # Also include admin ecosystem (system agents)
    if ADMIN_ECOSYSTEM_ID not in ecosystem_ids:
        ecosystem_ids.append(ADMIN_ECOSYSTEM_ID)

    # Get enabled agents from these ecosystems
    agents = db.query(Agent).join(Ecosystem).filter(
        Agent.ecosystem_id.in_(ecosystem_ids),
        Agent.enabled == True,
        # Exclude system agents not intended for public contact
        Agent.is_platform_agent == False,
    ).all()

    result = []
    for agent in agents:
        result.append({
            "id": agent.id,
            "slug": agent.slug,
            "name": agent.name,
            "avatar_url": agent.avatar_url,
            "persona": agent.persona[:200] if agent.persona else None,  # Truncate for preview
            "ecosystem_id": agent.ecosystem_id,
            "ecosystem_slug": agent.ecosystem.slug,
            "ecosystem_name": agent.ecosystem.name,
        })

    return {
        "agents": result,
        "current_primary_contact_agent_id": user.primary_contact_agent_id,
    }


# =============================================================================
# PUBLIC PROFILE API
# =============================================================================


@router.get("/by-username/{username}", response_model=PublicUserProfile)
async def get_public_profile(
    username: str,
    db: Session = Depends(get_db),
):
    """
    Get public profile by username (no auth required).

    Respects user privacy settings. Includes:
    - Primary contact agent (for initiating communications)
    - Ecosystem memberships (public ecosystems only)
    """
    user = db.query(User).filter(
        User.username.ilike(username),
        User.is_active == True,
    ).first()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    # Check privacy settings
    privacy = user.privacy_settings or {}
    if not privacy.get("profile_public", True):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Profile is private"
        )

    # Get primary contact agent if set
    primary_contact_agent_data = None
    if user.primary_contact_agent_id:
        agent = db.query(Agent).filter(
            Agent.id == user.primary_contact_agent_id,
            Agent.enabled == True,
        ).first()
        if agent:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()
            primary_contact_agent_data = PrimaryContactAgent(
                id=agent.id,
                slug=agent.slug,
                name=agent.name,
                avatar_url=agent.avatar_url,
                ecosystem_slug=ecosystem.slug if ecosystem else "unknown",
                ecosystem_name=ecosystem.name if ecosystem else "Unknown",
            )

    # Get ecosystem memberships (only show public ecosystems by default)
    memberships_data = []
    if privacy.get("show_memberships", True):
        memberships = db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == user.id
        ).all()

        for membership in memberships:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == membership.ecosystem_id).first()
            if ecosystem:
                # Check if ecosystem has public access (using model columns directly)
                is_public_ecosystem = ecosystem.listed and ecosystem.access_level in ["public", "direct_link"]
                if not is_public_ecosystem:
                    continue

                # Attach rich role metadata when the membership has a
                # configured EcosystemMembershipRole so frontend badges can
                # render with the right color/icon/display name. Falls back
                # to the legacy string role when no rich role is set.
                role_info = None
                membership_role = getattr(membership, "membership_role", None)
                if membership_role is not None:
                    role_info = MembershipRoleInfo(
                        slug=membership_role.slug,
                        display_name=membership_role.display_name,
                        access_tier=membership_role.access_tier,
                        badge_color=membership_role.badge_color or "default",
                        badge_icon=membership_role.badge_icon,
                    )

                memberships_data.append(EcosystemMembershipInfo(
                    ecosystem_id=ecosystem.id,
                    ecosystem_slug=ecosystem.slug,
                    ecosystem_name=ecosystem.name,
                    role=membership.display_role if role_info else membership.role,
                    is_public=True,
                    role_info=role_info,
                ))

    # Polymorphic dynamic links — replaces / supplements the legacy
    # social_links dict. Joined to LinkPlatform for category + icon
    # metadata so the frontend can render without hitting the registry
    # separately. Visibility-toggled per-link via EntityLink.visible,
    # plus the global show_social privacy flag.
    links_data: List[PublicEntityLink] = []
    if privacy.get("show_social", True):
        from modules.services.entity_link_service import get_public_links_for_subject
        # Centralized read/serialize (joins link_platforms + folds in unfurl
        # metadata). The same helper serves agent/ecosystem links.
        links_data = get_public_links_for_subject(db, "user", user.id)

    public_presence = None
    if privacy.get("show_online_status", False):
        public_presence = PresenceService(db, ADMIN_ECOSYSTEM_ID).resolve_user_presence(user.id)

    return PublicUserProfile(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        avatar_url=user.avatar_url if privacy.get("show_avatar", True) else None,
        bio=user.bio if privacy.get("show_bio", True) else None,
        location=user.location if privacy.get("show_location", True) else None,
        website_url=_normalize_public_url(user.website_url) if privacy.get("show_website", True) else None,
        social_links=_normalize_social_links(user.social_links) if privacy.get("show_social", True) else None,
        links=links_data,
        is_verified=user.is_verified,
        created_at=user.created_at,
        primary_contact_agent=primary_contact_agent_data,
        ecosystem_memberships=memberships_data,
        presence=public_presence,
    )


@router.get("/search", response_model=List[UserSearchResult])
async def search_users(
    q: str = Query(..., min_length=2, description="Search query"),
    ecosystem_id: int = Query(..., description="Ecosystem ID to search within"),
    limit: int = Query(20, le=50, description="Maximum results"),
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Search users by name/username within an ecosystem.

    Only returns users who are members of the specified ecosystem.
    """
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

    # Find users matching the query who are members of the ecosystem
    users = (
        db.query(User)
        .join(UserEcosystemMembership)
        .filter(
            UserEcosystemMembership.ecosystem_id == ecosystem_id,
            User.is_active == True,
            or_(
                User.username.ilike(f"%{q}%"),
                User.first_name.ilike(f"%{q}%"),
                User.last_name.ilike(f"%{q}%"),
            ),
        )
        .limit(limit)
        .all()
    )

    return [
        UserSearchResult(
            id=u.id,
            username=u.username,
            display_name=u.display_name,
            avatar_url=u.avatar_url,
            is_verified=u.is_verified,
        )
        for u in users
    ]


@router.get("/{user_id}/audit-log", response_model=ProfileAuditLogResponse)
async def get_profile_audit_log(
    user_id: int,
    limit: int = Query(50, le=200, description="Maximum entries"),
    offset: int = Query(0, description="Number of entries to skip"),
    field_name: Optional[str] = Query(None, description="Filter by field name"),
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Get audit log for user profile (own profile or superuser).

    Returns a history of profile changes for compliance purposes.
    """
    # Users can only view their own audit log unless superuser
    if current_user.id != user_id and not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to view this audit log"
        )

    # Get audit logs
    logs = ProfileAuditService.get_audit_log(
        user_id=user_id,
        db=db,
        limit=limit,
        offset=offset,
        field_name=field_name,
    )

    # Get total count
    total = ProfileAuditService.get_audit_log_count(
        user_id=user_id,
        db=db,
        field_name=field_name,
    )

    # Build response with changed_by usernames
    log_entries = []
    for log in logs:
        changed_by_username = None
        if log.changed_by_user_id:
            changed_by = db.query(User).filter(User.id == log.changed_by_user_id).first()
            if changed_by:
                changed_by_username = changed_by.username

        log_entries.append(ProfileAuditLogEntry(
            id=log.id,
            field_name=log.field_name,
            old_value=log.old_value,
            new_value=log.new_value,
            changed_by_user_id=log.changed_by_user_id,
            changed_by_username=changed_by_username,
            ip_address=log.ip_address,
            created_at=log.created_at,
        ))

    return ProfileAuditLogResponse(logs=log_entries, total=total)


@router.get("/{user_id}/profile-suggestions")
async def get_profile_suggestions(
    user_id: int,
    current_user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Get suggestions for completing the user profile.

    Returns a list of fields that can be filled in to increase profile completeness.
    """
    # Users can only view their own suggestions unless superuser
    if current_user.id != user_id and not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to view profile suggestions"
        )

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    suggestions = ProfileService.get_completion_suggestions(user)

    return {
        "completeness": user.profile_completeness,
        "suggestions": suggestions,
    }
