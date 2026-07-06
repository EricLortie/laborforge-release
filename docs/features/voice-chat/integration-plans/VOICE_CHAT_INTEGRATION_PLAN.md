# Voice Chat Integration Development Plan

## Project Overview

This document outlines the development plan for integrating real-time voice chat capabilities into the LaborForge AI agent platform. The plan is designed to align with the existing app architecture, leveraging current infrastructure while adding voice-specific functionality.

> **📋 Implementation Details**: For detailed technical specifications, API references, and configuration guides, see the [ElevenLabs Voice Integration Implementation](./implementation/elevenlabs-voice-integration/) directory.

## Current App Architecture Analysis

### Existing Infrastructure (✅ Available)

#### **Backend Infrastructure**
- **Conversation System**: `Conversation` and `Message` models with full CRUD operations
- **Streaming API**: Server-Sent Events (SSE) streaming via `/api/conversations/{id}/messages/stream`
- **File Upload System**: Multi-provider file storage via `FileStorageService`
- **Provider Management**: Dynamic provider configuration via `CascadingConfigManager`
- **Voice Tools**: ElevenLabs TTS/STT tools (`speak_text`, `transcribe_audio`)
- **Voice Service**: Auto-TTS generation with caching and rate limiting
- **Database Schema**: Voice-specific tables (`voice_configurations`, `voice_usage_analytics`)

#### **Frontend Infrastructure**
- **Chat Interface**: `ChatWindow` component with streaming support
- **Message Rendering**: `MessageRenderer` with tool usage and reasoning display
- **File Upload**: Audio file upload support in `ChatWindow`
- **Provider Configuration**: `ProviderConfigurationTab` for ElevenLabs settings
- **Streaming Handler**: `useStreamingChatHandler` for real-time responses

#### **Integration Points**
- **Ecosystem Context**: `useEcosystem` hook for multi-tenant support
- **Session Management**: `useSession` for user authentication
- **Query Management**: React Query for data fetching and caching
- **Error Handling**: Comprehensive error handling throughout the app

### Missing Components (❌ Need to Build)

#### **Frontend Components**
- Real-time audio recording with Voice Activity Detection (VAD)
- Audio playback with streaming support
- Voice chat mode toggle and UI controls
- Voice message components for conversation history
- WebSocket integration for real-time voice streaming

#### **Backend API Extensions**
- Voice-specific conversation endpoints
- WebSocket support for real-time voice streaming
- Voice message persistence and retrieval
- Voice session management

#### **Integration Enhancements**
- Voice mode integration with existing `ChatWindow`
- Voice settings in provider configuration
- Voice analytics and monitoring

## Development Plan

### Phase 1: Voice UI Components (3-4 days)

#### **1.1 Audio Recording Component**
```typescript
// frontend/src/components/voice/AudioRecorder.tsx
interface AudioRecorderProps {
  onAudioData: (audioBlob: Blob) => void;
  onRecordingStateChange: (isRecording: boolean) => void;
  vadThreshold?: number;
  maxDuration?: number;
  disabled?: boolean;
}

// Key Features:
// - WebRTC MediaRecorder with Opus/WebM encoding
// - Voice Activity Detection (VAD) for auto-start/stop
// - Chunked recording (2-3 second segments)
// - Visual recording indicator with waveform
// - Error handling for microphone permissions
// - Integration with existing error handling system
```

#### **1.2 Audio Player Component**
```typescript
// frontend/src/components/voice/AudioPlayer.tsx
interface AudioPlayerProps {
  audioUrl: string;
  autoPlay?: boolean;
  preBuffer?: boolean;
  onPlaybackComplete?: () => void;
  showControls?: boolean;
  disabled?: boolean;
}

// Key Features:
// - HTML5 audio with custom controls
// - Pre-buffering for low latency
// - Playback speed control
// - Volume normalization
// - Error handling for audio format compatibility
// - Integration with existing loading states
```

#### **1.3 Voice Chat Toggle**
```typescript
// frontend/src/components/voice/VoiceChatToggle.tsx
interface VoiceChatToggleProps {
  mode: 'text' | 'voice' | 'upload';
  onModeChange: (mode: 'text' | 'voice' | 'upload') => void;
  disabled?: boolean;
  showLabels?: boolean;
}

// Key Features:
// - Clean mode switching with state persistence
// - Visual indicators for current mode
// - Smooth transitions between modes
// - Disabled state handling
// - Integration with existing theme system
```

