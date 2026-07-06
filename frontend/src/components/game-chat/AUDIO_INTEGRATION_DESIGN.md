# Game Chat Audio Integration Design

## Overview

This document outlines the design for integrating audio capabilities into the game-themed chat components. The goal is to create a polished, high-quality audio experience that leverages existing backend infrastructure while providing a cohesive game-themed UI.

---

## Existing Infrastructure Summary

### Backend Capabilities

| Mode | Endpoint | Latency | Features |
|------|----------|---------|----------|
| **Traditional** | `/api/voice/ws/{conversation_id}` | 1-3s | STT → LLM → TTS, VAD, tool support |
| **Realtime (OpenAI)** | `/api/voice/realtime/{conversation_id}` | 300-500ms | Native voice model, function calling |
| **Realtime (ElevenLabs)** | `/api/voice/realtime/{conversation_id}` | 500-800ms | Custom voices, external LLM |

### Frontend Services Available

| Service | Purpose | Location |
|---------|---------|----------|
| `VoiceService` | WebSocket voice connection | `services/voiceService.ts` |
| `AudioCaptureService` | Microphone capture (AudioWorklet) | `services/audioCaptureService.ts` |
| `AudioVisualizationService` | Real-time audio levels | `services/audioVisualizationService.ts` |
| `useAudioRecording` | Recording hook with VAD | `hooks/useAudioRecording.ts` |
| `useAudioAnalyzer` | FFT analysis for visualizers | `hooks/useAudioAnalyzer.ts` |
| `useVoiceChat` | High-level voice state | `components/chat-bubble/useVoiceChat.ts` |

### Avatar/Visualizer Components

| Component | Purpose |
|-----------|---------|
| `WireframeAvatarCanvas` | 3D face with lip-sync |
| `AudioVisualizer` | 8 visualizer types (bars, waveform, orb, etc.) |
| `AvatarChatLayout` | 2-column layout for avatar + chat |

---

## Audio Mode Hierarchy

Based on agent capabilities and user preference:

```
┌─────────────────────────────────────────────────────────────────┐
│                     AUDIO MODE SELECTION                        │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  Agent Config Check                                             │
│  ├── Has realtime provider configured?                          │
│  │   ├── Yes → Offer: Realtime, Traditional, Click-to-Send     │
│  │   └── No  → Offer: Traditional, Click-to-Send               │
│  │                                                              │
│  └── Has TTS/STT configured?                                    │
│      ├── Yes → Enable voice features                           │
│      └── No  → Text-only mode                                  │
│                                                                 │
│  User Preference (stored locally)                               │
│  ├── Preferred input mode: Push-to-Talk | Auto-Turn | Click    │
│  └── Preferred visual: Visualizer | Avatar | Minimal           │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

---

## Component Architecture

### New Game-Chat Components

```
frontend/src/components/game-chat/
├── GameChatContainer.tsx          # Main orchestrator (exists)
├── useGameChat.ts                 # Chat state hook (exists)
├── useGameVoice.ts                # NEW: Voice state hook
├── GameVoiceInput.tsx             # NEW: Voice input UI
├── GameVoiceIndicator.tsx         # NEW: Voice state indicator
├── GameAudioVisualizer.tsx        # NEW: Game-themed visualizer wrapper
├── GameVoiceSettings.tsx          # NEW: Voice settings panel
└── GameAvatarLayout.tsx           # NEW: Avatar + chat layout
```

### Component Relationships

```
GameChatContainer
├── GameAgentHeader (showVoiceMode toggle)
├── GameAvatarLayout (optional, when avatar mode active)
│   ├── Avatar Section
│   │   ├── WireframeAvatarCanvas (3D face)
│   │   └── GameAudioVisualizer (fallback/alternative)
│   └── Chat Section
│       └── GameMessageList
├── GameMessageList (when not in avatar mode)
├── GameVoiceIndicator (always visible when voice active)
└── GameChatInput
    ├── Text input (always available)
    ├── GameVoiceInput (voice button/controls)
    │   ├── Click-to-Send mode
    │   ├── Push-to-Talk mode
    │   └── Realtime mode indicator
    └── Voice settings toggle
