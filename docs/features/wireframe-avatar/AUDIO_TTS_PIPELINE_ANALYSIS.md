# Wireframe Avatar Audio/TTS Pipeline Analysis

## Overview
This document analyzes how the audio/TTS pipeline works for wireframe avatar animation, to enable testing and simulation capabilities.

## Current Architecture

### 1. **Backend TTS Generation** (`modules/api/voice_websocket.py`)

**Flow:**
1. User sends audio via WebSocket → STT transcription
2. Agent generates text response
3. Backend calls `VoiceService.generate_tts_stream()` with:
   - Agent's text response
   - Agent's voice settings (from `settings.voice` in database)
   - Agent ID (for voice configuration lookup)
4. TTS streams audio chunks via WebSocket binary frames
5. Frontend receives chunks and assembles into audio blob

**Key Code:**
```python
# modules/api/voice_websocket.py:334-348
await manager.send_message(session_id, {
    "type": "tts_start",
    "text": agent_response_text
})

# Stream TTS audio chunks with agent-specific voice settings
agent_id = agent.id if agent else None
async for audio_chunk in voice_service.generate_tts_stream(
    agent_response_text,
    voice_id=None,  # Will be resolved from agent settings
    agent_id=agent_id
):
    if audio_chunk:
        await manager.send_audio(session_id, audio_chunk)

await manager.send_message(session_id, {
    "type": "tts_end"
})
```

**Voice Service** (`modules/services/voice_service.py`):
- Loads agent voice settings from database (`settings.voice` JSONB column)
- Calls ElevenLabs sidecar service via HTTP
- Streams audio chunks back to WebSocket

### 2. **Frontend Audio Reception** (`frontend/src/components/voice/VoiceInline.tsx`)

**Flow:**
1. WebSocket receives `tts_start` message
2. Creates `HTMLAudioElement` for playback
3. Receives binary audio chunks
4. Assembles chunks into blob URL
5. Sets `audioElement.src = blobURL`
6. Plays audio element
7. Passes `audioElement` to avatar components

**Key Code:**
```typescript
// VoiceInline.tsx receives WebSocket messages
if (message.type === 'tts_start') {
  // Create audio element
  const audio = new Audio()
  // ... setup audio element
}

if (message.type === 'audio') {
  // Receive binary audio chunks
  // Assemble into blob
  // Set audio.src = blobURL
}

// Pass to avatar via props
<AvatarChatLayout audioElement={audioElement} />
```

### 3. **Avatar Audio Analysis** (`frontend/src/components/avatar/WireframeAvatarCanvas.tsx`)

**Flow:**
1. Receives `audioElement` prop (HTMLAudioElement)
2. Creates `AudioContext` and `AnalyserNode`
3. Connects audio element to analyser via `createMediaElementSource()`
4. Analyzes audio in real-time:
   - RMS (volume)
   - Pitch (frequency)
   - Frequency bands (low/mid/high energy)
5. Converts audio features to face parameters via `audioFrameToParams()`
6. Applies parameters to face vertices via `applyExpressionToVertices()`
7. Updates Three.js geometry each frame

**Key Code:**
```typescript
// WireframeAvatarCanvas.tsx:203-312
useEffect(() => {
  if (!audioElement) return;
  
  const audioContext = new AudioContext()
  const analyser = audioContext.createAnalyser()
  const source = audioContext.createMediaElementSource(audioElement)
  source.connect(analyser)
  
  // Analyze audio frame-by-frame
  const analyze = () => {
    const frequencyData = new Uint8Array(analyser.frequencyBinCount)
    analyser.getByteFrequencyData(frequencyData)
    
    // Calculate RMS, pitch, energy bands
    const audioFeatures: AudioFeatures = {
      rms: calculateRMS(frequencyData),
      pitch: calculatePitch(frequencyData),
      energyLow: calculateEnergyBand(frequencyData, 0, 20),
      energyMid: calculateEnergyBand(frequencyData, 20, 100),
      energyHigh: calculateEnergyBand(frequencyData, 100, 128)
    }
    
    // Convert to face parameters
    const params = audioFrameToParams(audioFeatures, prevParams)
    
    // Apply to vertices
    applyExpressionToVertices(faceDefinition, params)
  }
  
  requestAnimationFrame(analyze)
}, [audioElement])
```

