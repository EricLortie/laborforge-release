# Video Provider Integration

**Status**: Active  
**Version**: 0.9.72+  
**Last Updated**: October 14, 2025

---

## Overview

LaborForge's video provider system enables AI agents to generate professional avatar videos using multiple providers (HeyGen, D-ID, Runway, etc.). The architecture follows the same pattern as voice providers (TTS/STT), providing a consistent, extensible interface for video generation.

## Quick Start

### Using HeyGen Provider

```python
from modules.video.heygen_provider import HeyGenVideoProvider
from modules.video.video_base import VideoRequest, VideoQuality

# Initialize provider
provider = HeyGenVideoProvider(
    ecosystem_id=1,
    api_key="your_heygen_api_key"
)

# Generate video
request = VideoRequest(
    text="Welcome to our platform!",
    ecosystem_id=1,
    avatar_id="Daisy-inskirt-20220818",
    voice_id="2d5b0e6cf36f460aa7fc47e3eee4ba54",
    quality=VideoQuality.STANDARD
)

response = await provider.generate(request)
print(f"Video URL: {response.video_url}")
```

### Via Agent Tool

Agents can use the `generate_video` tool automatically:

```python
from modules.agents.video_executor import get_video_executor

executor = get_video_executor()

result = await executor.generate_video(
    ecosystem_id=1,
    text="Our Q4 results show significant growth...",
    agent_id=5,
    avatar_id="professional_male",
    voice_id="en-US-neural"
)
```

---

## Architecture

### Provider Pattern

```
modules/video/
├── video_base.py          # Base classes (VideoProvider, VideoRequest, VideoResponse)
├── heygen_provider.py     # HeyGen implementation
├── (future) did_provider.py     # D-ID implementation
├── (future) runway_provider.py  # Runway implementation
└── __init__.py
```

### Core Components

1. **VideoProvider**: Abstract base class all providers implement
2. **VideoRequest**: Standardized request model
3. **VideoResponse**: Standardized response model
4. **VideoExecutor**: Orchestrates provider selection and execution
5. **Configuration**: YAML-based provider configuration

### Data Flow

```
Agent Tool
    ↓
VideoExecutor
    ↓
Provider Selection (based on ecosystem config)
    ↓
HeyGenVideoProvider / DIDVideoProvider / RunwayVideoProvider
    ↓
Provider API (HeyGen, D-ID, Runway)
    ↓
VideoResponse (video_id, video_url, status, cost, etc.)
    ↓
Cost Tracking (log to database)
    ↓
Return to Agent
```

---

## Available Providers

### HeyGen (Active)

**Features**:
- 140+ pre-built avatars
- 300+ voices in 40+ languages
- Custom photo avatars (instant avatar from photos)
- Emotion control (excited, friendly, serious, soothing, broadcaster)
- Multiple resolutions (720p, 1080p)
- WebM and MP4 formats

**Pricing**: ~$0.12/minute (~$0.02 for 10s video)

**Documentation**: `HEYGEN_MIGRATION_GUIDE.md`

### D-ID (Planned)

**Features**:
- Quick talking head videos
- Fast generation (10-30 seconds)
- Simple API
- Fixed pricing per video

**Pricing**: ~$0.30 per video (up to 2 minutes)

### Runway Gen-4 (Planned)

**Features**:
- High-quality, cinematic video generation
- Text-to-video
- Image-to-video
- Advanced editing capabilities

**Pricing**: ~$1.00 per 10 seconds

---

## Configuration

### Provider Configuration (YAML)

**File**: `imports/system/video_providers.yaml`

```yaml
providers:
  heygen:
    display_name: "HeyGen"
    provider_type: "video"
    is_active: true
    is_default: true
    connection_config:
      api_key_source: "ecosystem_api_key"
      base_url: "https://api.heygen.com"
      timeout: 300
    capabilities:
      video_generation: true
      photo_avatars: true
      supports_emotions: true
    cost_tracking:
      enabled: true
      cost_per_minute: 0.12
```

### API Key Configuration

Add API keys per ecosystem in the `ecosystem_api_keys` table:

```sql
INSERT INTO ecosystem_api_keys (
    ecosystem_id, 
    provider, 
    api_key, 
    is_active
) VALUES (
    1, 
    'heygen', 
    'your_heygen_api_key', 
    true
);
```

Or via the UI: **Settings > Provider Configuration > HeyGen**

---

## API Reference

### VideoProvider Interface