```

---

## Voice Modes Detailed

### 1. Click-to-Send Mode

**Use Case**: Deliberate voice messages, review before sending
**Latency Tolerance**: High (user reviews before send)

```
┌──────────────────────────────────────────────────────┐
│  [🎤 Record]  →  [▶️ Preview]  →  [📤 Send]  →  [🗑️ Cancel]  │
└──────────────────────────────────────────────────────┘

Flow:
1. User clicks Record → starts capturing
2. User clicks Stop → shows preview with waveform
3. User clicks Send → transcribes + sends to agent
4. OR clicks Cancel → discards recording
```

**Implementation**:
- Use `useAudioRecording` hook
- Display recording waveform during capture
- Show playback controls in preview
- On send: submit audio blob to traditional voice endpoint

### 2. Push-to-Talk Mode

**Use Case**: Quick voice input, similar to walkie-talkie
**Latency Tolerance**: Medium (immediate send on release)

```
┌──────────────────────────────────────────────────────┐
│  [ Hold 🎤 to speak ]  ←→  [ Release to send ]       │
│                                                      │
│  Keyboard: Hold SPACE                                │
│  Touch: Hold microphone button                       │
└──────────────────────────────────────────────────────┘

Flow:
1. User holds button/spacebar → starts recording
2. Visual feedback: pulsing indicator, audio level
3. User releases → immediately sends to agent
4. Agent responds with TTS playback
```

**Implementation**:
- Use `VoiceService` with WebSocket connection
- Stream audio chunks while holding
- On release: trigger VAD end-of-utterance
- Play TTS response automatically

### 3. Realtime Conversation Mode

**Use Case**: Natural back-and-forth conversation
**Latency Tolerance**: Low (sub-second responses)

```
┌──────────────────────────────────────────────────────┐
│  🔵 Listening...  ←→  🟣 Agent speaking...           │
│                                                      │
│  Automatic turn-taking with VAD                      │
│  Can interrupt agent mid-response                    │
└──────────────────────────────────────────────────────┘

Flow:
1. User speaks → VAD detects speech
2. Agent processes in realtime
3. Agent responds with streaming audio
4. User can interrupt at any time
5. Continuous loop until user exits
```

**Implementation**:
- Use realtime WebSocket (`/api/voice/realtime/{conversation_id}`)
- Provider-side VAD for turn detection
- Support interruption (cancel current response)
- Visual state: idle → listening → processing → speaking

---

## UI Components Design

### GameVoiceInput Component

```tsx
interface GameVoiceInputProps {
  mode: 'click-to-send' | 'push-to-talk' | 'realtime'
  onModeChange?: (mode: VoiceMode) => void
  disabled?: boolean
  conversationId: number
  ecosystemId: number
  agentId: number
  onTranscript?: (text: string) => void
  onAgentResponse?: (text: string) => void
  onAudioElementChange?: (element: HTMLAudioElement | null) => void
}
```

**Visual States**:
```
┌─────────────────────────────────────────────────────────────────┐
│ IDLE          │ Ready to record                                 │
│               │ [🎤] Mic button with glow effect               │
├───────────────┼─────────────────────────────────────────────────┤
│ RECORDING     │ Capturing audio                                 │
│               │ [🔴] Pulsing red with audio level ring         │
│               │ Waveform visualization                          │
├───────────────┼─────────────────────────────────────────────────┤
│ PROCESSING    │ Transcribing / waiting for agent               │
│               │ [⏳] Scanner animation                          │
├───────────────┼─────────────────────────────────────────────────┤
│ PLAYING       │ Agent TTS playing                               │
│               │ [🔊] Speaker icon with pulse                    │
│               │ Avatar lip-sync active                          │
├───────────────┼─────────────────────────────────────────────────┤
│ ERROR         │ Connection/processing error                     │
│               │ [⚠️] Error icon with retry option              │
└───────────────┴─────────────────────────────────────────────────┘
```

### GameVoiceIndicator Component

Persistent indicator showing voice state (can be in header or floating):

```tsx
interface GameVoiceIndicatorProps {
  state: 'idle' | 'listening' | 'processing' | 'speaking' | 'error'
  audioLevel: number  // 0-1
  latency?: number    // ms, shown in realtime mode
  compact?: boolean
}
```

**Visual Design**:
```
┌──────────────────────────────────┐
│  ◉ Listening     [====    ] 45% │  ← Audio level bar
│  ⏱ 234ms                        │  ← Latency (realtime only)
└──────────────────────────────────┘
```

### GameAudioVisualizer Component

Wrapper around existing visualizers with game theme:

```tsx
interface GameAudioVisualizerProps {
  type: 'bars' | 'waveform' | 'orb' | 'neural' | 'spectrum'
  audioElement?: HTMLAudioElement | null
  useMicrophone?: boolean
  size?: 'sm' | 'md' | 'lg'
  colorScheme?: 'neon' | 'cyberpunk' | 'custom'
}
```

---

## useGameVoice Hook Design

Central hook for managing voice state in game-chat:

```typescript
interface UseGameVoiceConfig {
  conversationId: number | null
  ecosystemId: number
  agentId: number
  agentName: string
  usePublicEndpoint?: boolean

