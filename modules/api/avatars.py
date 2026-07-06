"""
Avatar API Endpoints

REST API for managing Live2D avatars for agents.
"""

import logging
from fastapi import APIRouter, Depends, HTTPException, status, Body, Request
from sqlalchemy.orm import Session
from sqlalchemy import select, update, delete
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field, ConfigDict

logger = logging.getLogger(__name__)

from modules.database import get_db
from modules.models import Agent, AgentAvatar, EcosystemAvatarLibrary, AvatarGenerationCost
from modules.services.sprite_avatar_service import SpriteAvatarService
from modules.api.auth import current_active_user
from modules.api.access import require_ecosystem_membership
from modules.models import User
from modules.api.dependencies import get_request_ecosystem_id
from modules.services.voice_service import VoiceService
from fastapi.responses import Response


router = APIRouter(prefix="/avatars", tags=["avatars"])


# ============================================================================
# TTS Test Endpoint
# ============================================================================

class TestTTSRequest(BaseModel):
    """Request to generate test TTS audio."""
    text: str = Field(default="This is what I look like", description="Text to convert to speech")


@router.post("/agents/{agent_id}/test-tts")
async def test_tts(
    agent_id: int,
    request: TestTTSRequest,
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Generate test TTS audio for avatar animation testing.
    
    Uses the agent's configured voice settings to generate audio that can be
    used to test wireframe avatar animation without a full conversation.
    """
    if not ecosystem_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ecosystem ID is required"
        )
    
    # Verify agent exists and belongs to ecosystem
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id
    ).first()
    
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found in ecosystem {ecosystem_id}"
        )
    
    try:
        # Initialize voice service
        voice_service = VoiceService(ecosystem_id)
        
        # Generate TTS audio stream
        audio_chunks = []
        try:
            async for chunk in voice_service.generate_tts_stream(
                request.text,
                agent_id=agent_id
            ):
                if chunk:
                    audio_chunks.append(chunk)
        except RuntimeError as stream_error:
            # RuntimeError from voice_service with user-friendly message
            error_msg = str(stream_error)
            logger.error(f"TTS generation error for agent {agent_id}: {stream_error}")
            # Return 400 for configuration errors (voice not found, etc.)
            if 'voice not found' in error_msg.lower() or 'voice configuration' in error_msg.lower():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=error_msg
                )
            # Return 500 for other runtime errors
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=error_msg
            )
        except Exception as stream_error:
            # Catch-all for other exceptions
            error_str = str(stream_error).lower()
            if 'voice_not_found' in error_str or ('404' in error_str and 'voice' in error_str):
                logger.error(f"TTS voice not found for agent {agent_id}: {stream_error}")
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="TTS voice not found. Please configure a valid voice in the agent's voice settings or ecosystem defaults."
                )
            # Re-raise other errors to be caught by outer handler
            raise
        
        if not audio_chunks:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="TTS generation failed: no audio data returned. Check voice configuration."
            )
        
        # Combine all chunks into single audio blob
        audio_blob = b''.join(audio_chunks)
        
        # Return as audio/mpeg response (voice sidecar returns MP3)
        return Response(
            content=audio_blob,
            media_type="audio/mpeg",
            headers={
                "Content-Disposition": f'attachment; filename="test-tts-{agent_id}.mp3"'
            }
        )
        
    except HTTPException:
        # Re-raise HTTP exceptions (like the voice_not_found one above)
        raise
    except Exception as e:
        logger.error(f"TTS test generation failed for agent {agent_id}: {e}", exc_info=True)
        # Extract more useful error message
        error_detail = str(e)
        if 'voice_not_found' in error_detail or '404' in error_detail:
            error_detail = "TTS voice not found. Please configure a valid voice in agent or ecosystem settings."
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"TTS generation failed: {error_detail}"
        )


# ============================================================================
# Pydantic Models
# ============================================================================

class Live2DConfigModel(BaseModel):
    """Live2D-specific configuration."""
    modelId: Optional[str] = Field(default=None, description="ID of the Live2D model from registry")
    customModelUrl: Optional[str] = Field(default=None, description="Custom model URL (overrides modelId)")
    scale: float = Field(default=1.0, ge=0.1, le=3.0, description="Model scale multiplier")
    backgroundColor: str = Field(default="#1a1a2e", description="Background color (hex)")
    position: Dict[str, float] = Field(default_factory=lambda: {"x": 0.5, "y": 0.8}, description="Position as fraction of canvas")
    lipSyncSensitivity: float = Field(default=1.0, ge=0.1, le=3.0, description="Lip sync sensitivity")
    lipSyncSmoothing: float = Field(default=0.5, ge=0, le=0.9, description="Lip sync smoothing")
    idleMotion: Dict[str, Any] = Field(default_factory=lambda: {"enabled": True}, description="Idle motion config")
    expressionMap: Optional[Dict[str, str]] = Field(default=None, description="Map semantic expressions to model expressions")
    preferences: Optional[Dict[str, Any]] = Field(default=None, description="Avatar preferences for auto-matching")

    model_config = ConfigDict(extra="allow")


class AvatarConfigModel(BaseModel):
    """Avatar configuration model."""
    avatar_type: Optional[str] = Field(default=None)  # 'sprite', 'live2d', or 'wireframe'
    expressions: Dict[str, str] = Field(default_factory=dict)
    lip_sync: Dict[str, Any] = Field(default_factory=dict)
    idle_animation: Dict[str, Any] = Field(default_factory=dict)
    position: Dict[str, float] = Field(default_factory=dict)
    face_definition: Optional[Dict[str, Any]] = Field(default=None)  # For wireframe avatars
    # Wireframe-only: additional generation + styling config (expanded "character creator" settings)
    wireframe: Dict[str, Any] = Field(default_factory=dict)
    # Live2D-specific configuration
    live2d: Optional[Live2DConfigModel] = Field(default=None, description="Live2D model configuration")
    avatarPreferences: Optional[Dict[str, Any]] = Field(default=None, description="Agent avatar preferences for auto-matching")

    model_config = ConfigDict(extra="allow")


class AvatarResponse(BaseModel):
    """Avatar response model."""
    id: int
    agent_id: int
    ecosystem_id: int
    model_url: str
    thumbnail_url: Optional[str] = None
    design_type: str
    designed_by_agent: bool
    is_active: bool
    processing_status: str
    avatar_config: Dict[str, Any]
    created_at: str
    
    model_config = ConfigDict(from_attributes=True)
    
    @classmethod
    def from_orm(cls, obj):
        """Custom from_orm to handle datetime conversion."""
        data = {
            'id': obj.id,
            'agent_id': obj.agent_id,
            'ecosystem_id': obj.ecosystem_id,
            'model_url': obj.model_url or "",
            'thumbnail_url': obj.thumbnail_url,
            'design_type': obj.design_type,
            'designed_by_agent': obj.designed_by_agent,
            'is_active': obj.is_active,
            'processing_status': obj.processing_status,
            'avatar_config': dict(obj.avatar_config) if obj.avatar_config else {},
            'created_at': obj.created_at.isoformat() if obj.created_at else ""
        }
        return cls(**data)


class CreateAvatarRequest(BaseModel):
    """Request to create/upload avatar."""
    model_url: str
    design_type: str = "user_uploaded"
    avatar_config: Optional[Dict[str, Any]] = None


class SelfDesignRequest(BaseModel):
    """Request for agent self-design."""
    agent_id: int
    style_preferences: Optional[List[str]] = None
    approval_required: bool = True
    auto_enable: bool = True


class UpdateAvatarRequest(BaseModel):
    """Request to update avatar configuration."""
    avatar_config: Optional[AvatarConfigModel] = None
    is_active: Optional[bool] = None


# ============================================================================
# API Endpoints
# ============================================================================

@router.get("/agents/{agent_id}/avatar", response_model=Optional[AvatarResponse])
def get_agent_avatar(
    agent_id: int,
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Get agent's current active avatar configuration.
    
    Returns the currently active avatar for the agent, or None if no avatar is configured.
    """
    require_ecosystem_membership(db, user, ecosystem_id)
    
    if not ecosystem_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ecosystem ID is required"
        )
    
    # Get active avatar
    avatar = db.query(AgentAvatar).filter(
        AgentAvatar.agent_id == agent_id,
        AgentAvatar.ecosystem_id == ecosystem_id,
        AgentAvatar.is_active == True
    ).first()
    
    if not avatar:
        return None
    
    # Use the same simple pattern as other endpoints
    return AvatarResponse.from_orm(avatar)


