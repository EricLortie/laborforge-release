# Model Configuration UI Refactor Plan

## Current Issues

### 1. Double-Save Confusion
- **StaticModelSelector**: Has ✓/✗ buttons to "confirm" changes to a single field
- **Page-level Save button**: Required to actually persist to database
- **Problem**: Users don't know which save does what - feels redundant

### 2. Provider-Specific Fields Not Dynamic
- Audio (ElevenLabs): Needs voice selector
- Video (HeyGen): Needs avatar + voice selectors
- Currently hardcoded in `ModelConfigurationTab.tsx` with `extraFields` prop
- Not scalable for new providers or capabilities

### 3. Inconsistent Experience Between Contexts
- **Ecosystem Settings**: Uses `ModelConfigurationTab.tsx` with full UI
- **Agent Edit**: Uses `ModelsTab.tsx` with different layout
- Different code paths = different behavior

### 4. No "Push to Agents" Feature
- Can't propagate ecosystem default model to all agents
- Users must edit each agent individually

---

## Solution Architecture

### Phase 1: Unified `ModelCapabilityCard` Component

Create a single, reusable component that:
- Displays current model configuration
- Supports inline editing (no separate "confirm" button - just change it)
- Dynamically loads provider-specific fields from backend
- Works in both ecosystem and agent contexts

**File**: `frontend/src/components/models/ModelCapabilityCard.tsx`

```typescript
interface ModelCapabilityCardProps {
  capability: string;
  value: string;  // "provider:model" format
  onChange: (value: string, extraConfig?: Record<string, any>) => void;
  extraConfig?: Record<string, any>;  // voice_id, avatar_id, etc.
  context: 'ecosystem' | 'agent';
  disabled?: boolean;
  showPushToAgents?: boolean;  // Only for ecosystem context
  onPushToAgents?: () => void;
}
```

### Phase 2: Backend Capability Metadata Endpoint

Create endpoint that returns per-capability metadata including extra fields:

**Endpoint**: `GET /api/settings/capabilities/{capability}/metadata`

```json
{
  "capability": "audio_generation",
  "extra_fields": [
    {
      "key": "voice_id",
      "label": "Voice",
      "type": "select",
      "options_endpoint": "/api/settings/providers/{provider}/voices",
      "required": false
    }
  ],
  "provider_specific": {
    "elevenlabs": {
      "extra_fields": [
        { "key": "voice_id", "label": "Voice", "type": "select", ... },
        { "key": "stability", "label": "Stability", "type": "slider", "min": 0, "max": 1 }
      ]
    },
    "heygen": {
      "extra_fields": [
        { "key": "avatar_id", "label": "Avatar", "type": "select", ... },
        { "key": "voice_id", "label": "Voice", "type": "select", ... }
      ]
    }
  }
}
```

### Phase 3: Remove Double-Save UX

**Current flow**:
1. Click edit pencil → opens selector
2. Select model → click checkmark to "confirm"
3. Click page Save button to persist

**New flow**:
1. Click card or pencil → opens selector overlay/dialog
2. Select model + extra fields → changes are staged
3. Click page Save button to persist all changes

**Changes**:
- Remove ✓/✗ buttons from `StaticModelSelector`
- Add "staged changes" indicator on cards
- Keep single Save button for persistence

### Phase 4: Push Model to Agents Feature

**Backend Endpoint**: `POST /api/settings/push-model-to-agents`

```json
{
  "capability": "text_generation",
  "model": "openrouter:anthropic/claude-haiku-4.5"
}
```

Updates all agents in ecosystem where:
- Agent doesn't have explicit override
- OR user confirms "overwrite all"

**UI**: Add button below Text Generation card:
```
[📤 Push to All Agents]
```

With confirmation dialog explaining impact.

---

## Implementation Plan

### Files to Create