  // Mode configuration
  preferredMode?: 'click-to-send' | 'push-to-talk' | 'realtime'
  autoDetectMode?: boolean  // Check agent capabilities

  // Callbacks
  onTranscript?: (text: string) => void
  onAgentMessage?: (message: Message) => void
  onAudioElementChange?: (element: HTMLAudioElement | null) => void
  onError?: (error: string) => void
}

interface UseGameVoiceReturn {
  // State
  isConnected: boolean
  isRecording: boolean
  isProcessing: boolean
  isPlaying: boolean
  audioLevel: number
  error: string | null
  latency: number | null

  // Available modes (based on agent config)
  availableModes: VoiceMode[]
  activeMode: VoiceMode | null

  // Voice settings
  voiceSettings: VoiceSettings | null

  // Actions
  connect: () => Promise<void>
  disconnect: () => void

  // Click-to-send actions
  startRecording: () => Promise<void>
  stopRecording: () => Promise<AudioBlob>
  sendRecording: (blob: AudioBlob) => Promise<void>
  cancelRecording: () => void

  // Push-to-talk actions
  beginPushToTalk: () => Promise<void>
  endPushToTalk: () => void

  // Realtime actions
  enterRealtimeMode: () => Promise<void>
  exitRealtimeMode: () => void
  interrupt: () => void

  // Mode switching
  setMode: (mode: VoiceMode) => void

  // Audio element (for avatar sync)
  audioElement: HTMLAudioElement | null
}
```

---

## Avatar Integration

### GameAvatarLayout Component

Wrapper for avatar + chat with game styling:

```tsx
interface GameAvatarLayoutProps {
  avatarType: 'wireframe' | 'visualizer' | 'live2d' | 'sprite'
  audioElement?: HTMLAudioElement | null
  agentId: number
  ecosystemId: number
  children: React.ReactNode  // Chat content

  // Layout
  avatarPosition?: 'left' | 'right' | 'top'
  avatarSize?: 'sm' | 'md' | 'lg'

  // Wireframe-specific
  faceArchetype?: FaceArchetype
  audioReactivity?: AudioReactivity
}
```

### Avatar Type Resolution

```
Agent.avatar_config.avatar_type
├── 'wireframe' → WireframeAvatarCanvas
├── 'visualizer' → GameAudioVisualizer (equalizer default)
├── 'live2d' → Live2DAvatarCanvas
├── 'sprite' → SpriteAvatarCanvas
└── undefined → GameAudioVisualizer (fallback)
```

---

## Configuration Flow

### Agent Voice Capability Check

```typescript
async function checkAgentVoiceCapabilities(
  agentId: number,
  ecosystemId: number
): Promise<VoiceCapabilities> {
  // 1. Fetch voice modes from API
  const modes = await api.get(`/api/voice-modes/agent/${agentId}`)

  return {
    hasTraditional: modes.available_modes.some(m => m.mode === 'traditional' && m.available),
    hasRealtime: modes.available_modes.some(m => m.mode === 'realtime' && m.available),
    realtimeProvider: modes.active_realtime_provider,
    defaultMode: modes.active_mode,
    voiceSettings: modes.effective_settings,
    avatarConfig: modes.avatar_config,
  }
}
```

### User Preference Storage

```typescript
interface VoicePreferences {
  inputMode: 'click-to-send' | 'push-to-talk' | 'realtime'
  visualMode: 'avatar' | 'visualizer' | 'minimal'
  autoConnect: boolean
  pushToTalkKey: string  // default: 'Space'
}

