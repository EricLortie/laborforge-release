"""
Video generation providers for LaborForge.

This module provides video generation capabilities through various providers
including HeyGen, D-ID, and Runway. All providers implement the VideoProvider
abstract base class defined in video_base.py.

Available Providers:
    - HeyGenVideoProvider: AI avatar videos with HeyGen API
    - (Future) DIDVideoProvider: Quick talking head videos
    - (Future) RunwayVideoProvider: Cinematic video generation

Usage:
    from modules.video.heygen_provider import HeyGenVideoProvider
    from modules.video.video_base import VideoRequest, VideoQuality
    
    # Create provider instance
    provider = HeyGenVideoProvider(
        ecosystem_id=1,
        api_key="your_api_key"
    )
    
    # Generate video
    request = VideoRequest(
        text="Welcome to our platform!",
        ecosystem_id=1,
        avatar_id="professional_male",
        voice_id="en-US-neural",
        quality=VideoQuality.STANDARD
    )
    
    response = await provider.generate(request)
    print(f"Video URL: {response.video_url}")
"""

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

__all__ = [
    "VideoProvider",
    "VideoRequest",
    "VideoResponse",
    "VideoStatus",
    "VideoQuality",
    "VideoFormat",
    "Avatar",
    "Voice",
]