#### **1.4 Voice Message Component**
```typescript
// frontend/src/components/voice/VoiceMessage.tsx
interface VoiceMessageProps {
  message: Message;
  agentName: string;
  onPlaybackComplete?: () => void;
  showTranscript?: boolean;
  showAudioControls?: boolean;
}

// Key Features:
// - Display voice messages in conversation history
// - Show transcript with audio playback
// - Visual indicators for voice vs text messages
// - Integration with existing MessageRenderer
// - Support for both user and agent voice messages
```

### Phase 2: Backend API Extensions (4-5 days)

#### **2.1 Voice Conversation Endpoints**
```python
# modules/api/voice_conversations.py
@router.post("/conversations/{conversation_id}/voice-message")
async def send_voice_message(
    conversation_id: int,
    audio_file: UploadFile,
    mode: str = "voice",
    session_token: str = None,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    # Enhanced voice message processing
    # Integration with existing conversation system
    # Voice-specific metadata handling
    pass

@router.get("/conversations/{conversation_id}/voice-messages")
async def get_voice_messages(
    conversation_id: int,
    limit: int = 50,
    offset: int = 0,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    # Retrieve voice message history with pagination
    # Integration with existing message retrieval
    pass
```

#### **2.2 WebSocket Voice Streaming**
```python
# modules/api/voice_websocket.py
@router.websocket("/conversations/{conversation_id}/voice-stream")
async def voice_stream_websocket(
    websocket: WebSocket,
    conversation_id: int,
    session_token: str,
    ecosystem_id: int
):
    # Real-time voice streaming with chunked processing
    # STT → LLM → TTS pipeline with streaming responses
    # Integration with existing streaming infrastructure
    pass
```

#### **2.3 Voice Session Management**
```python
# modules/services/voice_session_service.py
class VoiceSessionService:
    def create_voice_session(self, conversation_id: int, user_id: int) -> str:
        # Create unique session token for voice chat
        pass
    
    def validate_voice_session(self, session_token: str) -> bool:
        # Validate session token and permissions
        pass
    
    def cleanup_voice_session(self, session_token: str):
        # Cleanup orphaned voice sessions
        pass
```

### Phase 3: ChatWindow Integration (3-4 days)

#### **3.1 Voice Mode Integration**
```typescript
// Enhanced ChatWindow with voice support
interface ChatWindowProps {
  // ... existing props
  voiceMode?: boolean;
  onVoiceModeChange?: (enabled: boolean) => void;
  voiceSettings?: VoiceSettings;
}

// Key Features:
// - Voice mode toggle in existing ChatWindow
// - Audio recording integration
// - Voice message display in conversation history
// - Seamless switching between text and voice modes
// - Integration with existing streaming handler
```

#### **3.2 Voice Settings Integration**
```typescript
// frontend/src/components/voice/VoiceSettings.tsx
interface VoiceSettingsProps {
  settings: VoiceSettings;
  onSettingsChange: (settings: VoiceSettings) => void;
  provider: string;
  disabled?: boolean;
}

// Key Features:
// - Voice provider selection (ElevenLabs)
// - Voice model selection
// - Audio quality settings
// - Auto-playback preferences
// - Integration with existing provider configuration
```

#### **3.3 Voice Hooks**
```typescript
// frontend/src/hooks/useVoiceChat.ts
interface VoiceChatState {
  mode: 'text' | 'voice' | 'upload';
  isRecording: boolean;
  isPlaying: boolean;
  currentAudioUrl: string | null;
  sessionToken: string | null;
  voiceSettings: VoiceSettings;
  error: string | null;
}

// Key Features:
// - Voice session state management
// - Race condition prevention (one mic, one playback)
// - Error state management
// - Voice session cleanup
// - Integration with existing conversation handler
```

### Phase 4: Real-Time Voice Pipeline (4-5 days)

