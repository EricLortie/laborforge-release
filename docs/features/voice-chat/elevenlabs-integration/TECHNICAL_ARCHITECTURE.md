# ElevenLabs Voice Integration - Technical Architecture

## Overview

This document outlines the technical architecture for integrating ElevenLabs voice capabilities into the LaborForge platform, ensuring seamless integration with existing systems while maintaining multi-tenant support and provider-agnostic design.

## System Integration Points

### 1. Provider Configuration System

#### 1.1 Voice Provider YAML Configuration
**File**: `imports/system/voice_providers.yaml`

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
```

#### 1.2 Provider Registry Integration
**Integration Point**: `modules/providers/registry.py`

```python
PROVIDER_CAPABILITIES = {
    # ... existing providers
    "elevenlabs": {
        "text_to_speech": True,
        "speech_to_text": True,
        "voice_cloning": False,  # Future feature
        "real_time": True,
        "languages": ["en", "es", "fr", "de", "it", "pt", "pl", "tr", "ru", "nl", "cs", "ar", "zh", "ja", "hu", "ko"],
        "voice_models": ["eleven_multilingual_v2", "eleven_turbo_v2"],
        "stt_models": ["scribe_v1", "whisper_large_v3_turbo"]
    }
}
```

### 2. Database Schema Extensions

#### 2.1 Migration Updates
**File**: `alembic/versions/967bb658e90d_create_complete_database.py`

```python
# Add voice-specific fields to existing tool_usage_analytics table
ALTER TABLE tool_usage_analytics ADD COLUMN voice_type VARCHAR(10) CHECK (voice_type IN ('tts', 'stt'));
ALTER TABLE tool_usage_analytics ADD COLUMN voice_id VARCHAR(100);
ALTER TABLE tool_usage_analytics ADD COLUMN audio_duration_ms INTEGER;
ALTER TABLE tool_usage_analytics ADD COLUMN audio_size_bytes INTEGER;

# Add voice configurations table
CREATE TABLE voice_configurations (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id),
    voice_id VARCHAR(100) NOT NULL,
    voice_name VARCHAR(200),
    provider VARCHAR(50) DEFAULT 'elevenlabs',
    model_id VARCHAR(100),
    voice_settings JSONB,
    is_default BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

# Add voice usage analytics table
CREATE TABLE voice_usage_analytics (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id),
    conversation_id INTEGER REFERENCES conversations(id),
    message_id INTEGER REFERENCES messages(id),
    tool_call_id VARCHAR(100),
    voice_type VARCHAR(10) CHECK (voice_type IN ('tts', 'stt')),
    provider VARCHAR(50),
    model_id VARCHAR(100),
    voice_id VARCHAR(100),
    duration_ms INTEGER,
    audio_size_bytes INTEGER,
    success BOOLEAN,
    error_message TEXT,
    created_at TIMESTAMP DEFAULT NOW()
);
```

#### 2.2 Model Updates
**File**: `modules/models.py`

```python
class VoiceConfiguration(Base):
    """Voice configuration for ecosystems."""
    __tablename__ = "voice_configurations"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False, index=True)
    voice_id = Column(String(100), nullable=False)
    voice_name = Column(String(200))
    provider = Column(String(50), default="elevenlabs")
    model_id = Column(String(100))
    voice_settings = Column(JSON)
    is_default = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

class VoiceUsageAnalytics(Base):
    """Analytics for voice usage."""
    __tablename__ = "voice_usage_analytics"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False, index=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True)
    message_id = Column(Integer, ForeignKey("messages.id"), nullable=True)
    tool_call_id = Column(String(100))
    voice_type = Column(String(10), CheckConstraint("voice_type IN ('tts', 'stt')"))
    provider = Column(String(50))
    model_id = Column(String(100))
    voice_id = Column(String(100))
    duration_ms = Column(Integer)
    audio_size_bytes = Column(Integer)
    success = Column(Boolean)
    error_message = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
    
    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    conversation = relationship("Conversation", foreign_keys=[conversation_id])
    message = relationship("Message", foreign_keys=[message_id])
