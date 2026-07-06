# ElevenLabs Voice Integration - API Reference

## Overview

This document provides a comprehensive reference for the ElevenLabs voice integration API endpoints, schemas, and usage patterns within the LaborForge platform.

## Voice Tools API

### 1. Text-to-Speech Tool

#### Tool Definition
```json
{
  "tool_id": "speak_text",
  "name": "Text to Speech",
  "description": "Convert text to speech using ElevenLabs",
  "category": "voice",
  "provider": "elevenlabs",
  "permission_level": "ecosystem",
  "requires_permissions": ["voice_synthesis"]
}
```

#### Tool Schema
```json
{
  "type": "object",
  "properties": {
    "text": {
      "type": "string",
      "description": "Text to convert to speech",
      "minLength": 1,
      "maxLength": 5000
    },
    "voice_id": {
      "type": "string",
      "description": "ElevenLabs voice ID to use",
      "default": "Rachel"
    },
    "model_id": {
      "type": "string",
      "description": "ElevenLabs TTS model to use",
      "default": "eleven_multilingual_v2"
    },
    "format": {
      "type": "string",
      "enum": ["mp3", "opus", "wav"],
      "default": "mp3",
      "description": "Audio output format"
    },
    "stability": {
      "type": "number",
      "minimum": 0,
      "maximum": 1,
      "default": 0.5,
      "description": "Voice stability setting"
    },
    "similarity_boost": {
      "type": "number",
      "minimum": 0,
      "maximum": 1,
      "default": 0.75,
      "description": "Voice similarity boost setting"
    },
    "style": {
      "type": "number",
      "minimum": 0,
      "maximum": 1,
      "default": 0.0,
      "description": "Voice style setting"
    },
    "use_speaker_boost": {
      "type": "boolean",
      "default": true,
      "description": "Enable speaker boost"
    }
  },
  "required": ["text"]
}
```

#### Tool Execution
```python
# Example tool execution
tool_args = {
    "text": "Hello, this is a test of the text-to-speech system.",
    "voice_id": "Rachel",
    "model_id": "eleven_multilingual_v2",
    "format": "mp3",
    "stability": 0.5,
    "similarity_boost": 0.75,
    "style": 0.0,
    "use_speaker_boost": True
}

result = await execute_tool("speak_text", tool_args, ecosystem_id)
```

#### Response Format
```json
{
  "status": "completed",
  "output": {
    "audio_url": "https://storage.example.com/tts/audio_123.mp3",
    "format": "mp3",
    "provider": "elevenlabs",
    "model_id": "eleven_multilingual_v2",
    "voice_id": "Rachel",
    "latency_ms": 1250,
    "text_length": 58,
    "audio_size_bytes": 45678
  }
}
```

### 2. Speech-to-Text Tool

#### Tool Definition
```json
{
  "tool_id": "transcribe_audio",
  "name": "Speech to Text",
  "description": "Transcribe audio to text using ElevenLabs",
  "category": "voice",
  "provider": "elevenlabs",
  "permission_level": "ecosystem",
  "requires_permissions": ["speech_recognition"]
}
```

#### Tool Schema
```json
{
  "type": "object",
  "properties": {
    "audio_url": {
      "type": "string",
      "format": "uri",
      "description": "URL of the audio file to transcribe",
      "required": true
    },
    "model_id": {
      "type": "string",
      "description": "ElevenLabs STT model to use",
      "default": "scribe_v1"
    },
    "language": {
      "type": "string",
      "description": "Language code for transcription",
      "pattern": "^[a-z]{2}(-[A-Z]{2})?$"
    },
    "timestamps": {
      "type": "boolean",
      "default": true,
      "description": "Include timestamps in transcription"
    },
    "diarize": {
      "type": "boolean",
      "default": false,
      "description": "Enable speaker diarization"
    },
    "punctuate": {
      "type": "boolean",
      "default": true,
      "description": "Enable automatic punctuation"
    }
  },
  "required": ["audio_url"]
}
```

#### Tool Execution
```python
# Example tool execution
tool_args = {
    "audio_url": "https://storage.example.com/audio/recording_123.mp3",
    "model_id": "scribe_v1",
    "language": "en",
    "timestamps": True,
    "diarize": False,
    "punctuate": True
}

result = await execute_tool("transcribe_audio", tool_args, ecosystem_id)
```

