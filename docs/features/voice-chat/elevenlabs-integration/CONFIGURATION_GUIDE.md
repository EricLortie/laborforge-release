# ElevenLabs Voice Integration - Configuration Guide

## Overview

This guide explains how to configure ElevenLabs voice integration within the LaborForge platform, including provider setup, ecosystem configuration, and voice settings management.

## Prerequisites

### 1. ElevenLabs Account Setup
- Create an account at [ElevenLabs](https://elevenlabs.io)
- Obtain API key from the ElevenLabs dashboard
- Verify account has sufficient credits for voice operations

### 2. LaborForge Platform Access
- Admin access to LaborForge platform
- Access to ecosystem configuration settings
- Ability to modify provider configurations

## Provider Configuration

### 1. Environment Variables

#### Required Environment Variables
```bash
# ElevenLabs API Configuration
ELEVENLABS_API_KEY=your_elevenlabs_api_key_here
ELEVENLABS_DEFAULT_VOICE_ID=Rachel
ELEVENLABS_DEFAULT_TTS_MODEL=eleven_multilingual_v2
ELEVENLABS_DEFAULT_STT_MODEL=scribe_v1
```

#### Optional Environment Variables
```bash
# Advanced Configuration
ELEVENLABS_BASE_URL=https://api.elevenlabs.io/v1
ELEVENLABS_MAX_FILE_SIZE_MB=25
ELEVENLABS_DEFAULT_SAMPLE_RATE=22050
ELEVENLABS_CACHE_TTL_SECONDS=3600
```

### 2. Provider YAML Configuration

#### File: `imports/system/voice_providers.yaml`
```yaml
providers:
  elevenlabs:
    display_name: "ElevenLabs"
    description: "AI voice synthesis and speech recognition"
    provider_type: "voice"
    is_active: true
    is_default: true
    is_public: true
    connection_config:
      api_key_env: "ELEVENLABS_API_KEY"
      base_url: "https://api.elevenlabs.io/v1"
      default_voice_id: "Rachel"
      default_tts_model: "eleven_multilingual_v2"
      default_stt_model: "scribe_v1"
    voice_settings:
      stability: 0.5
      similarity_boost: 0.75
      style: 0.0
      use_speaker_boost: true
    audio_settings:
      default_format: "mp3"
      sample_rate: 22050
      max_file_size_mb: 25
    capabilities:
      - text_to_speech
      - speech_to_text
      - voice_cloning
      - real_time_streaming
    processing_capabilities:
      - multi_language_support
      - voice_customization
      - batch_processing
      - streaming_audio
    rate_limits:
      tts_requests_per_minute: 30
      tts_requests_per_hour: 300
      stt_requests_per_minute: 20
      stt_requests_per_hour: 200
    supported_languages:
      - "en"
      - "es"
      - "fr"
      - "de"
      - "it"
      - "pt"
      - "pl"
      - "tr"
      - "ru"
      - "nl"
      - "cs"
      - "ar"
      - "zh"
      - "ja"
      - "hu"
      - "ko"
    supported_voices:
      - "Rachel"
      - "Drew"
      - "Clyde"
      - "Paul"
      - "Domi"
      - "Dave"
      - "Fin"
      - "Sarah"
      - "Antoni"
      - "Thomas"
      - "Charlie"
      - "Emily"
      - "Elli"
      - "Callum"
      - "Patrick"
      - "Harry"
      - "Liam"
      - "Charlotte"
      - "Arthur"
      - "Grace"
      - "Daniel"
      - "Lily"
      - "Serena"
      - "Adam"
      - "Nicole"
      - "Jessie"
      - "Ryan"
      - "Sam"
      - "Glinda"
      - "Giovanni"
      - "Mimi"
      - "Freya"
    supported_models:
      tts:
        - "eleven_multilingual_v2"
        - "eleven_turbo_v2"
      stt:
        - "scribe_v1"
        - "whisper_large_v3_turbo"
```

### 3. Database Seeding

#### Voice Provider Seeding
The voice provider configuration is automatically seeded when the database is initialized. The seeding process:

1. **Creates Provider Record**: Adds ElevenLabs to the `providers` table
2. **Sets Capabilities**: Configures voice-specific capabilities
3. **Creates Default Configurations**: Sets up default voice settings
4. **Enables Tools**: Registers voice tools in the tool registry

#### Manual Seeding (if needed)
```python
# Run voice provider seeding
python -m modules.seed_complete_database --seed-voice-providers
```

## Ecosystem Configuration

### 1. Voice Settings

#### Basic Voice Configuration
```json
{
  "voice_settings": {
    "enabled": true,
    "provider": "elevenlabs",
    "default_voice_id": "Rachel",
    "default_tts_model": "eleven_multilingual_v2",
    "default_stt_model": "scribe_v1",
    "auto_tts": false,
    "auto_stt_promotion": true
  }
}
```

#### Advanced Voice Configuration
```json
{
  "voice_settings": {
    "enabled": true,
    "provider": "elevenlabs",
    "default_voice_id": "Drew",
    "default_tts_model": "eleven_turbo_v2",
    "default_stt_model": "scribe_v1",
    "auto_tts": true,
    "auto_stt_promotion": false,
    "voice_customization": {
      "stability": 0.6,
      "similarity_boost": 0.8,
      "style": 0.1,
      "use_speaker_boost": true
    },
    "audio_settings": {
      "default_format": "mp3",
      "sample_rate": 22050,
      "max_file_size_mb": 25,
      "cache_enabled": true,
      "cache_ttl_seconds": 3600
    },
    "rate_limits": {
      "tts_requests_per_minute": 30,
      "tts_requests_per_hour": 300,
      "stt_requests_per_minute": 20,
      "stt_requests_per_hour": 200
    }
  }
}
```

### 2. API Key Configuration

#### Ecosystem-Level API Keys
```json
{
  "provider_configs": {
    "elevenlabs": {
      "enabled": true,
      "api_key": "your_ecosystem_specific_api_key",
      "base_url": "https://api.elevenlabs.io/v1",
      "timeout_seconds": 60,
      "retry_attempts": 3,
      "retry_delay_seconds": 1
    }
  }
}
```

#### Global API Key (Fallback)
If ecosystem-specific API keys are not configured, the system will use the global environment variable `ELEVENLABS_API_KEY`.

### 3. Voice Tool Configuration

#### Tool-Level Settings
```json
{
  "tool_configurations": {
    "speak_text": {
      "enabled": true,
      "permission_level": "ecosystem",
      "rate_limits": {
        "requests_per_minute": 30,
        "requests_per_hour": 300
      },
      "caching": {
        "enabled": true,
        "ttl_seconds": 3600
      },
      "default_settings": {
        "voice_id": "Rachel",
        "model_id": "eleven_multilingual_v2",
        "format": "mp3",
        "stability": 0.5,
        "similarity_boost": 0.75,
        "style": 0.0,
        "use_speaker_boost": true
      }
    },
    "transcribe_audio": {
      "enabled": true,
      "permission_level": "ecosystem",
      "rate_limits": {
        "requests_per_minute": 20,
        "requests_per_hour": 200
      },
      "caching": {
        "enabled": false
      },
      "default_settings": {
        "model_id": "scribe_v1",
        "timestamps": true,
        "diarize": false,
        "punctuate": true
      }
    }
  }
}
```

## Agent Configuration

### 1. Agent-Level Voice Settings

#### Enable Voice Tools for Agent
```json
{
  "agent_settings": {
    "voice_tools_enabled": true,
    "auto_tts_enabled": false,
    "auto_stt_promotion": true,
    "voice_preferences": {
      "default_voice_id": "Rachel",
      "voice_settings": {
        "stability": 0.5,
        "similarity_boost": 0.75,
        "style": 0.0,
        "use_speaker_boost": true
      }
    }
  }
}
```

#### Agent Tool Permissions
```json
{
  "tool_permissions": {
    "speak_text": {
      "enabled": true,
      "permission_level": "agent",
      "custom_settings": {
        "voice_id": "Drew",
        "stability": 0.6
      }
    },
    "transcribe_audio": {
      "enabled": true,
      "permission_level": "agent",
      "custom_settings": {
        "model_id": "scribe_v1",
        "diarize": true
      }
    }
  }
}
```

### 2. Agent Voice Customization

#### Custom Voice Settings
```json
{
  "voice_customization": {
    "personality": "professional",
    "speaking_style": "conversational",
    "emotion_level": "neutral",
    "speed": "normal",
    "pitch": "medium",
    "volume": "medium"
  }
}
```

## Frontend Configuration

### 1. Voice Settings UI

#### Voice Configuration Component
```tsx
// Voice settings component
const VoiceSettings = () => {
  const [voiceSettings, setVoiceSettings] = useState({
    auto_tts: false,
    auto_stt_promotion: true,
    default_voice_id: 'Rachel',
    voice_customization: {
      stability: 0.5,
      similarity_boost: 0.75,
      style: 0.0,
      use_speaker_boost: true
    }
  });

  return (
    <Box>
      <FormControlLabel
        control={
          <Switch
            checked={voiceSettings.auto_tts}
            onChange={(e) => setVoiceSettings(prev => ({
              ...prev,
              auto_tts: e.target.checked
            }))}
          />
        }
        label="Auto-generate speech for assistant responses"
      />
      
      <FormControl fullWidth>
        <InputLabel>Default Voice</InputLabel>
        <Select
          value={voiceSettings.default_voice_id}
          onChange={(e) => setVoiceSettings(prev => ({
            ...prev,
            default_voice_id: e.target.value
          }))}
        >
          <MenuItem value="Rachel">Rachel</MenuItem>
          <MenuItem value="Drew">Drew</MenuItem>
          {/* ... other voices */}
        </Select>
      </FormControl>
    </Box>
  );
};
```

### 2. Chat Interface Configuration

#### Audio Upload Configuration
```tsx
// Audio upload configuration
const audioUploadConfig = {
  acceptedFormats: ['audio/webm', 'audio/mpeg', 'audio/wav', 'audio/mp4'],
  maxFileSize: 25 * 1024 * 1024, // 25MB
  autoTranscribe: true,
  showTranscription: true
};
```

#### Voice Playback Configuration
```tsx
// Voice playback configuration
const voicePlaybackConfig = {
  autoPlay: false,
  showControls: true,
  preload: 'metadata',
  volume: 0.8
};
```

## Security Configuration

### 1. API Key Security

#### Secure API Key Storage
```python
# API keys are stored using existing secure key management
class VoiceAPIKeyManager:
    def __init__(self, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id
    
    async def get_api_key(self) -> str:
        # Retrieve API key from secure storage
        return await self._get_secure_api_key("elevenlabs", self.ecosystem_id)
    
    async def rotate_api_key(self, new_key: str) -> bool:
        # Rotate API key securely
        return await self._update_secure_api_key("elevenlabs", new_key, self.ecosystem_id)
```

#### API Key Validation
```python
# Validate API key before use
async def validate_elevenlabs_api_key(api_key: str) -> bool:
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                "https://api.elevenlabs.io/v1/voices",
                headers={"xi-api-key": api_key}
            )
            return response.status_code == 200
    except Exception:
        return False
```

### 2. Access Control

#### Voice Tool Permissions
```python
# Voice tool permission checking
class VoicePermissionChecker:
    async def check_voice_permission(self, user_id: int, ecosystem_id: int, 
                                   tool_name: str) -> bool:
        # Check if user has permission to use voice tools
        if tool_name in ['speak_text', 'transcribe_audio']:
            return await self._check_voice_synthesis_permission(user_id, ecosystem_id)
        return False
```

#### Ecosystem Isolation
```python
# Ensure voice data is isolated by ecosystem
class VoiceDataIsolation:
    def __init__(self, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id
    
    async def store_voice_data(self, data: Dict[str, Any]) -> str:
        # Store voice data with ecosystem isolation
        data['ecosystem_id'] = self.ecosystem_id
        return await self._store_isolated_data(data)
```

## Monitoring Configuration

### 1. Voice Usage Monitoring

#### Usage Tracking Configuration
```json
{
  "monitoring": {
    "voice_usage_tracking": {
      "enabled": true,
      "track_latency": true,
      "track_audio_size": true,
      "track_success_rate": true,
      "track_cost": true
    },
    "alerts": {
      "high_latency_threshold_ms": 5000,
      "low_success_rate_threshold": 0.9,
      "high_cost_threshold_usd": 100
    }
  }
}
```

#### Analytics Configuration
```json
{
  "analytics": {
    "voice_analytics": {
      "enabled": true,
      "retention_days": 90,
      "aggregation_intervals": ["hourly", "daily", "weekly"],
      "metrics": [
        "request_count",
        "success_rate",
        "average_latency",
        "total_cost",
        "audio_size_bytes"
      ]
    }
  }
}
```

### 2. Performance Monitoring

#### Performance Metrics Configuration
```json
{
  "performance_monitoring": {
    "voice_performance": {
      "enabled": true,
      "metrics": [
        "tts_latency",
        "stt_latency",
        "audio_quality_score",
        "transcription_accuracy",
        "voice_similarity_score"
      ],
      "thresholds": {
        "max_tts_latency_ms": 3000,
        "max_stt_latency_ms": 5000,
        "min_audio_quality_score": 0.8,
        "min_transcription_accuracy": 0.9
      }
    }
  }
}
```

## Troubleshooting

### 1. Common Configuration Issues

#### API Key Issues
```bash
# Check API key configuration
curl -H "xi-api-key: YOUR_API_KEY" https://api.elevenlabs.io/v1/voices

# Expected response: List of available voices
```

#### Voice Tool Registration Issues
```python
# Check if voice tools are registered
from modules.database import SessionLocal
from modules.models import ToolRegistry

db = SessionLocal()
voice_tools = db.query(ToolRegistry).filter(ToolRegistry.category == 'voice').all()
print(f"Registered voice tools: {[tool.tool_id for tool in voice_tools]}")
db.close()
```

#### Provider Configuration Issues
```python
# Check provider configuration
from modules.cascading_config import get_all_settings_for_ecosystem

settings = await get_all_settings_for_ecosystem(ecosystem_id)
voice_config = settings.get('provider_configs', {}).get('elevenlabs', {})
print(f"Voice provider enabled: {voice_config.get('enabled', False)}")
```

### 2. Debugging Voice Operations

#### Enable Debug Logging
```python
# Enable debug logging for voice operations
import logging

logging.getLogger('modules.tools.voice').setLevel(logging.DEBUG)
logging.getLogger('modules.analytics.voice_analytics').setLevel(logging.DEBUG)
```

#### Test Voice Configuration
```python
# Test voice configuration
async def test_voice_config(ecosystem_id: int):
    from modules.tools.voice.speak_text import SpeakTextTool
    
    tool = SpeakTextTool(ecosystem_id)
    result = await tool._execute({
        "text": "This is a test of the voice configuration.",
        "voice_id": "Rachel"
    })
    
    print(f"Voice test result: {result}")
```

### 3. Performance Optimization

#### Caching Configuration
```json
{
  "caching": {
    "tts_cache": {
      "enabled": true,
      "ttl_seconds": 3600,
      "max_size_mb": 1000,
      "compression": true
    },
    "voice_config_cache": {
      "enabled": true,
      "ttl_seconds": 300,
      "max_entries": 1000
    }
  }
}
```

#### Rate Limiting Configuration
```json
{
  "rate_limiting": {
    "voice_tools": {
      "enabled": true,
      "strategy": "token_bucket",
      "tokens_per_minute": 30,
      "burst_size": 10
    }
  }
}
```

This configuration guide provides comprehensive instructions for setting up and managing ElevenLabs voice integration within the LaborForge platform.