```

### 3. Tool Implementation

#### 3.1 Base Voice Tool Class
**File**: `tools/voice/base.py`

```python
from modules.tools.base import BaseTool
from modules.cascading_config import get_all_settings_for_ecosystem
from modules.storage import save_bytes_and_get_url, fetch_to_bytes
from modules.analytics.tool_analytics import get_tool_analytics_service
import httpx
import uuid
import time
from typing import Dict, Any

class BaseVoiceTool(BaseTool):
    """Base class for voice tools."""
    
    def __init__(self, tool_id: str, name: str, description: str, ecosystem_id: int):
        super().__init__(
            tool_id=tool_id,
            name=name,
            description=description,
            category="voice",
            provider="elevenlabs",
            ecosystem_id=ecosystem_id
        )
    
    async def _get_voice_config(self) -> Dict[str, Any]:
        """Get voice configuration for the ecosystem."""
        settings = await get_all_settings_for_ecosystem(self.ecosystem_id)
        provider_config = settings.get("provider_configs", {}).get("elevenlabs", {})
        
        if not provider_config.get("enabled", False):
            raise ValueError("ElevenLabs voice is not enabled for this ecosystem")
        
        api_key = provider_config.get("api_key")
        if not api_key:
            raise ValueError("ElevenLabs API key not configured")
        
        return provider_config
    
    async def _track_voice_analytics(self, tool_name: str, success: bool, 
                                   response_time_ms: int, metadata: Dict[str, Any]):
        """Track voice usage analytics."""
        analytics_service = get_tool_analytics_service()
        await analytics_service.track_tool_call(
            ecosystem_id=self.ecosystem_id,
            tool_name=tool_name,
            tool_id=f"{tool_name}_{uuid.uuid4()}",
            success=success,
            response_time_ms=response_time_ms,
            metadata=metadata
        )
```

#### 3.2 Text-to-Speech Tool
**File**: `tools/voice/speak_text.py`

```python
from .base import BaseVoiceTool
import httpx
import uuid
import time
from typing import Dict, Any

class SpeakTextTool(BaseVoiceTool):
    """Convert text to speech using ElevenLabs TTS."""
    
    def __init__(self, ecosystem_id: int):
        super().__init__(
            tool_id="speak_text",
            name="Text to Speech",
            description="Convert text to speech using ElevenLabs",
            ecosystem_id=ecosystem_id
        )
    
    async def _execute(self, args: Dict[str, Any]) -> Dict[str, Any]:
        start_time = time.perf_counter()
        
        try:
            # Get voice configuration
            voice_config = await self._get_voice_config()
            
            # Extract parameters with defaults
            text = args["text"]
            voice_id = args.get("voice_id") or voice_config.get("default_voice_id", "Rachel")
            model_id = args.get("model_id") or voice_config.get("default_tts_model", "eleven_multilingual_v2")
            audio_format = args.get("format", "mp3")
            
            # Voice settings
            voice_settings = {
                "stability": args.get("stability", voice_config.get("voice_settings", {}).get("stability", 0.5)),
                "similarity_boost": args.get("similarity_boost", voice_config.get("voice_settings", {}).get("similarity_boost", 0.75)),
                "style": args.get("style", voice_config.get("voice_settings", {}).get("style", 0.0)),
                "use_speaker_boost": args.get("use_speaker_boost", voice_config.get("voice_settings", {}).get("use_speaker_boost", True))
            }
            
            # Prepare request
            headers = {
                "xi-api-key": voice_config["api_key"],
                "Accept": f"audio/{audio_format if audio_format != 'mp3' else 'mpeg'}"
            }
            
            body = {
                "text": text,
                "model_id": model_id,
                "voice_settings": voice_settings
            }
            
            endpoint = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}?output_format={audio_format}"
            
            # Make API call
            async with httpx.AsyncClient(timeout=60) as client:
                response = await client.post(endpoint, headers=headers, json=body)
                response.raise_for_status()
                audio_bytes = response.content
            
            # Save audio file using existing storage service
            from modules.services.file_storage_service import FileStorageService
            from modules.database import SessionLocal
            
            db = SessionLocal()
            try:
                storage_service = FileStorageService(db, self.ecosystem_id)
                file_path = f"tts/{self.ecosystem_id}/{uuid.uuid4()}.{audio_format}"
                
                # Create a file-like object from bytes
                import io
                audio_file = io.BytesIO(audio_bytes)
                audio_file.name = f"tts_{uuid.uuid4()}.{audio_format}"
                
                result = await storage_service.upload_file(
                    file_data=audio_file,
                    filename=audio_file.name,
                    content_type=f"audio/{audio_format if audio_format != 'mp3' else 'mpeg'}",
                    agent_id=None,  # Voice tools are ecosystem-level
                    user_id=None
                )
                
                if not result.get('success'):
                    raise ValueError(f"File storage failed: {result.get('error_message', 'Unknown error')}")
                
                audio_url = result.get('url')
                
            finally:
                db.close()
            
            latency_ms = int((time.perf_counter() - start_time) * 1000)
            
            # Track analytics
            await self._track_voice_analytics(
                tool_name="speak_text",
                success=True,
                response_time_ms=latency_ms,
                metadata={
                    "voice_id": voice_id,
                    "model_id": model_id,
                    "format": audio_format,
                    "text_length": len(text),
                    "audio_size_bytes": len(audio_bytes)
                }
            )
            
            return {
                "status": "completed",
                "output": {
                    "audio_url": audio_url,
                    "format": audio_format,
                    "provider": "elevenlabs",
                    "model_id": model_id,
                    "voice_id": voice_id,
                    "latency_ms": latency_ms,
                    "text_length": len(text),
                    "audio_size_bytes": len(audio_bytes)
                }
            }
            
        except Exception as e:
            latency_ms = int((time.perf_counter() - start_time) * 1000)
            
            # Track error analytics
            await self._track_voice_analytics(
                tool_name="speak_text",
                success=False,
                response_time_ms=latency_ms,
                metadata={"error": str(e)}
            )
            
            return {
                "status": "error",
                "error": str(e),
                "output": None
            }