#### Response Format
```json
{
  "status": "completed",
  "output": {
    "text": "Hello, this is a test of the speech-to-text system.",
    "segments": [
      {
        "text": "Hello, this is a test of the speech-to-text system.",
        "start": 0.0,
        "end": 3.5,
        "speaker": null
      }
    ],
    "language": "en",
    "provider": "elevenlabs",
    "model_id": "scribe_v1",
    "latency_ms": 3200,
    "audio_size_bytes": 45678
  },
  "parent_audio_url": "https://storage.example.com/audio/recording_123.mp3"
}
```

## Voice Configuration API

### 1. Get Voice Configuration

#### Endpoint
```
GET /api/admin/analytics/ecosystem/{ecosystem_id}/voice-config
```

#### Headers
```
Authorization: Bearer <admin_token>
Content-Type: application/json
```

#### Response
```json
{
  "success": true,
  "data": {
    "ecosystem_id": 1,
    "provider": "elevenlabs",
    "default_voice_id": "Rachel",
    "default_tts_model": "eleven_multilingual_v2",
    "default_stt_model": "scribe_v1",
    "voice_settings": {
      "stability": 0.5,
      "similarity_boost": 0.75,
      "style": 0.0,
      "use_speaker_boost": true
    },
    "audio_settings": {
      "default_format": "mp3",
      "sample_rate": 22050,
      "max_file_size_mb": 25
    },
    "auto_tts": false,
    "auto_stt_promotion": true
  }
}
```

### 2. Update Voice Configuration

#### Endpoint
```
POST /api/admin/analytics/ecosystem/{ecosystem_id}/voice-config
```

#### Headers
```
Authorization: Bearer <admin_token>
Content-Type: application/json
```

#### Request Body
```json
{
  "default_voice_id": "Drew",
  "default_tts_model": "eleven_turbo_v2",
  "voice_settings": {
    "stability": 0.6,
    "similarity_boost": 0.8,
    "style": 0.1,
    "use_speaker_boost": true
  },
  "auto_tts": true,
  "auto_stt_promotion": false
}
```

#### Response
```json
{
  "success": true,
  "message": "Voice configuration updated successfully",
  "data": {
    "ecosystem_id": 1,
    "updated_at": "2025-01-10T12:00:00Z"
  }
}
```

## Voice Analytics API

### 1. Get Voice Usage Analytics

#### Endpoint
```
GET /api/admin/analytics/ecosystem/{ecosystem_id}/voice-usage
```

#### Query Parameters
- `start_date` (optional): Start date for analytics (ISO 8601)
- `end_date` (optional): End date for analytics (ISO 8601)
- `voice_type` (optional): Filter by voice type (`tts` or `stt`)
- `model_id` (optional): Filter by model ID
- `limit` (optional): Number of results to return (default: 100)

#### Headers
```
Authorization: Bearer <admin_token>
Content-Type: application/json
```

#### Response
```json
{
  "success": true,
  "data": {
    "summary": {
      "total_requests": 1250,
      "successful_requests": 1200,
      "failed_requests": 50,
      "success_rate": 0.96,
      "total_duration_ms": 1250000,
      "total_audio_size_bytes": 50000000,
      "average_latency_ms": 1250
    },
    "by_voice_type": {
      "tts": {
        "requests": 800,
        "success_rate": 0.98,
        "average_latency_ms": 1100,
        "total_audio_size_bytes": 40000000
      },
      "stt": {
        "requests": 450,
        "success_rate": 0.93,
        "average_latency_ms": 1500,
        "total_audio_size_bytes": 10000000
      }
    },
    "by_model": {
      "eleven_multilingual_v2": {
        "requests": 1000,
        "success_rate": 0.97,
        "average_latency_ms": 1200
      },
      "scribe_v1": {
        "requests": 250,
        "success_rate": 0.92,
        "average_latency_ms": 1400
      }
    },
    "recent_activity": [
      {
        "id": 1,
        "conversation_id": 123,
        "message_id": 456,
        "tool_call_id": "speak_text_789",
        "voice_type": "tts",
        "provider": "elevenlabs",
        "model_id": "eleven_multilingual_v2",
        "voice_id": "Rachel",
        "duration_ms": 1200,
        "audio_size_bytes": 32000,
        "success": true,
        "created_at": "2025-01-10T12:00:00Z"
      }
    ]
  }
}
```

