"""
Internal API endpoints for Human Interaction MCP Server

Provides agent-to-human workflow capabilities including:
- Contacting human users
- User discovery and lookup
- Profile access
- Ecosystem member listing
"""

from fastapi import APIRouter, Depends, HTTPException, Header, status
from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any
from sqlalchemy.orm import Session
from modules.database import get_db
from modules.api.internal_auth import verify_internal_jwt
from modules.models import User, UserEcosystemMembership, Agent, Notification
from modules.services.notification_service import NotificationService
from modules.constants import UserEcosystemRole
from datetime import datetime
import logging

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/internal/human-interaction", tags=["internal"])


# ============================================================================
# Request/Response Models
# ============================================================================

class ContactHumanRequest(BaseModel):
    """Request to contact a human user."""
    user_identifier: str = Field(
        ..., 
        description=(
            "Who to contact. Supports: "
            "'superadmin' (platform superuser), "
            "'admin'/'ecosystem_admin' (ecosystem admin), "
            "'owner'/'ecosystem_owner' (ecosystem owner), "
            "'creator' (agent's creator), "
            "email address, or numeric user_id. "
            "Falls back to best available if not found."
        )
    )
    message: str = Field(..., min_length=10)
    subject: Optional[str] = None
    priority: str = Field("normal", pattern="^(low|normal|high|urgent)$")
    requires_response: bool = False


class ContactHumanResponse(BaseModel):
    """Response from contacting a human."""
    success: bool
    user_id: Optional[int]
    user_email: Optional[str]
    user_name: Optional[str]
    notification_id: Optional[int]
    status: str
    message: str


class FindUserResponse(BaseModel):
    """Response from finding a user."""
    found: bool
    users: List[Dict[str, Any]]
    count: int
    message: str


class ListMembersResponse(BaseModel):
    """Response from listing ecosystem members."""
    success: bool
    members: List[Dict[str, Any]]
    count: int
    message: str


class UserProfileResponse(BaseModel):
    """Response with user profile."""
    found: bool
    user: Optional[Dict[str, Any]]
    message: str


# ============================================================================
# Internal Endpoints
# ============================================================================

