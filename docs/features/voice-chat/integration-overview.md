# Voice Chat Integration

## Overview

LaborForge now supports voice chat functionality that allows users to interact with agents using speech instead of text. The voice chat system uses ElevenLabs for Speech-to-Text (STT) and Text-to-Speech (TTS) processing, integrated with the existing agent conversation system.

## Architecture

### Backend Components

1. **Voice Conversation API** (`modules/api/voice_conversations.py`)
   - REST endpoints for voice message processing
   - Session management for voice conversations
   - Integration with existing conversation system

2. **Voice Tools** (`tools/voice/`)
   - `speak_text.py` - ElevenLabs TTS integration
   - `transcribe_audio.py` - ElevenLabs STT integration
   - Both use ecosystem-level configuration

3. **Voice Service** (`modules/services/voice_service.py`)
   - Auto-TTS generation for agent responses
   - Caching, rate limiting, and monitoring
   - Integration with existing agent system

### Frontend Components

1. **Voice Chat Service** (`frontend/src/services/voiceChatService.ts`)
   - REST API integration for voice chat
   - Audio capture and playback
   - Session management

2. **Voice Chat Modal** (`frontend/src/components/voice/`)
   - `VoiceChatModal.tsx` - Main wrapper component
   - `VoiceChatModalComponent.tsx` - Core voice chat interface
   - Microphone selection and voice settings

## API Endpoints

### Voice Session Management
- `POST /api/voice/conversations/{id}/voice-session` - Create voice session
- `DELETE /api/voice/conversations/{id}/voice-session` - Cleanup voice session
- `GET /api/voice/conversations/{id}/voice-session/status` - Get session status

### Voice Message Processing
- `POST /api/voice/conversations/{id}/voice-message` - Send voice message
- `GET /api/voice/conversations/{id}/voice-messages` - Get voice message history
- `POST /api/voice/conversations/{id}/voice-message/stream` - Streaming voice response

## Voice Chat Flow

1. **Initialize Voice Chat**
   - User opens voice chat modal
   - System creates voice session
   - Microphone access requested

2. **Voice Input**
   - User starts voice chat
   - Audio captured via MediaRecorder
   - Audio level monitoring for visual feedback

3. **Processing Pipeline**
   - Audio sent to `/voice/conversations/{id}/voice-message` endpoint
   - Backend transcribes audio using ElevenLabs STT
   - Transcript processed by existing agent system
   - Agent response generated using configured LLM provider

4. **Voice Output**
   - Agent response converted to speech using ElevenLabs TTS
   - Audio played back to user
   - Transcript and response displayed in UI

## Configuration

### ElevenLabs Provider Setup

The system is configured via `imports/system/voice_providers.yaml`:

```yaml
providers:
  elevenlabs:
    display_name: "ElevenLabs"
    provider_type: "voice"
    connection_config:
      api_key_source: "ecosystem_api_key"
      default_voice_id: "Rachel"
      default_tts_model: "eleven_multilingual_v2"
      default_stt_model: "scribe_v1"
    capabilities:
      text_to_speech: true
      speech_to_text: true
```

### Voice Settings

Users can configure voice settings through the UI:
- Voice ID (Rachel, Drew, Clyde, etc.)
- Model ID (eleven_multilingual_v2, eleven_turbo_v2)
- Stability (0.0-1.0)
- Similarity Boost (0.0-1.0)
- Style (0.0-1.0)
- Speaker Boost (true/false)

## Integration with Existing System

### Agent Integration
- Voice chat uses the same agent system as text chat
- Dynamic provider selection (OpenAI, Gemini, Anthropic, etc.)
- User-configurable system prompts and instructions
- Full tool calling capabilities

### Conversation Context
- Voice messages are stored in the same conversation history
- Context is maintained across voice and text interactions
- Message metadata includes audio URLs and voice settings

### Ecosystem Configuration
- Voice settings are configured at the ecosystem level
- API keys managed through existing ecosystem API key system
- Provider configuration follows same patterns as text providers

## Usage

### Starting Voice Chat

1. Open a conversation with an agent
2. Click the microphone button in the chat interface
3. Grant microphone permissions when prompted
4. Select microphone if multiple devices available

### Voice Chat Controls

- **Start Voice Chat**: Begin audio capture
- **Stop Voice Chat**: End audio capture and process message
- **Disconnect**: Close voice session
- **Settings**: Configure voice parameters

### Voice Chat States

- **Ready**: Connected and ready to chat
- **Speaking**: User is speaking (audio being captured)
- **Processing**: Audio being transcribed and processed
- **Agent Responding**: Agent is speaking (TTS playback)

## Error Handling

### Common Issues

1. **Microphone Access Denied**
   - Browser requires HTTPS for microphone access
   - User must grant permissions
   - Check browser settings

2. **Audio Processing Errors**
   - Network connectivity issues
   - ElevenLabs API errors
   - Audio format compatibility

3. **Session Management**
   - Session tokens expire after 30 minutes
   - Automatic cleanup on disconnect
   - Error recovery and reconnection

### Error Recovery

- Automatic retry for transient errors
- Graceful degradation to text-only mode
- User-friendly error messages
- Session cleanup on errors

## Performance Considerations

### Audio Processing
- WebM format for optimal browser support
- Chunked audio processing
- Audio level monitoring for visual feedback

### Caching
- TTS responses cached to avoid regeneration
- Voice configuration cached
- Session state management

### Rate Limiting
- ElevenLabs API rate limits respected
- Circuit breaker pattern for error handling
- Monitoring and analytics

## Security

### Authentication
- JWT token validation for all requests
- Ecosystem-level access control
- Session token validation

### Data Protection
- Audio data encrypted in transit
- Secure API key management
- PII redaction in transcripts

## Monitoring and Analytics

### Metrics Tracked
- Voice chat session duration
- Audio processing latency
- Success/failure rates
- User engagement metrics

### Logging
- Structured logging for debugging
- Performance metrics
- Error tracking and analysis

## Future Enhancements

### Planned Features
- Real-time voice activity detection
- Noise suppression and echo cancellation
- Multi-language support
- Voice cloning integration

### Integration Opportunities
- WebSocket-based real-time voice chat
- Multi-participant voice conversations
- Voice command integration
- Accessibility improvements

## Troubleshooting

### Common Solutions

1. **Voice Chat Not Working**
   - Check microphone permissions
   - Verify HTTPS connection
   - Check browser compatibility

2. **Audio Quality Issues**
   - Adjust microphone settings
   - Check network connectivity
   - Verify ElevenLabs API key

3. **Performance Issues**
   - Check audio file size limits
   - Monitor network latency
   - Verify server resources

### Support

For issues with voice chat functionality:
1. Check browser console for errors
2. Verify ElevenLabs API key configuration
3. Test microphone access in browser
4. Check network connectivity
5. Review server logs for backend errors