```

#### 3.3 Speech-to-Text Tool
**File**: `tools/voice/transcribe_audio.py`

```python
from .base import BaseVoiceTool
import httpx
import time
from typing import Dict, Any

class TranscribeAudioTool(BaseVoiceTool):
    """Transcribe audio to text using ElevenLabs STT."""
    
    def __init__(self, ecosystem_id: int):
        super().__init__(
            tool_id="transcribe_audio",
            name="Speech to Text",
            description="Transcribe audio to text using ElevenLabs",
            ecosystem_id=ecosystem_id
        )
    
    async def _execute(self, args: Dict[str, Any]) -> Dict[str, Any]:
        start_time = time.perf_counter()
        
        try:
            # Get voice configuration
            voice_config = await self._get_voice_config()
            
            # Extract parameters
            audio_url = args["audio_url"]
            model_id = args.get("model_id") or voice_config.get("default_stt_model", "scribe_v1")
            language = args.get("language")
            timestamps = args.get("timestamps", True)
            diarize = args.get("diarize", False)
            punctuate = args.get("punctuate", True)
            
            # Fetch audio file using existing storage service
            from modules.storage import fetch_to_bytes
            audio_bytes, mime_type = await fetch_to_bytes(audio_url)
            
            # Prepare request
            headers = {"xi-api-key": voice_config["api_key"]}
            files = {"file": ("input", audio_bytes, mime_type or "application/octet-stream")}
            
            data = {"model_id": model_id}
            if language:
                data["language"] = language
            if timestamps is not None:
                data["timestamps"] = str(timestamps).lower()
            if diarize is not None:
                data["diarize"] = str(diarize).lower()
            if punctuate is not None:
                data["punctuate"] = str(punctuate).lower()
            
            # Make API call
            async with httpx.AsyncClient(timeout=120) as client:
                response = await client.post(
                    "https://api.elevenlabs.io/v1/speech-to-text",
                    headers=headers,
                    data=data,
                    files=files
                )
                response.raise_for_status()
                result = response.json()
            
            latency_ms = int((time.perf_counter() - start_time) * 1000)
            
            # Track analytics
            await self._track_voice_analytics(
                tool_name="transcribe_audio",
                success=True,
                response_time_ms=latency_ms,
                metadata={
                    "model_id": model_id,
                    "language": language,
                    "audio_size_bytes": len(audio_bytes),
                    "transcript_length": len(result.get("text", "")),
                    "segments_count": len(result.get("segments", []))
                }
            )
            
            return {
                "status": "completed",
                "output": {
                    "text": result.get("text", ""),
                    "segments": result.get("segments", []),
                    "language": result.get("language"),
                    "provider": "elevenlabs",
                    "model_id": model_id,
                    "latency_ms": latency_ms,
                    "audio_size_bytes": len(audio_bytes)
                },
                "parent_audio_url": audio_url
            }
            
        except Exception as e:
            latency_ms = int((time.perf_counter() - start_time) * 1000)
            
            # Track error analytics
            await self._track_voice_analytics(
                tool_name="transcribe_audio",
                success=False,
                response_time_ms=latency_ms,
                metadata={"error": str(e)}
            )
            
            return {
                "status": "error",
                "error": str(e),
                "output": None
            }