// Store in localStorage with ecosystem scope
const STORAGE_KEY = `voice_prefs_${ecosystemId}`
```

---

## Implementation Phases

### Phase 1: Core Voice Input (useGameVoice + GameVoiceInput)

1. Create `useGameVoice` hook wrapping `VoiceService`
2. Create `GameVoiceInput` with push-to-talk mode
3. Integrate into `GameChatInput` as optional voice button
4. Add voice state to `GameChatContainer`

**Deliverables**:
- `useGameVoice.ts`
- `GameVoiceInput.tsx`
- Updated `GameChatInput.tsx` with voice slot
- Updated `GameChatContainer.tsx` with voice state

### Phase 2: Visual Feedback (Indicators + Visualizers)

1. Create `GameVoiceIndicator` for voice state display
2. Create `GameAudioVisualizer` wrapper
3. Add audio level visualization to input
4. Style all components with game theme

**Deliverables**:
- `GameVoiceIndicator.tsx`
- `GameAudioVisualizer.tsx`
- Visual polish for all voice states

### Phase 3: Avatar Integration

1. Create `GameAvatarLayout` for split view
2. Wire audio element to `WireframeAvatarCanvas`
3. Support visualizer fallback mode
4. Add avatar mode toggle to header

**Deliverables**:
- `GameAvatarLayout.tsx`
- Avatar mode in `GameChatContainer`
- Agent avatar config integration

### Phase 4: Advanced Modes

1. Implement click-to-send with preview
2. Implement realtime mode (if agent supports)
3. Add mode switching UI
4. Voice settings panel

**Deliverables**:
- Click-to-send flow in `GameVoiceInput`
- Realtime mode support
- `GameVoiceSettings.tsx`
- Mode selector UI

### Phase 5: Polish & Multi-tenant

1. Per-agent voice capability detection
2. Ecosystem-level defaults
3. Error handling & recovery
4. Accessibility (keyboard shortcuts)
5. Mobile touch support

**Deliverables**:
- Capability detection integration
- Robust error handling
- Keyboard shortcuts (Space for PTT)
- Touch-friendly controls

---

## API Integration Points

### WebSocket Connections

```typescript
// Traditional voice
const wsUrl = `${wsProtocol}//${host}/api/voice/ws/${conversationId}?ecosystem=${ecosystemId}${isPublic ? '&public=true' : ''}`

// Realtime voice
const wsUrl = `${wsProtocol}//${host}/api/voice/realtime/${conversationId}?ecosystem=${ecosystemId}`
```

### REST Endpoints

```typescript
// Get agent voice modes
GET /api/voice-modes/agent/{agentId}

// Get available realtime providers
GET /api/voice-modes/realtime-providers

// Update agent voice settings (admin)
PUT /api/voice-modes/agent/{agentId}
```

---

## Success Criteria

1. **Functional**: All three voice modes work reliably
2. **Visual**: Consistent game theme across all voice UI
3. **Performance**: Sub-100ms UI response, smooth animations
4. **Avatar**: Lip-sync works with TTS playback
5. **Multi-tenant**: Respects agent/ecosystem voice config
6. **Accessible**: Keyboard shortcuts, screen reader friendly
7. **Mobile**: Touch-friendly push-to-talk

---

## Open Questions

1. **Realtime mode in sidebar**: Should sidebar support realtime mode or only push-to-talk?
2. **Avatar in sidebar**: Too cramped? Maybe visualizer-only?
3. **Voice message history**: Show audio waveforms in message list?
4. **Interruption UX**: How to indicate user can interrupt agent?
5. **Error recovery**: Auto-reconnect on WebSocket drop?
