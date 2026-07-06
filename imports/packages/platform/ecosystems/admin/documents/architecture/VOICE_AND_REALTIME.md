# Voice and Realtime System

## Voice Chat, Phone, and Real-time Communication

**Version**: 1.0.0
**Last Updated**: March 2026

---

## Overview

The voice system enables real-time voice communication between users and AI agents. It supports multiple architectures and providers, from traditional STT→LLM→TTS pipelines to single-hop realtime providers.

**Key Principle**: Voice mode is configurable at system, ecosystem, and agent levels with cascading priority (Agent > Ecosystem > System).

---

## Voice Modes

### Traditional Mode (3-hop)

Sequential pipeline with separate providers for each step:

```
User Speech → STT → Text → LLM → Response Text → TTS → Audio
             (hop 1)        (hop 2)                (hop 3)
```

**Characteristics**:
- Latency: ~1-3 seconds end-to-end
- Flexibility: Mix and match providers
- Debugging: Each step is inspectable
- Cost: Pay per component

**Configuration**:
```yaml
voice_mode:
  mode: traditional
  traditional:
    stt_provider: deepgram
    stt_model: nova-2
    tts_provider: elevenlabs
    tts_model: eleven_flash_v2_5
    tts_voice_id: optional-specific-voice
```

### Realtime Mode (1-hop)

Integrated provider handles STT, reasoning, and TTS:

```
User Speech → Realtime Provider → Audio Response
             (single hop)
```

**Characteristics**:
- Latency: ~300-800ms depending on provider
- Integration: Native tool/function calling
- Simplicity: Single provider to configure
- Limited: Provider-specific features only

**Supported Providers**:
| Provider | Features |
|----------|----------|
| `openai_realtime` | OpenAI Realtime API with GPT-4 |
| `elevenlabs_convai` | ElevenLabs Conversational AI |

**Configuration**:
```yaml
voice_mode:
  mode: realtime
  realtime:
    provider: openai_realtime
    voice_id: marin
    temperature: 0.8
    enable_tools: true
    language: en
```

### LiveKit Mode

WebRTC-based voice with LiveKit infrastructure:

```
User Browser ↔ WebRTC ↔ LiveKit ↔ Agent Pipeline
```

**Characteristics**:
- Low-latency WebRTC transport
- Room-based sessions
- Supports multiple participants
- Built-in recording capability

---

## Voice Sessions

### LiveKit Voice Sessions

Track browser-based voice chat sessions.

| Field | Type | Description |
|-------|------|-------------|
| `session_id` | string | Unique session identifier |
| `room_name` | string | LiveKit room name |
| `ecosystem_id` | int | Owning ecosystem |
| `agent_id` | int | Target agent |
| `user_id` | int | Initiating user |
| `conversation_id` | int | Linked conversation |
| `status` | enum | created, active, ended, failed, expired |
| `duration_seconds` | int | Call duration |
| `session_metadata` | json | STT/TTS plugins, client info |

**Room Naming Convention**:
```
{ecosystem_slug}:{agent_slug}:{session_id}
```

**Session Lifecycle**:
1. `created` - Session record created, token generated
2. `active` - Participant connected to LiveKit room
3. `ended` - Session completed normally
4. `failed` - Session terminated due to error
5. `expired` - Session timed out without connection

---

## Phone System

### Phone Providers

Configure telephony providers per ecosystem (e.g., Twilio).

| Field | Type | Description |
|-------|------|-------------|
| `provider_name` | string | Provider identifier (twilio) |
| `provider_config` | json | Non-secret configuration |
| `is_default` | boolean | Default for ecosystem |
| `channels_enabled` | json | voice, sms, mms, whatsapp |

**Channel Configuration**:
```json
{
  "voice": true,
  "sms": true,
  "mms": false,
  "whatsapp": false
}
```

### Phone Number Bindings

Route inbound calls/SMS to ecosystems or agents.

| Field | Type | Description |
|-------|------|-------------|
| `phone_number_e164` | string | Number in E.164 format |
| `binding_type` | enum | ecosystem, agent |
| `agent_id` | int | Target agent (if agent binding) |
| `inbound_voice_mode` | enum | realtime_stream, ivr_stream |
| `inbound_sms_mode` | enum | agent, keyword_router |
| `routing_config` | json | Custom routing rules |

**Routing Example**:
```json
{
  "fallback_agent_slug": "support",
  "keyword_routes": {
    "sales": "sales-agent",
    "support": "support-agent"
  }
}
```

### Phone Sessions

Track voice call sessions.

| Field | Type | Description |
|-------|------|-------------|
| `direction` | enum | inbound, outbound |
| `from_number_e164` | string | Caller number |
| `to_number_e164` | string | Called number |
| `provider_call_id` | string | Provider's call ID (e.g., Twilio CallSid) |
| `provider_stream_id` | string | Stream ID for realtime audio |
| `status` | string | Call status |
| `conversation_id` | int | Linked conversation |

### Phone Messages

Track SMS/MMS/WhatsApp messages.

| Field | Type | Description |
|-------|------|-------------|
| `direction` | enum | inbound, outbound |
| `body` | text | Message content |
| `provider_message_id` | string | Provider's message ID |
| `status` | string | Delivery status |

---

## WebSocket Architecture

### Voice WebSocket Manager