```

### 4. Tool Registration

#### 4.1 Tool Registry Seeding
**File**: `modules/seed_complete_database.py` (additions to existing `seed_tool_registry` function)

```python
# Add to existing tool seeding in seed_tool_registry function
{
    'tool_id': 'speak_text',
    'name': 'Text to Speech',
    'description': 'Convert text to speech using ElevenLabs',
    'category': 'voice',
    'provider': 'elevenlabs',
    'permission_level': 'ecosystem',
    'ecosystem_restricted': False,
    'requires_permissions': ['voice_synthesis'],
    'implemented': True,
    'config_schema': {
        'voice_id': {'type': 'string', 'default': 'Rachel'},
        'model_id': {'type': 'string', 'default': 'eleven_multilingual_v2'},
        'format': {'type': 'string', 'enum': ['mp3', 'opus', 'wav'], 'default': 'mp3'},
        'stability': {'type': 'number', 'minimum': 0, 'maximum': 1, 'default': 0.5},
        'similarity_boost': {'type': 'number', 'minimum': 0, 'maximum': 1, 'default': 0.75},
        'style': {'type': 'number', 'minimum': 0, 'maximum': 1, 'default': 0.0},
        'use_speaker_boost': {'type': 'boolean', 'default': True}
    },
    'prompt_template': 'Use this tool when you need to convert text to speech for audio responses.',
    'system_level_enabled': True,
    'ecosystem_level_enabled': True,
    'agent_level_enabled': True,
    'rate_limits': {'requests_per_minute': 30, 'requests_per_hour': 300},
    'caching_config': {'enabled': True, 'ttl_seconds': 3600},
    'async_support': True,
    'streaming_support': False,
    'validation_schema': {
        'text': {'type': 'string', 'required': True, 'min_length': 1, 'max_length': 5000}
    },
    'error_handling': {
        'retry_on_failure': True,
        'max_retries': 2,
        'fallback_response': 'Unable to generate speech at this time.'
    },
    'capabilities': [
        {'key': 'text_to_speech', 'value': 'true'},
        {'key': 'voice_synthesis', 'value': 'true'},
        {'key': 'multi_language', 'value': 'true'}
    ]
},
{
    'tool_id': 'transcribe_audio',
    'name': 'Speech to Text',
    'description': 'Transcribe audio to text using ElevenLabs',
    'category': 'voice',
    'provider': 'elevenlabs',
    'permission_level': 'ecosystem',
    'ecosystem_restricted': False,
    'requires_permissions': ['speech_recognition'],
    'implemented': True,
    'config_schema': {
        'model_id': {'type': 'string', 'default': 'scribe_v1'},
        'language': {'type': 'string'},
        'timestamps': {'type': 'boolean', 'default': True},
        'diarize': {'type': 'boolean', 'default': False},
        'punctuate': {'type': 'boolean', 'default': True}
    },
    'prompt_template': 'Use this tool when you need to transcribe audio to text.',
    'system_level_enabled': True,
    'ecosystem_level_enabled': True,
    'agent_level_enabled': True,
    'rate_limits': {'requests_per_minute': 20, 'requests_per_hour': 200},
    'caching_config': {'enabled': False},
    'async_support': True,
    'streaming_support': False,
    'validation_schema': {
        'audio_url': {'type': 'string', 'required': True, 'format': 'uri'}
    },
    'error_handling': {
        'retry_on_failure': True,
        'max_retries': 2,
        'fallback_response': 'Unable to transcribe audio at this time.'
    },
    'capabilities': [
        {'key': 'speech_to_text', 'value': 'true'},
        {'key': 'audio_transcription', 'value': 'true'},
        {'key': 'multi_language', 'value': 'true'},
        {'key': 'speaker_diarization', 'value': 'true'}
    ]
}
```

### 5. Frontend Integration

#### 5.1 ToolCallCard Extensions
**File**: `frontend/src/components/ToolCallCard.tsx` (additions to existing component)

```tsx
// Add to existing ToolCallCard component
const renderVoiceToolContent = (call: ToolCallState) => {
  if (call.name === 'transcribe_audio') {
    return (
      <Box>
        {call.status === 'running' && (
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <CircularProgress size={16} />
            <Typography variant="body2">Transcribing audio...</Typography>
          </Box>
        )}
        
        {call.status === 'completed' && call.output && (
          <Box>
            <Typography variant="body2" sx={{ mb: 1 }}>
              <strong>Transcript:</strong>
            </Typography>
            <Typography variant="body1" sx={{ 
              whiteSpace: 'pre-wrap',
              fontFamily: 'monospace',
              backgroundColor: 'grey.50',
              p: 1,
              borderRadius: 1
            }}>
              {call.output.text}
            </Typography>
            
            {call.output.segments && call.output.segments.length > 0 && (
              <Collapse in={inputExpanded}>
                <Box sx={{ mt: 2 }}>
                  <Typography variant="subtitle2" gutterBottom>
                    Segments:
                  </Typography>
                  {call.output.segments.map((segment: any, index: number) => (
                    <Box key={index} sx={{ mb: 1, p: 1, bgcolor: 'grey.50', borderRadius: 1 }}>
                      <Typography variant="caption" color="text.secondary">
                        {segment.start?.toFixed(2)}s - {segment.end?.toFixed(2)}s
                        {segment.speaker && ` • Speaker: ${segment.speaker}`}
                      </Typography>
                      <Typography variant="body2">
                        {segment.text}
                      </Typography>
                    </Box>
                  ))}
                </Box>
              </Collapse>
            )}
            
            <Box sx={{ mt: 1, display: 'flex', gap: 1, flexWrap: 'wrap' }}>
              <Chip 
                size="small" 
                label={`${call.output.provider} • ${call.output.model_id}`}
                variant="outlined"
              />
              <Chip 
                size="small" 
                label={`${call.output.latency_ms}ms`}
                variant="outlined"
              />
              {call.output.language && (
                <Chip 
                  size="small" 
                  label={call.output.language}
                  variant="outlined"
                />
              )}
            </Box>
          </Box>
        )}
        
        {call.status === 'error' && (
          <Alert severity="error">
            {call.error || 'Transcription failed'}
          </Alert>
        )}
      </Box>
    );
  }
  
  if (call.name === 'speak_text') {
    return (
      <Box>
        {call.status === 'running' && (
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <CircularProgress size={16} />
            <Typography variant="body2">Generating speech...</Typography>
          </Box>
        )}
        
        {call.status === 'completed' && call.output && (
          <Box>
            <audio controls src={call.output.audio_url} style={{ width: '100%' }} />
            
            <Box sx={{ mt: 1, display: 'flex', gap: 1, flexWrap: 'wrap' }}>
              <Chip 
                size="small" 
                label={`${call.output.provider} • ${call.output.model_id}`}
                variant="outlined"
              />
              <Chip 
                size="small" 
                label={`Voice: ${call.output.voice_id}`}
                variant="outlined"
              />
              <Chip 
                size="small" 
                label={`${call.output.latency_ms}ms`}
                variant="outlined"
              />
              <Chip 
                size="small" 
                label={`${call.output.text_length} chars`}
                variant="outlined"
              />
            </Box>
          </Box>
        )}
        
        {call.status === 'error' && (
          <Alert severity="error">
            {call.error || 'Speech generation failed'}
          </Alert>
        )}
      </Box>
    );
  }
  
  return null;
};