@router.post("/contact-human", response_model=ContactHumanResponse)
async def contact_human(
    request: ContactHumanRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Contact a human user from an agent.
    
    Supports multiple user_identifier types:
    - "superadmin": Platform superuser (highest level)
    - "admin" or "ecosystem_admin": Admin of current ecosystem
    - "owner" or "ecosystem_owner": Owner of current ecosystem  
    - "creator": User who created the calling agent
    - email address: Direct email lookup
    - user ID: Numeric user ID
    
    Cascading fallback: If specified user not found, tries to find best alternative.
    
    Internal endpoint for Human Interaction MCP Server.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
        agent_id = jwt_payload.get("agent_id")
        
        # Get agent info
        agent = db.query(Agent).filter(Agent.id == agent_id).first() if agent_id else None
        agent_name = agent.name if agent else "System Agent"
        
        # User lookup with cascading fallbacks
        user = None
        lookup_method = None
        identifier_lower = request.user_identifier.lower().strip()
        
        # === PRIMARY LOOKUPS ===
        
        if identifier_lower == "superadmin":
            # Find any superuser
            user = db.query(User).filter(User.is_superuser == True).first()
            lookup_method = "superadmin"
            
        elif identifier_lower in ("admin", "ecosystem_admin"):
            # Find admin of current ecosystem
            admin_membership = db.query(UserEcosystemMembership).filter(
                UserEcosystemMembership.ecosystem_id == ecosystem_id,
                UserEcosystemMembership.role.in_(UserEcosystemRole.admin_roles())
            ).first()
            if admin_membership:
                user = db.query(User).filter(User.id == admin_membership.user_id).first()
            lookup_method = "ecosystem_admin"
            
        elif identifier_lower in ("owner", "ecosystem_owner"):
            # Find owner of current ecosystem
            owner_membership = db.query(UserEcosystemMembership).filter(
                UserEcosystemMembership.ecosystem_id == ecosystem_id,
                UserEcosystemMembership.role == UserEcosystemRole.OWNER
            ).first()
            if owner_membership:
                user = db.query(User).filter(User.id == owner_membership.user_id).first()
            lookup_method = "ecosystem_owner"
            
        elif identifier_lower == "creator":
            # Find user who created the calling agent
            if agent and agent.created_by_user_id:
                user = db.query(User).filter(User.id == agent.created_by_user_id).first()
            lookup_method = "agent_creator"
            
        elif "@" in request.user_identifier:
            # Email lookup
            user = db.query(User).filter(User.email == request.user_identifier).first()
            lookup_method = "email"
            
        else:
            # Try as user ID
            try:
                user_id = int(request.user_identifier)
                user = db.query(User).filter(User.id == user_id).first()
                lookup_method = "user_id"
            except ValueError:
                lookup_method = "unknown"
        
        # === CASCADING FALLBACKS ===
        # If primary lookup failed, try to find ANY appropriate human
        
        fallback_used = None
        if not user:
            logger.warning(
                f"Primary lookup failed for '{request.user_identifier}' (method: {lookup_method}). "
                f"Attempting fallback for ecosystem {ecosystem_id}..."
            )
            
            # Fallback 1: Try ecosystem admin
            if lookup_method not in ("ecosystem_admin", "ecosystem_owner"):
                admin_membership = db.query(UserEcosystemMembership).filter(
                    UserEcosystemMembership.ecosystem_id == ecosystem_id,
                    UserEcosystemMembership.role.in_(UserEcosystemRole.admin_roles())
                ).first()
                if admin_membership:
                    user = db.query(User).filter(User.id == admin_membership.user_id).first()
                    fallback_used = "ecosystem_admin"
            
            # Fallback 2: Try any superuser
            if not user and lookup_method != "superadmin":
                user = db.query(User).filter(User.is_superuser == True).first()
                if user:
                    fallback_used = "superadmin"
            
            # Fallback 3: Try any active user in ecosystem
            if not user:
                any_membership = db.query(UserEcosystemMembership).filter(
                    UserEcosystemMembership.ecosystem_id == ecosystem_id
                ).first()
                if any_membership:
                    user = db.query(User).filter(
                        User.id == any_membership.user_id,
                        User.is_active == True
                    ).first()
                    if user:
                        fallback_used = "ecosystem_member"
        
        # Log diagnostics for debugging
        if fallback_used:
            logger.info(
                f"Used fallback '{fallback_used}' to find user {user.email if user else 'None'} "
                f"(original request: {request.user_identifier})"
            )
        
        if not user:
            # Provide detailed error for debugging
            total_users = db.query(User).count()
            superusers = db.query(User).filter(User.is_superuser == True).count()
            ecosystem_members = db.query(UserEcosystemMembership).filter(
                UserEcosystemMembership.ecosystem_id == ecosystem_id
            ).count()
            
            detail = (
                f"User not found: {request.user_identifier} (lookup: {lookup_method}). "
                f"Stats: {total_users} total users, {superusers} superusers, "
                f"{ecosystem_members} members in ecosystem {ecosystem_id}. "
                f"All fallbacks exhausted."
            )
            logger.error(detail)
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=detail
            )
        
        # Check if user is in ecosystem (unless they're superadmin)
        if not user.is_superuser:
            membership = db.query(UserEcosystemMembership).filter(
                UserEcosystemMembership.user_id == user.id,
                UserEcosystemMembership.ecosystem_id == ecosystem_id
            ).first()
            
            if not membership:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"User {user.email} is not a member of this ecosystem"
                )
        
        # Create notification using NotificationService (handles delivery automatically)
        subject = request.subject or f"Message from {agent_name}"
        
        # Create notification using NotificationService (handles delivery automatically)
        try:
            notification_service = NotificationService(db, ecosystem_id)
            notification = await notification_service.create_notification(
                user_id=user.id,
                agent_id=agent_id,
                notification_type="agent_contact",
                title=subject,
                message=request.message,
                priority=request.priority or "normal",
                data={
                    "agent_id": agent_id,
                    "agent_name": agent_name,
                    "requires_response": request.requires_response,
                    "contact_type": "proactive"
                }
            )
        except Exception as e:
            logger.error(f"Failed to create notification via service: {e}", exc_info=True)
            # Fallback: create notification directly if service fails
            category = NotificationService(db, ecosystem_id)._get_category_from_type("agent_contact")
            notification = Notification(
                user_id=user.id,
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                type="agent_contact",
                category=category,
                priority=request.priority or "normal",
                title=subject,
                message=request.message,
                data={
                    "agent_id": agent_id,
                    "agent_name": agent_name,
                    "requires_response": request.requires_response,
                    "contact_type": "proactive"
                }
            )
            db.add(notification)
            db.commit()
            db.refresh(notification)
        
        logger.info(
            f"Agent {agent_id} contacted user {user.id} ({user.email}) "
            f"via notification {notification.id}"
        )
        
        return ContactHumanResponse(
            success=True,
            user_id=user.id,
            user_email=user.email,
            user_name=f"{user.first_name} {user.last_name}".strip() or user.username,
            notification_id=notification.id,
            status="sent",
            message=f"Successfully contacted {user.email}"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to contact human: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to contact human"
        )