@router.get("/agents/{agent_id}/avatars", response_model=List[AvatarResponse])
def list_agent_avatars(
    agent_id: int,
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    List all avatars for an agent (including inactive ones).
    
    Returns avatar history including previous versions and designs.
    """
    require_ecosystem_membership(db, user, ecosystem_id)
    
    if not ecosystem_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ecosystem ID is required"
        )
    
    # Get all avatars
    avatars = db.query(AgentAvatar).filter(
        AgentAvatar.agent_id == agent_id,
        AgentAvatar.ecosystem_id == ecosystem_id
    ).order_by(AgentAvatar.created_at.desc()).all()
    
    # Use the same simple pattern as other endpoints
    return [AvatarResponse.from_orm(avatar) for avatar in avatars]


@router.post("/agents/{agent_id}/avatar", status_code=status.HTTP_201_CREATED)
def create_avatar(
    agent_id: int,
    request: CreateAvatarRequest,
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Create/upload a new avatar for an agent.
    
    This endpoint allows manual upload of Live2D model files.
    """
    require_ecosystem_membership(db, user, ecosystem_id)

    logger.info(f"Creating avatar for agent {agent_id}, ecosystem {ecosystem_id}, request data: {request.model_dump()}")
    
    if not ecosystem_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ecosystem ID is required"
        )
    
    # Verify agent exists
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id
    ).first()
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found in ecosystem {ecosystem_id}"
        )
    
    # Deactivate existing active avatars
    # The constraint uq_active_avatar_per_agent enforces uniqueness on (agent_id, is_active)
    # This means only one avatar can have is_active=True, and only one can have is_active=False
    # To avoid constraint violations, we need to delete existing inactive avatars first
    existing_inactive = db.query(AgentAvatar).filter(
        AgentAvatar.agent_id == agent_id,
        AgentAvatar.ecosystem_id == ecosystem_id,
        AgentAvatar.is_active == False
    ).all()
    
    if existing_inactive:
        # Delete old inactive avatars to make room for the new one
        for old_avatar in existing_inactive:
            db.delete(old_avatar)
        db.flush()  # Flush deletes before updating
    
    # Now deactivate the active avatar(s)
    db.query(AgentAvatar).filter(
        AgentAvatar.agent_id == agent_id,
        AgentAvatar.ecosystem_id == ecosystem_id,
        AgentAvatar.is_active == True
    ).update({"is_active": False}, synchronize_session=False)
    
    db.flush()  # Flush updates before creating new avatar
    
    # Extract avatar_type from config if provided
    avatar_config_dict = request.avatar_config or {}
    avatar_type = avatar_config_dict.get('avatar_type', 'sprite')  # Default to sprite for backward compatibility
    
    # For wireframe avatars, generate face definition if not provided or incomplete
    if avatar_type == 'wireframe':
        existing_face_def = avatar_config_dict.get('face_definition')
        # Check if face_definition is missing or incomplete (missing vertices/edges)
        needs_generation = (
            not existing_face_def or
            not isinstance(existing_face_def, dict) or
            'vertices' not in existing_face_def or
            'edges' not in existing_face_def
        )
        
        if needs_generation:
            from modules.services.wireframe_face_service import generate_random_face
            # Use seed from request if provided, otherwise generate random
            seed = existing_face_def.get('identity_seed') if existing_face_def and isinstance(existing_face_def, dict) else None
            wireframe_cfg = avatar_config_dict.get("wireframe") if isinstance(avatar_config_dict.get("wireframe"), dict) else None
            face_def = generate_random_face(seed=seed, wireframe_config=wireframe_cfg)
            # Convert FaceDefinition to dict
            avatar_config_dict['face_definition'] = {
                "vertices": [
                    {
                        "name": v.name,
                        "base": list(v.base),
                        "noise": list(v.noise),
                        "position": list(v.position)
                    }
                    for v in face_def.vertices
                ],
                "edges": [list(e) for e in face_def.edges],
                "identity_seed": face_def.identity_seed,
                **({"metadata": face_def.metadata} if getattr(face_def, "metadata", None) else {}),
            }
    
    # Create new avatar - following the same simple pattern as other endpoints
    avatar = AgentAvatar(
        agent_id=agent_id,
        ecosystem_id=ecosystem_id,
        avatar_type=avatar_type,
        model_url=request.model_url or "",  # Wireframe doesn't need model_url
        design_type=request.design_type,
        designed_by_agent=False,
        avatar_config=avatar_config_dict,
        is_active=True,
        processing_status="ready",
        created_by_user_id=user.id
    )
    
    try:
        db.add(avatar)
        db.commit()
        db.refresh(avatar)

        # Emit timeline event (best-effort)
        try:
            from modules.timeline.emitters import emit_avatar_event
            emit_avatar_event(db, avatar, event_type="avatar_generated", include_snapshot=False)
        except Exception as e:
            logger.debug("Could not emit timeline event for avatar create: %s", e)
    
        # Return simple response for now
        logger.info(f"Avatar created successfully: {avatar.id}")
        return {
            "id": avatar.id,
            "agent_id": avatar.agent_id,
            "ecosystem_id": avatar.ecosystem_id,
            "model_url": avatar.model_url,
            "design_type": avatar.design_type,
            "is_active": avatar.is_active,
            "processing_status": avatar.processing_status,
            "avatar_config": dict(avatar.avatar_config) if avatar.avatar_config else {},
            "created_at": avatar.created_at.isoformat() if avatar.created_at else None
        }
    except Exception as e:
        db.rollback()
        logger.error(f"Error creating avatar: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create avatar"
        )


