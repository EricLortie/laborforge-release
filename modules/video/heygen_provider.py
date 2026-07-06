"""
HeyGen Video Generation Provider

Implements VideoProvider interface for HeyGen's avatar video generation API.
Supports text-to-video with customizable avatars, voices, and emotions.

Features:
    - 140+ pre-built avatars
    - 300+ voices in 40+ languages
    - Custom photo avatars (instant avatar from photos)
    - Emotion control (excited, friendly, serious, soothing, broadcaster)
    - Multiple resolutions (720p, 1080p)
    - WebM and MP4 formats

Pricing: ~$0.12/minute (~$0.02 for 10s video)

API Documentation: https://docs.heygen.com/reference/api-reference
"""

import logging
import asyncio
import httpx
from typing import List, Dict, Any, Optional
from modules.video.video_base import (
    VideoProvider,
    VideoRequest,
    VideoResponse,
    VideoStatus,
    VideoQuality,
    VideoFormat,
    Avatar,
    Voice,
)
from modules.providers.external_service_rate_limiter import (
    ServiceRateLimitScope,
    acquire_service_slot,
    release_service_slot,
    record_service_error,
)

logger = logging.getLogger(__name__)


class HeyGenVideoProvider(VideoProvider):
    """
    HeyGen video generation provider implementation.
    
    Specializes in avatar-based talking head videos with support for photo avatars.
    Best for consistent agent personas and professional presentations.
    
    Architecture:
        - Async video generation (returns immediately with video_id)
        - Polling required for video completion status
        - Supports webhooks for completion notification (optional)
        - 720p and 1080p resolutions supported
    
    Example:
        provider = HeyGenVideoProvider(
            ecosystem_id=1,
            api_key="heygen_api_key_here",
            base_url="https://api.heygen.com"
        )
        
        request = VideoRequest(
            text="Welcome to our platform!",
            ecosystem_id=1,
            avatar_id="Daisy-inskirt-20220818",
            voice_id="2d5b0e6cf36f460aa7fc47e3eee4ba54",
            quality=VideoQuality.STANDARD
        )
        
        response = await provider.generate(request)
    """
    
    def __init__(
        self, 
        ecosystem_id: int,
        api_key: str,
        base_url: str = "https://api.heygen.com",
        timeout: int = 300,
        **kwargs
    ):
        """
        Initialize HeyGen video provider.
        
        Args:
            ecosystem_id: ID of the ecosystem using this provider
            api_key: HeyGen API key
            base_url: HeyGen API base URL (default: https://api.heygen.com)
            timeout: Request timeout in seconds (default: 300)
            **kwargs: Additional configuration options
        """
        super().__init__(ecosystem_id, api_key=api_key, base_url=base_url, timeout=timeout, **kwargs)
        
        self.api_key = api_key
        self.base_url = base_url.rstrip('/')
        self.timeout = timeout
        
        # HTTP headers for HeyGen API
        self._headers = {
            "x-api-key": self.api_key,
            "accept": "application/json",
            "content-type": "application/json"
        }
        
        logger.info(
            f"[HeyGen] Provider initialized | ecosystem={ecosystem_id}, base_url={self.base_url}"
        )

    def _get_rate_limit_scope(self) -> ServiceRateLimitScope:
        """Get rate limit scope for this provider instance."""
        api_key_hash = ServiceRateLimitScope.hash_api_key(self.api_key) if self.api_key else None
        return ServiceRateLimitScope(
            service_type="video",
            provider="heygen",
            api_key_id=api_key_hash,
            ecosystem_id=self.ecosystem_id,
        )

    async def generate(self, req: VideoRequest) -> VideoResponse:
        """
        Generate avatar video using HeyGen API.

        Uses V2 API endpoint for video generation. Returns immediately with
        video_id that can be polled for completion status.

        Args:
            req: VideoRequest with text, avatar, voice, and settings

        Returns:
            VideoResponse with video_id and PROCESSING status

        Raises:
            Exception: If API call fails
        """
        # Check rate limit before making request
        scope = self._get_rate_limit_scope()
        rate_result = acquire_service_slot(scope)
        if not rate_result.allowed:
            logger.warning(f"[HeyGen] Rate limited: {rate_result.reason}")
            return VideoResponse(
                success=False,
                video_id="error",
                status=VideoStatus.FAILED,
                error_message=f"Rate limited: {rate_result.reason}",
                metadata={"provider": "heygen"}
            )

        try:
            logger.info(
                f"[HeyGen] Generating video | ecosystem={req.ecosystem_id}, "
                f"agent={req.agent_id}, text_length={len(req.text)}, "
                f"avatar={req.avatar_id}, voice={req.voice_id}"
            )
            
            # Build video inputs for HeyGen API
            video_inputs = [{
                "character": {
                    "type": "avatar",
                    "avatar_id": req.avatar_id or "Daisy-inskirt-20220818",  # Default avatar
                    "avatar_style": "normal"
                },
                "voice": {
                    "type": "text",
                    "input_text": req.text,
                    "voice_id": req.voice_id or "2d5b0e6cf36f460aa7fc47e3eee4ba54",  # Default voice
                },
                "background": req.background or {
                    "type": "color",
                    "value": "#FFFFFF"  # White background
                }
            }]
            
            # Add emotion if specified
            if req.metadata and req.metadata.get("emotion"):
                video_inputs[0]["voice"]["emotion"] = req.metadata["emotion"]
            
            # Get dimensions from quality setting
            dimensions = self._get_dimensions(req.quality)
            
            # Build API payload
            payload = {
                "video_inputs": video_inputs,
                "dimension": dimensions,
                "caption": False,  # Optional: can enable captions
            }
            
            # Add webhook URL if provided in metadata
            if req.metadata and req.metadata.get("webhook_url"):
                payload["callback_url"] = req.metadata["webhook_url"]
            
            # Make API call
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    f"{self.base_url}/v2/video/generate",
                    headers=self._headers,
                    json=payload
                )
                
                response.raise_for_status()
                data = response.json()
            
            video_id = data["data"]["video_id"]
            
            logger.info(f"[HeyGen] Video generation started | video_id={video_id}")
            
            # Estimate cost based on typical duration
            estimated_duration = req.duration or self._estimate_duration_from_text(req.text)
            estimated_cost = self._calculate_cost(estimated_duration)
            
            return VideoResponse(
                success=True,
                video_id=video_id,
                status=VideoStatus.PROCESSING,
                format=VideoFormat.MP4,
                resolution=f"{dimensions['width']}x{dimensions['height']}",
                estimated_cost_usd=estimated_cost,
                metadata={
                    "provider": "heygen",
                    "avatar_id": req.avatar_id,
                    "voice_id": req.voice_id,
                    "estimated_duration_seconds": estimated_duration
                }
            )
            
        except httpx.HTTPStatusError as e:
            error_msg = f"HeyGen API error: {e.response.status_code} - {e.response.text}"
            logger.error(f"[HeyGen] {error_msg}")
            # Record rate limit errors for cooldown
            if e.response.status_code == 429:
                record_service_error(scope, str(e))

            return VideoResponse(
                success=False,
                video_id="error",
                status=VideoStatus.FAILED,
                error_message=error_msg,
                metadata={"provider": "heygen", "status_code": e.response.status_code}
            )

        except Exception as e:
            error_msg = f"HeyGen generation failed: {str(e)}"
            logger.error(f"[HeyGen] {error_msg}", exc_info=True)

            return VideoResponse(
                success=False,
                video_id="error",
                status=VideoStatus.FAILED,
                error_message=error_msg,
                metadata={"provider": "heygen"}
            )

        finally:
            release_service_slot(scope)
    
    async def get_status(self, video_id: str) -> VideoStatus:
        """
        Check video generation status.

        Args:
            video_id: HeyGen video ID

        Returns:
            Current VideoStatus
        """
        # Check rate limit before making request
        scope = self._get_rate_limit_scope()
        rate_result = acquire_service_slot(scope)
        if not rate_result.allowed:
            logger.warning(f"[HeyGen] Rate limited: {rate_result.reason}")
            return VideoStatus.FAILED

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.get(
                    f"{self.base_url}/v1/video/{video_id}",
                    headers=self._headers
                )

                response.raise_for_status()
                data = response.json()

            status_str = data.get("data", {}).get("status", "pending")
            return self._map_status(status_str)

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                record_service_error(scope, str(e))
            logger.error(f"[HeyGen] Status check failed for {video_id}: {e}")
            return VideoStatus.FAILED
        except Exception as e:
            logger.error(f"[HeyGen] Status check failed for {video_id}: {e}")
            return VideoStatus.FAILED
        finally:
            release_service_slot(scope)
    
    async def get_video(self, video_id: str) -> VideoResponse:
        """
        Get completed video details and download URL.

        Args:
            video_id: HeyGen video ID

        Returns:
            VideoResponse with complete video data

        Raises:
            Exception: If video not completed or not found
        """
        # Check rate limit before making request
        scope = self._get_rate_limit_scope()
        rate_result = acquire_service_slot(scope)
        if not rate_result.allowed:
            logger.warning(f"[HeyGen] Rate limited: {rate_result.reason}")
            raise Exception(f"Rate limited: {rate_result.reason}")

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.get(
                    f"{self.base_url}/v1/video/{video_id}",
                    headers=self._headers
                )

                response.raise_for_status()
                data = response.json()["data"]

            status = self._map_status(data.get("status", "pending"))

            if status != VideoStatus.COMPLETED:
                raise Exception(f"Video not completed: status={status.value}")

            duration = data.get("duration", 0)
            actual_cost = self._calculate_cost(duration)

            return VideoResponse(
                success=True,
                video_id=video_id,
                video_url=data["video_url"],
                thumbnail_url=data.get("thumbnail_url"),
                status=VideoStatus.COMPLETED,
                duration_seconds=duration,
                resolution=f"{data.get('width', 1280)}x{data.get('height', 720)}",
                format=VideoFormat.MP4,
                file_size_bytes=data.get("file_size", 0),
                cost_usd=actual_cost,
                metadata={
                    "provider": "heygen",
                    "video_id": video_id,
                    "raw_data": data
                }
            )

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                record_service_error(scope, str(e))
            logger.error(f"[HeyGen] Failed to get video {video_id}: {e}")
            raise
        except Exception as e:
            logger.error(f"[HeyGen] Failed to get video {video_id}: {e}")
            raise
        finally:
            release_service_slot(scope)
    
    async def list_avatars(self) -> List[Avatar]:
        """
        List available HeyGen avatars.

        Returns:
            List of Avatar objects
        """
        # Check rate limit before making request
        scope = self._get_rate_limit_scope()
        rate_result = acquire_service_slot(scope)
        if not rate_result.allowed:
            logger.warning(f"[HeyGen] Rate limited: {rate_result.reason}")
            return []

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.get(
                    f"{self.base_url}/v2/avatars",
                    headers=self._headers
                )

                response.raise_for_status()
                data = response.json()

            avatars = []
            for item in data.get("data", {}).get("avatars", []):
                avatars.append(Avatar(
                    avatar_id=item["avatar_id"],
                    name=item["avatar_name"],
                    description=item.get("description", ""),
                    preview_url=item.get("preview_image_url"),
                    type="preset",
                    gender=item.get("gender"),
                    supports_emotions=True,  # HeyGen avatars support emotions
                    provider="heygen"
                ))

            logger.info(f"[HeyGen] Listed {len(avatars)} avatars")
            return avatars

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                record_service_error(scope, str(e))
            logger.error(f"[HeyGen] Failed to list avatars: {e}")
            return []
        except Exception as e:
            logger.error(f"[HeyGen] Failed to list avatars: {e}")
            return []
        finally:
            release_service_slot(scope)
    
    async def list_voices(self) -> List[Voice]:
        """
        List available HeyGen voices.

        Returns:
            List of Voice objects
        """
        # Check rate limit before making request
        scope = self._get_rate_limit_scope()
        rate_result = acquire_service_slot(scope)
        if not rate_result.allowed:
            logger.warning(f"[HeyGen] Rate limited: {rate_result.reason}")
            return []

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.get(
                    f"{self.base_url}/v2/voices",
                    headers=self._headers
                )

                response.raise_for_status()
                data = response.json()

            voices = []
            for item in data.get("data", {}).get("voices", []):
                voices.append(Voice(
                    voice_id=item["voice_id"],
                    name=item["voice_name"],
                    language=item.get("language", "en"),
                    language_name=item.get("language_name"),
                    gender=item.get("gender"),
                    accent=item.get("accent"),
                    preview_url=item.get("preview_audio_url"),
                    supports_emotions=True,  # HeyGen voices support emotions
                    available_emotions=["Excited", "Friendly", "Serious", "Soothing", "Broadcaster"],
                    provider="heygen"
                ))

            logger.info(f"[HeyGen] Listed {len(voices)} voices")
            return voices

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                record_service_error(scope, str(e))
            logger.error(f"[HeyGen] Failed to list voices: {e}")
            return []
        except Exception as e:
            logger.error(f"[HeyGen] Failed to list voices: {e}")
            return []
        finally:
            release_service_slot(scope)
    
    async def create_avatar_from_photo(
        self,
        photo_url: str,
        name: str,
        **kwargs
    ) -> Avatar:
        """
        Create custom photo avatar from uploaded image.

        This is HeyGen's signature feature - instant talking avatars from photos.

        Args:
            photo_url: URL to photo image
            name: Name for the custom avatar
            **kwargs: Additional options (e.g., avatar_style)

        Returns:
            Avatar object for the created avatar

        Raises:
            Exception: If avatar creation fails
        """
        # Check rate limit before making request
        scope = self._get_rate_limit_scope()
        rate_result = acquire_service_slot(scope)
        if not rate_result.allowed:
            logger.warning(f"[HeyGen] Rate limited: {rate_result.reason}")
            raise Exception(f"Rate limited: {rate_result.reason}")

        try:
            payload = {
                "name": name,
                "image_url": photo_url,
                **kwargs
            }

            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    f"{self.base_url}/v2/photo_avatar",
                    headers=self._headers,
                    json=payload
                )

                response.raise_for_status()
                data = response.json()["data"]

            avatar_id = data["avatar_id"]

            logger.info(f"[HeyGen] Created photo avatar | avatar_id={avatar_id}, name={name}")

            return Avatar(
                avatar_id=avatar_id,
                name=name,
                description=f"Custom photo avatar: {name}",
                preview_url=photo_url,
                type="photo",
                supports_emotions=True,
                provider="heygen"
            )

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                record_service_error(scope, str(e))
            logger.error(f"[HeyGen] Failed to create photo avatar: {e}")
            raise
        except Exception as e:
            logger.error(f"[HeyGen] Failed to create photo avatar: {e}")
            raise
        finally:
            release_service_slot(scope)
    
    async def estimate_cost(self, req: VideoRequest) -> float:
        """
        Estimate cost for HeyGen video generation.
        
        HeyGen pricing: ~$0.12/minute
        
        Args:
            req: VideoRequest
            
        Returns:
            Estimated cost in USD
        """
        duration = req.duration or self._estimate_duration_from_text(req.text)
        return self._calculate_cost(duration)
    
    def _calculate_cost(self, duration_seconds: float) -> float:
        """
        Calculate actual cost based on video duration.
        
        HeyGen pricing: ~$0.12/minute = $0.002/second
        """
        minutes = duration_seconds / 60
        return minutes * 0.12
    
    def _estimate_duration_from_text(self, text: str) -> int:
        """
        Estimate video duration based on text length.
        
        Approximation: ~150 words per minute = 2.5 words per second
        """
        word_count = len(text.split())
        duration = int(word_count / 2.5)
        return max(10, duration)  # Minimum 10 seconds
    
    def _get_dimensions(self, quality: VideoQuality) -> Dict[str, int]:
        """
        Get video dimensions for quality preset.
        
        Args:
            quality: VideoQuality enum
            
        Returns:
            Dict with width and height
        """
        dimensions_map = {
            VideoQuality.LOW: {"width": 640, "height": 360},
            VideoQuality.STANDARD: {"width": 1280, "height": 720},
            VideoQuality.HIGH: {"width": 1920, "height": 1080},
            VideoQuality.ULTRA: {"width": 3840, "height": 2160}
        }
        return dimensions_map.get(quality, {"width": 1280, "height": 720})
    
    def _map_status(self, heygen_status: str) -> VideoStatus:
        """
        Map HeyGen-specific status to VideoStatus enum.
        
        Args:
            heygen_status: Status string from HeyGen API
            
        Returns:
            VideoStatus enum value
        """
        status_map = {
            "pending": VideoStatus.PENDING,
            "processing": VideoStatus.PROCESSING,
            "completed": VideoStatus.COMPLETED,
            "failed": VideoStatus.FAILED,
            "error": VideoStatus.FAILED,
        }
        
        normalized = heygen_status.lower() if heygen_status else "pending"
        return status_map.get(normalized, VideoStatus.PENDING)
    
    async def close(self) -> None:
        """Clean up resources."""
        logger.info(f"[HeyGen] Provider closed | ecosystem={self.ecosystem_id}")


