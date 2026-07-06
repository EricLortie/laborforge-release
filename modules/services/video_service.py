"""
Video service for AI avatar video generation.
Integrates with existing provider management and ecosystem configuration.
Follows the same pattern as VoiceService for consistency.
"""
import logging
import asyncio
from typing import Dict, Any, Optional, List
from modules.database import SessionLocal
from modules.cascading_config import CascadingConfigManager
from modules.video.video_base import VideoRequest, VideoResponse, VideoQuality, VideoFormat, Avatar, Voice
from modules.services.credential_service import UnifiedCredentialService

logger = logging.getLogger(__name__)


class VideoService:
    """
    Video service using HeyGen and other video providers with ecosystem configuration.
    
    This service handles:
    - Ecosystem-level video configuration defaults
    - Agent-level video setting overrides
    - Provider selection and instantiation
    - Cost tracking and budget management
    """
    
    def __init__(self, ecosystem_id: int, db=None):
        self.ecosystem_id = ecosystem_id
        # Pass db to avoid connection leaks in long-running processes
        self.config_manager = CascadingConfigManager(db)
        self._initialized = False
    
    async def _ensure_initialized(self):
        """Initialize video service using existing configuration system."""
        if self._initialized:
            return
        
        try:
            # Get ecosystem settings using existing config system
            settings = self.config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
            
            # Check if video is enabled for this ecosystem
            video_config = settings.get("video_config", {})
            if not video_config:
                logger.warning(f"No video_config found for ecosystem {self.ecosystem_id}, using defaults")
            
            self._initialized = True
            logger.info(f"Video service initialized for ecosystem {self.ecosystem_id}")
            
        except Exception as e:
            logger.error(f"Failed to initialize video service for ecosystem {self.ecosystem_id}: {e}")
            raise
    
    async def generate_video(
        self,
        text: str,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        avatar_id: Optional[str] = None,
        voice_id: Optional[str] = None,
        emotion: Optional[str] = None,
        quality: Optional[str] = None,
        background: Optional[Dict[str, Any]] = None,
        **kwargs
    ) -> Dict[str, Any]:
        """
        Generate video using agent-specific or ecosystem configuration.
        
        Args:
            text: Text to be spoken in the video
            agent_id: Optional agent ID for agent-specific video settings
            conversation_id: Optional conversation ID for tracking
            avatar_id: Optional avatar ID override
            voice_id: Optional voice ID override
            emotion: Optional emotion override (e.g., "Excited", "Friendly", "Serious")
            quality: Optional quality override (e.g., "360p", "720p", "1080p")
            background: Optional background config override
            **kwargs: Additional video generation parameters
            
        Returns:
            Dict with video generation results and metadata
        """
        try:
            await self._ensure_initialized()
            
            # Get video configuration from ecosystem settings
            settings = self.config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
            video_config = settings.get("video_config", {})
            provider_configs = settings.get("provider_configs", {})
            capability_models = settings.get("capability_models", {})
            
            # Determine provider using avatar_video_generation capability
            # Format: "provider_id" (e.g., "heygen", "d-id")
            provider_name = capability_models.get("avatar_video_generation")
            
            # Fallback to video_config for backwards compatibility
            if not provider_name:
                provider_name = video_config.get("default_video_provider", "heygen")
                logger.warning(
                    f"No avatar_video_generation capability configured for ecosystem {self.ecosystem_id}, "
                    f"falling back to video_config.default_video_provider: {provider_name}"
                )
            
            # Use configured defaults or overrides
            # Load defaults from provider_configs (new location) or video_config (fallback)
            provider_config = provider_configs.get(provider_name, {})
            
            if not avatar_id:
                avatar_id = provider_config.get("default_avatar_id") or video_config.get("default_avatar_id")
            
            if not voice_id:
                voice_id = provider_config.get("default_voice_id") or video_config.get("default_voice_id")
            
            if not emotion:
                emotion = video_config.get("default_emotion")
            
            if not quality:
                quality = video_config.get("default_quality", "720p")
            
            if not background:
                background = video_config.get("default_background", {"type": "color", "value": "#FFFFFF"})
            
            # Apply agent-specific video settings if agent_id provided
            if agent_id:
                try:
                    from modules.models import Agent
                    
                    db = SessionLocal()
                    try:
                        agent = db.query(Agent).filter(Agent.id == agent_id).first()
                        if agent and agent.settings and isinstance(agent.settings, dict):
                            agent_video_settings = agent.settings.get("video", {})
                            if agent_video_settings:
                                logger.info(f"Applying agent-specific video settings for agent {agent_id}")
                                # Override with agent-specific settings
                                if agent_video_settings.get("provider"):
                                    provider_name = agent_video_settings["provider"]
                                if agent_video_settings.get("avatar_id"):
                                    avatar_id = agent_video_settings["avatar_id"]
                                if agent_video_settings.get("voice_id"):
                                    voice_id = agent_video_settings["voice_id"]
                                if agent_video_settings.get("emotion"):
                                    emotion = agent_video_settings["emotion"]
                                if agent_video_settings.get("quality"):
                                    quality = agent_video_settings["quality"]
                                if agent_video_settings.get("background"):
                                    background = agent_video_settings["background"]
                    finally:
                        db.close()
                except Exception as e:
                    logger.warning(f"Failed to load agent video settings for agent {agent_id}: {e}")
            
            # Validate required fields
            if not avatar_id:
                raise ValueError("No avatar_id configured. Please configure in video_config or agent settings.")
            
            if not voice_id:
                raise ValueError("No voice_id configured. Please configure in video_config or agent settings.")
            
            # Get provider API key
            db = SessionLocal()
            try:
                credential_service = UnifiedCredentialService(db, self.ecosystem_id)
                api_key = credential_service.get_provider_api_key(provider_name)
                if not api_key:
                    raise ValueError(
                        f"No API key configured for {provider_name}. "
                        "Please add API key in Settings > Provider Configuration."
                    )
            finally:
                db.close()
            
            # Create provider instance
            provider_instance = self._create_provider(
                provider_name=provider_name,
                api_key=api_key,
                provider_config=provider_configs.get(provider_name, {})
            )
            
            # Map quality string to VideoQuality enum
            quality_map = {
                "360p": VideoQuality.LOW,
                "720p": VideoQuality.STANDARD,
                "1080p": VideoQuality.HIGH,
                "4k": VideoQuality.ULTRA
            }
            quality_enum = quality_map.get(quality, VideoQuality.STANDARD)
            
            # Build video request
            video_request = VideoRequest(
                text=text,
                ecosystem_id=self.ecosystem_id,
                agent_id=agent_id,
                conversation_id=conversation_id,
                avatar_id=avatar_id,
                voice_id=voice_id,
                emotion=emotion,
                quality=quality_enum,
                format=VideoFormat.MP4,
                background=background,
                metadata={
                    "provider": provider_name,
                    **kwargs
                }
            )
            
            # Generate video
            logger.info(
                f"[VIDEO] Generating video | provider={provider_name}, avatar={avatar_id}, "
                f"voice={voice_id}, quality={quality}, text_length={len(text)}"
            )
            
            response: VideoResponse = await provider_instance.generate(video_request)
            
            if response.success:
                logger.info(
                    f"[VIDEO] Generation successful | video_id={response.video_id}, "
                    f"status={response.status.value}, estimated_cost=${response.estimated_cost_usd or 0:.4f}"
                )
            else:
                logger.error(f"[VIDEO] Generation failed | error={response.error_message}")
            
            # Convert VideoResponse to dict for API
            return {
                "success": response.success,
                "video_id": response.video_id,
                "video_url": response.video_url,
                "thumbnail_url": response.thumbnail_url,
                "status": response.status.value,
                "duration_seconds": response.duration_seconds,
                "resolution": response.resolution,
                "error_message": response.error_message,
                "cost_usd": response.cost_usd,
                "estimated_cost_usd": response.estimated_cost_usd,
                "metadata": {
                    "provider": provider_name,
                    "ecosystem_id": self.ecosystem_id,
                    "agent_id": agent_id,
                    "conversation_id": conversation_id,
                    **response.metadata
                }
            }
            
        except Exception as e:
            logger.error(f"Video generation error: {e}", exc_info=True)
            return {
                "success": False,
                "error_message": str(e),
                "metadata": {
                    "provider": provider_name if 'provider_name' in locals() else "unknown",
                    "ecosystem_id": self.ecosystem_id
                }
            }
    
    async def get_video_status(self, video_id: str, provider: Optional[str] = None) -> Dict[str, Any]:
        """
        Get video generation status.
        
        Args:
            video_id: The video ID to check
            provider: Optional provider name (defaults to ecosystem default)
            
        Returns:
            Dict with video status and details
        """
        try:
            await self._ensure_initialized()
            
            # Get configuration
            settings = self.config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
            video_config = settings.get("video_config", {})
            provider_configs = settings.get("provider_configs", {})
            
            # Determine provider
            provider_name = provider or video_config.get("default_video_provider", "heygen")
            
            # Get API key
            db = SessionLocal()
            try:
                credential_service = UnifiedCredentialService(db, self.ecosystem_id)
                api_key = credential_service.get_provider_api_key(provider_name)
                if not api_key:
                    raise ValueError(f"No API key configured for {provider_name}")
            finally:
                db.close()
            
            # Create provider and check status
            provider_instance = self._create_provider(
                provider_name=provider_name,
                api_key=api_key,
                provider_config=provider_configs.get(provider_name, {})
            )
            
            response: VideoResponse = await provider_instance.get_status(video_id)
            
            return {
                "success": response.success,
                "video_id": response.video_id,
                "video_url": response.video_url,
                "thumbnail_url": response.thumbnail_url,
                "status": response.status.value,
                "duration_seconds": response.duration_seconds,
                "resolution": response.resolution,
                "cost_usd": response.cost_usd,
                "error_message": response.error_message,
                "metadata": response.metadata
            }
            
        except Exception as e:
            logger.error(f"Error getting video status: {e}")
            return {
                "success": False,
                "error_message": str(e)
            }
    
    async def list_avatars(self, provider: Optional[str] = None) -> List[Avatar]:
        """
        List available avatars from the video provider.
        
        Args:
            provider: Optional provider name (defaults to ecosystem default)
            
        Returns:
            List of Avatar objects
        """
        try:
            await self._ensure_initialized()
            
            # Get configuration
            settings = self.config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
            video_config = settings.get("video_config", {})
            provider_configs = settings.get("provider_configs", {})
            
            # Determine provider
            provider_name = provider or video_config.get("default_video_provider", "heygen")
            
            # Get API key
            db = SessionLocal()
            try:
                credential_service = UnifiedCredentialService(db, self.ecosystem_id)
                api_key = credential_service.get_provider_api_key(provider_name)
                if not api_key:
                    raise ValueError(f"No API key configured for {provider_name}")
            finally:
                db.close()
            
            # Create provider and list avatars
            provider_instance = self._create_provider(
                provider_name=provider_name,
                api_key=api_key,
                provider_config=provider_configs.get(provider_name, {})
            )
            
            avatars = await provider_instance.list_avatars()
            logger.info(f"[VIDEO] Listed {len(avatars)} avatars from {provider_name}")
            
            return avatars
            
        except Exception as e:
            logger.error(f"Error listing avatars: {e}")
            return []
    
    async def list_voices(self, provider: Optional[str] = None) -> List[Voice]:
        """
        List available voices from the video provider.
        
        Args:
            provider: Optional provider name (defaults to ecosystem default)
            
        Returns:
            List of Voice objects
        """
        try:
            await self._ensure_initialized()
            
            # Get configuration
            settings = self.config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
            video_config = settings.get("video_config", {})
            provider_configs = settings.get("provider_configs", {})
            
            # Determine provider
            provider_name = provider or video_config.get("default_video_provider", "heygen")
            
            # Get API key
            db = SessionLocal()
            try:
                credential_service = UnifiedCredentialService(db, self.ecosystem_id)
                api_key = credential_service.get_provider_api_key(provider_name)
                if not api_key:
                    raise ValueError(f"No API key configured for {provider_name}")
            finally:
                db.close()
            
            # Create provider and list voices
            provider_instance = self._create_provider(
                provider_name=provider_name,
                api_key=api_key,
                provider_config=provider_configs.get(provider_name, {})
            )
            
            voices = await provider_instance.list_voices()
            logger.info(f"[VIDEO] Listed {len(voices)} voices from {provider_name}")
            
            return voices
            
        except Exception as e:
            logger.error(f"Error listing voices: {e}")
            return []
    
    def _create_provider(self, provider_name: str, api_key: str, provider_config: Dict[str, Any]):
        """
        Create a video provider instance.
        
        Args:
            provider_name: Name of the provider (e.g., "heygen")
            api_key: API key for the provider
            provider_config: Provider configuration dict
            
        Returns:
            VideoProvider instance
        """
        if provider_name.lower() == "heygen":
            from modules.video.heygen_provider import HeyGenVideoProvider
            
            base_url = provider_config.get("connection_config", {}).get("base_url", "https://api.heygen.com")
            timeout = provider_config.get("connection_config", {}).get("timeout", 300)
            
            return HeyGenVideoProvider(
                ecosystem_id=self.ecosystem_id,
                api_key=api_key,
                base_url=base_url,
                timeout=timeout
            )
        else:
            raise ValueError(f"Unsupported video provider: {provider_name}")
    
    async def close(self) -> None:
        """Clean up resources."""
        self._initialized = False
        logger.info(f"Video service closed for ecosystem {self.ecosystem_id}")