@router.post("/agents/{agent_id}/avatar/self-design")
def agent_self_design(
    agent_id: int,
    request: SelfDesignRequest,
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Trigger agent self-design workflow.
    
    The agent will analyze its own persona and generate its visual appearance.
    """
    require_ecosystem_membership(db, user, ecosystem_id)
    
    if not ecosystem_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ecosystem ID is required"
        )
    
    # Execute self-design
    service = SpriteAvatarService(db)
    result = service.execute_self_design(
        agent_id=agent_id,
        ecosystem_id=ecosystem_id,
        style_preferences=request.style_preferences or ["anime", "professional"],
        approval_required=request.approval_required
    )
    
    # If auto-enable and completed, update agent
    if request.auto_enable and result.get("status") == "completed":
        db.query(Agent).filter(Agent.id == agent_id).update({"avatar_enabled": True})
        db.commit()

    return result


class GenerateProfileImageRequest(BaseModel):
    """Request to generate a static profile image for an agent."""
    additional_context: Optional[str] = Field(
        default=None,
        description="Optional additional guidance for the image generation"
    )


@router.post("/agents/{agent_id}/avatar/generate-profile-image")
async def generate_agent_profile_image(
    agent_id: int,
    request: GenerateProfileImageRequest = Body(default=GenerateProfileImageRequest()),
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Generate a static profile image for an agent using AI image generation.

    This is a simpler alternative to the full sprite/Live2D avatar system.
    Uses the ecosystem's style guide to maintain visual consistency.
    The generated image is stored and set as the agent's avatar_url.
    """
    if not ecosystem_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ecosystem ID is required"
        )

    # Get agent
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id
    ).first()

    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found in ecosystem {ecosystem_id}"
        )

    try:
        from modules.cascading_config import CascadingConfigManager
        from modules.content.hero_image import _generate_image_bytes
        from modules.services.image_upload_service import ImageUploadService
        from fastapi import UploadFile
        from io import BytesIO
        from datetime import datetime

        cfg = CascadingConfigManager(db)

        # Get ecosystem style guide
        style_guide = cfg.get_setting(ecosystem_id, "style_guide", default="")
        if style_guide:
            style_guide = f"Style: {style_guide.strip()}"

        # Build agent description from persona/public_description
        agent_description = agent.persona or agent.public_description or f"An AI agent that serves as {agent.name}"

        # Get prompt from template
        prompt = cfg.get_system_prompt_template(
            template_key="avatar.profile_image",
            ecosystem_id=ecosystem_id,
            agent_name=agent.name,
            agent_description=agent_description,
            style_guide=style_guide,
        )

        # Add additional context if provided
        if request.additional_context:
            prompt += f" {request.additional_context}"

        logger.info(f"Generating profile image for agent {agent_id} with prompt: {prompt[:200]}...")

        # Generate image (1024x1024 square for profile images)
        gen_result = await _generate_image_bytes(
            ecosystem_id=ecosystem_id,
            prompt=prompt,
            size="1024x1024",
        )

        if not gen_result:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Image generation failed - no image capability configured or generation error"
            )

        # Upload the generated image
        image_bytes = gen_result["image_bytes"]
        filename = f"avatar_agent_{agent_id}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.png"
        upload_file = UploadFile(
            filename=filename,
            file=BytesIO(image_bytes),
            headers={"content-type": "image/png"}
        )

        image_service = ImageUploadService(db, ecosystem_id)
        upload_result = await image_service.upload_image(
            file=upload_file,
            entity_type="agent",
            entity_id=agent_id,
            image_type="avatar",
            max_size_mb=10,
            user_id=user.id,
            agent_id=None,
        )

        if not upload_result.get("success"):
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to upload generated image"
            )

        avatar_url = upload_result.get("url")

        # Update agent's avatar_url
        agent.avatar_url = avatar_url
        db.commit()

        logger.info(f"Generated profile image for agent {agent_id}: {avatar_url}")

        return {
            "success": True,
            "agent_id": agent_id,
            "avatar_url": avatar_url,
            "generation_model": gen_result.get("litellm_model"),
            "prompt_used": prompt[:500] + "..." if len(prompt) > 500 else prompt,
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error generating profile image for agent {agent_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate profile image"
        )


@router.put("/avatars/{avatar_id}", response_model=AvatarResponse)
def update_avatar(
    avatar_id: int,
    request: UpdateAvatarRequest,
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Update avatar configuration.
    
    Allows updating avatar settings like expressions, lip-sync parameters, etc.
    """
    require_ecosystem_membership(db, user, ecosystem_id)
    
    if not ecosystem_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ecosystem ID is required"
        )
    
    # Get avatar
    avatar = db.query(AgentAvatar).filter(
        AgentAvatar.id == avatar_id,
        AgentAvatar.ecosystem_id == ecosystem_id
    ).first()
    
    if not avatar:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Avatar {avatar_id} not found"
        )
    
    # Update fields
    if request.avatar_config:
        if isinstance(request.avatar_config, dict):
            avatar.avatar_config = request.avatar_config.copy()
        else:
            # Pydantic model - use model_dump() for v2 or dict() for v1
            try:
                avatar.avatar_config = request.avatar_config.model_dump() if hasattr(request.avatar_config, 'model_dump') else request.avatar_config.dict()
            except:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid avatar_config format"
                )
    
    if request.is_active is not None:
        # If activating this avatar, deactivate others for same agent
        if request.is_active:
            db.query(AgentAvatar).filter(
                AgentAvatar.agent_id == avatar.agent_id,
                AgentAvatar.id != avatar_id,
                AgentAvatar.is_active == True
            ).update({"is_active": False}, synchronize_session=False)
        avatar.is_active = request.is_active
    
    db.commit()
    db.refresh(avatar)
    
    # Use the same simple pattern as other endpoints
    # Emit timeline event (best-effort)
    try:
        from modules.timeline.emitters import emit_avatar_event
        event_type = "avatar_activated" if request.is_active else "avatar_updated"
        emit_avatar_event(db, avatar, event_type=event_type, include_snapshot=False)
    except Exception as e:
        logger.debug("Could not emit timeline event for avatar update: %s", e)

    return AvatarResponse.from_orm(avatar)


@router.delete("/avatars/{avatar_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_avatar(
    avatar_id: int,
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Delete an avatar.
    
    Permanently removes the avatar configuration.
    """
    require_ecosystem_membership(db, user, ecosystem_id)
    
    if not ecosystem_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ecosystem ID is required"
        )
    
    # Verify avatar exists
    avatar = db.query(AgentAvatar).filter(
        AgentAvatar.id == avatar_id,
        AgentAvatar.ecosystem_id == ecosystem_id
    ).first()
    
    if not avatar:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Avatar {avatar_id} not found"
        )
    
    # Delete avatar
    db.delete(avatar)
    db.commit()
    
    return None