```python
class VideoProvider(ABC):
    """Abstract base class for video generation providers."""
    
    async def generate(self, req: VideoRequest) -> VideoResponse:
        """Generate a video from the given request."""
        pass
    
    async def get_status(self, video_id: str) -> VideoStatus:
        """Check the status of an in-progress video generation."""
        pass
    
    async def get_video(self, video_id: str) -> VideoResponse:
        """Get a completed video's details and download URL."""
        pass
    
    async def list_avatars(self) -> List[Avatar]:
        """List available avatars from this provider."""
        pass
    
    async def list_voices(self) -> List[Voice]:
        """List available voices from this provider."""
        pass
    
    async def create_avatar_from_photo(
        self, photo_url: str, name: str, **kwargs
    ) -> Avatar:
        """Create a custom avatar from a photo (if supported)."""
        pass
    
    async def estimate_cost(self, req: VideoRequest) -> float:
        """Estimate the cost of generating a video."""
        pass
```

### VideoRequest

```python
@dataclass
class VideoRequest:
    text: str                           # Script/narration text
    ecosystem_id: int                   # Ecosystem ID
    agent_id: Optional[int]             # Agent ID (optional)
    conversation_id: Optional[int]      # Conversation ID (optional)
    avatar_id: Optional[str]            # Avatar identifier
    voice_id: Optional[str]             # Voice identifier
    title: Optional[str]                # Video title
    quality: VideoQuality               # 360p, 720p, 1080p, 4k
    format: VideoFormat                 # mp4, webm, mov
    duration: Optional[int]             # Max duration in seconds
    background: Optional[Dict]          # Background settings
    metadata: Optional[Dict]            # Additional parameters
```

### VideoResponse

```python
@dataclass
class VideoResponse:
    success: bool                       # Success flag
    video_id: str                       # Provider's video ID
    video_url: Optional[str]            # Download/stream URL
    thumbnail_url: Optional[str]        # Thumbnail URL
    status: VideoStatus                 # pending, processing, completed, failed
    duration_seconds: Optional[float]   # Actual duration
    resolution: Optional[str]           # e.g., "1280x720"
    format: VideoFormat                 # mp4, webm, mov
    file_size_bytes: Optional[int]      # File size
    cost_usd: Optional[float]           # Actual cost
    estimated_cost_usd: Optional[float] # Estimated cost
    error_message: Optional[str]        # Error description
    metadata: Optional[Dict]            # Additional data
    created_at: datetime                # Creation timestamp
```

---

## Usage Examples

### Generate Simple Video

```python
from modules.video.heygen_provider import HeyGenVideoProvider
from modules.video.video_base import VideoRequest, VideoQuality

provider = HeyGenVideoProvider(ecosystem_id=1, api_key="...")

request = VideoRequest(
    text="Hello! Welcome to our platform.",
    ecosystem_id=1,
    quality=VideoQuality.STANDARD
)

response = await provider.generate(request)

if response.success:
    print(f"Video ID: {response.video_id}")
    print(f"Status: {response.status.value}")
else:
    print(f"Error: {response.error_message}")
```

### Generate with Custom Avatar and Voice

```python
request = VideoRequest(
    text="Our Q4 results show significant growth in all sectors.",
    ecosystem_id=1,
    agent_id=5,
    avatar_id="professional_male",
    voice_id="en-US-neural-male",
    title="Q4 Financial Report",
    quality=VideoQuality.HIGH
)

response = await provider.generate(request)
```

### List Available Avatars

```python
avatars = await provider.list_avatars()

for avatar in avatars:
    print(f"{avatar.name}: {avatar.description}")
    print(f"  ID: {avatar.avatar_id}")
    print(f"  Gender: {avatar.gender}")
    print(f"  Emotions: {avatar.supports_emotions}")
```

### Create Photo Avatar (HeyGen)

```python
avatar = await provider.create_avatar_from_photo(
    photo_url="https://example.com/agent-photo.jpg",
    name="Custom Agent Avatar"
)

print(f"Created avatar ID: {avatar.avatar_id}")

# Use in video generation
request = VideoRequest(
    text="Hello, I'm your custom agent!",
    avatar_id=avatar.avatar_id,
    ...
)
```

### Poll for Video Completion

```python
from modules.video.video_base import VideoStatus

response = await provider.generate(request)
video_id = response.video_id

while True:
    status = await provider.get_status(video_id)
    print(f"Status: {status.value}")
    
    if status == VideoStatus.COMPLETED:
        video = await provider.get_video(video_id)
        print(f"Video ready: {video.video_url}")
        break
    elif status == VideoStatus.FAILED:
        print("Video generation failed")
        break
    
    await asyncio.sleep(5)  # Poll every 5 seconds
```

---

## Cost Tracking

Video generation costs are automatically tracked in the database:

```python
# Cost is logged automatically by VideoExecutor
result = await executor.generate_video(
    ecosystem_id=1,
    text="...",
    ...
)

# Access cost data
print(f"Estimated: ${result.metadata['estimated_cost_usd']:.2f}")
print(f"Actual: ${result.metadata['cost_usd']:.2f}")
```

