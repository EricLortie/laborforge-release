# Live2D Avatar Chat Architecture

**Phase 2 Design Requirements**  
**Priority**: Get avatar functional in chat, not configuration UI  
**Date**: 2025-01-03

---

## 🎯 Core Requirement

**This is a multi-modal chat page overhaul that must not break existing modes.**

The /chat page needs to support **three distinct modes**:
1. **Text Mode** (existing) - Text input/output only
2. **Voice Mode** (existing) - Voice input + text output in single column
3. **Avatar Mode** (NEW) - Voice input + avatar video column + text output column

---

## 🏗️ Architecture Design

### Current State

```
/chat Page (Single Column)
┌─────────────────────────────────┐
│  ChatWindow                      │
│  ├─ MessageList (scroll)         │
│  ├─ StreamlinedChatInput         │
│  └─ VoiceModal (overlay)         │
│     └─ VoiceInline component     │
└─────────────────────────────────┘
```

### Target State (Multi-Modal)

```
/chat Page (Mode Switcher)
┌───────────────────────────────────────────────────────────┐
│  Mode Selector: [Text] [Voice] [Avatar] ← Top right       │
├───────────────────────────────────────────────────────────┤
│                                                            │
│  Mode 1: Text (existing - no changes)                     │
│  ┌────────────────────────────────┐                       │
│  │  MessageList                   │                       │
│  │  StreamlinedChatInput          │                       │
│  └────────────────────────────────┘                       │
│                                                            │
│  Mode 2: Voice (existing - minimal changes)               │
│  ┌────────────────────────────────┐                       │
│  │  MessageList                   │                       │
│  │  VoiceInline (not modal)       │                       │
│  └────────────────────────────────┘                       │
│                                                            │
│  Mode 3: Avatar (NEW - 2 column layout)                   │
│  ┌────────────────┬───────────────────────────┐          │
│  │  Avatar Column │  Text Column               │          │
│  │                │                            │          │
│  │  ┌──────────┐  │  ┌──────────────────────┐ │          │
│  │  │          │  │  │  MessageList         │ │          │
│  │  │  Live2D  │  │  │  (conversation text) │ │          │
│  │  │  Avatar  │  │  │                      │ │          │
│  │  │          │  │  └──────────────────────┘ │          │
│  │  │ (video)  │  │                            │          │
│  │  │          │  │  VoiceInline controls      │          │
│  │  └──────────┘  │  (bottom)                  │          │
│  │                │                            │          │
│  └────────────────┴───────────────────────────┘          │
│                                                            │
└───────────────────────────────────────────────────────────┘
```

---

## 📋 Implementation Requirements

### Priority 1: Core Functionality (Phase 2A)

**MUST HAVE:**
1. **Live2DAvatarCanvas component** - Actually render Live2D model
2. **2-column layout for avatar mode** - Split screen layout
3. **Mode switcher** - Toggle between text/voice/avatar
4. **Basic lip-sync** - Avatar mouth moves with TTS audio
5. **Don't break existing modes** - Text and voice still work

**File Structure:**
```
frontend/src/components/avatar/
├── Live2DAvatarCanvas.tsx       # PixiJS renderer (PRIORITY)
├── AvatarChatLayout.tsx         # 2-column layout
└── ChatModeSelector.tsx         # Mode switcher

frontend/src/pages/
└── ChatPage.tsx                 # Updated for multi-modal
```

### Priority 2: Configuration (Phase 2B)

**NICE TO HAVE (later):**
- Avatar configuration tab in agent edit form
- Avatar library browser
- Upload custom models
- Expression configuration UI

**These are SECONDARY to getting the avatar visible and functional in chat.**

---

## 🎨 Component Specifications

### 1. Live2DAvatarCanvas (CRITICAL)

**Purpose**: Render Live2D model with PixiJS in the chat interface.

**Location**: `frontend/src/components/avatar/Live2DAvatarCanvas.tsx`