### 2. Get Voice Call History

#### Endpoint
```
GET /api/analytics/conversations/{conversation_id}/voice-calls
```

#### Query Parameters
- `limit` (optional): Number of results to return (default: 50)
- `voice_type` (optional): Filter by voice type (`tts` or `stt`)

#### Headers
```
Authorization: Bearer <user_token>
Content-Type: application/json
```

#### Response
```json
{
  "success": true,
  "data": [
    {
      "id": 1,
      "conversation_id": 123,
      "message_id": 456,
      "tool_call_id": "speak_text_789",
      "voice_type": "tts",
      "provider": "elevenlabs",
      "model_id": "eleven_multilingual_v2",
      "voice_id": "Rachel",
      "duration_ms": 1200,
      "audio_size_bytes": 32000,
      "success": true,
      "error_message": null,
      "created_at": "2025-01-10T12:00:00Z"
    },
    {
      "id": 2,
      "conversation_id": 123,
      "message_id": 457,
      "tool_call_id": "transcribe_audio_790",
      "voice_type": "stt",
      "provider": "elevenlabs",
      "model_id": "scribe_v1",
      "voice_id": null,
      "duration_ms": 1500,
      "audio_size_bytes": 25000,
      "success": true,
      "error_message": null,
      "created_at": "2025-01-10T12:05:00Z"
    }
  ]
}
```

## Voice Provider API

### 1. Get Available Voices

#### Endpoint
```
GET /api/admin/analytics/ecosystem/{ecosystem_id}/voices
```

#### Headers
```
Authorization: Bearer <admin_token>
Content-Type: application/json
```

#### Response
```json
{
  "success": true,
  "data": {
    "voices": [
      {
        "voice_id": "Rachel",
        "name": "Rachel",
        "category": "premade",
        "description": "A calm, warm, and friendly voice",
        "labels": {
          "gender": "female",
          "age": "young",
          "accent": "american"
        },
        "samples": [
          {
            "text": "Hello, this is Rachel speaking.",
            "audio_url": "https://api.elevenlabs.io/v1/samples/rachel_1.mp3"
          }
        ]
      },
      {
        "voice_id": "Drew",
        "name": "Drew",
        "category": "premade",
        "description": "A calm, warm, and friendly voice",
        "labels": {
          "gender": "male",
          "age": "young",
          "accent": "american"
        },
        "samples": [
          {
            "text": "Hello, this is Drew speaking.",
            "audio_url": "https://api.elevenlabs.io/v1/samples/drew_1.mp3"
          }
        ]
      }
    ],
    "models": {
      "tts": [
        {
          "model_id": "eleven_multilingual_v2",
          "name": "Eleven Multilingual v2",
          "description": "High-quality multilingual TTS model",
          "languages": ["en", "es", "fr", "de", "it", "pt", "pl", "tr", "ru", "nl", "cs", "ar", "zh", "ja", "hu", "ko"]
        },
        {
          "model_id": "eleven_turbo_v2",
          "name": "Eleven Turbo v2",
          "description": "Fast, high-quality TTS model",
          "languages": ["en"]
        }
      ],
      "stt": [
        {
          "model_id": "scribe_v1",
          "name": "Scribe v1",
          "description": "High-accuracy speech-to-text model",
          "languages": ["en", "es", "fr", "de", "it", "pt", "pl", "tr", "ru", "nl", "cs", "ar", "zh", "ja", "hu", "ko"]
        }
      ]
    }
  }
}
```

### 2. Test Voice Configuration

#### Endpoint
```
POST /api/admin/analytics/ecosystem/{ecosystem_id}/test-voice
```

#### Headers
```
Authorization: Bearer <admin_token>
Content-Type: application/json
```

#### Request Body
```json
{
  "voice_type": "tts",
  "text": "This is a test of the voice configuration.",
  "voice_id": "Rachel",
  "model_id": "eleven_multilingual_v2",
  "voice_settings": {
    "stability": 0.5,
    "similarity_boost": 0.75,
    "style": 0.0,
    "use_speaker_boost": true
  }
}
```

