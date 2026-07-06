# Video Provider Architecture for Agent Video Messages

**Status**: 🚧 Design Phase  
**Version**: 1.0  
**For**: LaborForge v0.9.51+

---

## Executive Summary

This document maps out the complete architecture for enabling agents to create and send video messages. The system supports three video generation providers (HeyGen, D-ID, Runway Gen-4) with a unified interface that integrates seamlessly with the existing provider infrastructure.

### Key Features

- **Agent Profile Videos**: Static avatar photos and animated profile videos
- **Video Messages**: Agents can generate talking-head videos from text
- **Multi-Provider Support**: 3 providers with different strengths
- **Async Processing**: Background job queue for video generation
- **UI Dynamic**: Real-time status updates and preview capabilities
- **Cost Tracking**: Per-video cost logging and budgeting

---

## Table of Contents

1. [Use Cases](#use-cases)
2. [Provider Selection](#provider-selection)
3. [Architecture Overview](#architecture-overview)
4. [Base Provider Class](#base-provider-class)
5. [Provider Implementations](#provider-implementations)
6. [UI Dynamicity Requirements](#ui-dynamicity-requirements)
7. [Database Schema](#database-schema)
8. [API Endpoints](#api-endpoints)
9. [Integration Points](#integration-points)
10. [Cost Management](#cost-management)

---

## Use Cases

### 1. **Agent Profile Videos**

**Scenario**: Agent "Rachel" has a profile photo and can send video introductions

```
Agent: Rachel (Marketing Agent)
- Profile Photo: Static avatar image
- Profile Video: 10s intro video ("Hi, I'm Rachel, your marketing assistant...")
- Video Messages: Dynamic videos generated per conversation
```

**Flow**:
1. Admin uploads photo or selects avatar for agent
2. System generates profile video (one-time or reusable)
3. Profile video shown in agent cards, chat headers
4. Can be regenerated with new script/settings

### 2. **Conversational Video Messages**

**Scenario**: User asks complex question, agent responds with video

```
User: "Can you explain our Q4 marketing strategy?"
Agent: [Generates 30s video explaining strategy with visuals]
```

**Flow**:
1. Agent determines video response is appropriate
2. Generates script from LLM response
3. Queues video generation job (async)
4. Sends placeholder message with "Video generating..."
5. Updates message when video ready
6. User watches video in chat interface

### 3. **Scheduled Video Updates**

**Scenario**: Daily summary videos from analytics agent

```
Schedule: Every day at 9am
Agent: "Analytics Bot"
Action: Generate video summary of yesterday's metrics
Delivery: Post to #daily-updates channel
```

---

## Provider Selection

### The 3 Best Providers for Agent Video Messages

| Provider | Best For | Strengths | Pricing | Integration |
|----------|----------|-----------|---------|-------------|
| **HeyGen** | Talking avatar videos | 140+ avatars, 300+ voices, instant avatars from photos | $0.12/min | ✅ Excellent API |
| **D-ID** | Quick talking head videos | Fast generation (10-30s), simple API, cost-effective | $0.30/video | ✅ Simple REST |
| **Runway Gen-4** | Cinematic agent videos | High-quality, flexible scenes, reference consistency | $1.00/10s | ✅ Feature-rich |

### Why These 3?

#### 1. **HeyGen** - Primary Avatar Provider

**Perfect for**: Agent personas sending consistent video messages

**Capabilities**:
- **Instant Photo Avatars**: Upload agent photo → talking avatar in minutes
- **140+ Pre-built Avatars**: Professional avatars ready to use
- **300+ Voices**: 40+ languages, natural-sounding speech
- **Emotion Control**: Excited, Friendly, Serious, Soothing, Broadcaster
- **Webhook Support**: Real-time notifications when video ready
- **WebM Support**: Lightweight format for web delivery

**API Endpoints**:
```
POST /v2/video/generate - Create avatar video
GET /v1/video/{id} - Check video status
POST /v2/photo_avatar - Generate photo avatar from image
GET /v1/avatars - List available avatars
GET /v1/voices - List available voices
```

**Integration Complexity**: ⭐⭐⭐⭐⭐ (5/5 - Excellent)

**Cost**: ~$0.12/minute (~$0.02 for 10s video)

#### 2. **D-ID** - Quick Video Provider

**Perfect for**: Fast, simple talking head videos without custom avatars

**Capabilities**:
- **Presenter Videos**: Photo + voice → talking head
- **Studio Avatars**: Ready-to-use professional presenters
- **Fast Generation**: 10-30 seconds typical
- **Simple API**: Single endpoint for most use cases
- **Low Cost**: Fixed pricing per video
- **Animations**: Basic gestures and movements

**API Endpoints**:
```
POST /talks - Create talking head video
GET /talks/{id} - Get video status
POST /clips - Create video clip
GET /actors - List available actors
```

**Integration Complexity**: ⭐⭐⭐⭐ (4/5 - Simple)

**Cost**: ~$0.30 per video (fixed, regardless of length up to 2min)

#### 3. **Runway Gen-4** - Cinematic Provider

**Perfect for**: High-quality agent introduction videos, marketing content

**Capabilities**:
- **Text-to-Video**: Generate videos from text descriptions
- **Image-to-Video**: Animate static images
- **Reference Consistency**: Maintain character across shots
- **Advanced Editing**: Style transfer, motion control
- **High Quality**: Cinema-grade output
- **Flexible Scenes**: Not limited to avatars

**API Endpoints**:
```
POST /v1/generate - Generate video
GET /v1/tasks/{id} - Check generation status
POST /v1/upscale - Enhance video quality
GET /v1/assets - List generated assets
```

**Integration Complexity**: ⭐⭐⭐ (3/5 - More complex)

**Cost**: ~$1.00 per 10 seconds (~$6.00 for 1 minute)

---

## Architecture Overview

### System Components

```
┌─────────────────────────────────────────────────────────────────┐
│                         LaborForge                               │
├─────────────────────────────────────────────────────────────────┤
│                                                                   │
│  ┌──────────────┐      ┌──────────────┐      ┌──────────────┐  │
│  │   Agent UI   │      │  Chat UI     │      │  Admin UI    │  │
│  │              │      │              │      │              │  │
│  │ - Profile    │      │ - Video Msgs │      │ - Provider   │  │
│  │ - Settings   │      │ - Real-time  │      │ - Budgets    │  │
│  │ - Preview    │      │ - Status     │      │ - Analytics  │  │
│  └──────┬───────┘      └──────┬───────┘      └──────┬───────┘  │
│         │                     │                      │          │
│         └─────────────────────┴──────────────────────┘          │
│                               │                                  │
│  ┌────────────────────────────▼────────────────────────────┐   │
│  │              FastAPI Backend (modules/api)              │   │
│  │  - /api/video/generate                                  │   │
│  │  - /api/video/{id}/status                              │   │
│  │  - /api/agents/{id}/profile-video                       │   │
│  │  - /api/agents/{id}/avatars                            │   │
│  └────────────────────────┬────────────────────────────────┘   │
│                            │                                     │
│  ┌────────────────────────▼────────────────────────────────┐   │
│  │         Video Provider Base Class                       │   │
│  │         (modules/providers/video_base.py)               │   │
│  │                                                          │   │
│  │  - generate_video()                                     │   │
│  │  - get_video_status()                                   │   │
│  │  - list_avatars()                                       │   │
│  │  - create_avatar_from_photo()                           │   │
│  └────────┬─────────────┬──────────────┬──────────────────┘   │
│           │             │              │                        │
│  ┌────────▼──────┐ ┌───▼──────┐ ┌────▼─────────┐             │
│  │   HeyGen      │ │   D-ID   │ │  Runway      │             │
│  │   Provider    │ │ Provider │ │  Provider    │             │
│  └────────┬──────┘ └───┬──────┘ └────┬─────────┘             │
│           │            │             │                         │
│           └────────────┴─────────────┘                         │
│                        │                                        │
│  ┌────────────────────▼─────────────────────────────┐         │
│  │          APScheduler Background Jobs              │         │
│  │  - Poll video status (async)                      │         │
│  │  - Update database when complete                  │         │
│  │  - Send WebSocket notifications                   │         │
│  └────────────────────────────────────────────────────┘        │
│                                                                  │
└──────────────────────────────────────────────────────────────────┘

External APIs:
  - HeyGen API (https://api.heygen.com)
  - D-ID API (https://api.d-id.com)
  - Runway API (https://api.runwayml.com)
```

### Data Flow: Agent Sends Video Message

```
1. User Message
   └─> Agent LLM processes
       └─> Determines video response needed
           └─> Calls video generation API
               │
2. Video Generation Request
   └─> POST /api/video/generate
       ├─> Validate: provider, agent, content
       ├─> Create VideoGeneration record (status: "queued")
       ├─> Queue background job
       └─> Return: video_id, status, estimated_time
               │
3. Background Processing
   └─> APScheduler job picks up task
       ├─> Call provider API (HeyGen/D-ID/Runway)
       ├─> Get provider task_id
       ├─> Update DB: status = "processing"
       └─> Poll status every 5-10 seconds
               │
4. Video Complete
   └─> Provider returns video URL
       ├─> Download video to storage (S3/MinIO/local)
       ├─> Update DB: status = "completed", video_url
       ├─> Send WebSocket notification
       └─> Update conversation message with video
               │
5. UI Update
   └─> WebSocket notification received
       ├─> Update chat message (replace placeholder)
       ├─> Load video player component
       └─> Display video to user
```

---

## Base Provider Class

### Core Interface

```python
# modules/providers/video_base.py

from abc import ABC, abstractmethod
from typing import Dict, Any, List, Optional
from enum import Enum
from dataclasses import dataclass
import logging

logger = logging.getLogger(__name__)


class VideoFormat(Enum):
    """Supported video output formats."""
    MP4 = "mp4"
    WEBM = "webm"
    MOV = "mov"


class VideoQuality(Enum):
    """Video quality presets."""
    LOW = "360p"      # 640x360
    STANDARD = "720p"  # 1280x720
    HIGH = "1080p"     # 1920x1080
    ULTRA = "4k"       # 3840x2160


class VideoStatus(Enum):
    """Video generation status."""
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class VideoGenerationRequest:
    """Standard video generation request."""
    text: str                          # Script/narration
    agent_id: int                      # Agent generating video
    avatar_id: Optional[str] = None    # Avatar to use (provider-specific)
    voice_id: Optional[str] = None     # Voice to use (provider-specific)
    background: Optional[Dict] = None  # Background settings
    duration: Optional[int] = None     # Max duration in seconds
    format: VideoFormat = VideoFormat.MP4
    quality: VideoQuality = VideoQuality.STANDARD
    emotion: Optional[str] = None      # Voice emotion (if supported)
    webhook_url: Optional[str] = None  # Callback URL when complete


@dataclass
class VideoGenerationResponse:
    """Standard video generation response."""
    video_id: str                      # Provider's video ID
    status: VideoStatus
    estimated_time: Optional[int] = None  # Seconds until completion
    cost_estimate: Optional[float] = None  # USD
    provider: str = ""


@dataclass
class VideoAsset:
    """Completed video asset."""
    video_id: str
    video_url: str                     # Download URL
    thumbnail_url: Optional[str] = None
    duration: float                    # Seconds
    format: VideoFormat
    resolution: str                    # e.g., "1280x720"
    file_size: int                     # Bytes
    cost: Optional[float] = None       # USD
    metadata: Dict[str, Any] = None


@dataclass
class Avatar:
    """Avatar/character that can be used in videos."""
    avatar_id: str
    name: str
    description: str
    preview_url: Optional[str] = None
    type: str = "preset"  # "preset", "custom", "photo"
    supports_emotions: bool = False
    available_poses: List[str] = None
    provider: str = ""


class BaseVideoProvider(ABC):
    """
    Base class for video generation providers.
    
    Extends BaseLLMClient to integrate with existing provider infrastructure.
    """
    
    def __init__(self, api_key: str, base_url: str = "", **kwargs):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.custom_config = kwargs
        self.timeout = kwargs.get("timeout", 300)  # 5 minutes default
        
    # ===== Abstract Methods (Must Implement) =====
    
    @abstractmethod
    def generate_video(self, request: VideoGenerationRequest) -> VideoGenerationResponse:
        """
        Generate a video. Returns immediately with video_id for polling.
        
        Args:
            request: Video generation parameters
            
        Returns:
            VideoGenerationResponse with video_id and status
        """
        pass
    
    @abstractmethod
    def get_video_status(self, video_id: str) -> VideoStatus:
        """
        Check status of video generation.
        
        Args:
            video_id: Provider's video ID
            
        Returns:
            Current VideoStatus
        """
        pass
    
    @abstractmethod
    def get_video_asset(self, video_id: str) -> VideoAsset:
        """
        Get completed video asset details and download URL.
        
        Args:
            video_id: Provider's video ID
            
        Returns:
            VideoAsset with download URL
            
        Raises:
            Exception if video not completed
        """
        pass
    
    @abstractmethod
    def list_avatars(self) -> List[Avatar]:
        """
        List available avatars/characters for this provider.
        
        Returns:
            List of Avatar objects
        """
        pass
    
    @abstractmethod
    def list_voices(self) -> List[Dict[str, Any]]:
        """
        List available voices for narration.
        
        Returns:
            List of voice dictionaries (same format as TTS providers)
        """
        pass
    
    # ===== Optional Methods (Provider-Specific) =====
    
    def create_avatar_from_photo(
        self,
        photo_url: str,
        name: str,
        **kwargs
    ) -> Avatar:
        """
        Create a custom avatar from a photo (if supported).
        
        Args:
            photo_url: URL to photo
            name: Name for the avatar
            **kwargs: Provider-specific options
            
        Returns:
            Avatar object
            
        Raises:
            NotImplementedError if provider doesn't support photo avatars
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} does not support photo avatars"
        )
    
    def cancel_video(self, video_id: str) -> bool:
        """
        Cancel a video generation in progress (if supported).
        
        Args:
            video_id: Provider's video ID
            
        Returns:
            True if cancelled successfully
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} does not support cancellation"
        )
    
    def estimate_cost(self, request: VideoGenerationRequest) -> float:
        """
        Estimate cost in USD for video generation.
        
        Args:
            request: Video generation parameters
            
        Returns:
            Estimated cost in USD
        """
        # Default implementation - override for accurate pricing
        duration = request.duration or 10
        return duration * 0.10  # $0.10 per second (conservative estimate)
    
    # ===== Helper Methods =====
    
    def _standardize_video_info(self, provider_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Standardize provider-specific video data to common format.
        
        Args:
            provider_data: Raw data from provider
            
        Returns:
            Standardized dictionary
        """
        return {
            "provider": self.__class__.__name__.replace("Client", "").lower(),
            "video_id": provider_data.get("video_id") or provider_data.get("id"),
            "status": self._map_status(provider_data.get("status")),
            "video_url": provider_data.get("video_url") or provider_data.get("url"),
            "thumbnail_url": provider_data.get("thumbnail_url"),
            "duration": provider_data.get("duration"),
            "cost": provider_data.get("cost"),
            "metadata": provider_data
        }
    
    def _map_status(self, provider_status: str) -> VideoStatus:
        """
        Map provider-specific status to VideoStatus enum.
        
        Args:
            provider_status: Provider's status string
            
        Returns:
            VideoStatus enum value
        """
        # Common mappings
        status_map = {
            "pending": VideoStatus.QUEUED,
            "queued": VideoStatus.QUEUED,
            "processing": VideoStatus.PROCESSING,
            "in_progress": VideoStatus.PROCESSING,
            "rendering": VideoStatus.PROCESSING,
            "completed": VideoStatus.COMPLETED,
            "done": VideoStatus.COMPLETED,
            "success": VideoStatus.COMPLETED,
            "failed": VideoStatus.FAILED,
            "error": VideoStatus.FAILED,
            "cancelled": VideoStatus.CANCELLED,
            "canceled": VideoStatus.CANCELLED
        }
        
        normalized = provider_status.lower() if provider_status else "queued"
        return status_map.get(normalized, VideoStatus.QUEUED)
```

---

## Provider Implementations

### 1. HeyGen Provider

```python
# modules/providers/heygen.py

import requests
from typing import List, Dict, Any, Optional
from .video_base import (
    BaseVideoProvider,
    VideoGenerationRequest,
    VideoGenerationResponse,
    VideoAsset,
    Avatar,
    VideoStatus,
    VideoFormat
)
import logging

logger = logging.getLogger(__name__)


class Client(BaseVideoProvider):
    """
    HeyGen video generation provider.
    
    Specializes in avatar-based talking head videos with photo avatar support.
    Best for consistent agent personas and professional presentations.
    """
    
    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.heygen.com",
        **kwargs
    ):
        super().__init__(api_key, base_url, **kwargs)
        self._headers = {
            "x-api-key": self.api_key,
            "accept": "application/json",
            "content-type": "application/json"
        }
    
    def generate_video(self, request: VideoGenerationRequest) -> VideoGenerationResponse:
        """
        Generate avatar video using HeyGen API.
        
        Uses V2 API endpoint with enhanced features.
        """
        try:
            # Build request payload
            video_inputs = [{
                "character": {
                    "type": "avatar" if not request.avatar_id else "avatar",
                    "avatar_id": request.avatar_id or "Daisy-inskirt-20220818",  # Default avatar
                    "avatar_style": "normal"
                },
                "voice": {
                    "type": "text",
                    "input_text": request.text,
                    "voice_id": request.voice_id or "2d5b0e6cf36f460aa7fc47e3eee4ba54",
                    **({"emotion": request.emotion} if request.emotion else {})
                },
                "background": request.background or {
                    "type": "color",
                    "value": "#FFFFFF"
                }
            }]
            
            # Video dimensions based on quality
            dimensions = self._get_dimensions(request.quality)
            
            payload = {
                "video_inputs": video_inputs,
                "dimension": dimensions,
                "caption": False,  # Optional: can enable captions
            }
            
            if request.webhook_url:
                payload["callback_url"] = request.webhook_url
            
            logger.info(
                "[HEYGEN] Generating video | avatar=%s, voice=%s, text_length=%d",
                request.avatar_id,
                request.voice_id,
                len(request.text)
            )
            
            # Make API call
            response = requests.post(
                f"{self.base_url}/v2/video/generate",
                headers=self._headers,
                json=payload,
                timeout=self.timeout
            )
            
            response.raise_for_status()
            data = response.json()
            
            video_id = data["data"]["video_id"]
            
            logger.info("[HEYGEN] Video generation started | video_id=%s", video_id)
            
            return VideoGenerationResponse(
                video_id=video_id,
                status=VideoStatus.PROCESSING,
                estimated_time=30,  # HeyGen typically takes 20-60 seconds
                cost_estimate=self.estimate_cost(request),
                provider="heygen"
            )
            
        except Exception as e:
            logger.error("[HEYGEN] Video generation failed: %s", e)
            raise
    
    def get_video_status(self, video_id: str) -> VideoStatus:
        """Check video generation status."""
        try:
            response = requests.get(
                f"{self.base_url}/v1/video/{video_id}",
                headers=self._headers,
                timeout=self.timeout
            )
            
            response.raise_for_status()
            data = response.json()
            
            status = data.get("data", {}).get("status", "pending")
            return self._map_status(status)
            
        except Exception as e:
            logger.error("[HEYGEN] Status check failed: %s", e)
            return VideoStatus.FAILED
    
    def get_video_asset(self, video_id: str) -> VideoAsset:
        """Get completed video asset."""
        try:
            response = requests.get(
                f"{self.base_url}/v1/video/{video_id}",
                headers=self._headers,
                timeout=self.timeout
            )
            
            response.raise_for_status()
            data = response.json()["data"]
            
            if data.get("status") != "completed":
                raise Exception(f"Video not ready: {data.get('status')}")
            
            return VideoAsset(
                video_id=video_id,
                video_url=data["video_url"],
                thumbnail_url=data.get("thumbnail_url"),
                duration=data.get("duration", 0),
                format=VideoFormat.MP4,
                resolution=f"{data.get('width', 1280)}x{data.get('height', 720)}",
                file_size=data.get("file_size", 0),
                cost=self._calculate_actual_cost(data.get("duration", 10)),
                metadata=data
            )
            
        except Exception as e:
            logger.error("[HEYGEN] Failed to get video asset: %s", e)
            raise
    
    def list_avatars(self) -> List[Avatar]:
        """List available HeyGen avatars."""
        try:
            response = requests.get(
                f"{self.base_url}/v2/avatars",
                headers=self._headers,
                timeout=self.timeout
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
                    supports_emotions=True,
                    provider="heygen"
                ))
            
            logger.info("[HEYGEN] Listed %d avatars", len(avatars))
            return avatars
            
        except Exception as e:
            logger.error("[HEYGEN] Failed to list avatars: %s", e)
            return []
    
    def list_voices(self) -> List[Dict[str, Any]]:
        """List available HeyGen voices."""
        try:
            response = requests.get(
                f"{self.base_url}/v2/voices",
                headers=self._headers,
                timeout=self.timeout
            )
            
            response.raise_for_status()
            data = response.json()
            
            voices = []
            for item in data.get("data", {}).get("voices", []):
                voices.append({
                    "voice_id": item["voice_id"],
                    "name": item["voice_name"],
                    "language": item.get("language", "en"),
                    "gender": item.get("gender"),
                    "preview_url": item.get("preview_audio_url"),
                    "emotions_supported": item.get("emotions_supported", False),
                    "provider": "heygen"
                })
            
            return voices
            
        except Exception as e:
            logger.error("[HEYGEN] Failed to list voices: %s", e)
            return []
    
    def create_avatar_from_photo(
        self,
        photo_url: str,
        name: str,
        **kwargs
    ) -> Avatar:
        """
        Create custom photo avatar from uploaded image.
        
        This is HeyGen's killer feature - instant talking avatars from photos.
        """
        try:
            payload = {
                "name": name,
                "image_url": photo_url,
                **kwargs
            }
            
            response = requests.post(
                f"{self.base_url}/v2/photo_avatar",
                headers=self._headers,
                json=payload,
                timeout=self.timeout
            )
            
            response.raise_for_status()
            data = response.json()["data"]
            
            avatar_id = data["avatar_id"]
            
            logger.info("[HEYGEN] Created photo avatar | avatar_id=%s", avatar_id)
            
            return Avatar(
                avatar_id=avatar_id,
                name=name,
                description=f"Custom photo avatar: {name}",
                preview_url=photo_url,
                type="photo",
                supports_emotions=True,
                provider="heygen"
            )
            
        except Exception as e:
            logger.error("[HEYGEN] Failed to create photo avatar: %s", e)
            raise
    
    def estimate_cost(self, request: VideoGenerationRequest) -> float:
        """
        Estimate cost for HeyGen video.
        
        HeyGen pricing: ~$0.12/minute
        """
        duration = request.duration or 10  # Seconds
        minutes = duration / 60
        return minutes * 0.12
    
    def _calculate_actual_cost(self, duration_seconds: float) -> float:
        """Calculate actual cost based on generated video duration."""
        minutes = duration_seconds / 60
        return minutes * 0.12
    
    def _get_dimensions(self, quality: str) -> Dict[str, int]:
        """Get video dimensions for quality preset."""
        dimensions_map = {
            "360p": {"width": 640, "height": 360},
            "720p": {"width": 1280, "height": 720},
            "1080p": {"width": 1920, "height": 1080},
            "4k": {"width": 3840, "height": 2160}
        }
        return dimensions_map.get(quality.value, {"width": 1280, "height": 720})
```

### 2. D-ID Provider

```python
# modules/providers/did.py

import requests
from typing import List, Dict, Any
from .video_base import (
    BaseVideoProvider,
    VideoGenerationRequest,
    VideoGenerationResponse,
    VideoAsset,
    Avatar,
    VideoStatus,
    VideoFormat
)
import logging

logger = logging.getLogger(__name__)


class Client(BaseVideoProvider):
    """
    D-ID video generation provider.
    
    Specializes in quick talking head videos with simple API.
    Best for cost-effective, rapid video generation.
    """
    
    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.d-id.com",
        **kwargs
    ):
        super().__init__(api_key, base_url, **kwargs)
        self._headers = {
            "authorization": f"Basic {self.api_key}",
            "accept": "application/json",
            "content-type": "application/json"
        }
    
    def generate_video(self, request: VideoGenerationRequest) -> VideoGenerationResponse:
        """Generate talking head video using D-ID."""
        try:
            payload = {
                "script": {
                    "type": "text",
                    "input": request.text,
                    **({"provider": {"type": request.voice_id}} if request.voice_id else {})
                },
                "source_url": request.avatar_id or "https://create-images-results.d-id.com/api_docs/assets/noelle.jpeg",
                "config": {
                    "result_format": request.format.value
                }
            }
            
            if request.webhook_url:
                payload["webhook"] = request.webhook_url
            
            logger.info("[D-ID] Generating video | avatar=%s, text_length=%d", request.avatar_id, len(request.text))
            
            response = requests.post(
                f"{self.base_url}/talks",
                headers=self._headers,
                json=payload,
                timeout=self.timeout
            )
            
            response.raise_for_status()
            data = response.json()
            
            video_id = data["id"]
            
            return VideoGenerationResponse(
                video_id=video_id,
                status=VideoStatus.PROCESSING,
                estimated_time=20,  # D-ID is fast: 10-30 seconds
                cost_estimate=0.30,  # Fixed cost per video
                provider="did"
            )
            
        except Exception as e:
            logger.error("[D-ID] Video generation failed: %s", e)
            raise
    
    def get_video_status(self, video_id: str) -> VideoStatus:
        """Check video status."""
        try:
            response = requests.get(
                f"{self.base_url}/talks/{video_id}",
                headers=self._headers,
                timeout=self.timeout
            )
            
            response.raise_for_status()
            data = response.json()
            
            return self._map_status(data.get("status", "created"))
            
        except Exception as e:
            logger.error("[D-ID] Status check failed: %s", e)
            return VideoStatus.FAILED
    
    def get_video_asset(self, video_id: str) -> VideoAsset:
        """Get completed video."""
        try:
            response = requests.get(
                f"{self.base_url}/talks/{video_id}",
                headers=self._headers,
                timeout=self.timeout
            )
            
            response.raise_for_status()
            data = response.json()
            
            if data.get("status") != "done":
                raise Exception(f"Video not ready: {data.get('status')}")
            
            return VideoAsset(
                video_id=video_id,
                video_url=data["result_url"],
                thumbnail_url=None,
                duration=data.get("duration", 0),
                format=VideoFormat.MP4,
                resolution="1280x720",  # D-ID default
                file_size=0,  # Not provided
                cost=0.30,  # Fixed cost
                metadata=data
            )
            
        except Exception as e:
            logger.error("[D-ID] Failed to get video asset: %s", e)
            raise
    
    def list_avatars(self) -> List[Avatar]:
        """List D-ID presenter avatars."""
        try:
            response = requests.get(
                f"{self.base_url}/actors",
                headers=self._headers,
                timeout=self.timeout
            )
            
            response.raise_for_status()
            data = response.json()
            
            avatars = []
            for item in data.get("actors", []):
                avatars.append(Avatar(
                    avatar_id=item["id"],
                    name=item["name"],
                    description=item.get("description", ""),
                    preview_url=item.get("image_url"),
                    type="preset",
                    supports_emotions=False,
                    provider="did"
                ))
            
            return avatars
            
        except Exception as e:
            logger.error("[D-ID] Failed to list avatars: %s", e)
            return []
    
    def list_voices(self) -> List[Dict[str, Any]]:
        """List D-ID voices."""
        # D-ID uses Microsoft Azure voices
        return [{
            "voice_id": "en-US-JennyNeural",
            "name": "Jenny",
            "language": "en-US",
            "gender": "female",
            "provider": "did"
        }]
    
    def estimate_cost(self, request: VideoGenerationRequest) -> float:
        """D-ID has fixed pricing per video (up to 2 minutes)."""
        return 0.30
```

### 3. Runway Provider

```python
# modules/providers/runway.py

import requests
from typing import List, Dict, Any
from .video_base import (
    BaseVideoProvider,
    VideoGenerationRequest,
    VideoGenerationResponse,
    VideoAsset,
    Avatar,
    VideoStatus,
    VideoFormat
)
import logging

logger = logging.getLogger(__name__)


class Client(BaseVideoProvider):
    """
    Runway Gen-4 video generation provider.
    
    Specializes in high-quality, cinematic video generation.
    Best for marketing content and high-production value videos.
    """
    
    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.runwayml.com/v1",
        **kwargs
    ):
        super().__init__(api_key, base_url, **kwargs)
        self._headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }
    
    def generate_video(self, request: VideoGenerationRequest) -> VideoGenerationResponse:
        """Generate video using Runway Gen-4."""
        try:
            payload = {
                "prompt": request.text,
                "model": "gen4",
                "duration": request.duration or 10,
                "resolution": request.quality.value
            }
            
            if request.avatar_id:  # Reference image
                payload["image_url"] = request.avatar_id
            
            logger.info("[RUNWAY] Generating video | prompt_length=%d", len(request.text))
            
            response = requests.post(
                f"{self.base_url}/generate",
                headers=self._headers,
                json=payload,
                timeout=self.timeout
            )
            
            response.raise_for_status()
            data = response.json()
            
            video_id = data["task_id"]
            
            return VideoGenerationResponse(
                video_id=video_id,
                status=VideoStatus.PROCESSING,
                estimated_time=90,  # Runway takes 60-180 seconds
                cost_estimate=self.estimate_cost(request),
                provider="runway"
            )
            
        except Exception as e:
            logger.error("[RUNWAY] Video generation failed: %s", e)
            raise
    
    def get_video_status(self, video_id: str) -> VideoStatus:
        """Check Runway task status."""
        try:
            response = requests.get(
                f"{self.base_url}/tasks/{video_id}",
                headers=self._headers,
                timeout=self.timeout
            )
            
            response.raise_for_status()
            data = response.json()
            
            return self._map_status(data.get("status", "pending"))
            
        except Exception as e:
            logger.error("[RUNWAY] Status check failed: %s", e)
            return VideoStatus.FAILED
    
    def get_video_asset(self, video_id: str) -> VideoAsset:
        """Get completed Runway video."""
        try:
            response = requests.get(
                f"{self.base_url}/tasks/{video_id}",
                headers=self._headers,
                timeout=self.timeout
            )
            
            response.raise_for_status()
            data = response.json()
            
            if data.get("status") != "completed":
                raise Exception(f"Video not ready: {data.get('status')}")
            
            return VideoAsset(
                video_id=video_id,
                video_url=data["output_url"],
                thumbnail_url=data.get("thumbnail_url"),
                duration=data.get("duration", 10),
                format=VideoFormat.MP4,
                resolution=data.get("resolution", "1280x720"),
                file_size=data.get("file_size", 0),
                cost=data.get("cost", self._calculate_actual_cost(data.get("duration", 10))),
                metadata=data
            )
            
        except Exception as e:
            logger.error("[RUNWAY] Failed to get video asset: %s", e)
            raise
    
    def list_avatars(self) -> List[Avatar]:
        """Runway doesn't have preset avatars - uses image references."""
        return []
    
    def list_voices(self) -> List[Dict[str, Any]]:
        """Runway doesn't have built-in voices."""
        return []
    
    def estimate_cost(self, request: VideoGenerationRequest) -> float:
        """
        Runway pricing: ~$1.00 per 10 seconds.
        """
        duration = request.duration or 10
        return (duration / 10) * 1.00
    
    def _calculate_actual_cost(self, duration_seconds: float) -> float:
        """Calculate actual cost."""
        return (duration_seconds / 10) * 1.00
```

---

## UI Dynamicity Requirements

### Agent Profile Management

#### 1. **Agent Edit Form - Profile Section**

**New Fields**:

```typescript
// Agent model extension
interface Agent {
  // ... existing fields
  profile_photo_url?: string;
  profile_video_url?: string;
  video_avatar_id?: string;      // Provider-specific avatar ID
  video_avatar_provider?: string; // "heygen", "did", "runway"
  video_voice_id?: string;        // Default voice for videos
  video_voice_provider?: string;
}
```

**UI Components**:

```tsx
// frontend/src/components/agents/tabs/ProfileTab.tsx

<ProfileTab>
  {/* Profile Photo */}
  <ProfilePhotoUpload
    currentPhoto={agent.profile_photo_url}
    onUpload={handlePhotoUpload}
    onGenerateAvatar={handleGenerateAvatar}  // New: Create HeyGen avatar
  />
  
  {/* Profile Video (Optional) */}
  <ProfileVideoSection
    videoUrl={agent.profile_video_url}
    isGenerating={videoGenerationState.isGenerating}
    progress={videoGenerationState.progress}
    onGenerate={handleGenerateProfileVideo}
    onDelete={handleDeleteProfileVideo}
  />
  
  {/* Video Settings */}
  <VideoSettingsPanel>
    <ProviderSelector
      value={agent.video_avatar_provider}
      options={['heygen', 'did', 'runway']}
      onChange={handleProviderChange}
    />
    
    {/* Avatar Selector - Dynamic based on provider */}
    <AvatarSelector
      provider={agent.video_avatar_provider}
      value={agent.video_avatar_id}
      avatars={availableAvatars}  // Fetched from provider
      onSelect={handleAvatarSelect}
      onCreateFromPhoto={handleCreatePhotoAvatar}  // HeyGen only
    />
    
    {/* Voice Selector - Dynamic based on provider */}
    <VoiceSelector
      provider={agent.video_voice_provider}
      value={agent.video_voice_id}
      voices={availableVoices}  // Fetched from provider
      onSelect={handleVoiceSelect}
      showPreview={true}
    />
  </VideoSettingsPanel>
</ProfileTab>
```

**Dynamic State Management**:

```typescript
// Video generation state
const [videoGenerationState, setVideoGenerationState] = useState({
  isGenerating: false,
  status: 'idle',        // 'idle' | 'queued' | 'processing' | 'completed' | 'failed'
  progress: 0,           // 0-100
  videoId: null,
  estimatedTime: null,
  cost: null,
  error: null
});

// WebSocket subscription for real-time updates
useEffect(() => {
  if (videoGenerationState.videoId) {
    const ws = new WebSocket(`/ws/video/${videoGenerationState.videoId}`);
    
    ws.onmessage = (event) => {
      const update = JSON.parse(event.data);
      setVideoGenerationState(prev => ({
        ...prev,
        status: update.status,
        progress: update.progress,
        videoUrl: update.video_url
      }));
    };
    
    return () => ws.close();
  }
}, [videoGenerationState.videoId]);
```

#### 2. **Avatar Creation from Photo Flow**

```tsx
// frontend/src/components/agents/ProfilePhotoUpload.tsx

const handleGenerateAvatar = async (photoFile: File) => {
  // 1. Upload photo
  const photoUrl = await uploadPhoto(photoFile);
  
  // 2. Create HeyGen avatar
  setAvatarCreationState({ status: 'creating', progress: 0 });
  
  const response = await api.post('/api/video/avatars/create', {
    provider: 'heygen',
    photo_url: photoUrl,
    agent_id: agentId,
    name: agent.name
  });
  
  // 3. Poll for avatar training completion
  const avatarId = response.data.avatar_id;
  pollAvatarStatus(avatarId);
};

const pollAvatarStatus = async (avatarId: string) => {
  const interval = setInterval(async () => {
    const status = await api.get(`/api/video/avatars/${avatarId}/status`);
    
    setAvatarCreationState({
      status: status.data.status,
      progress: status.data.progress
    });
    
    if (status.data.status === 'completed') {
      clearInterval(interval);
      // Update agent with new avatar
      updateAgent({ video_avatar_id: avatarId });
    }
  }, 5000); // Poll every 5 seconds
};
```

### Chat Interface - Video Messages

#### 1. **Video Message Component**

```tsx
// frontend/src/components/chat/VideoMessage.tsx

interface VideoMessageProps {
  videoId: string;
  status: VideoStatus;
  videoUrl?: string;
  thumbnailUrl?: string;
  duration?: number;
  cost?: number;
  metadata?: any;
}

const VideoMessage: React.FC<VideoMessageProps> = ({
  videoId,
  status,
  videoUrl,
  thumbnailUrl,
  duration,
  cost
}) => {
  const [isPlaying, setIsPlaying] = useState(false);
  
  // Real-time status updates via WebSocket
  const { currentStatus, progress } = useVideoStatus(videoId);
  
  return (
    <Box className="video-message">
      {currentStatus === 'processing' && (
        <VideoGeneratingPlaceholder
          progress={progress}
          estimatedTime={metadata?.estimated_time}
        />
      )}
      
      {currentStatus === 'completed' && (
        <VideoPlayer
          url={videoUrl}
          thumbnail={thumbnailUrl}
          duration={duration}
          autoPlay={false}
          controls={true}
          onPlay={() => setIsPlaying(true)}
          onPause={() => setIsPlaying(false)}
        />
      )}
      
      {currentStatus === 'failed' && (
        <VideoErrorState
          error={metadata?.error}
          onRetry={() => retryVideoGeneration(videoId)}
        />
      )}
      
      {/* Video metadata footer */}
      <VideoMetadata
        duration={duration}
        provider={metadata?.provider}
        cost={cost}
      />
    </Box>
  );
};
```

#### 2. **Video Generation Trigger**

```typescript
// Agent decides to send video response
const handleSendVideoMessage = async (script: string) => {
  // 1. Create placeholder message
  const placeholderMessage = await createMessage({
    type: 'video',
    status: 'generating',
    content: script
  });
  
  // 2. Request video generation
  const response = await api.post('/api/video/generate', {
    agent_id: agentId,
    conversation_id: conversationId,
    text: script,
    provider: agent.video_avatar_provider,
    avatar_id: agent.video_avatar_id,
    voice_id: agent.video_voice_id
  });
  
  // 3. Update message with video ID
  updateMessage(placeholderMessage.id, {
    video_id: response.data.video_id,
    estimated_time: response.data.estimated_time
  });
  
  // 4. WebSocket will handle status updates
};
```

### Settings Page - Video Configuration

#### 1. **Model Configuration Tab - Video Generation**

```tsx
// frontend/src/components/settings/ModelConfigurationTab.tsx

// Add video generation card (similar to audio_generation)
<Paper sx={{ p: 3 }}>
  <Box sx={{ display: 'flex', alignItems: 'center', mb: 2 }}>
    <Typography variant="h6" sx={{ flexGrow: 1 }}>
      Video Generation
    </Typography>
    <Chip label="Video" size="small" color="secondary" variant="outlined" />
  </Box>
  
  <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
    Generate videos from text and images
  </Typography>
  
  {/* Provider Selection */}
  <StaticModelSelector
    capability="video_generation"
    value={capabilityModels.video_generation || ''}
    onChange={(value) => setCapabilityModels(prev => ({
      ...prev,
      video_generation: value
    }))}
    label="Default Video Provider"
    placeholder="Select video generation provider..."
    showProvider={true}
    size="small"
    staticLabel="Provider"
    displayFormat="compact"
  />
  
  {/* Cost Budget Settings */}
  <Box sx={{ mt: 2 }}>
    <TextField
      label="Monthly Budget (USD)"
      type="number"
      value={videoBudget.monthly_limit}
      onChange={(e) => updateVideoBudget({ monthly_limit: e.target.value })}
      helperText="Set spending limit for video generation"
    />
  </Box>
</Paper>
```

#### 2. **Provider Configuration Tab - Video Providers**

```tsx
// Add video provider cards to existing provider list
{providers
  .filter(p => p.provider_type === 'video')
  .map(provider => (
    <Card key={provider.name}>
      <CardContent>
        <Typography variant="h6">{provider.display_name}</Typography>
        
        {/* API Key Configuration */}
        <TextField
          label="API Key"
          type="password"
          value={provider.api_key || ''}
          onChange={(e) => updateProviderConfig(provider.name, {
            api_key: e.target.value
          })}
        />
        
        {/* Provider-Specific Settings */}
        {provider.name === 'heygen' && (
          <>
            <FormControlLabel
              control={<Switch />}
              label="Enable Photo Avatars"
            />
            <FormControlLabel
              control={<Switch />}
              label="Use Webhooks"
            />
          </>
        )}
        
        {/* Test Connection */}
        <Button
          variant="outlined"
          startIcon={<TestIcon />}
          onClick={() => testProviderConnection(provider.name)}
        >
          Test Connection
        </Button>
        
        {/* View Available Avatars */}
        <Button
          variant="text"
          onClick={() => openAvatarBrowser(provider.name)}
        >
          Browse Avatars
        </Button>
      </CardContent>
    </Card>
  ))}
```

### Avatar Browser Modal

```tsx
// frontend/src/components/video/AvatarBrowserModal.tsx

interface AvatarBrowserProps {
  provider: string;
  onSelect: (avatarId: string) => void;
  onClose: () => void;
}

const AvatarBrowserModal: React.FC<AvatarBrowserProps> = ({
  provider,
  onSelect,
  onClose
}) => {
  const { avatars, loading } = useAvatars(provider);
  
  return (
    <Dialog open fullWidth maxWidth="lg">
      <DialogTitle>
        Select Avatar - {provider}
      </DialogTitle>
      
      <DialogContent>
        {/* Filter Options */}
        <Box sx={{ mb: 3 }}>
          <TextField
            placeholder="Search avatars..."
            onChange={(e) => setSearchQuery(e.target.value)}
          />
          
          <Select label="Gender">
            <MenuItem value="all">All</MenuItem>
            <MenuItem value="male">Male</MenuItem>
            <MenuItem value="female">Female</MenuItem>
          </Select>
          
          <Select label="Type">
            <MenuItem value="all">All</MenuItem>
            <MenuItem value="preset">Preset</MenuItem>
            <MenuItem value="photo">Photo Avatar</MenuItem>
          </Select>
        </Box>
        
        {/* Avatar Grid */}
        <Grid container spacing={2}>
          {avatars.map(avatar => (
            <Grid item xs={12} sm={6} md={4} key={avatar.avatar_id}>
              <Card
                sx={{ cursor: 'pointer' }}
                onClick={() => onSelect(avatar.avatar_id)}
              >
                <CardMedia
                  component="img"
                  image={avatar.preview_url}
                  alt={avatar.name}
                />
                <CardContent>
                  <Typography variant="h6">{avatar.name}</Typography>
                  <Typography variant="body2" color="text.secondary">
                    {avatar.description}
                  </Typography>
                  
                  {avatar.supports_emotions && (
                    <Chip
                      label="Emotions"
                      size="small"
                      color="primary"
                      sx={{ mt: 1 }}
                    />
                  )}
                </CardContent>
              </Card>
            </Grid>
          ))}
        </Grid>
      </DialogContent>
    </Dialog>
  );
};
```

---

## Database Schema

### New Tables

#### 1. **video_generations**

Tracks all video generation requests and their status.

```sql
CREATE TABLE video_generations (
    id SERIAL PRIMARY KEY,
    
    -- Ownership
    agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    ecosystem_id INTEGER NOT NULL REFERENCES ecosystems(id) ON DELETE CASCADE,
    conversation_id INTEGER REFERENCES conversations(id) ON DELETE SET NULL,
    message_id INTEGER REFERENCES messages(id) ON DELETE SET NULL,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    
    -- Provider Info
    provider VARCHAR(50) NOT NULL,  -- 'heygen', 'did', 'runway'
    provider_video_id VARCHAR(255),  -- Provider's video ID
    
    -- Request Details
    script TEXT NOT NULL,
    avatar_id VARCHAR(255),
    voice_id VARCHAR(255),
    background JSONB,
    duration INTEGER,  -- Requested duration in seconds
    format VARCHAR(20) DEFAULT 'mp4',
    quality VARCHAR(20) DEFAULT '720p',
    emotion VARCHAR(50),
    
    -- Status Tracking
    status VARCHAR(50) NOT NULL DEFAULT 'queued',
        -- 'queued', 'processing', 'completed', 'failed', 'cancelled'
    progress INTEGER DEFAULT 0,  -- 0-100
    estimated_completion_time TIMESTAMP,
    
    -- Results
    video_url TEXT,
    thumbnail_url TEXT,
    actual_duration FLOAT,  -- Actual duration in seconds
    file_size BIGINT,  -- Bytes
    resolution VARCHAR(20),
    
    -- Cost Tracking
    estimated_cost DECIMAL(10, 4),
    actual_cost DECIMAL(10, 4),
    
    -- Metadata
    request_payload JSONB,
    response_payload JSONB,
    error_message TEXT,
    retry_count INTEGER DEFAULT 0,
    
    -- Timestamps
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    started_at TIMESTAMP,
    completed_at TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
    
    -- Indexes
    INDEX idx_video_gen_agent (agent_id),
    INDEX idx_video_gen_status (status),
    INDEX idx_video_gen_provider (provider),
    INDEX idx_video_gen_conversation (conversation_id),
    INDEX idx_video_gen_created (created_at DESC)
);
```

#### 2. **agent_avatars**

Stores custom avatars created for agents (especially photo avatars).

```sql
CREATE TABLE agent_avatars (
    id SERIAL PRIMARY KEY,
    
    -- Ownership
    agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    ecosystem_id INTEGER NOT NULL REFERENCES ecosystems(id) ON DELETE CASCADE,
    
    -- Avatar Details
    provider VARCHAR(50) NOT NULL,
    provider_avatar_id VARCHAR(255) NOT NULL,
    avatar_name VARCHAR(255) NOT NULL,
    avatar_type VARCHAR(50) NOT NULL,  -- 'photo', 'preset', 'custom'
    
    -- Source Info
    source_photo_url TEXT,
    preview_url TEXT,
    
    -- Capabilities
    supports_emotions BOOLEAN DEFAULT FALSE,
    available_poses JSONB,
    available_emotions JSONB,
    
    -- Training Status (for photo avatars)
    training_status VARCHAR(50),  -- 'pending', 'training', 'completed', 'failed'
    training_started_at TIMESTAMP,
    training_completed_at TIMESTAMP,
    
    -- Usage Stats
    video_count INTEGER DEFAULT 0,
    last_used_at TIMESTAMP,
    
    -- Metadata
    metadata JSONB,
    
    -- Timestamps
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
    
    -- Constraints
    UNIQUE (agent_id, provider, provider_avatar_id),
    
    -- Indexes
    INDEX idx_agent_avatars_agent (agent_id),
    INDEX idx_agent_avatars_provider (provider),
    INDEX idx_agent_avatars_type (avatar_type)
);
```

#### 3. **video_generation_costs**

Detailed cost tracking and budgeting.

```sql
CREATE TABLE video_generation_costs (
    id SERIAL PRIMARY KEY,
    
    -- Reference
    video_generation_id INTEGER NOT NULL REFERENCES video_generations(id) ON DELETE CASCADE,
    ecosystem_id INTEGER NOT NULL REFERENCES ecosystems(id) ON DELETE CASCADE,
    agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    
    -- Cost Details
    provider VARCHAR(50) NOT NULL,
    cost_usd DECIMAL(10, 4) NOT NULL,
    duration_seconds FLOAT NOT NULL,
    cost_per_second DECIMAL(10, 6),
    
    -- Budget Tracking
    budget_period VARCHAR(20),  -- 'daily', 'monthly'
    budget_remaining DECIMAL(10, 4),
    
    -- Metadata
    pricing_tier VARCHAR(50),
    discount_applied DECIMAL(10, 4),
    
    -- Timestamp
    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
    
    -- Indexes
    INDEX idx_video_costs_ecosystem (ecosystem_id),
    INDEX idx_video_costs_agent (agent_id),
    INDEX idx_video_costs_date (created_at DESC)
);
```

#### 4. **video_webhooks**

Webhook event log for debugging and monitoring.

```sql
CREATE TABLE video_webhooks (
    id SERIAL PRIMARY KEY,
    
    -- Reference
    video_generation_id INTEGER REFERENCES video_generations(id) ON DELETE CASCADE,
    provider VARCHAR(50) NOT NULL,
    
    -- Event Details
    event_type VARCHAR(100) NOT NULL,
    event_data JSONB NOT NULL,
    
    -- Processing
    processed BOOLEAN DEFAULT FALSE,
    processed_at TIMESTAMP,
    error_message TEXT,
    
    -- Timestamp
    received_at TIMESTAMP NOT NULL DEFAULT NOW(),
    
    -- Indexes
    INDEX idx_video_webhooks_video (video_generation_id),
    INDEX idx_video_webhooks_processed (processed),
    INDEX idx_video_webhooks_received (received_at DESC)
);
```

### Agent Table Extension

```sql
-- Add video-related columns to agents table
ALTER TABLE agents ADD COLUMN IF NOT EXISTS profile_photo_url TEXT;
ALTER TABLE agents ADD COLUMN IF NOT EXISTS profile_video_url TEXT;
ALTER TABLE agents ADD COLUMN IF NOT EXISTS video_avatar_id VARCHAR(255);
ALTER TABLE agents ADD COLUMN IF NOT EXISTS video_avatar_provider VARCHAR(50);
ALTER TABLE agents ADD COLUMN IF NOT EXISTS video_voice_id VARCHAR(255);
ALTER TABLE agents ADD COLUMN IF NOT EXISTS video_voice_provider VARCHAR(50);
ALTER TABLE agents ADD COLUMN IF NOT EXISTS video_settings JSONB DEFAULT '{}';

CREATE INDEX IF NOT EXISTS idx_agents_video_provider ON agents(video_avatar_provider);
```

---

## API Endpoints

### Video Generation Endpoints

#### 1. **Generate Video**

```python
# modules/api/video.py

@router.post("/video/generate")
@performance_logger("generate_video")
async def generate_video(
    request: VideoGenerationRequest,
    background_tasks: BackgroundTasks,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """
    Generate a video using specified provider.
    
    This endpoint queues a video generation job and returns immediately.
    Use WebSocket or polling to get status updates.
    """
    try:
        # Validate agent exists and belongs to ecosystem
        agent = db.query(Agent).filter(
            Agent.id == request.agent_id,
            Agent.ecosystem_id == ecosystem_id
        ).first()
        
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found")
        
        # Get provider configuration
        provider_name = request.provider or agent.video_avatar_provider or "heygen"
        provider_config = get_provider_config(provider_name, ecosystem_id, db)
        
        # Create video generation record
        video_gen = VideoGeneration(
            agent_id=agent.id,
            ecosystem_id=ecosystem_id,
            conversation_id=request.conversation_id,
            message_id=request.message_id,
            user_id=user.id,
            provider=provider_name,
            script=request.text,
            avatar_id=request.avatar_id or agent.video_avatar_id,
            voice_id=request.voice_id or agent.video_voice_id,
            background=request.background,
            duration=request.duration,
            format=request.format,
            quality=request.quality,
            emotion=request.emotion,
            status="queued",
            estimated_cost=0.0  # Will be calculated
        )
        
        db.add(video_gen)
        db.commit()
        db.refresh(video_gen)
        
        # Queue background job for actual generation
        background_tasks.add_task(
            process_video_generation,
            video_gen.id,
            provider_config
        )
        
        logger.info(
            "[VIDEO] Video generation queued | id=%d, agent=%s, provider=%s",
            video_gen.id,
            agent.name,
            provider_name
        )
        
        return {
            "video_id": video_gen.id,
            "provider_video_id": None,  # Will be set when processing starts
            "status": "queued",
            "estimated_time": 30,  # Seconds
            "estimated_cost": video_gen.estimated_cost
        }
        
    except Exception as e:
        logger.error("[VIDEO] Generation request failed: %s", e)
        raise HTTPException(status_code=500, detail=str(e))
```

#### 2. **Get Video Status**

```python
@router.get("/video/{video_id}/status")
@performance_logger("get_video_status")
async def get_video_status(
    video_id: int,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """Get current status of video generation."""
    video_gen = db.query(VideoGeneration).filter(
        VideoGeneration.id == video_id,
        VideoGeneration.ecosystem_id == ecosystem_id
    ).first()
    
    if not video_gen:
        raise HTTPException(status_code=404, detail="Video not found")
    
    return {
        "video_id": video_gen.id,
        "provider_video_id": video_gen.provider_video_id,
        "status": video_gen.status,
        "progress": video_gen.progress,
        "video_url": video_gen.video_url,
        "thumbnail_url": video_gen.thumbnail_url,
        "duration": video_gen.actual_duration,
        "cost": float(video_gen.actual_cost) if video_gen.actual_cost else None,
        "error": video_gen.error_message,
        "created_at": video_gen.created_at,
        "completed_at": video_gen.completed_at
    }
```

#### 3. **List Agent Videos**

```python
@router.get("/agents/{agent_id}/videos")
@performance_logger("list_agent_videos")
async def list_agent_videos(
    agent_id: int,
    limit: int = 50,
    offset: int = 0,
    status: Optional[str] = None,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """List all videos generated by an agent."""
    query = db.query(VideoGeneration).filter(
        VideoGeneration.agent_id == agent_id,
        VideoGeneration.ecosystem_id == ecosystem_id
    )
    
    if status:
        query = query.filter(VideoGeneration.status == status)
    
    videos = query.order_by(
        VideoGeneration.created_at.desc()
    ).offset(offset).limit(limit).all()
    
    return {
        "videos": [
            {
                "id": v.id,
                "status": v.status,
                "script": v.script[:100],  # Preview
                "video_url": v.video_url,
                "duration": v.actual_duration,
                "cost": float(v.actual_cost) if v.actual_cost else None,
                "created_at": v.created_at
            }
            for v in videos
        ],
        "total": query.count()
    }
```

### Avatar Management Endpoints

#### 4. **Create Avatar from Photo**

```python
@router.post("/video/avatars/create")
@performance_logger("create_avatar_from_photo")
async def create_avatar_from_photo(
    request: CreateAvatarRequest,
    background_tasks: BackgroundTasks,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """
    Create a custom avatar from a photo (HeyGen only).
    
    This is async - avatar training takes 5-10 minutes.
    """
    try:
        # Validate provider supports photo avatars
        if request.provider != "heygen":
            raise HTTPException(
                status_code=400,
                detail="Only HeyGen supports photo avatars"
            )
        
        # Get provider client
        provider_config = get_provider_config(request.provider, ecosystem_id, db)
        provider = get_video_provider_client(request.provider, provider_config)
        
        # Create avatar record
        avatar = AgentAvatar(
            agent_id=request.agent_id,
            ecosystem_id=ecosystem_id,
            provider=request.provider,
            avatar_name=request.name,
            avatar_type="photo",
            source_photo_url=request.photo_url,
            training_status="pending"
        )
        
        db.add(avatar)
        db.commit()
        db.refresh(avatar)
        
        # Queue avatar creation job
        background_tasks.add_task(
            process_avatar_creation,
            avatar.id,
            provider,
            request.photo_url,
            request.name
        )
        
        return {
            "avatar_id": avatar.id,
            "status": "pending",
            "estimated_time": 600  # 10 minutes
        }
        
    except Exception as e:
        logger.error("[VIDEO] Avatar creation failed: %s", e)
        raise HTTPException(status_code=500, detail=str(e))
```

#### 5. **List Available Avatars**

```python
@router.get("/video/avatars")
@performance_logger("list_avatars")
async def list_avatars(
    provider: str = "heygen",
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """List avatars available from provider."""
    try:
        provider_config = get_provider_config(provider, ecosystem_id, db)
        provider_client = get_video_provider_client(provider, provider_config)
        
        avatars = provider_client.list_avatars()
        
        return {
            "provider": provider,
            "avatars": [
                {
                    "avatar_id": a.avatar_id,
                    "name": a.name,
                    "description": a.description,
                    "preview_url": a.preview_url,
                    "type": a.type,
                    "supports_emotions": a.supports_emotions
                }
                for a in avatars
            ]
        }
        
    except Exception as e:
        logger.error("[VIDEO] Failed to list avatars: %s", e)
        raise HTTPException(status_code=500, detail=str(e))
```

#### 6. **List Available Voices**

```python
@router.get("/video/voices")
@performance_logger("list_voices")
async def list_voices(
    provider: str = "heygen",
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """List voices available from provider."""
    try:
        provider_config = get_provider_config(provider, ecosystem_id, db)
        provider_client = get_video_provider_client(provider, provider_config)
        
        voices = provider_client.list_voices()
        
        return {
            "provider": provider,
            "voices": voices
        }
        
    except Exception as e:
        logger.error("[VIDEO] Failed to list voices: %s", e)
        raise HTTPException(status_code=500, detail=str(e))
```

### Webhook Endpoints

#### 7. **Provider Webhooks**

```python
@router.post("/webhooks/video/{provider}")
async def video_webhook(
    provider: str,
    request: Request,
    db: Session = Depends(get_db)
):
    """
    Receive webhook notifications from video providers.
    
    Providers send updates when video generation completes.
    """
    try:
        payload = await request.json()
        
        logger.info("[VIDEO] Webhook received | provider=%s", provider)
        
        # Store webhook event
        webhook = VideoWebhook(
            provider=provider,
            event_type=payload.get("event", "unknown"),
            event_data=payload,
            processed=False
        )
        
        db.add(webhook)
        db.commit()
        
        # Process webhook based on provider
        if provider == "heygen":
            process_heygen_webhook(payload, db)
        elif provider == "did":
            process_did_webhook(payload, db)
        elif provider == "runway":
            process_runway_webhook(payload, db)
        
        return {"status": "received"}
        
    except Exception as e:
        logger.error("[VIDEO] Webhook processing failed: %s", e)
        return {"status": "error", "message": str(e)}
```

---

## Integration Points

### 1. **Agent Response Generation**

**How agents decide to send video responses:**

```python
# modules/agents/unified_agent.py

class UnifiedAgent:
    def _should_respond_with_video(
        self,
        conversation_context: Dict[str, Any],
        response_text: str
    ) -> bool:
        """
        Determine if response should be delivered as video.
        
        Criteria:
        - Agent has video capabilities configured
        - Response is substantial (>100 words)
        - User preference or conversation context indicates video
        - Within budget limits
        """
        # Check agent has video settings
        if not self.agent.video_avatar_id:
            return False
        
        # Check response length
        word_count = len(response_text.split())
        if word_count < 100:
            return False
        
        # Check budget
        if not self._check_video_budget():
            return False
        
        # Check conversation context
        if conversation_context.get("prefer_video"):
            return True
        
        # Check for video trigger words
        video_triggers = [
            "explain",
            "walk me through",
            "show me",
            "demonstrate",
            "present"
        ]
        
        user_message = conversation_context.get("last_user_message", "").lower()
        if any(trigger in user_message for trigger in video_triggers):
            return True
        
        return False
    
    async def _generate_video_response(
        self,
        response_text: str,
        conversation_id: int
    ):
        """Generate video from text response."""
        try:
            # Create video generation request
            response = await self.http_client.post(
                "/api/video/generate",
                json={
                    "agent_id": self.agent.id,
                    "conversation_id": conversation_id,
                    "text": response_text,
                    "provider": self.agent.video_avatar_provider,
                    "avatar_id": self.agent.video_avatar_id,
                    "voice_id": self.agent.video_voice_id,
                    "emotion": self._determine_emotion(response_text)
                }
            )
            
            video_id = response["video_id"]
            
            # Return placeholder message
            return {
                "type": "video",
                "status": "generating",
                "video_id": video_id,
                "estimated_time": response["estimated_time"],
                "text_fallback": response_text
            }
            
        except Exception as e:
            logger.error("[AGENT] Video generation failed: %s", e)
            # Fallback to text response
            return {
                "type": "text",
                "content": response_text
            }
```

### 2. **Background Job Processing**

**APScheduler job for polling video status:**

```python
# modules/jobs/video_processor.py

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from modules.providers.factory import get_video_provider_client

async def process_video_generation(
    video_gen_id: int,
    provider_config: Dict[str, Any]
):
    """
    Process video generation job.
    
    1. Call provider API to start generation
    2. Poll status every 5-10 seconds
    3. Download completed video
    4. Update database
    5. Send WebSocket notification
    """
    db = get_db_session()
    
    try:
        # Get video generation record
        video_gen = db.query(VideoGeneration).get(video_gen_id)
        if not video_gen:
            return
        
        # Get provider client
        provider = get_video_provider_client(
            video_gen.provider,
            provider_config
        )
        
        # Build request
        request = VideoGenerationRequest(
            text=video_gen.script,
            agent_id=video_gen.agent_id,
            avatar_id=video_gen.avatar_id,
            voice_id=video_gen.voice_id,
            background=video_gen.background,
            duration=video_gen.duration,
            format=video_gen.format,
            quality=video_gen.quality,
            emotion=video_gen.emotion
        )
        
        # Start generation
        response = provider.generate_video(request)
        
        # Update record
        video_gen.provider_video_id = response.video_id
        video_gen.status = "processing"
        video_gen.started_at = datetime.utcnow()
        video_gen.estimated_cost = response.cost_estimate
        db.commit()
        
        # Poll for completion
        max_polls = 60  # 5 minutes max
        poll_interval = 5  # seconds
        
        for i in range(max_polls):
            await asyncio.sleep(poll_interval)
            
            status = provider.get_video_status(response.video_id)
            
            # Update progress
            video_gen.progress = min(95, (i / max_polls) * 100)
            video_gen.status = status.value
            db.commit()
            
            # Send WebSocket update
            await send_websocket_update(video_gen_id, {
                "status": status.value,
                "progress": video_gen.progress
            })
            
            if status == VideoStatus.COMPLETED:
                # Get video asset
                asset = provider.get_video_asset(response.video_id)
                
                # Download video to storage
                video_url = await download_and_store_video(
                    asset.video_url,
                    video_gen.id
                )
                
                # Update record
                video_gen.status = "completed"
                video_gen.progress = 100
                video_gen.video_url = video_url
                video_gen.thumbnail_url = asset.thumbnail_url
                video_gen.actual_duration = asset.duration
                video_gen.file_size = asset.file_size
                video_gen.actual_cost = asset.cost
                video_gen.completed_at = datetime.utcnow()
                db.commit()
                
                # Record cost
                record_video_cost(video_gen, db)
                
                # Send completion notification
                await send_websocket_update(video_gen_id, {
                    "status": "completed",
                    "video_url": video_url,
                    "duration": asset.duration,
                    "cost": asset.cost
                })
                
                # Update conversation message if linked
                if video_gen.message_id:
                    update_message_with_video(
                        video_gen.message_id,
                        video_url,
                        db
                    )
                
                logger.info(
                    "[VIDEO] Generation completed | id=%d, duration=%.1fs, cost=$%.2f",
                    video_gen.id,
                    asset.duration,
                    asset.cost
                )
                
                break
                
            elif status == VideoStatus.FAILED:
                video_gen.status = "failed"
                video_gen.error_message = "Provider reported failure"
                db.commit()
                
                await send_websocket_update(video_gen_id, {
                    "status": "failed",
                    "error": video_gen.error_message
                })
                
                break
        
    except Exception as e:
        logger.error("[VIDEO] Processing failed: %s", e)
        
        video_gen.status = "failed"
        video_gen.error_message = str(e)
        db.commit()
        
        await send_websocket_update(video_gen_id, {
            "status": "failed",
            "error": str(e)
        })
    
    finally:
        db.close()
```

### 3. **WebSocket Real-Time Updates**

```python
# modules/api/websockets.py

from fastapi import WebSocket

@router.websocket("/ws/video/{video_id}")
async def video_status_websocket(
    websocket: WebSocket,
    video_id: int
):
    """
    WebSocket endpoint for real-time video generation updates.
    
    Clients connect and receive status updates as video generates.
    """
    await websocket.accept()
    
    try:
        # Subscribe to video updates
        channel = f"video:{video_id}"
        
        async for message in subscribe_to_channel(channel):
            await websocket.send_json(message)
            
            # Close connection when complete or failed
            if message.get("status") in ["completed", "failed", "cancelled"]:
                break
        
    except WebSocketDisconnect:
        logger.info("[WS] Client disconnected from video:%d", video_id)
    
    finally:
        await websocket.close()
```

---

## Cost Management

### Budget Configuration

**Ecosystem-Level Budgets:**

```yaml
# config/ecosystems/{ecosystem_name}/settings.yaml

video_generation:
  enabled: true
  default_provider: "heygen"
  
  budgets:
    daily_limit_usd: 50.00
    monthly_limit_usd: 1000.00
    per_video_limit_usd: 5.00
    
  cost_alerts:
    - threshold: 0.5  # 50% of budget
      notify: ["admin@example.com"]
    - threshold: 0.8  # 80% of budget
      notify: ["admin@example.com", "finance@example.com"]
    - threshold: 0.95  # 95% of budget
      action: "pause_generation"
  
  provider_preferences:
    - provider: "heygen"
      priority: 1
      max_cost_per_video: 0.50
    - provider: "did"
      priority: 2
      max_cost_per_video: 0.30
    - provider: "runway"
      priority: 3
      max_cost_per_video: 5.00
```

### Budget Checking

```python
# modules/video/budget_manager.py

class VideoBudgetManager:
    """Manage video generation budgets and cost tracking."""
    
    def check_budget(
        self,
        ecosystem_id: int,
        estimated_cost: float,
        db: Session
    ) -> Tuple[bool, str]:
        """
        Check if video generation is within budget.
        
        Returns:
            (can_proceed, reason)
        """
        # Get budget config
        config = get_ecosystem_video_config(ecosystem_id, db)
        
        # Check daily budget
        today_costs = self.get_daily_costs(ecosystem_id, db)
        daily_limit = config.get("budgets", {}).get("daily_limit_usd", 50.00)
        
        if today_costs + estimated_cost > daily_limit:
            return False, f"Daily budget exceeded: ${today_costs:.2f} / ${daily_limit:.2f}"
        
        # Check monthly budget
        month_costs = self.get_monthly_costs(ecosystem_id, db)
        monthly_limit = config.get("budgets", {}).get("monthly_limit_usd", 1000.00)
        
        if month_costs + estimated_cost > monthly_limit:
            return False, f"Monthly budget exceeded: ${month_costs:.2f} / ${monthly_limit:.2f}"
        
        # Check per-video limit
        per_video_limit = config.get("budgets", {}).get("per_video_limit_usd", 5.00)
        
        if estimated_cost > per_video_limit:
            return False, f"Video cost ${estimated_cost:.2f} exceeds limit ${per_video_limit:.2f}"
        
        return True, "Within budget"
    
    def get_daily_costs(self, ecosystem_id: int, db: Session) -> float:
        """Get total video costs for today."""
        today = date.today()
        
        costs = db.query(
            func.sum(VideoGenerationCost.cost_usd)
        ).filter(
            VideoGenerationCost.ecosystem_id == ecosystem_id,
            func.date(VideoGenerationCost.created_at) == today
        ).scalar()
        
        return float(costs or 0)
    
    def get_monthly_costs(self, ecosystem_id: int, db: Session) -> float:
        """Get total video costs for this month."""
        first_day = date.today().replace(day=1)
        
        costs = db.query(
            func.sum(VideoGenerationCost.cost_usd)
        ).filter(
            VideoGenerationCost.ecosystem_id == ecosystem_id,
            VideoGenerationCost.created_at >= first_day
        ).scalar()
        
        return float(costs or 0)
    
    def record_cost(
        self,
        video_gen: VideoGeneration,
        db: Session
    ):
        """Record video generation cost."""
        cost_record = VideoGenerationCost(
            video_generation_id=video_gen.id,
            ecosystem_id=video_gen.ecosystem_id,
            agent_id=video_gen.agent_id,
            provider=video_gen.provider,
            cost_usd=video_gen.actual_cost,
            duration_seconds=video_gen.actual_duration,
            cost_per_second=video_gen.actual_cost / video_gen.actual_duration if video_gen.actual_duration else 0,
            budget_period="monthly"
        )
        
        db.add(cost_record)
        db.commit()
        
        # Check if alerts need to be sent
        self.check_budget_alerts(video_gen.ecosystem_id, db)
```

### Cost Analytics

```python
@router.get("/video/analytics/costs")
@performance_logger("video_cost_analytics")
async def get_video_cost_analytics(
    period: str = "month",  # 'day', 'week', 'month'
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """Get cost analytics for video generation."""
    
    # Determine date range
    if period == "day":
        start_date = date.today()
    elif period == "week":
        start_date = date.today() - timedelta(days=7)
    else:  # month
        start_date = date.today().replace(day=1)
    
    # Total costs
    total_cost = db.query(
        func.sum(VideoGenerationCost.cost_usd)
    ).filter(
        VideoGenerationCost.ecosystem_id == ecosystem_id,
        VideoGenerationCost.created_at >= start_date
    ).scalar() or 0
    
    # Costs by provider
    provider_costs = db.query(
        VideoGenerationCost.provider,
        func.sum(VideoGenerationCost.cost_usd).label("total"),
        func.count(VideoGenerationCost.id).label("count")
    ).filter(
        VideoGenerationCost.ecosystem_id == ecosystem_id,
        VideoGenerationCost.created_at >= start_date
    ).group_by(VideoGenerationCost.provider).all()
    
    # Costs by agent
    agent_costs = db.query(
        Agent.name,
        func.sum(VideoGenerationCost.cost_usd).label("total"),
        func.count(VideoGenerationCost.id).label("count")
    ).join(
        Agent, VideoGenerationCost.agent_id == Agent.id
    ).filter(
        VideoGenerationCost.ecosystem_id == ecosystem_id,
        VideoGenerationCost.created_at >= start_date
    ).group_by(Agent.name).all()
    
    # Budget status
    config = get_ecosystem_video_config(ecosystem_id, db)
    budget_limit = config.get("budgets", {}).get(f"{period}ly_limit_usd", 1000.00)
    
    return {
        "period": period,
        "total_cost": float(total_cost),
        "budget_limit": budget_limit,
        "budget_used_percent": (total_cost / budget_limit * 100) if budget_limit > 0 else 0,
        "by_provider": [
            {
                "provider": p.provider,
                "total_cost": float(p.total),
                "video_count": p.count,
                "avg_cost_per_video": float(p.total / p.count) if p.count > 0 else 0
            }
            for p in provider_costs
        ],
        "by_agent": [
            {
                "agent_name": a.name,
                "total_cost": float(a.total),
                "video_count": a.count,
                "avg_cost_per_video": float(a.total / a.count) if a.count > 0 else 0
            }
            for a in agent_costs
        ]
    }
```

---

**✅ Complete Architecture Mapped!**

This comprehensive document now includes all 10 sections needed for implementation. Want me to proceed with creating the actual provider implementations, migrations, and configurations?