| File | Purpose |
|------|---------|
| `frontend/src/components/models/ModelCapabilityCard.tsx` | Unified card component |
| `frontend/src/components/models/ProviderExtraFields.tsx` | Dynamic extra fields renderer |
| `frontend/src/components/models/PushModelDialog.tsx` | Confirmation dialog for push |
| `frontend/src/hooks/useCapabilityMetadata.ts` | Hook for fetching capability metadata |

### Files to Modify

| File | Changes |
|------|---------|
| `frontend/src/components/settings/ModelConfigurationTab.tsx` | Use new `ModelCapabilityCard` |
| `frontend/src/components/agents/tabs/ModelsTab.tsx` | Use new `ModelCapabilityCard` |
| `frontend/src/components/StaticModelSelector.tsx` | Remove ✓/✗ buttons, simplify to pure selector |
| `modules/api/settings.py` | Add push-model-to-agents endpoint |
| `modules/api/settings.py` | Add capability metadata endpoint |

### Migration Path

1. **Phase 1**: Create new components alongside existing ones
2. **Phase 2**: Update ecosystem settings to use new components
3. **Phase 3**: Update agent edit to use new components  
4. **Phase 4**: Remove old components once verified

---

## Capability Field Registry

Define which capabilities need extra fields:

| Capability | Extra Fields | Provider-Specific |
|------------|--------------|-------------------|
| `text_generation` | None | - |
| `embedding` | None | - |
| `image_generation` | None | - |
| `image_analysis` | None | - |
| `audio_generation` | `voice_id` | ElevenLabs: stability, similarity_boost |
| `audio_transcription` | None | - |
| `video_generation` | None | Runway: duration, aspect_ratio |
| `avatar_video_generation` | `avatar_id`, `voice_id` | HeyGen: emotion, background |
| `video_analysis` | None | - |
| `reasoning` | None | - |
| `code_generation` | None | - |
| `multimodal` | None | - |

---

## UI Mockup

### Model Card (View Mode)
```
┌─────────────────────────────────────────┐
│ Text Generation                    Core │
│ Generate text content, responses...     │
│                                         │
│ ┌─────────────────────────────────────┐ │
│ │ [openrouter] anthropic/claude-4.5  ✏️│ │
│ └─────────────────────────────────────┘ │
│                                         │
│ [📤 Push to All Agents] (ecosystem only)│
└─────────────────────────────────────────┘
```

### Model Card (Edit Mode - Dialog)
```
┌─────────────────────────────────────────┐
│ Select Text Generation Model        [X] │
├─────────────────────────────────────────┤
│                                         │
│ Provider: [openrouter        ▼]         │
│                                         │
│ Model:    [anthropic/claude-haiku-4.5▼] │
│                                         │
│ (No extra fields for this capability)   │
│                                         │
│              [Cancel]  [Apply]          │
└─────────────────────────────────────────┘
```

### Audio Card (Edit Mode - With Extra Fields)
```
┌─────────────────────────────────────────┐
│ Select Audio Generation Model       [X] │
├─────────────────────────────────────────┤
│                                         │
│ Provider: [elevenlabs        ▼]         │
│                                         │
│ Model:    [eleven_flash_v2_5 ▼]         │
│                                         │
│ ─── Voice Settings ───                  │
│ Voice:    [Rachel            ▼]         │
│ Stability: ████████░░ 0.8               │
│                                         │
│              [Cancel]  [Apply]          │
└─────────────────────────────────────────┘
```

---

## To-dos

- [ ] Create capability metadata system (backend)
- [ ] Create `ModelCapabilityCard` component
- [ ] Create `ProviderExtraFields` dynamic renderer
- [ ] Create `PushModelDialog` component
- [ ] Add push-model-to-agents endpoint
- [ ] Refactor `ModelConfigurationTab` to use new components
- [ ] Refactor `ModelsTab` (agent edit) to use new components
- [ ] Remove redundant save buttons
- [ ] Test ecosystem settings flow
- [ ] Test agent edit flow
- [ ] Add visual "unsaved changes" indicator


