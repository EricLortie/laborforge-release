"""
Base interface for video generation providers.

This module provides abstract base classes and data models for implementing
video generation providers. All video providers (HeyGen, D-ID, Runway, etc.)
must implement the VideoProvider interface.

Architecture Pattern:
    Similar to TTS/STT providers in modules/voice/, this module defines:
    - VideoRequest: Standard request model for video generation
    - VideoResponse: Standard response model with video data and metadata
    - VideoProvider: Abstract base class that all providers must implement

Usage:
    from modules.video.video_base import VideoProvider, VideoRequest, VideoResponse
    
    class MyVideoProvider(VideoProvider):
        async def generate(self, req: VideoRequest) -> VideoResponse:
            # Implementation
            pass
"""

from typing import Optional, Dict, Any, List
from dataclasses import dataclass, field
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from enum import Enum


class VideoStatus(Enum):
    """Status of video generation."""
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class VideoQuality(Enum):
    """Video quality presets."""
    LOW = "360p"      # 640x360
    STANDARD = "720p"  # 1280x720
    HIGH = "1080p"     # 1920x1080
    ULTRA = "4k"       # 3840x2160


class VideoFormat(Enum):
    """Supported video output formats."""
    MP4 = "mp4"
    WEBM = "webm"
    MOV = "mov"


@dataclass
class VideoRequest:
    """
    Request model for video generation.
    
    Standard request object passed to all video providers. Providers may
    support additional optional parameters specific to their implementation.
    
    Attributes:
        text: Text content/script for the video
        ecosystem_id: ID of the ecosystem making the request
        agent_id: Optional agent ID for attribution and tracking
        conversation_id: Optional conversation ID for context
        avatar_id: Optional provider-specific avatar identifier
        voice_id: Optional provider-specific voice identifier
        title: Optional video title/name
        quality: Video quality preset (default: STANDARD)
        format: Output video format (default: MP4)
        duration: Optional max duration in seconds
        background: Optional background settings (provider-specific)
        metadata: Optional additional provider-specific parameters
    """
    text: str
    ecosystem_id: int
    agent_id: Optional[int] = None
    conversation_id: Optional[int] = None
    avatar_id: Optional[str] = None
    voice_id: Optional[str] = None
    title: Optional[str] = None
    quality: VideoQuality = VideoQuality.STANDARD
    format: VideoFormat = VideoFormat.MP4
    duration: Optional[int] = None
    background: Optional[Dict[str, Any]] = None
    metadata: Optional[Dict[str, Any]] = None


@dataclass
class VideoResponse:
    """
    Response model for video generation.
    
    Standard response object returned by all video providers. Contains
    the generated video data, status, and metadata.
    
    Attributes:
        success: Whether the generation succeeded
        video_id: Provider's unique identifier for the video
        video_url: URL to download/stream the generated video
        thumbnail_url: Optional thumbnail/poster image URL
        status: Current status of the video generation
        duration_seconds: Actual duration of the generated video
        resolution: Video resolution (e.g., "1280x720")
        format: Video format (mp4, webm, etc.)
        file_size_bytes: Size of the video file
        cost_usd: Actual cost in USD (if available)
        estimated_cost_usd: Estimated cost in USD
        error_message: Error description if success=False
        metadata: Additional provider-specific data
        created_at: Timestamp when the video was generated
    """
    success: bool
    video_id: str
    video_url: Optional[str] = None
    thumbnail_url: Optional[str] = None
    status: VideoStatus = VideoStatus.PENDING
    duration_seconds: Optional[float] = None
    resolution: Optional[str] = None
    format: VideoFormat = VideoFormat.MP4
    file_size_bytes: Optional[int] = None
    cost_usd: Optional[float] = None
    estimated_cost_usd: Optional[float] = None
    error_message: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = field(default_factory=dict)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class Avatar:
    """
    Represents an avatar/character available from a video provider.
    
    Attributes:
        avatar_id: Provider's unique identifier for the avatar
        name: Display name of the avatar
        description: Human-readable description
        preview_url: URL to avatar preview image
        type: Type of avatar ("preset", "custom", "photo")
        gender: Optional gender classification
        age_range: Optional age range (e.g., "adult", "senior")
        supports_emotions: Whether the avatar supports emotion control
        available_poses: List of available poses/angles
        provider: Name of the provider this avatar belongs to
    """
    avatar_id: str
    name: str
    description: str
    preview_url: Optional[str] = None
    type: str = "preset"  # preset, custom, photo
    gender: Optional[str] = None
    age_range: Optional[str] = None
    supports_emotions: bool = False
    available_poses: List[str] = field(default_factory=list)
    provider: str = ""