@router.get("/find-user", response_model=FindUserResponse)
async def find_user(
    search_type: str,
    search_value: str,
    return_all: bool = False,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Find users by various criteria.
    
    Internal endpoint for Human Interaction MCP Server.
    """
    try:
        from sqlalchemy import or_, func
        
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
        agent_id = jwt_payload.get("agent_id")
        
        # Check if agent is system agent (cross-ecosystem access)
        is_platform_agent = False
        if agent_id:
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            if agent and agent.is_platform_agent:
                is_platform_agent = True
        
        # Build query based on search type
        query = db.query(User)
        
        if search_type == "role":
            # Find by role in ecosystem
            query = query.join(UserEcosystemMembership).filter(
                UserEcosystemMembership.role == search_value
            )
            if not is_platform_agent:
                query = query.filter(UserEcosystemMembership.ecosystem_id == ecosystem_id)
        
        elif search_type == "email":
            query = query.filter(User.email == search_value)
        
        elif search_type == "name":
            # Fuzzy search on first_name, last_name, username
            pattern = f"%{search_value}%"
            query = query.filter(
                or_(
                    func.lower(User.first_name).like(func.lower(pattern)),
                    func.lower(User.last_name).like(func.lower(pattern)),
                    func.lower(User.username).like(func.lower(pattern))
                )
            )
            if not is_platform_agent:
                query = query.join(UserEcosystemMembership).filter(
                    UserEcosystemMembership.ecosystem_id == ecosystem_id
                )
        
        elif search_type == "id":
            try:
                user_id = int(search_value)
                query = query.filter(User.id == user_id)
            except ValueError:
                return FindUserResponse(
                    found=False,
                    users=[],
                    count=0,
                    message=f"Invalid user ID: {search_value}"
                )
        
        elif search_type == "any":
            # Search across all fields
            pattern = f"%{search_value}%"
            query = query.filter(
                or_(
                    User.email.like(pattern),
                    func.lower(User.first_name).like(func.lower(pattern)),
                    func.lower(User.last_name).like(func.lower(pattern)),
                    func.lower(User.username).like(func.lower(pattern))
                )
            )
            if not is_platform_agent:
                query = query.join(UserEcosystemMembership).filter(
                    UserEcosystemMembership.ecosystem_id == ecosystem_id
                )
        
        else:
            return FindUserResponse(
                found=False,
                users=[],
                count=0,
                message=f"Invalid search type: {search_type}"
            )
        
        # Execute query
        if return_all:
            users = query.limit(50).all()  # Cap at 50 for safety
        else:
            user = query.first()
            users = [user] if user else []
        
        # Format results
        user_list = []
        for user in users:
            user_list.append({
                "user_id": user.id,
                "email": user.email,
                "username": user.username,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "display_name": f"{user.first_name} {user.last_name}".strip() or user.username,
                "is_superuser": user.is_superuser,
                "is_active": user.is_active
            })
        
        return FindUserResponse(
            found=len(user_list) > 0,
            users=user_list,
            count=len(user_list),
            message=f"Found {len(user_list)} user(s)" if user_list else "No users found"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to find user: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to find user"
        )


@router.get("/list-members", response_model=ListMembersResponse)
async def list_members(
    role_filter: Optional[str] = None,
    include_details: bool = False,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    List all members in an ecosystem.
    
    Internal endpoint for Human Interaction MCP Server.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
        
        # Query ecosystem members
        query = db.query(User).join(UserEcosystemMembership).filter(
            UserEcosystemMembership.ecosystem_id == ecosystem_id
        )
        
        # Apply role filter if provided
        if role_filter:
            query = query.filter(UserEcosystemMembership.role == role_filter)
        
        members = query.all()
        
        # Format results
        member_list = []
        for user in members:
            membership = db.query(UserEcosystemMembership).filter(
                UserEcosystemMembership.user_id == user.id,
                UserEcosystemMembership.ecosystem_id == ecosystem_id
            ).first()
            
            member_data = {
                "user_id": user.id,
                "email": user.email,
                "username": user.username,
                "display_name": f"{user.first_name} {user.last_name}".strip() or user.username,
                "role": membership.role if membership else "member",
                "is_active": user.is_active
            }
            
            # Include detailed info if requested
            if include_details:
                member_data.update({
                    "first_name": user.first_name,
                    "last_name": user.last_name,
                    "is_superuser": user.is_superuser,
                    "joined_at": membership.joined_at.isoformat() if membership and membership.joined_at else None
                })
            
            member_list.append(member_data)
        
        return ListMembersResponse(
            success=True,
            members=member_list,
            count=len(member_list),
            message=f"Found {len(member_list)} member(s) in ecosystem"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to list members: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to list members"
        )


@router.get("/user-profile/{user_id}", response_model=UserProfileResponse)
async def get_user_profile(
    user_id: int,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Get detailed user profile.
    
    Internal endpoint for Human Interaction MCP Server.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
        
        # Get user
        user = db.query(User).filter(User.id == user_id).first()
        
        if not user:
            return UserProfileResponse(
                found=False,
                user=None,
                message=f"User {user_id} not found"
            )
        
        # Check ecosystem membership (unless superuser)
        if not user.is_superuser:
            membership = db.query(UserEcosystemMembership).filter(
                UserEcosystemMembership.user_id == user_id,
                UserEcosystemMembership.ecosystem_id == ecosystem_id
            ).first()
            
            if not membership:
                return UserProfileResponse(
                    found=False,
                    user=None,
                    message=f"User {user_id} is not a member of this ecosystem"
                )
        
        # Get membership details
        membership = db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == user_id,
            UserEcosystemMembership.ecosystem_id == ecosystem_id
        ).first()
        
        # Build profile
        profile = {
            "user_id": user.id,
            "email": user.email,
            "username": user.username,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "display_name": f"{user.first_name} {user.last_name}".strip() or user.username,
            "is_superuser": user.is_superuser,
            "is_active": user.is_active,
            "role": membership.role if membership else None,
            "joined_at": membership.joined_at.isoformat() if membership and membership.joined_at else None,
            "created_at": user.created_at.isoformat() if hasattr(user, 'created_at') and user.created_at else None
        }
        
        return UserProfileResponse(
            found=True,
            user=profile,
            message=f"Retrieved profile for {user.email}"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get user profile: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get user profile"
        )

