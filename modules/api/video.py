"""
Video Generation API

REST API endpoints for AI avatar video generation using VideoService.
Supports ecosystem defaults and agent-specific overrides.
"""
import logging
from typing import Dict, Any, Optional, List
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from modules.api.auth import current_active_user
from modules.api.agents import get_current_ecosystem_id, require_ecosystem_membership
from modules.models import User
from modules.services.video_service import VideoService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/video", tags=["video"])


# Request/Response Models
class VideoGenerationRequest(BaseModel):
    """Request model for video generation"""
    text: str = Field(..., description="Text to be spoken in the video", min_length=1)
    agent_id: Optional[int] = Field(None, description="Agent ID for agent-specific settings")
    conversation_id: Optional[int] = Field(None, description="Conversation ID for tracking")
    avatar_id: Optional[str] = Field(None, description="Override avatar ID")
    voice_id: Optional[str] = Field(None, description="Override voice ID")
    emotion: Optional[str] = Field(None, description="Emotion (Excited, Friendly, Serious, Soothing, Broadcaster)")
    quality: Optional[str] = Field(None, description="Quality (360p, 720p, 1080p, 4k)")
    background: Optional[Dict[str, Any]] = Field(None, description="Background configuration")
    
    class Config:
        json_schema_extra = {
            "example": {
                "text": "Hello! Welcome to our AI-powered video generation service.",
                "agent_id": 1,
                "avatar_id": "Daisy-inskirt-20220818",
                "voice_id": "2d5b0e6cf36f460aa7fc47e3eee4ba54",
                "emotion": "Friendly",
                "quality": "720p"
            }
        }


class VideoStatusRequest(BaseModel):
    """Request model for video status check"""
    video_id: str = Field(..., description="Video ID to check status")
    provider: Optional[str] = Field(None, description="Provider name (defaults to ecosystem default)")


# Endpoints
@router.post("/generate")
async def generate_video(
    request: VideoGenerationRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """
    Generate an AI avatar video with text-to-speech.
    
    Uses ecosystem-level defaults from video_config and applies agent-specific
    overrides if agent_id is provided.
    
    Args:
        request: Video generation request
        ecosystem_id: Current ecosystem ID
        user: Current authenticated user
        
    Returns:
        Dict with video generation results including video_id, status, cost estimate
    """
    try:
        logger.info(
            f"[API] Video generation request | ecosystem={ecosystem_id}, "
            f"user={user.id}, agent={request.agent_id}, text_length={len(request.text)}"
        )
        
        # Check ecosystem membership
        if not user.is_superuser:
            require_ecosystem_membership(user, ecosystem_id)
        
        # Create video service
        video_service = VideoService(ecosystem_id)
        
        # Generate video
        result = await video_service.generate_video(
            text=request.text,
            agent_id=request.agent_id,
            conversation_id=request.conversation_id,
            avatar_id=request.avatar_id,
            voice_id=request.voice_id,
            emotion=request.emotion,
            quality=request.quality,
            background=request.background
        )
        
        if result["success"]:
            logger.info(
                f"[API] Video generation successful | video_id={result['video_id']}, "
                f"status={result['status']}, estimated_cost=${result.get('estimated_cost_usd', 0):.4f}"
            )
        else:
            logger.error(f"[API] Video generation failed | error={result['error_message']}")
        
        return result
        
    except ValueError as e:
        logger.error(f"[API] Video generation validation error: {e}")
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"[API] Video generation error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Video generation failed")