@dataclass
class Voice:
    """
    Represents a voice/narrator available from a video provider.
    
    Attributes:
        voice_id: Provider's unique identifier for the voice
        name: Display name of the voice
        language: Language code (e.g., "en-US", "es-ES")
        language_name: Human-readable language name
        gender: Optional gender of the voice
        accent: Optional accent description
        preview_url: URL to audio preview
        supports_emotions: Whether the voice supports emotion control
        available_emotions: List of supported emotions
        provider: Name of the provider this voice belongs to
    """
    voice_id: str
    name: str
    language: str
    language_name: Optional[str] = None
    gender: Optional[str] = None
    accent: Optional[str] = None
    preview_url: Optional[str] = None
    supports_emotions: bool = False
    available_emotions: List[str] = field(default_factory=list)
    provider: str = ""


class VideoProvider(ABC):
    """
    Abstract base class for video generation providers.
    
    All video providers (HeyGen, D-ID, Runway, etc.) must implement this interface.
    Providers handle video generation, status polling, and asset retrieval.
    
    Architecture:
        - Providers are stateless and can be instantiated per-request
        - All configuration (API keys, endpoints) passed via constructor
        - Providers return standardized VideoResponse objects
        - Async by default for long-running video generation
    
    Example Implementation:
        class HeyGenVideoProvider(VideoProvider):
            def __init__(self, api_key: str, base_url: str = "https://api.heygen.com"):
                self.api_key = api_key
                self.base_url = base_url
            
            async def generate(self, req: VideoRequest) -> VideoResponse:
                # Call HeyGen API
                response = await self._call_heygen_api(req)
                return VideoResponse(
                    success=True,
                    video_id=response["id"],
                    video_url=response["url"],
                    ...
                )
    """
    
    def __init__(self, ecosystem_id: int, **config):
        """
        Initialize the video provider.
        
        Args:
            ecosystem_id: ID of the ecosystem using this provider
            **config: Provider-specific configuration (api_key, base_url, etc.)
        """
        self.ecosystem_id = ecosystem_id
        self.config = config
    
    @abstractmethod
    async def generate(self, req: VideoRequest) -> VideoResponse:
        """
        Generate a video from the given request.
        
        This method initiates video generation and may return immediately with
        a processing status, or wait for completion depending on the provider.
        
        Args:
            req: VideoRequest containing text, avatar, voice, and settings
            
        Returns:
            VideoResponse with video details and status
            
        Raises:
            Exception: If video generation fails
        """
        pass
    
    @abstractmethod
    async def get_status(self, video_id: str) -> VideoStatus:
        """
        Check the status of an in-progress video generation.
        
        Args:
            video_id: Provider's video ID
            
        Returns:
            Current VideoStatus
            
        Raises:
            Exception: If status check fails
        """
        pass
    
    @abstractmethod
    async def get_video(self, video_id: str) -> VideoResponse:
        """
        Get a completed video's details and download URL.
        
        Args:
            video_id: Provider's video ID
            
        Returns:
            VideoResponse with complete video data
            
        Raises:
            Exception: If video not found or not completed
        """
        pass
    
    async def list_avatars(self) -> List[Avatar]:
        """
        List available avatars from this provider.
        
        Returns:
            List of Avatar objects
            
        Note:
            Not all providers support avatar listing. Default implementation
            returns empty list. Override if provider supports avatars.
        """
        return []
    
    async def list_voices(self) -> List[Voice]:
        """
        List available voices from this provider.
        
        Returns:
            List of Voice objects
            
        Note:
            Not all providers support voice listing. Default implementation
            returns empty list. Override if provider supports voices.
        """
        return []
    
    async def create_avatar_from_photo(
        self, 
        photo_url: str, 
        name: str,
        **kwargs
    ) -> Avatar:
        """
        Create a custom avatar from a photo (if supported).
        
        Args:
            photo_url: URL to photo image
            name: Name for the custom avatar
            **kwargs: Provider-specific options
            
        Returns:
            Avatar object for the created avatar
            
        Raises:
            NotImplementedError: If provider doesn't support photo avatars
            
        Note:
            Only some providers (like HeyGen) support creating avatars from photos.
            Most providers will not override this method.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} does not support creating avatars from photos"
        )
    
    async def estimate_cost(self, req: VideoRequest) -> float:
        """
        Estimate the cost of generating a video.
        
        Args:
            req: VideoRequest with generation parameters
            
        Returns:
            Estimated cost in USD
            
        Note:
            Default implementation returns conservative estimate.
            Providers should override with accurate pricing.
        """
        # Conservative default: $0.10 per second
        duration = req.duration or 10
        return duration * 0.10
    
    async def close(self) -> None:
        """Clean up resources (optional)."""
        pass