Query costs from database:

```sql
SELECT 
    provider,
    SUM(cost_usd) as total_cost,
    COUNT(*) as video_count,
    AVG(cost_usd) as avg_cost_per_video
FROM video_generation_costs
WHERE ecosystem_id = 1
  AND created_at >= NOW() - INTERVAL '30 days'
GROUP BY provider;
```

---

## Best Practices

### 1. Error Handling

Always check `response.success` and handle errors:

```python
response = await provider.generate(request)

if not response.success:
    logger.error(f"Video generation failed: {response.error_message}")
    # Implement retry logic or fallback
    return
```

### 2. Async/Await

Video generation is async - always use `await`:

```python
# Good
response = await provider.generate(request)

# Bad
response = provider.generate(request)  # Returns coroutine, not result
```

### 3. Cost Estimation

Estimate costs before generating expensive videos:

```python
estimated_cost = await provider.estimate_cost(request)

if estimated_cost > 5.0:  # $5 threshold
    logger.warning(f"Video will cost ${estimated_cost:.2f}, skipping")
    return
```

### 4. Timeout Configuration

Set appropriate timeouts for video generation:

```python
provider = HeyGenVideoProvider(
    ecosystem_id=1,
    api_key="...",
    timeout=600  # 10 minutes for long videos
)
```

### 5. Caching Avatars/Voices

Cache avatar and voice lists to avoid repeated API calls:

```python
# Cache for 1 hour
@lru_cache(maxsize=128)
async def get_cached_avatars(provider_name: str):
    provider = get_provider(provider_name)
    return await provider.list_avatars()
```

---

## Troubleshooting

### Common Issues

| Issue | Cause | Solution |
|-------|-------|----------|
| `VideoProviderNotConfiguredError` | No video provider set for ecosystem | Configure provider in Settings > Model Configuration |
| `API key not configured` | Missing API key | Add key to `ecosystem_api_keys` table |
| `VideoGenerationTimeoutError` | Video generation took too long | Increase `timeout` parameter |
| `ModuleNotFoundError: modules.video` | Missing module | Ensure `modules/video/` directory exists |
| `Video generation failed: 401` | Invalid API key | Verify API key is correct and active |

### Debug Logging

Enable detailed logging:

```python
import logging

logging.basicConfig(level=logging.DEBUG)
logger = logging.getLogger("modules.video")
logger.setLevel(logging.DEBUG)
```

---

## Extending the System

### Adding a New Provider

1. **Create provider class** in `modules/video/`:

```python
# modules/video/did_provider.py

from modules.video.video_base import VideoProvider, VideoRequest, VideoResponse

class DIDVideoProvider(VideoProvider):
    def __init__(self, ecosystem_id: int, api_key: str, **kwargs):
        super().__init__(ecosystem_id, api_key=api_key, **kwargs)
        self.api_key = api_key
    
    async def generate(self, req: VideoRequest) -> VideoResponse:
        # Implement D-ID API call
        pass
    
    async def get_status(self, video_id: str) -> VideoStatus:
        # Implement status check
        pass
    
    async def get_video(self, video_id: str) -> VideoResponse:
        # Implement video retrieval
        pass
```

2. **Add configuration** to `imports/system/video_providers.yaml`:

```yaml
providers:
  did:
    display_name: "D-ID"
    provider_type: "video"
    is_active: true
    connection_config:
      api_key_source: "ecosystem_api_key"
      base_url: "https://api.d-id.com"
    cost_tracking:
      enabled: true
      cost_per_video: 0.30
```

3. **Update VideoExecutor** to support new provider:

```python
# modules/agents/video_executor.py

if provider_name == "heygen":
    from modules.video.heygen_provider import HeyGenVideoProvider
    provider_class = HeyGenVideoProvider
elif provider_name == "did":
    from modules.video.did_provider import DIDVideoProvider
    provider_class = DIDVideoProvider
```

---

## Resources

- **Migration Guide**: `HEYGEN_MIGRATION_GUIDE.md`
- **Architecture**: `VIDEO_PROVIDER_ARCHITECTURE.md`
- **API Reference**: `modules/video/video_base.py`
- **HeyGen Docs**: https://docs.heygen.com/reference/api-reference
- **D-ID Docs**: https://docs.d-id.com/
- **Runway Docs**: https://docs.runwayml.com/

---

## Support

For issues, questions, or feature requests:
1. Check this documentation and migration guide
2. Review `modules/video/video_base.py` for API details
3. Examine `modules/video/heygen_provider.py` for implementation example
4. Check application logs for detailed error traces
5. Consult the changelog for recent changes

---

**Last Updated**: October 14, 2025  
**Version**: 0.9.72+  
**Status**: Active, Stable