**Props**:
```typescript
interface Live2DAvatarCanvasProps {
  agentId: number;
  ecosystemId: number;
  audioElement?: HTMLAudioElement;    // TTS audio for lip-sync
  width?: number;                      // Default: 400px
  height?: number;                     // Default: 600px
  expression?: string;                 // Current expression
  onModelLoaded?: () => void;
  onError?: (error: Error) => void;
}
```

**Key Features**:
- Load avatar config from API (`/api/avatars/agents/{id}/avatar`)
- Load Live2D model using PixiJS + pixi-live2d-display
- Analyze audio stream for lip-sync (Web Audio API)
- Map audio frequencies to visemes (A, E, I, O, U)
- Update mouth parameters in real-time
- Handle expressions (neutral, happy, sad, thinking)
- Idle animations (blink every 3s, breathing)

**Dependencies** (install these first):
```bash
docker exec laborforge-dev-frontend-1 npm install pixi.js@7.x
docker exec laborforge-dev-frontend-1 npm install pixi-live2d-display@0.5.0
docker exec laborforge-dev-frontend-1 npm install @types/pixi.js --save-dev
```

### 2. AvatarChatLayout (NEW)

**Purpose**: 2-column layout for avatar + text chat.

**Location**: `frontend/src/components/avatar/AvatarChatLayout.tsx`

**Layout**:
```typescript
interface AvatarChatLayoutProps {
  agentId: number;
  ecosystemId: number;
  conversationId?: number;
  audioElement?: HTMLAudioElement;
}

// Layout:
// ┌────────────────┬───────────────────────────┐
// │  Avatar Col    │  Text Col                 │
// │  (30-40%)      │  (60-70%)                 │
// │                │                           │
// │  Live2D Canvas │  MessageList (scrollable) │
// │  (fixed top)   │                           │
// │                │  VoiceInline (bottom)     │
// └────────────────┴───────────────────────────┘
```

**Responsive**:
- Desktop (>900px): Side-by-side 40/60 split
- Mobile (<900px): Stack vertically, avatar on top (smaller)

### 3. ChatModeSelector (NEW)

**Purpose**: Toggle between chat modes.

**Location**: `frontend/src/components/chat/ChatModeSelector.tsx`

**UI**:
```typescript
type ChatMode = 'text' | 'voice' | 'avatar';

interface ChatModeSelectorProps {
  currentMode: ChatMode;
  onModeChange: (mode: ChatMode) => void;
  avatarEnabled: boolean;  // Disable avatar mode if no avatar
}

// Render as:
// [💬 Text] [🎤 Voice] [🎭 Avatar]
// ToggleButtonGroup from MUI
```

**Placement**: Top-right of chat page, near agent name

### 4. ChatPage Updates

**Purpose**: Support multi-modal chat.

**Location**: `frontend/src/pages/ChatPage.tsx`

**Changes**:
```typescript
const [chatMode, setChatMode] = useState<ChatMode>('text');
const [avatarConfig, setAvatarConfig] = useState<Avatar | null>(null);

// Load avatar if agent has one
useEffect(() => {
  if (agent?.avatar_enabled) {
    avatarApi.getAgentAvatar(agent.id, ecosystemId).then(setAvatarConfig);
  }
}, [agent?.id, agent?.avatar_enabled]);

// Render based on mode
{chatMode === 'text' && <ChatWindow />}
{chatMode === 'voice' && <ChatWindow withVoice />}
{chatMode === 'avatar' && (
  <AvatarChatLayout 
    agentId={agent.id}
    ecosystemId={ecosystemId}
    audioElement={audioRef.current}
  />
)}
```

---

## 🔧 Technical Implementation

### Live2D Rendering Pipeline

```
1. Load Avatar Config
   └─ GET /api/avatars/agents/{id}/avatar
   
2. Load Live2D Model
   └─ Fetch model.json from model_url
   └─ Load textures
   └─ Initialize with PixiJS
   
3. Setup Audio Analysis
   └─ Create AudioContext
   └─ Connect TTS audio to AnalyserNode
   └─ Get frequency data (FFT)
   
4. Lip-Sync Loop (requestAnimationFrame)
   └─ Analyze audio frequencies
   └─ Map to visemes (A, E, I, O, U)
   └─ Update Live2D mouth parameters
   └─ Apply smoothing
   
5. Expression Updates
   └─ Listen for sentiment changes
   └─ Transition to new expression
   └─ Blend over 300ms
   
6. Idle Animations
   └─ Blink every 3000ms
   └─ Breathing sine wave
```