@router.post("/status")
async def get_video_status(
    request: VideoStatusRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """
    Get video generation status and details.
    
    Args:
        request: Status request with video_id
        ecosystem_id: Current ecosystem ID
        user: Current authenticated user
        
    Returns:
        Dict with video status, URL (if completed), and metadata
    """
    try:
        logger.info(
            f"[API] Video status check | ecosystem={ecosystem_id}, "
            f"user={user.id}, video_id={request.video_id}"
        )
        
        # Check ecosystem membership
        if not user.is_superuser:
            require_ecosystem_membership(user, ecosystem_id)
        
        # Create video service
        video_service = VideoService(ecosystem_id)
        
        # Get status
        result = await video_service.get_video_status(
            video_id=request.video_id,
            provider=request.provider
        )
        
        return result
        
    except Exception as e:
        logger.error(f"[API] Video status check error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Status check failed")


@router.get("/avatars")
async def list_avatars(
    provider: Optional[str] = None,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """
    List available avatars from the video provider.
    
    Fetches avatars dynamically from the provider API (e.g., HeyGen v2/avatars).
    
    Args:
        provider: Optional provider name (defaults to ecosystem default)
        ecosystem_id: Current ecosystem ID
        user: Current authenticated user
        
    Returns:
        List of avatar objects with id, name, preview_url, etc.
    """
    try:
        logger.info(
            f"[API] List avatars | ecosystem={ecosystem_id}, "
            f"user={user.id}, provider={provider}"
        )
        
        # Check ecosystem membership
        if not user.is_superuser:
            require_ecosystem_membership(user, ecosystem_id)
        
        # Create video service
        video_service = VideoService(ecosystem_id)
        
        # List avatars
        avatars = await video_service.list_avatars(provider=provider)
        
        # Convert Avatar objects to dicts
        avatar_list = [
            {
                "avatar_id": a.avatar_id,
                "name": a.name,
                "description": a.description,
                "preview_url": a.preview_url,
                "type": a.type,
                "supports_emotions": a.supports_emotions,
                "available_poses": a.available_poses,
                "provider": a.provider
            }
            for a in avatars
        ]
        
        logger.info(f"[API] Listed {len(avatar_list)} avatars")
        
        return {
            "avatars": avatar_list,
            "count": len(avatar_list),
            "provider": provider or "default"
        }
        
    except Exception as e:
        logger.error(f"[API] List avatars error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to list avatars")


@router.get("/voices")
async def list_voices(
    provider: Optional[str] = None,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """
    List available voices from the video provider.
    
    Fetches voices dynamically from the provider API (e.g., HeyGen v2/voices).
    
    Args:
        provider: Optional provider name (defaults to ecosystem default)
        ecosystem_id: Current ecosystem ID
        user: Current authenticated user
        
    Returns:
        List of voice objects with id, name, language, gender, etc.
    """
    try:
        logger.info(
            f"[API] List voices | ecosystem={ecosystem_id}, "
            f"user={user.id}, provider={provider}"
        )
        
        # Check ecosystem membership
        if not user.is_superuser:
            require_ecosystem_membership(user, ecosystem_id)
        
        # Create video service
        video_service = VideoService(ecosystem_id)
        
        # List voices
        voices = await video_service.list_voices(provider=provider)
        
        # Convert Voice objects to dicts
        voice_list = [
            {
                "voice_id": v.voice_id,
                "name": v.name,
                "language": v.language,
                "gender": v.gender,
                "preview_url": v.preview_url,
                "emotions_supported": v.emotions_supported,
                "provider": v.provider
            }
            for v in voices
        ]
        
        logger.info(f"[API] Listed {len(voice_list)} voices")
        
        return {
            "voices": voice_list,
            "count": len(voice_list),
            "provider": provider or "default"
        }
        
    except Exception as e:
        logger.error(f"[API] List voices error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to list voices")


@router.post("/test")
async def test_video_generation(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """
    Test video generation with ecosystem defaults.
    
    Generates a short test video using the ecosystem's configured defaults.
    Useful for validating provider configuration and API keys.
    
    Args:
        ecosystem_id: Current ecosystem ID
        user: Current authenticated user
        
    Returns:
        Dict with test video generation results
    """
    try:
        logger.info(
            f"[API] Test video generation | ecosystem={ecosystem_id}, user={user.id}"
        )
        
        # Check ecosystem membership
        if not user.is_superuser:
            require_ecosystem_membership(user, ecosystem_id)
        
        # Create video service
        video_service = VideoService(ecosystem_id)
        
        # Generate test video
        result = await video_service.generate_video(
            text="This is a test video to verify the video generation configuration. "
                 "If you can see this video, everything is working correctly!"
        )
        
        if result["success"]:
            logger.info(
                f"[API] Test video successful | video_id={result['video_id']}"
            )
        else:
            logger.error(f"[API] Test video failed | error={result['error_message']}")
        
        return result
        
    except Exception as e:
        logger.error(f"[API] Test video error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Test failed")