### 4. **Audio-to-Parameters Conversion** (`frontend/src/components/avatar/AudioToParams.ts`)

**Pure function** that maps audio features to face expression parameters:
- `rms` → `jawOpen`, `mouthWide`, `smile`
- `pitch` → `browUp`
- `energyLow` → `headNod`
- `energyMid` → `headTilt`
- Smoothing applied to prevent jitter

## Testing/Simulation Requirements

### Current Gap
The wireframe avatar **requires** an `HTMLAudioElement` that is:
1. Playing audio (not just loaded)
2. Connected to AudioContext
3. Streaming real audio data

### Proposed Solution: TTS Test Button

**Location:** `AvatarConfigSection.tsx` (wireframe avatar configuration UI)

**Functionality:**
1. Button: "Test Animation" or "Preview with Audio"
2. On click:
   - Call backend TTS API with test text: "This is what I look like"
   - Use agent's configured TTS voice settings
   - Generate audio blob
   - Create `HTMLAudioElement` with blob URL
   - Pass to `WireframeAvatarCanvas` preview
   - Play audio and animate face

**Implementation Steps:**

1. **Create TTS test endpoint** (or reuse existing):
   - `POST /api/agents/{agent_id}/test-tts`
   - Takes `text` parameter
   - Returns audio blob
   - Uses agent's configured voice settings

2. **Add test button to UI:**
   ```typescript
   const handleTestAnimation = async () => {
     // Generate TTS audio
     const audioBlob = await generateTestTTS(agentId, "This is what I look like")
     const audioURL = URL.createObjectURL(audioBlob)
     const audioElement = new Audio(audioURL)
     
     // Pass to preview canvas
     setTestAudioElement(audioElement)
     audioElement.play()
   }
   ```

3. **Update preview to accept audio:**
   ```typescript
   <WireframeAvatarCanvas
     agentId={agentId}
     ecosystemId={ecosystemId}
     audioElement={testAudioElement}  // Add this
     width={300}
     height={400}
   />
   ```

## Alternative: Direct TTS API Call

Instead of WebSocket, call TTS API directly:

```typescript
// frontend/src/services/avatarApi.ts
export async function generateTestTTS(
  agentId: number,
  ecosystemId: number,
  text: string
): Promise<Blob> {
  const response = await apiClient.post(
    `/api/agents/${agentId}/test-tts`,
    { text },
    { 
      responseType: 'blob',
      headers: { 'X-Ecosystem-ID': ecosystemId.toString() }
    }
  )
  return response.data
}
```

**Backend endpoint:**
```python
@router.post("/agents/{agent_id}/test-tts")
async def test_tts(
    agent_id: int,
    request: TestTTSRequest,
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    db: Session = Depends(get_db)
):
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(404, "Agent not found")
    
    voice_service = VoiceService(ecosystem_id)
    
    # Aggregate TTS stream into single blob
    audio_chunks = []
    async for chunk in voice_service.generate_tts_stream(
        request.text,
        agent_id=agent_id
    ):
        audio_chunks.append(chunk)
    
    audio_blob = b''.join(audio_chunks)
    
    return Response(
        content=audio_blob,
        media_type="audio/wav"  # or whatever format ElevenLabs returns
    )
```

## Summary

**Current State:**
- ✅ Backend TTS generation works (via WebSocket)
- ✅ Frontend audio reception works (VoiceInline)
- ✅ Avatar audio analysis works (WireframeAvatarCanvas)
- ❌ **No way to test without full conversation flow**

**Proposed Solution:**
- Add TTS test button in avatar config UI
- Call TTS API directly (bypass WebSocket)
- Generate audio blob
- Create HTMLAudioElement
- Pass to preview canvas
- Animate face in real-time

**Benefits:**
- Test wireframe animation without full chat
- Verify audio analysis pipeline
- Debug face expression mapping
- User can see avatar "speaking" during configuration