#### **4.1 End-to-End Voice Flow**
```typescript
// frontend/src/hooks/useVoiceRecorder.ts
const useVoiceRecorder = () => {
  const startRecording = async () => {
    // WebRTC MediaRecorder with VAD
    // Chunked audio streaming (2-3 second segments)
    // Real-time STT processing
    // Integration with existing streaming handler
  };
  
  const stopRecording = async () => {
    // Finalize audio chunk
    // Send to LLM for response
    // Trigger TTS generation
    // Integration with existing conversation system
  };
};
```

#### **4.2 Voice Streaming Integration**
```typescript
// frontend/src/hooks/useVoicePlayback.ts
const useVoicePlayback = () => {
  const playAudio = async (audioUrl: string) => {
    // Pre-buffer audio for smooth playback
    // Handle streaming audio responses
    // Manage playback state
    // Integration with existing audio player
  };
};
```

#### **4.3 Voice Message Persistence**
```python
# Enhanced Message model for voice support
class VoiceMessage(Base):
    __tablename__ = "voice_messages"
    
    id = Column(Integer, primary_key=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"))
    message_id = Column(Integer, ForeignKey("messages.id"))
    user_audio_url = Column(String)  # User's recorded audio
    transcript = Column(Text)        # STT transcript
    agent_response = Column(Text)    # LLM response
    tts_audio_url = Column(String)  # Generated TTS audio
    session_token = Column(String)   # Multi-speaker support
    duration_ms = Column(Integer)    # Audio duration
    created_at = Column(DateTime, default=datetime.utcnow)
```

### Phase 5: Security & Optimization (3-4 days)

#### **5.1 Security Hardening**
```python
# modules/security/voice_security.py
class VoiceSecurityManager:
    def validate_audio_file(self, file: UploadFile) -> bool:
        # Validate audio format, size, duration
        # Strip metadata, scan for malicious content
        # Integration with existing file validation
        pass
    
    def enforce_rate_limits(self, user_id: int, ecosystem_id: int) -> bool:
        # Per-user rate limiting for ElevenLabs API calls
        # Cost protection and abuse prevention
        # Integration with existing rate limiting
        pass
    
    def obfuscate_api_keys(self, config: dict) -> dict:
        # Never expose API keys in frontend
        # Use server-side proxy for all ElevenLabs calls
        # Integration with existing security system
        pass
```

#### **5.2 Performance Optimization**
```python
# modules/services/voice_optimization.py
class VoiceOptimizationService:
    def pre_buffer_tts(self, text: str, voice_id: str):
        # Pre-generate common responses
        # Cache frequently used TTS audio
        # Integration with existing caching system
        pass
    
    def optimize_audio_format(self, input_format: str) -> str:
        # Server-side transcoding for mobile compatibility
        # Format optimization for ElevenLabs
        # Integration with existing file processing
        pass
```

#### **5.3 Monitoring & Analytics**
```python
# modules/monitoring/voice_monitoring.py
class VoiceMonitoringService:
    def track_voice_metrics(self, event_type: str, latency_ms: int, 
                          success: bool, metadata: dict):
        # Export to existing monitoring system
        # Track latency, error rates, token usage
        # Integration with existing analytics
        pass
    
    def log_voice_events(self, event: dict):
        # Structured logging for voice events
        # Include session tokens, user IDs, error details
        # Integration with existing logging system
        pass
```

## File Structure

### New Files to Create
```
frontend/src/components/voice/
├── AudioRecorder.tsx        # Mic recording with VAD
├── AudioPlayer.tsx          # Streaming playback
├── VoiceChatToggle.tsx      # Mode switcher
├── VoiceMessage.tsx         # Voice message display
├── VoiceSettings.tsx        # Voice configuration
└── hooks/
    ├── useVoiceChat.ts      # Voice session management
    ├── useVoiceRecorder.ts  # Recording logic
    └── useVoicePlayback.ts  # Playback logic

backend/modules/
├── api/
│   ├── voice_conversations.py  # Voice conversation endpoints
│   └── voice_websocket.py      # WebSocket streaming
├── security/
│   └── voice_security.py       # Security hardening
├── monitoring/
│   └── voice_monitoring.py     # Observability
└── services/
    ├── voice_session_service.py    # Session management
    ├── voice_optimization.py       # Performance optimization
    └── voice_conversation_service.py  # Conversation logic
```