### Audio → Viseme Mapping

```typescript
function analyzeAudioForViseme(
  frequencyData: Uint8Array
): string {
  // Analyze frequency bands
  const lowFreq = frequencyData.slice(0, 10);   // 0-500 Hz
  const midFreq = frequencyData.slice(10, 50);  // 500-2500 Hz
  const highFreq = frequencyData.slice(50, 100); // 2500+ Hz
  
  const lowPower = average(lowFreq);
  const midPower = average(midFreq);
  const highPower = average(highFreq);
  
  // Map to visemes based on frequency distribution
  if (lowPower > 100) return 'O';      // Open mouth (low freq)
  if (highPower > 80) return 'E';      // Ee sound (high freq)
  if (midPower > 90) return 'A';       // Ah sound (mid freq)
  if (highPower > 60 && lowPower < 50) return 'I';  // Ee sound
  return 'U';  // Default closed
}
```

### Live2D Parameter Updates

```typescript
// Update mouth parameters based on viseme
function updateMouthParameters(
  model: Live2DModel,
  viseme: string,
  smoothing: number = 0.3
) {
  const targetValues = {
    'A': { mouth_open: 0.8, mouth_wide: 0.3 },
    'E': { mouth_open: 0.4, mouth_wide: 0.6 },
    'I': { mouth_open: 0.2, mouth_wide: 0.8 },
    'O': { mouth_open: 0.9, mouth_wide: 0.2 },
    'U': { mouth_open: 0.3, mouth_wide: 0.1 },
  };
  
  const target = targetValues[viseme];
  
  // Smoothly interpolate to target
  model.internalModel.setParameterValueById(
    'ParamMouthOpenY',
    lerp(currentMouthOpen, target.mouth_open, smoothing)
  );
  
  model.internalModel.setParameterValueById(
    'ParamMouthForm',
    lerp(currentMouthWide, target.mouth_wide, smoothing)
  );
}
```

---

## 🚦 Implementation Phases

### Phase 2A: Core Avatar Display (Week 1-2)

**Goal**: Get avatar visible and lip-syncing in chat.

**Tasks**:
1. Install PixiJS dependencies
2. Create `Live2DAvatarCanvas` component
3. Implement basic Live2D loading
4. Add audio analysis for lip-sync
5. Create `AvatarChatLayout` with 2-column split
6. Add `ChatModeSelector` component
7. Update `ChatPage` for multi-modal support
8. Test with placeholder Live2D model

**Success Criteria**:
- Avatar loads and displays
- Mouth moves with TTS audio
- Text chat still works alongside
- Mode switcher toggles layouts
- No breaking changes to existing modes

### Phase 2B: Polish & Expressions (Week 3-4)

**Goal**: Add expressions and improve UX.

**Tasks**:
1. Implement expression system
2. Add sentiment analysis → expression mapping
3. Implement idle animations (blink, breathing)
4. Mobile optimization
5. Performance tuning
6. Error handling for missing avatars
7. Fallback to voice-only if avatar fails

**Success Criteria**:
- Expressions change based on conversation
- Smooth animations at 30+ FPS
- Works on mobile devices
- Graceful degradation

### Phase 3: Configuration UI (Week 5-6)

**Goal**: Let users configure avatars (secondary priority).

**Tasks**:
1. Add Avatar tab to agent edit form
2. Create avatar library browser
3. Upload custom models interface
4. Expression mapping configuration
5. Test audio preview

---

## 🎯 Key Design Decisions

### Decision 1: Mode-Based Layout (Not Modal)

**Chosen**: Dedicated layout for each mode on the same page
**Not**: Modal overlay for avatar

**Rationale**:
- Avatar mode is a primary interaction, not secondary
- 2-column layout provides better space for text + visual
- Easier to implement without breaking existing layouts
- More like professional video chat apps (Zoom, Teams)