// Add to the main render function
const renderToolContent = () => {
  // ... existing tool content rendering
  
  // Add voice tool rendering
  const voiceContent = renderVoiceToolContent(call);
  if (voiceContent) return voiceContent;
  
  // ... fallback for unknown tools
};
```

#### 5.2 ChatWindow Audio Integration
**File**: `frontend/src/components/ChatWindow.tsx` (additions to existing component)

```tsx
// Add to existing ChatWindow component
import { uploadFile } from '../api'; // Use existing upload function

const handleAudioUpload = async (file: File) => {
  try {
    // Use existing file upload system
    const formData = new FormData();
    formData.append('file', file);
    
    const response = await uploadFile(formData);
    const audioUrl = response.url;
    
    // Call transcribe_audio tool using existing tool calling pattern
    await runTool('transcribe_audio', { audio_url: audioUrl });
  } catch (error) {
    console.error('Error processing audio:', error);
  }
};

// Add to the message input area JSX
<Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
  {/* Existing text input */}
  <TextField
    // ... existing props
  />
  
  {/* Add audio upload button */}
  <input
    type="file"
    accept="audio/*"
    onChange={(e) => {
      const file = e.target.files?.[0];
      if (file) handleAudioUpload(file);
    }}
    style={{ display: 'none' }}
    id="audio-upload"
  />
  <label htmlFor="audio-upload">
    <IconButton component="span" disabled={isStreaming}>
      <Mic />
    </IconButton>
  </label>
  
  {/* Existing send button */}
  <Button
    variant="contained"
    onClick={handleSendMessage}
    disabled={isStreaming || !message.trim()}
  >
    Send
  </Button>