### Files to Modify
```
frontend/src/components/
├── ChatWindow.tsx           # Add voice mode support
├── MessageRenderer.tsx      # Add voice message rendering
└── settings/
    └── ProviderConfigurationTab.tsx  # Add voice settings

backend/modules/
├── models.py                # Add VoiceMessage model
├── api/
│   └── conversations.py     # Add voice message support
└── services/
    └── voice_service.py     # Enhance existing service
```

## Integration Strategy

### **Leverage Existing Infrastructure**
1. **Conversation System**: Extend existing `Conversation` and `Message` models
2. **Streaming API**: Build on existing SSE streaming infrastructure
3. **File Upload**: Use existing `FileStorageService` for audio files
4. **Provider Management**: Extend existing provider configuration system
5. **Error Handling**: Integrate with existing error handling patterns
6. **Authentication**: Use existing user and ecosystem context

### **Maintain Consistency**
1. **UI Patterns**: Follow existing Material-UI component patterns
2. **State Management**: Use existing React Query and context patterns
3. **API Design**: Follow existing RESTful API conventions
4. **Error Handling**: Use existing error handling and logging patterns
5. **Testing**: Follow existing testing patterns and conventions

### **Avoid Duplication**
1. **File Upload**: Reuse existing file upload infrastructure
2. **Provider Config**: Extend existing provider configuration
3. **Conversation Flow**: Build on existing conversation management
4. **Streaming**: Extend existing streaming infrastructure
5. **Error Handling**: Use existing error handling system

## Success Metrics

### **Performance Targets**
- **<200ms latency** for audio pipeline (STT → LLM → TTS)
- **<2% error rate** in transcription
- **<1% failed TTS responses**
- **100% session cleanup** (no orphaned mic streams)

### **Security Targets**
- **Zero API key exposure** in frontend
- **Per-user rate limiting** enforced
- **100% audio file validation** before processing
- **Session token rotation** for multi-speaker chats

### **Observability Targets**
- **All voice events logged** and queryable
- **Real-time metrics** in existing monitoring dashboard
- **Error tracking** with full context
- **Cost monitoring** for ElevenLabs API usage

## Timeline

- **Phase 1: Voice UI Components** - 3-4 days
- **Phase 2: Backend API Extensions** - 4-5 days  
- **Phase 3: ChatWindow Integration** - 3-4 days
- **Phase 4: Real-Time Voice Pipeline** - 4-5 days
- **Phase 5: Security & Optimization** - 3-4 days

**Total: 17-22 days for production-ready voice chat**

## Dependencies

### **External Dependencies**
- ElevenLabs API (already integrated)
- WebRTC MediaRecorder API
- HTML5 Audio API
- WebSocket support (FastAPI)

### **Internal Dependencies**
- Existing conversation system
- File storage service
- Provider configuration system
- Streaming infrastructure
- Error handling system

## Risk Mitigation

### **Technical Risks**
- **Browser Compatibility**: Test across major browsers
- **Audio Format Support**: Implement fallback transcoding
- **Network Latency**: Implement chunked streaming
- **Memory Usage**: Implement audio cleanup and garbage collection

### **Security Risks**
- **API Key Exposure**: Server-side proxy for all ElevenLabs calls
- **Audio File Validation**: Comprehensive file scanning
- **Rate Limiting**: Per-user and per-ecosystem limits
- **Session Management**: Secure token generation and validation

### **Performance Risks**
- **Audio Buffering**: Implement pre-buffering strategies
- **Memory Leaks**: Proper cleanup of audio resources
- **Network Issues**: Implement retry logic and fallbacks
- **Concurrent Users**: Implement proper session management

## Conclusion

This development plan provides a comprehensive roadmap for integrating voice chat capabilities into the LaborForge platform while maintaining consistency with the existing architecture. By leveraging current infrastructure and following established patterns, the implementation will be efficient, maintainable, and provide a seamless user experience.

The phased approach ensures that each component can be developed, tested, and integrated incrementally, reducing risk and allowing for early feedback and iteration. The focus on security, performance, and observability ensures that the voice chat feature will be production-ready and scalable.



