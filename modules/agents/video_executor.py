"""
Video Generation Executor - Unified video generation via MCP and traditional providers.

This module provides a unified interface for video generation, automatically routing
to the configured provider (MCP server or traditional API). It handles video creation,
status polling, error handling, and result normalization.

Architecture:
- Unified executor interface for both MCP and traditional providers
- Automatic provider detection from ecosystem settings
- Async video generation with status polling
- Comprehensive error handling and logging
- Extensible for new providers (D-ID, Runway, etc.)

Usage:
    executor = get_video_executor()
    result = await executor.generate_video(
        ecosystem_id=1,
        text="Welcome to our product!",
        avatar_id="optional_avatar_id",
        voice_id="optional_voice_id"
    )
"""

import asyncio
import logging
import json
import importlib
from typing import Dict, Any, Optional, List
from dataclasses import dataclass, field, asdict
from datetime import datetime

from modules.cascading_config import CascadingConfigManager
from modules.mcp.client_manager import get_mcp_client_manager
from modules.database import SessionLocal
from modules.models import MCPServerInstance, Ecosystem, ProviderModel, VideoGenerationCost

logger = logging.getLogger(__name__)


@dataclass
class VideoResult:
    """
    Result of video generation across all providers.
    
    Attributes:
        video_id: Unique identifier for the generated video
        video_url: URL to access the generated video (None if still processing)
        thumbnail_url: URL to video thumbnail/poster image
        status: Current status ('pending', 'processing', 'complete', 'error')
        provider: Provider identifier (e.g., 'mcp_heygen', 'google_video')
        provider_type: Type of provider ('mcp' or 'traditional')
        duration_seconds: Video duration in seconds
        resolution: Video resolution (e.g., '1080p', '720p')
        error_message: Error description if status is 'error'
        metadata: Additional provider-specific data
        created_at: Timestamp when video generation was initiated
    """
    video_id: str
    video_url: Optional[str] = None
    thumbnail_url: Optional[str] = None
    status: str = "processing"  # pending, processing, complete, error
    provider: str = ""
    provider_type: str = ""  # mcp, traditional
    duration_seconds: Optional[int] = None
    resolution: Optional[str] = None
    error_message: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=datetime.now)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization"""
        result = asdict(self)
        result['created_at'] = self.created_at.isoformat()
        return result


class VideoGenerationError(Exception):
    """Base exception for video generation errors"""
    pass


class VideoProviderNotConfiguredError(VideoGenerationError):
    """Raised when no video provider is configured for the ecosystem"""
    pass


class VideoGenerationTimeoutError(VideoGenerationError):
    """Raised when video generation times out"""
    pass


class VideoGenerationExecutor:
    """
    Unified video generation executor (MCP + traditional providers).
    
    This executor automatically detects the configured video provider for an ecosystem
    and routes video generation requests appropriately. It handles MCP servers
    (e.g., HeyGen) and traditional Python-based providers (e.g., Google, Runway).
    
    Features:
    - Automatic provider detection from ecosystem settings
    - MCP server integration via MCPClientManager
    - Traditional provider dynamic loading
    - Async status polling for long-running generations
    - Comprehensive error handling and retry logic
    - Structured logging for debugging
    
    Example:
        executor = VideoGenerationExecutor()
        result = await executor.generate_video(
            ecosystem_id=1,
            text="Introduce our new product features",
            avatar_id="professional_male",
            voice_id="en-US-neural"
        )
        
        if result.status == "complete":
            print(f"Video ready: {result.video_url}")
        elif result.status == "error":
            print(f"Error: {result.error_message}")
    """
    
    def __init__(self, db=None):
        """Initialize the video generation executor."""
        # Pass db to avoid connection leaks in long-running processes
        self.config_manager = CascadingConfigManager(db)
        self.mcp_manager = get_mcp_client_manager()
        logger.info("VideoGenerationExecutor initialized")
    
    async def generate_video(
        self,
        ecosystem_id: int,
        text: str,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        avatar_id: Optional[str] = None,
        voice_id: Optional[str] = None,
        title: Optional[str] = None,
        **kwargs
    ) -> VideoResult:
        """
        Generate video using the configured provider for the ecosystem.
        
        This method automatically detects whether to use an MCP server or traditional
        provider based on ecosystem configuration and routes the request appropriately.
        After successful generation, it logs costs to the database.
        
        Args:
            ecosystem_id: ID of the ecosystem making the request
            text: Text content for the video (script/narration)
            agent_id: Optional agent ID for tracking
            conversation_id: Optional conversation ID for context
            avatar_id: Optional avatar identifier (provider-specific)
            voice_id: Optional voice identifier (provider-specific)
            title: Optional video title (defaults to truncated text)
            **kwargs: Additional provider-specific parameters
            
        Returns:
            VideoResult with video details and status
            
        Raises:
            VideoProviderNotConfiguredError: No video provider configured
            VideoGenerationError: Video generation failed
            VideoGenerationTimeoutError: Video generation timed out
            
        Example:
            result = await executor.generate_video(
                ecosystem_id=1,
                text="Welcome to our platform!",
                avatar_id="professional_female",
                voice_id="en-US-Aria"
            )
        """
        logger.info(
            "Starting video generation for ecosystem %d (agent=%s, conversation=%s)",
            ecosystem_id, agent_id, conversation_id
        )
        
        try:
            # Get video provider configuration
            video_config = self._get_video_config(ecosystem_id)
            
            if not video_config:
                raise VideoProviderNotConfiguredError(
                    f"No video provider configured for ecosystem {ecosystem_id}. "
                    "Please configure a video provider in Settings > Model Configuration."
                )
            
            provider_type = video_config.get("provider_type")
            provider_id = video_config.get("provider")
            
            logger.info(
                "Using video provider: %s (type: %s) for text: %s",
                provider_id, provider_type, text[:100]
            )
            
            # Route to appropriate provider
            if provider_type == "mcp":
                result = await self._generate_via_mcp(
                    video_config, text, agent_id, conversation_id,
                    avatar_id, voice_id, title, **kwargs
                )
            elif provider_type == "traditional":
                result = await self._generate_via_traditional(
                    video_config, text, agent_id, conversation_id,
                    avatar_id, voice_id, title, **kwargs
                )
            else:
                raise VideoGenerationError(f"Unknown provider type: {provider_type}")
            
            logger.info(
                "Video generation completed: video_id=%s, status=%s, provider=%s",
                result.video_id, result.status, result.provider
            )
            
            # LOG COST (if video generation successful)
            if result.status == "complete":
                await self._log_video_cost(
                    result=result,
                    ecosystem_id=ecosystem_id,
                    agent_id=agent_id,
                    conversation_id=conversation_id
                )
            
            return result
            
        except Exception as e:
            logger.error(
                "Video generation failed for ecosystem %d: %s",
                ecosystem_id, str(e), exc_info=True
            )
            
            # Return error result instead of raising
            return VideoResult(
                video_id="error",
                status="error",
                provider=video_config.get("provider", "unknown") if video_config else "unknown",
                provider_type=video_config.get("provider_type", "unknown") if video_config else "unknown",
                error_message=str(e),
                metadata={"exception_type": type(e).__name__}
            )
    
    def _get_video_config(self, ecosystem_id: int) -> Optional[Dict[str, Any]]:
        """
        Get video provider configuration for ecosystem.
        
        Args:
            ecosystem_id: ID of the ecosystem
            
        Returns:
            Video provider configuration dict or None if not configured
        """
        try:
            # First, try cascading config
            settings = self.config_manager.get_all_settings_for_ecosystem(ecosystem_id)
            video_config = settings.get("default_models", {}).get("video_generation")
            
            if video_config:
                logger.debug("Found video config from cascading config: %s", video_config)
                return video_config
            
            # Fallback: Check database directly
            db = SessionLocal()
            try:
                ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
                if ecosystem and ecosystem.settings:
                    video_config = ecosystem.settings.get("default_models", {}).get("video_generation")
                    logger.debug("Found video config from database: %s", video_config)
                    return video_config
            finally:
                db.close()
            
            logger.warning("No video configuration found for ecosystem %d", ecosystem_id)
            return None
            
        except Exception as e:
            logger.error("Error getting video config for ecosystem %d: %s", ecosystem_id, str(e))
            return None
    
    async def _generate_via_mcp(
        self,
        config: Dict[str, Any],
        text: str,
        agent_id: Optional[int],
        conversation_id: Optional[int],
        avatar_id: Optional[str],
        voice_id: Optional[str],
        title: Optional[str],
        **kwargs
    ) -> VideoResult:
        """
        Generate video via MCP server (e.g., HeyGen).
        
        This method calls the MCP server's create_video tool, then polls for completion.
        
        Args:
            config: Video provider configuration from ecosystem settings
            text: Video text/script
            agent_id: Optional agent ID
            conversation_id: Optional conversation ID
            avatar_id: Optional avatar ID
            voice_id: Optional voice ID
            title: Optional video title
            **kwargs: Additional MCP-specific parameters
            
        Returns:
            VideoResult with video details
            
        Raises:
            VideoGenerationError: If MCP call fails
            VideoGenerationTimeoutError: If polling times out
        """
        mcp_server_id = config.get("mcp_server_instance_id")
        provider_id = config.get("provider")
        
        if not mcp_server_id:
            raise VideoGenerationError("MCP server instance ID not found in configuration")
        
        logger.info("Calling MCP server %d to create video", mcp_server_id)
        
        try:
            # Prepare arguments for create_video tool
            tool_arguments = {
                "text": text,
            }
            
            # Add optional parameters if provided
            if avatar_id:
                tool_arguments["avatar_id"] = avatar_id
            if voice_id:
                tool_arguments["voice_id"] = voice_id
            if title:
                tool_arguments["title"] = title
            else:
                # Default title is truncated text
                tool_arguments["title"] = text[:50] + ("..." if len(text) > 50 else "")
            
            # Add any additional kwargs
            tool_arguments.update(kwargs)
            
            # Call MCP create_video tool
            logger.debug("Calling create_video with arguments: %s", tool_arguments)
            result = await self.mcp_manager.call_tool(
                server_id=mcp_server_id,
                tool_name="create_video",
                arguments=tool_arguments
            )
            
            if not result.get("success"):
                error_msg = result.get("error", "Unknown MCP error")
                logger.error("MCP create_video failed: %s", error_msg)
                raise VideoGenerationError(f"MCP video creation failed: {error_msg}")
            
            # Extract video ID from result
            video_id = self._extract_video_id_from_mcp_result(result)
            logger.info("MCP video created with ID: %s", video_id)
            
            # Poll for video completion
            logger.info("Polling for video completion (ID: %s)", video_id)
            video_url, thumbnail_url, duration = await self._poll_video_status(
                mcp_server_id, video_id
            )
            
            return VideoResult(
                video_id=video_id,
                video_url=video_url,
                thumbnail_url=thumbnail_url,
                status="complete",
                provider=provider_id,
                provider_type="mcp",
                duration_seconds=duration,
                metadata={
                    "mcp_server_id": mcp_server_id,
                    "agent_id": agent_id,
                    "conversation_id": conversation_id,
                    "avatar_id": avatar_id,
                    "voice_id": voice_id
                }
            )
            
        except VideoGenerationTimeoutError:
            # Timeout is a special case - return processing status
            logger.warning("Video generation timed out, video may still be processing")
            return VideoResult(
                video_id=video_id if 'video_id' in locals() else "unknown",
                status="processing",
                provider=provider_id,
                provider_type="mcp",
                error_message="Video generation timed out (video may still be processing)",
                metadata={"mcp_server_id": mcp_server_id}
            )
        except Exception as e:
            logger.error("MCP video generation error: %s", str(e), exc_info=True)
            raise VideoGenerationError(f"MCP video generation failed: {str(e)}")
    
    async def _generate_via_traditional(
        self,
        config: Dict[str, Any],
        text: str,
        agent_id: Optional[int],
        conversation_id: Optional[int],
        avatar_id: Optional[str],
        voice_id: Optional[str],
        title: Optional[str],
        **kwargs
    ) -> VideoResult:
        """
        Generate video via traditional provider (e.g., HeyGen, D-ID, Runway).
        
        This method uses the new video provider architecture in modules/video/.
        It dynamically loads the provider class and calls its generate method.
        
        Args:
            config: Video provider configuration from ecosystem settings
            text: Video text/script
            agent_id: Optional agent ID
            conversation_id: Optional conversation ID
            avatar_id: Optional avatar ID
            voice_id: Optional voice ID
            title: Optional video title
            **kwargs: Additional provider-specific parameters
            
        Returns:
            VideoResult with video details
            
        Raises:
            VideoGenerationError: If traditional provider call fails
        """
        provider_name = config.get("provider", "heygen")
        ecosystem_id = self._get_ecosystem_id_from_config(config, agent_id, conversation_id)
        
        logger.info(f"Loading traditional video provider: {provider_name}")
        
        try:
            # Import provider from modules/video/
            if provider_name == "heygen":
                from modules.video.heygen_provider import HeyGenVideoProvider
                provider_class = HeyGenVideoProvider
            else:
                # For future providers (D-ID, Runway, etc.)
                raise VideoGenerationError(f"Unsupported video provider: {provider_name}")
            
            # Get API key from config
            api_key = self._get_video_provider_api_key(provider_name, ecosystem_id)
            
            if not api_key:
                raise VideoGenerationError(
                    f"API key not configured for video provider: {provider_name}. "
                    "Please configure in Settings > Provider Configuration."
                )
            
            # Create provider instance
            provider = provider_class(
                ecosystem_id=ecosystem_id,
                api_key=api_key,
                base_url=config.get("base_url", "https://api.heygen.com"),
                timeout=config.get("timeout", 300)
            )
            
            # Build VideoRequest
            from modules.video.video_base import VideoRequest, VideoQuality, VideoFormat
            
            video_request = VideoRequest(
                text=text,
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                conversation_id=conversation_id,
                avatar_id=avatar_id,
                voice_id=voice_id,
                title=title or text[:50],
                quality=VideoQuality.STANDARD,
                format=VideoFormat.MP4,
                metadata=kwargs
            )
            
            logger.debug(f"Calling {provider_name} provider.generate()")
            
            # Generate video
            video_response = await provider.generate(video_request)
            
            if not video_response.success:
                raise VideoGenerationError(
                    f"{provider_name} generation failed: {video_response.error_message}"
                )
            
            # Convert VideoResponse to VideoResult
            return VideoResult(
                video_id=video_response.video_id,
                video_url=video_response.video_url,
                thumbnail_url=video_response.thumbnail_url,
                status=video_response.status.value,
                provider=provider_name,
                provider_type="traditional",
                duration_seconds=video_response.duration_seconds,
                resolution=video_response.resolution,
                metadata={
                    **video_response.metadata,
                    "agent_id": agent_id,
                    "conversation_id": conversation_id,
                    "cost_usd": video_response.cost_usd,
                    "estimated_cost_usd": video_response.estimated_cost_usd
                }
            )
            
        except VideoGenerationError:
            # Re-raise video generation errors
            raise
        except Exception as e:
            logger.error(f"Traditional provider video generation error: {e}", exc_info=True)
            raise VideoGenerationError(f"Traditional provider video generation failed: {str(e)}")
    
    def _get_ecosystem_id_from_config(
        self, 
        config: Dict[str, Any],
        agent_id: Optional[int],
        conversation_id: Optional[int]
    ) -> int:
        """
        Extract ecosystem_id from config or fetch from agent/conversation.
        
        Args:
            config: Video configuration dict
            agent_id: Optional agent ID
            conversation_id: Optional conversation ID
            
        Returns:
            Ecosystem ID
        """
        # Try to get from config first
        if "ecosystem_id" in config:
            return config["ecosystem_id"]
        
        # Fallback: fetch from database if we have agent_id or conversation_id
        db = SessionLocal()
        try:
            if agent_id:
                from modules.models import Agent
                agent = db.query(Agent).filter_by(id=agent_id).first()
                if agent:
                    return agent.ecosystem_id
            
            if conversation_id:
                from modules.models import Conversation
                conversation = db.query(Conversation).filter_by(id=conversation_id).first()
                if conversation:
                    return conversation.ecosystem_id
        finally:
            db.close()
        
        # Default to 1 if we can't determine
        logger.warning("Could not determine ecosystem_id, defaulting to 1")
        return 1
    
    def _get_video_provider_api_key(
        self, 
        provider_name: str,
        ecosystem_id: int
    ) -> Optional[str]:
        """
        Get API key for video provider via unified credential service.
        
        Args:
            provider_name: Name of the provider (e.g., "heygen")
            ecosystem_id: ID of the ecosystem
            
        Returns:
            API key string or None if not configured
        """
        try:
            from modules.database import SessionLocal
            from modules.ecosystem_api_keys import EcosystemAPIKeyManager

            db = SessionLocal()
            try:
                return EcosystemAPIKeyManager.get_api_key(db, ecosystem_id, provider_name)
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error fetching API key for {provider_name}: {e}")
            return None
    
    def _extract_video_id_from_mcp_result(self, mcp_result: Dict) -> str:
        """
        Extract video ID from MCP result.
        
        MCP tools return results in various formats. This method handles:
        - Structured JSON in text content
        - Direct video_id in content
        - Backward-compatible formats
        
        Args:
            mcp_result: Result dict from MCPClientManager.call_tool()
            
        Returns:
            Extracted video ID
            
        Raises:
            ValueError: If video ID cannot be extracted
        """
        if not mcp_result.get("content"):
            raise ValueError("MCP result has no content")
        
        for item in mcp_result["content"]:
            if item.get("type") == "text":
                text = item.get("text", "")
                
                # Try parsing as JSON
                try:
                    data = json.loads(text)
                    if "video_id" in data:
                        return data["video_id"]
                    # Some providers return "id" instead
                    if "id" in data:
                        return data["id"]
                except (json.JSONDecodeError, TypeError):
                    # Not JSON, might be plain video ID
                    if text.strip():
                        return text.strip()
        
        raise ValueError("Could not extract video ID from MCP result")
    
    async def _poll_video_status(
        self,
        mcp_server_id: int,
        video_id: str,
        max_attempts: int = 60,
        poll_interval: int = 5
    ) -> tuple[str, Optional[str], Optional[int]]:
        """
        Poll MCP server for video generation status until complete.
        
        This method repeatedly calls get_video_status until the video is ready
        or the maximum attempts are reached.
        
        Args:
            mcp_server_id: ID of the MCP server instance
            video_id: ID of the video to poll
            max_attempts: Maximum number of polling attempts (default: 60 = 5 minutes)
            poll_interval: Seconds between polls (default: 5)
            
        Returns:
            Tuple of (video_url, thumbnail_url, duration_seconds)
            
        Raises:
            VideoGenerationTimeoutError: If polling exceeds max_attempts
            VideoGenerationError: If video generation fails
        """
        logger.info(
            "Polling video status (ID: %s, max_attempts: %d, interval: %ds)",
            video_id, max_attempts, poll_interval
        )
        
        for attempt in range(1, max_attempts + 1):
            try:
                # Call get_video_status tool
                result = await self.mcp_manager.call_tool(
                    server_id=mcp_server_id,
                    tool_name="get_video_status",
                    arguments={"video_id": video_id}
                )
                
                if result.get("success"):
                    status_data = self._parse_status_result(result)
                    
                    logger.debug(
                        "Video status poll attempt %d/%d: status=%s",
                        attempt, max_attempts, status_data.get("status")
                    )
                    
                    # Check if complete
                    if status_data.get("status") in ["complete", "completed", "ready"]:
                        video_url = status_data.get("url") or status_data.get("video_url")
                        thumbnail_url = status_data.get("thumbnail") or status_data.get("thumbnail_url")
                        duration = status_data.get("duration") or status_data.get("duration_seconds")
                        
                        if not video_url:
                            raise VideoGenerationError("Video marked complete but no URL provided")
                        
                        logger.info("Video generation complete: %s", video_url)
                        return video_url, thumbnail_url, duration
                    
                    # Check if error
                    elif status_data.get("status") in ["error", "failed"]:
                        error_msg = status_data.get("error") or "Video generation failed"
                        logger.error("Video generation failed: %s", error_msg)
                        raise VideoGenerationError(error_msg)
                    
                    # Still processing, continue polling
                    
                else:
                    logger.warning(
                        "Video status check failed (attempt %d/%d): %s",
                        attempt, max_attempts, result.get("error")
                    )
                
            except VideoGenerationError:
                # Re-raise generation errors
                raise
            except Exception as e:
                logger.warning(
                    "Error during video status poll (attempt %d/%d): %s",
                    attempt, max_attempts, str(e)
                )
            
            # Wait before next poll
            if attempt < max_attempts:
                await asyncio.sleep(poll_interval)
        
        # Timeout reached
        logger.error("Video generation timed out after %d attempts", max_attempts)
        raise VideoGenerationTimeoutError(
            f"Video generation timed out after {max_attempts * poll_interval} seconds"
        )
    
    def _parse_status_result(self, result: Dict) -> Dict:
        """
        Parse status result from MCP server.
        
        Handles both JSON-structured responses and direct text responses.
        
        Args:
            result: Result dict from MCPClientManager.call_tool()
            
        Returns:
            Parsed status data dict with keys like status, url, thumbnail, duration
        """
        if not result.get("content"):
            return {"status": "processing"}
        
        for item in result["content"]:
            if item.get("type") == "text":
                text = item.get("text", "")
                
                # Try parsing as JSON
                try:
                    data = json.loads(text)
                    return data
                except (json.JSONDecodeError, TypeError):
                    # Not JSON, return as-is
                    return {"status": "processing", "raw_text": text}
        
        return {"status": "processing"}
    
    async def _log_video_cost(
        self,
        result: VideoResult,
        ecosystem_id: int,
        agent_id: Optional[int],
        conversation_id: Optional[int]
    ):
        """
        Log video generation cost to database.

        Rules:
        - Never fabricate USD from credits.
        - Use configured pricing (MCP capability metadata or ProviderModel.pricing_data) when available.
        - If pricing is unavailable, store cost=0.0 and mark estimated_cost=True (unknown spend).
        
        Args:
            result: VideoResult from video generation
            ecosystem_id: Ecosystem ID
            agent_id: Optional agent ID
            conversation_id: Optional conversation ID
        """
        actual_cost = None
        credits_used = None
        credits_before = None
        credits_after = None
        
        # For MCP providers, try to get actual cost from check_credits
        if result.provider_type == "mcp" and result.metadata.get("mcp_server_id"):
            try:
                logger.info(
                    "Attempting to fetch actual cost from HeyGen MCP check_credits tool "
                    "(server_id: %d, video_id: %s)",
                    result.metadata["mcp_server_id"], result.video_id
                )
                
                # Query HeyGen MCP check_credits tool
                credits_result = await self.mcp_manager.call_tool(
                    server_id=result.metadata["mcp_server_id"],
                    tool_name="check_credits",
                    arguments={}
                )
                
                if credits_result.get("success"):
                    # Parse credit info from response
                    credits_info = self._parse_credit_info(credits_result)
                    
                    if credits_info:
                        credits_after = credits_info.get("credits")
                        # If we stored credits_before in metadata, calculate usage
                        credits_before = result.metadata.get("credits_before")
                        
                        if credits_before and credits_after:
                            credits_used = credits_before - credits_after
                            # Do not convert credits to USD here.
                            # USD pricing must come from configured provider pricing or MCP capability metadata,
                            # otherwise it should remain unknown/estimated.
                
            except Exception as e:
                logger.warning(
                    "Could not fetch actual cost from HeyGen MCP check_credits: %s "
                    "(will use estimated cost instead)",
                    str(e)
                )

        def _estimate_video_cost_from_mcp_instance(instance_id: int, duration_seconds: int, resolution: Optional[str]) -> Optional[float]:
            try:
                db = SessionLocal()
                try:
                    instance = db.query(MCPServerInstance).filter(MCPServerInstance.id == instance_id).first()
                    if not instance or not instance.definition:
                        return None

                    capability_metadata = instance.definition.capability_metadata or {}
                    cost_tracking = (capability_metadata.get("cost_tracking") or {}) if isinstance(capability_metadata, dict) else {}
                    if not cost_tracking.get("enabled"):
                        return None

                    pricing_tiers = cost_tracking.get("pricing_tiers", []) or []
                    if pricing_tiers:
                        tier = pricing_tiers[0] or {}
                        cps = tier.get("cost_per_second")
                        if cps is not None:
                            try:
                                return float(duration_seconds) * float(cps)
                            except Exception:
                                return None

                    # Fallback: estimated cost per video (if present)
                    est_per = cost_tracking.get("estimated_cost_per_unit")
                    if est_per is not None:
                        try:
                            return float(est_per)
                        except Exception:
                            return None

                    return None
                finally:
                    db.close()
            except Exception:
                return None

        def _estimate_video_cost_from_provider_model(provider: str, duration_seconds: int, resolution: Optional[str]) -> Optional[float]:
            try:
                db = SessionLocal()
                try:
                    pm = db.query(ProviderModel).filter(
                        ProviderModel.provider == provider,
                        ProviderModel.capability_type == "video_generation",
                    ).first()
                    pricing = pm.pricing_data if pm and pm.pricing_data else None
                    if not isinstance(pricing, dict):
                        return None

                    cost = None
                    if pricing.get("cost_per_second") is not None:
                        cost = float(duration_seconds) * float(pricing["cost_per_second"])
                    elif pricing.get("cost_per_video") is not None:
                        cost = float(pricing["cost_per_video"])
                    else:
                        return None

                    if resolution and isinstance(pricing.get("resolution_multipliers"), dict):
                        mult = pricing["resolution_multipliers"].get(resolution)
                        if mult is not None:
                            cost *= float(mult)
                    return float(cost)
                finally:
                    db.close()
            except Exception:
                return None

        # Determine estimated cost only if we have configured pricing.
        estimated_cost = True
        cost_to_store = 0.0
        if actual_cost is not None:
            try:
                cost_to_store = float(actual_cost)
                estimated_cost = False
            except Exception:
                cost_to_store = 0.0
                estimated_cost = True
        else:
            duration = int(result.duration_seconds or 0)
            mcp_id = result.metadata.get("mcp_server_id") if isinstance(result.metadata, dict) else None
            est = None
            if result.provider_type == "mcp" and mcp_id:
                try:
                    est = _estimate_video_cost_from_mcp_instance(int(mcp_id), duration, result.resolution)
                except Exception:
                    est = None
            if est is None and result.provider:
                est = _estimate_video_cost_from_provider_model(result.provider, duration, result.resolution)
            if est is not None:
                cost_to_store = float(est)
                estimated_cost = True

        # Persist VideoGenerationCost
        try:
            db = SessionLocal()
            try:
                db.add(
                    VideoGenerationCost(
                        ecosystem_id=ecosystem_id,
                        agent_id=agent_id,
                        conversation_id=conversation_id,
                        provider=result.provider,
                        provider_type=result.provider_type,
                        mcp_server_instance_id=(int(result.metadata.get("mcp_server_id")) if isinstance(result.metadata, dict) and result.metadata.get("mcp_server_id") else None),
                        video_id=result.video_id,
                        video_url=result.video_url,
                        duration_seconds=result.duration_seconds,
                        resolution=result.resolution,
                        cost=float(cost_to_store),
                        estimated_cost=bool(estimated_cost),
                        credits_used=credits_used,
                        credits_before=credits_before,
                        credits_after=credits_after,
                    )
                )
                db.commit()
            finally:
                db.close()
        except Exception as e:
            logger.error("Failed to log video cost to database: %s (video_id: %s)", str(e), result.video_id, exc_info=True)
    
    def _parse_credit_info(self, result: Dict) -> Optional[Dict]:
        """
        Parse credit information from HeyGen MCP check_credits result.
        
        Args:
            result: Result from MCPClientManager.call_tool("check_credits")
            
        Returns:
            Dict with credit info or None if parsing failed
            
        Example response format:
        {
            "success": True,
            "content": [{"type": "text", "text": '{"credits": 150.5, "credits_used_today": 12.3}'}]
        }
        """
        if not result.get("content"):
            return None
        
        for item in result["content"]:
            if item.get("type") == "text":
                text = item.get("text", "")
                
                # Try parsing as JSON
                try:
                    data = json.loads(text)
                    
                    # Extract credits info
                    if "credits" in data:
                        return {
                            "credits": float(data["credits"]),
                            "credits_used_today": float(data.get("credits_used_today", 0))
                        }
                    
                except (json.JSONDecodeError, TypeError, ValueError):
                    logger.warning("Could not parse credit info as JSON: %s", text[:100])
        
        return None


# Global executor instance (singleton pattern)
_video_executor: Optional[VideoGenerationExecutor] = None


def get_video_executor() -> VideoGenerationExecutor:
    """
    Get the global VideoGenerationExecutor instance.
    
    This function implements a singleton pattern for the executor,
    ensuring only one instance exists throughout the application lifecycle.
    
    Returns:
        VideoGenerationExecutor instance
        
    Example:
        executor = get_video_executor()
        result = await executor.generate_video(...)
    """
    global _video_executor
    
    if _video_executor is None:
        _video_executor = VideoGenerationExecutor()
        logger.info("Created global VideoGenerationExecutor instance")
    
    return _video_executor