</Box>
```

#### 5.3 Voice Settings Integration
**File**: `frontend/src/components/settings/ToolManagementTab.tsx` (additions to existing component)

```tsx
// Add voice settings section to existing ToolManagementTab
const VoiceSettingsSection = () => {
  const [voiceSettings, setVoiceSettings] = useState({
    auto_tts: false,
    auto_stt_promotion: true,
    default_voice_id: 'Rachel'
  });

  return (
    <Card sx={{ mt: 3 }}>
      <CardContent>
        <Typography variant="h6" gutterBottom>
          Voice Settings
        </Typography>
        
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
        
        <FormControlLabel
          control={
            <Switch
              checked={voiceSettings.auto_stt_promotion}
              onChange={(e) => setVoiceSettings(prev => ({
                ...prev,
                auto_stt_promotion: e.target.checked
              }))}
            />
          }
          label="Auto-promote transcriptions to user messages"
        />
        
        <FormControl fullWidth sx={{ mt: 2 }}>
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
            <MenuItem value="Clyde">Clyde</MenuItem>
            <MenuItem value="Paul">Paul</MenuItem>
            <MenuItem value="Domi">Domi</MenuItem>
            <MenuItem value="Dave">Dave</MenuItem>
            <MenuItem value="Fin">Fin</MenuItem>
            <MenuItem value="Sarah">Sarah</MenuItem>
            <MenuItem value="Antoni">Antoni</MenuItem>
            <MenuItem value="Thomas">Thomas</MenuItem>
            <MenuItem value="Charlie">Charlie</MenuItem>
            <MenuItem value="Emily">Emily</MenuItem>
            <MenuItem value="Elli">Elli</MenuItem>
            <MenuItem value="Callum">Callum</MenuItem>
            <MenuItem value="Patrick">Patrick</MenuItem>
            <MenuItem value="Harry">Harry</MenuItem>
            <MenuItem value="Liam">Liam</MenuItem>
            <MenuItem value="Charlotte">Charlotte</MenuItem>
            <MenuItem value="Arthur">Arthur</MenuItem>
            <MenuItem value="Grace">Grace</MenuItem>
            <MenuItem value="Daniel">Daniel</MenuItem>
            <MenuItem value="Lily">Lily</MenuItem>
            <MenuItem value="Serena">Serena</MenuItem>
            <MenuItem value="Adam">Adam</MenuItem>
            <MenuItem value="Nicole">Nicole</MenuItem>
            <MenuItem value="Jessie">Jessie</MenuItem>
            <MenuItem value="Ryan">Ryan</MenuItem>
            <MenuItem value="Sam">Sam</MenuItem>
            <MenuItem value="Glinda">Glinda</MenuItem>
            <MenuItem value="Giovanni">Giovanni</MenuItem>
            <MenuItem value="Mimi">Mimi</MenuItem>
            <MenuItem value="Freya">Freya</MenuItem>
            <MenuItem value="Grace">Grace</MenuItem>
            <MenuItem value="Lily">Lily</MenuItem>
            <MenuItem value="Serena">Serena</MenuItem>
            <MenuItem value="Adam">Adam</MenuItem>
            <MenuItem value="Nicole">Nicole</MenuItem>
            <MenuItem value="Jessie">Jessie</MenuItem>
            <MenuItem value="Ryan">Ryan</MenuItem>
            <MenuItem value="Sam">Sam</MenuItem>
            <MenuItem value="Glinda">Glinda</MenuItem>
            <MenuItem value="Giovanni">Giovanni</MenuItem>
            <MenuItem value="Mimi">Mimi</MenuItem>
            <MenuItem value="Freya">Freya</MenuItem>
          </Select>
        </FormControl>
      </CardContent>
    </Card>
  );
};