@router.patch("/agents/{agent_id}/avatar/toggle", response_model=Dict[str, Any])
def toggle_agent_avatar(
    agent_id: int,
    enabled: bool,
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Enable or disable avatar for an agent.
    
    Controls whether the avatar is shown in voice chat.
    """
    require_ecosystem_membership(db, user, ecosystem_id)
    
    if not ecosystem_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ecosystem ID is required"
        )
    
    # Update agent
    db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id
    ).update({"avatar_enabled": enabled})
    db.commit()

    # Emit timeline event for enabling/disabling avatar feature (best-effort)
    try:
        from modules.timeline.emitters import emit_avatar_event
        avatar = db.query(AgentAvatar).filter(
            AgentAvatar.agent_id == agent_id,
            AgentAvatar.ecosystem_id == ecosystem_id,
            AgentAvatar.is_active == True
        ).order_by(AgentAvatar.created_at.desc()).first()
        if avatar:
            emit_avatar_event(
                db,
                avatar,
                event_type="avatar_activated" if enabled else "avatar_updated",
                include_snapshot=False
            )
    except Exception as e:
        logger.debug("Could not emit timeline event for avatar toggle: %s", e)
    
    return {
        "agent_id": agent_id,
        "avatar_enabled": enabled,
        "message": f"Avatar {'enabled' if enabled else 'disabled'} for agent {agent_id}"
    }