### Decision 2: Avatar Column Size

**Chosen**: 30-40% of screen width (left side)
**Not**: Full-width overlay or tiny corner widget

**Rationale**:
- Avatar needs to be prominent (user is talking to agent)
- Text transcript still important (60-70% width)
- Matches video chat UX patterns
- Responsive: stacks vertically on mobile

### Decision 3: Voice Controls Placement

**Chosen**: Bottom of text column (with chat input area)
**Not**: Separate location or floating

**Rationale**:
- Consistent with existing voice mode
- Natural position near text input
- Doesn't clutter avatar display area

### Decision 4: Implementation Priority

**Phase 2A First**: Get avatar rendering and functional
**Phase 3 Later**: Configuration UI

**Rationale**:
- Core value is seeing the avatar work
- Configuration can use API directly initially
- Better to have working demo than polished config with no visual

---

## 🧪 Testing Strategy

### Manual Testing Checklist

**Avatar Display:**
- [ ] Avatar loads and displays when switching to avatar mode
- [ ] Avatar centered in left column
- [ ] Placeholder shown if no avatar configured
- [ ] Error message if loading fails

**Lip-Sync:**
- [ ] Mouth opens/closes with TTS audio
- [ ] Viseme mapping accurate (A, E, I, O, U)
- [ ] Smooth transitions (not jittery)
- [ ] Latency < 100ms

**Mode Switching:**
- [ ] Text mode: Single column, no avatar
- [ ] Voice mode: Single column, voice controls
- [ ] Avatar mode: 2 columns, avatar + text
- [ ] No errors when switching between modes
- [ ] State preserved when switching

**Responsive:**
- [ ] Desktop: Side-by-side layout
- [ ] Tablet: Adjusted column widths
- [ ] Mobile: Stacked vertically
- [ ] Avatar scales appropriately

**Performance:**
- [ ] Animation at 30+ FPS
- [ ] No memory leaks
- [ ] Reasonable CPU usage (<20%)
- [ ] Works for 10+ minute conversations

---

## 📝 File Checklist

**Phase 2A (Core):**
- [ ] `frontend/src/components/avatar/Live2DAvatarCanvas.tsx` (300+ lines)
- [ ] `frontend/src/components/avatar/AvatarChatLayout.tsx` (150 lines)
- [ ] `frontend/src/components/chat/ChatModeSelector.tsx` (80 lines)
- [ ] `frontend/src/pages/ChatPage.tsx` (updates)
- [ ] Package.json (pixi.js dependencies)

**Phase 2B (Polish):**
- [ ] Expression system
- [ ] Idle animations
- [ ] Mobile optimization
- [ ] Error boundaries

**Phase 3 (Config):**
- [ ] `frontend/src/components/agents/tabs/AvatarConfigurationTab.tsx`
- [ ] Avatar library components
- [ ] Upload interface

---

## 🚨 Critical Don'ts

1. ❌ **DON'T** start with configuration UI
2. ❌ **DON'T** use modal overlay for avatar (use layout)
3. ❌ **DON'T** break existing text/voice modes
4. ❌ **DON'T** make avatar full-screen (use column)
5. ❌ **DON'T** over-engineer before basic display works

## ✅ Critical DOs

1. ✅ **DO** get Live2D rendering working first
2. ✅ **DO** use 2-column layout for avatar mode
3. ✅ **DO** preserve existing text/voice modes
4. ✅ **DO** test lip-sync with real TTS audio
5. ✅ **DO** handle errors gracefully (fallback to voice)

---

## 🎯 Success Definition

**Phase 2A is successful when:**
1. User opens chat page
2. Switches to "Avatar" mode
3. Sees Live2D avatar on left
4. Sees conversation text on right
5. Speaks via voice input
6. Avatar's mouth moves with agent's TTS response
7. Can switch back to text/voice modes without issues

**That's it. Configuration UI is Phase 3.**

---

**Priority**: Get avatar visible and lip-syncing in chat  
**Timeline**: 2 weeks for Phase 2A  
**Next Step**: Install PixiJS and create `Live2DAvatarCanvas.tsx`