// Add to the main component JSX
return (
  <Box>
    {/* Existing tool management content */}
    
    {/* Add voice settings section */}
    <VoiceSettingsSection />
  </Box>
);
```

### 6. Auto-TTS Integration

#### 6.1 Streaming Integration
**File**: `modules/api/conversations.py` (additions to existing streaming logic)

```python
# Add to existing generate_stream function after assistant response is complete
if assistant_message_complete:
    # Check if auto-TTS is enabled for this ecosystem
    settings = await get_all_settings_for_ecosystem(ecosystem_id)
    voice_config = settings.get("voice_settings", {})
    
    if voice_config.get("auto_tts", False):
        # Automatically call speak_text tool
        await run_tool_for_message(
            message_id=assistant_message.id,
            tool_name="speak_text",
            args={"text": assistant_message.content},
            ecosystem_id=ecosystem_id
        )
```

#### 6.2 STT Auto-Promotion
**File**: `frontend/src/components/StreamingChatHandler.tsx` (additions to existing component)

```tsx
// Add to existing tool result handling
socket.on("tool_result", (evt) => {
  updateToolCall(evt.message_id, evt.result); // keeps ToolCallCard in sync

  // Optional auto-promote STT transcript to a user message
  if (evt.result?.output?.text &&
      evt.result?.tool_name === 'transcribe_audio' &&
      tenantFlags.voice?.auto_stt_promotion) {
    insertMessage({
      id: uid(),
      role: "user",
      content: evt.result.output.text,
      attachments: [{ type: "audio", url: evt.result.parent_audio_url }],
      metadata: { source: "stt", provider: "elevenlabs" }
    });
  }
});
```

## Security Considerations

1. **API Key Management**: ElevenLabs API keys are stored using existing ecosystem API key management
2. **File Storage**: Audio files are stored using existing secure file storage system
3. **Access Control**: Voice tools respect existing permission levels and ecosystem restrictions
4. **Data Privacy**: Audio files can be configured for automatic cleanup based on tenant policies

## Performance Considerations

1. **Caching**: TTS results are cached to avoid regenerating identical audio
2. **Rate Limiting**: Voice tools respect ElevenLabs rate limits and implement backoff
3. **File Size Limits**: Audio uploads are limited to prevent storage issues
4. **Streaming**: Voice tools support streaming for real-time applications

## Monitoring and Analytics

1. **Usage Tracking**: Voice tool usage is tracked in existing analytics system
2. **Performance Metrics**: Latency, success rates, and error tracking
3. **Cost Monitoring**: Track ElevenLabs API usage and costs per ecosystem
4. **Quality Metrics**: Monitor transcription accuracy and voice quality feedback