Handles real-time audio streaming over WebSocket.

```python
# Client connects to voice endpoint
ws://api/voice/{agent_id}/stream

# Server manages:
# - Audio input buffering
# - STT processing
# - LLM inference
# - TTS generation
# - Audio output streaming
```

### Realtime Voice WebSocket

Direct connection to realtime providers (OpenAI, ElevenLabs).

```python
# Connection flow
1. Client authenticates
2. Server establishes provider session
3. Client streams audio in
4. Server streams audio out
5. Tool calls executed bidirectionally
```

---

## Resilience

### Voice Circuit Breaker

Protects against provider failures with circuit breaker pattern.

| State | Behavior |
|-------|----------|
| `closed` | Normal operation, requests pass through |
| `open` | Requests fail fast, skip provider |
| `half_open` | Test requests to check recovery |

**Error Classification**:
| Error Type | Action |
|------------|--------|
| `transient` | Retry with backoff |
| `auth` | Fail, notify admin |
| `rate_limit` | Back off, respect limits |
| `provider_down` | Open circuit |
| `configuration` | Fail, log for debugging |

### Voice Session Logger

Audit logging for voice sessions:
- Session start/end events
- Error tracking
- Quality metrics
- Compliance recording

---

## Configuration Cascade

Voice settings cascade from system to agent:

```
System Default (admin ecosystem)
     ↓ (inherit if not set)
Ecosystem Settings
     ↓ (inherit if not set)
Agent Settings
```

**Ecosystem Settings**:
```yaml
settings:
  voice_mode:
    mode: realtime
    realtime:
      provider: openai_realtime
      voice_id: alloy
```

**Agent Override**:
```yaml
settings:
  voice_mode:
    mode: traditional
    traditional:
      tts_voice_id: specific-voice-for-this-agent
```

---

## API Endpoints

### Voice Sessions

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/voice/sessions` | POST | Create voice session |
| `/api/voice/sessions/{id}` | GET | Get session status |
| `/api/voice/sessions/{id}/token` | GET | Get LiveKit token |
| `/api/voice/modes` | GET | List available modes |
| `/api/voice/modes/config` | GET/PUT | Get/update mode config |

### Phone

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/phone/providers` | GET/POST | List/create providers |
| `/api/phone/bindings` | GET/POST | List/create bindings |
| `/api/phone/bindings/{id}` | PUT/DELETE | Manage binding |
| `/api/phone/call` | POST | Initiate outbound call |
| `/api/phone/sms` | POST | Send SMS |
| `/api/phone/webhooks/voice` | POST | Inbound voice webhook |
| `/api/phone/webhooks/sms` | POST | Inbound SMS webhook |

### WebSocket

| Endpoint | Protocol | Description |
|----------|----------|-------------|
| `/api/voice/{agent_id}/stream` | WS | Voice streaming |
| `/api/voice/realtime/{agent_id}` | WS | Realtime provider stream |

---

## Key Services

| Service | Location | Purpose |
|---------|----------|---------|
| `VoiceService` | `services/voice_service.py` | Session management |
| `VoiceSidecarClient` | `services/voice_sidecar_client.py` | LiveKit sidecar communication |
| `PhoneProviderService` | `services/phone_provider_service.py` | Phone provider management |
| `VoiceCircuitBreaker` | `voice/resilience.py` | Fault tolerance |
| `VoiceWebSocketManager` | `api/voice_websocket.py` | WebSocket handling |
| `RealtimeSessionManager` | `api/realtime_voice_websocket.py` | Realtime provider sessions |

---

## Realtime Providers

### OpenAI Realtime

Direct integration with OpenAI's Realtime API.

**Features**:
- Native GPT-4 integration
- Built-in function calling
- Low-latency speech-to-speech
- Configurable voice personas

**Configuration**:
```yaml
realtime:
  provider: openai_realtime
  voice_id: alloy  # alloy, echo, fable, onyx, nova, shimmer
  extra:
    model: gpt-4o-realtime-preview
```

### ElevenLabs ConvAI

Integration with ElevenLabs Conversational AI.

**Features**:
- High-quality voice synthesis
- Custom voice cloning
- Multilingual support
- LLM-agnostic (configurable backend)

**Configuration**:
```yaml
realtime:
  provider: elevenlabs_convai
  voice_id: your-elevenlabs-voice-id
  extra:
    llm_provider: anthropic
    llm_model: claude-3-5-sonnet
    tts_model: eleven_flash_v2_5
```

---

## Integration with Agents

Voice sessions connect to the agent conversation system:

1. Voice session created with agent context
2. Audio transcribed to text (STT or realtime)
3. Text sent to agent's LangGraph executor
4. Response generated and converted to audio
5. Tool calls executed if needed
6. Session linked to conversation for history

```python
# Voice session creates/links conversation
session = VoiceSession(
    agent_id=agent.id,
    conversation_id=conversation.id,  # New or existing
    session_metadata={
        "stt_plugin": "deepgram",
        "tts_plugin": "elevenlabs"
    }
)
```

---

## See Also

- `PROVIDER_SYSTEM.md` - Provider architecture
- `CONVERSATIONS_AND_MEMORY.md` - Conversation handling
- `DEGRADATION_AND_RECOVERY.md` - Fault tolerance
- `COST_AND_USAGE.md` - Voice cost tracking