#### Response
```json
{
  "success": true,
  "data": {
    "test_id": "test_123",
    "audio_url": "https://storage.example.com/test/voice_test_123.mp3",
    "latency_ms": 1200,
    "audio_size_bytes": 32000,
    "voice_settings": {
      "stability": 0.5,
      "similarity_boost": 0.75,
      "style": 0.0,
      "use_speaker_boost": true
    }
  }
}
```

## Error Handling

### Common Error Responses

#### 400 Bad Request
```json
{
  "success": false,
  "error": "Invalid request parameters",
  "details": {
    "field": "text",
    "message": "Text is required and must be between 1 and 5000 characters"
  }
}
```

#### 401 Unauthorized
```json
{
  "success": false,
  "error": "Unauthorized",
  "details": "Invalid or missing authentication token"
}
```

#### 403 Forbidden
```json
{
  "success": false,
  "error": "Forbidden",
  "details": "Insufficient permissions for voice operations"
}
```

#### 404 Not Found
```json
{
  "success": false,
  "error": "Not Found",
  "details": "Voice configuration not found for ecosystem"
}
```

#### 429 Too Many Requests
```json
{
  "success": false,
  "error": "Rate limit exceeded",
  "details": {
    "limit": 30,
    "window": "1 minute",
    "retry_after": 60
  }
}
```

#### 500 Internal Server Error
```json
{
  "success": false,
  "error": "Internal server error",
  "details": "Voice service temporarily unavailable"
}
```

## Rate Limits

### Voice Tool Rate Limits
- **TTS Requests**: 30 per minute, 300 per hour
- **STT Requests**: 20 per minute, 200 per hour
- **Configuration Updates**: 10 per minute, 100 per hour

### Rate Limit Headers
```
X-RateLimit-Limit: 30
X-RateLimit-Remaining: 25
X-RateLimit-Reset: 1640995200
```

## WebSocket Events

### Voice Tool Events

#### Tool Usage Event
```json
{
  "type": "tool_usage_details",
  "message_id": 456,
  "tool_call_id": "speak_text_789",
  "tool_name": "speak_text",
  "status": "completed",
  "output": {
    "audio_url": "https://storage.example.com/tts/audio_123.mp3",
    "format": "mp3",
    "provider": "elevenlabs",
    "model_id": "eleven_multilingual_v2",
    "voice_id": "Rachel",
    "latency_ms": 1250,
    "text_length": 58,
    "audio_size_bytes": 45678
  }
}
```

#### Tool Error Event
```json
{
  "type": "tool_usage_details",
  "message_id": 456,
  "tool_call_id": "speak_text_789",
  "tool_name": "speak_text",
  "status": "error",
  "error": "Text too long for voice synthesis",
  "output": null
}
```

## SDK Examples

### Python SDK
```python
from laborforge_sdk import LaborForgeClient

client = LaborForgeClient(api_key="your_api_key")

# Text-to-Speech
tts_result = await client.tools.execute(
    tool_name="speak_text",
    args={
        "text": "Hello, this is a test.",
        "voice_id": "Rachel",
        "format": "mp3"
    },
    ecosystem_id=1
)

# Speech-to-Text
stt_result = await client.tools.execute(
    tool_name="transcribe_audio",
    args={
        "audio_url": "https://storage.example.com/audio/recording.mp3",
        "model_id": "scribe_v1"
    },
    ecosystem_id=1
)
```

### JavaScript SDK
```javascript
import { LaborForgeClient } from 'laborforge-sdk';

const client = new LaborForgeClient({ apiKey: 'your_api_key' });

// Text-to-Speech
const ttsResult = await client.tools.execute('speak_text', {
  text: 'Hello, this is a test.',
  voice_id: 'Rachel',
  format: 'mp3'
}, { ecosystemId: 1 });

// Speech-to-Text
const sttResult = await client.tools.execute('transcribe_audio', {
  audio_url: 'https://storage.example.com/audio/recording.mp3',
  model_id: 'scribe_v1'
}, { ecosystemId: 1 });
```

This API reference provides comprehensive documentation for integrating with the ElevenLabs voice capabilities within the LaborForge platform.
