# Voice Configuration - Comprehensive Fix Summary

**Date**: October 26, 2025

---

## ✅ ISSUE #1: Voice ID Lookup - FIXED

### Problem
```
ERROR modules.services.voice_service Voice TTS streaming error: No default voice_id configured for TTS
```

### Root Cause
The voice service was looking for `default_voice_id` at the wrong path:
- **Looking for**: `provider_configs.elevenlabs.default_voice_id`
- **Actually at**: `provider_configs.elevenlabs.connection_config.default_voice_id`

### Solution Applied
**File**: `modules/services/voice_service.py`

Added fallback logic to check both paths:
```python
# Try connection_config first (where it's actually stored in YAML)
voice_id = eleven_cfg.get("connection_config", {}).get("default_voice_id")
if not voice_id:
    # Fallback to top-level (for manual config)
    voice_id = eleven_cfg.get("default_voice_id")
```

### Cascading Configuration ✅ CORRECT

The voice service **correctly implements cascading**:

**Priority Order** (highest to lowest):
1. **Agent-specific voice settings** (`agent.settings.voice.voice_id`) - Lines 128-171
2. **Ecosystem voice_config** (`ecosystem.settings.voice_config.default_voice_id`) - Line 119
3. **Ecosystem elevenlabs provider config** (`ecosystem.settings.provider_configs.elevenlabs.connection_config.default_voice_id`) - Lines 121-126
4. **Error if none found** - Line 174

**This is exactly what you wanted**: Agent overrides ecosystem, ecosystem provides fallback.

### Database Verification ✅ CONFIRMED

```sql
SELECT settings->'provider_configs'->'elevenlabs'->'connection_config'->'default_voice_id' 
FROM ecosystems WHERE id = 1;
-- Returns: "Rachel"
```

The voice provider **is seeded correctly** from `imports/system/voice_providers.yaml`.

---

## ⚠️ ISSUE #2: Missing Frontend Validation

### Problem
Users can save a voice model **without** selecting a voice_id, leading to runtime failures.

### Current Behavior
In `ModelsTab.tsx`:
- Voice model selection (provider + model) - Lines 105-145
- Voice ID selection (`DynamicVoiceSelector`) - Lines 148-166
- **No validation** that voice_id is required when voice model is set

### Expected Behavior (Based on User Request)

**Scenario 1: Agent has voice model but no voice_id**
- **Fallback**: Use ecosystem's default voice_id (from provider config)
- **Better**: Show warning in UI but allow save
- **Best**: Default-select ecosystem's voice_id in the dropdown

**Scenario 2: Ecosystem has no default voice_id configured**
- **Fallback**: Use system-level default ("Rachel" from `voice_providers.yaml`)
- **Better**: Show error and require selection
- **Best**: Prevent saving until voice_id is selected

### Recommended Frontend Fix

#### Option A: Soft Validation (Warning)
Show a warning chip when voice model is set but voice_id is empty:

```tsx
{formData.settings?.voice?.model && !formData.settings?.voice?.voice_id && (
  <Alert severity="warning" sx={{ mt: 2 }}>
    No voice selected. Will use ecosystem default ("{ecosystemDefaultVoice || 'Rachel'}").
  </Alert>
)}
```

#### Option B: Hard Validation (Block Save)
Add to form validation logic:

```tsx
const hasVoiceModel = !!formData.settings?.voice?.model;
const hasVoiceId = !!formData.settings?.voice?.voice_id;

if (hasVoiceModel && !hasVoiceId) {
  errors.push("Voice ID is required when a voice model is selected");
}
```

#### Option C: Auto-Default (Smart)
When voice model is selected, auto-populate voice_id from ecosystem default:

```tsx
const handleVoiceModelChange = async (value: string) => {
  const parts = value.split(':');
  const provider = parts[0];
  const model = parts.slice(1).join(':');
  
  // Fetch ecosystem default voice_id if none selected
  let voiceId = formData.settings?.voice?.voice_id;
  if (!voiceId) {
    const ecosystemDefaults = await fetchEcosystemDefaults();
    voiceId = ecosystemDefaults.voice_id || 'Rachel'; // System fallback
  }
  
  onChange({
    settings: {
      ...formData.settings,
      voice: {
        provider,
        model,
        voice_id: voiceId, // Auto-populate!
      }
    }
  });
};
```

**My Recommendation**: **Option C (Auto-Default)** because:
- ✅ Prevents user confusion
- ✅ Leverages cascading config correctly
- ✅ No runtime errors
- ✅ Can still be manually changed

---

## 🎯 ISSUE #3: Model Configuration Page Consistency

### Problem
The Settings → Model Configuration page should also enforce the same validation/defaults.

### File to Check
`frontend/src/components/settings/ModelConfigurationTab.tsx`

### Required Changes
1. When voice provider is selected, check if ecosystem has a default voice_id
2. If not, show warning or require selection
3. Provide "Restore Defaults" button that loads from system config

---

## Implementation Plan

### Phase 1: Backend Fix ✅ COMPLETE
- [x] Fix voice service lookup path
- [x] Verify cascading logic
- [x] Verify database seeding
- [x] Restart API

### Phase 2: Frontend Validation (PENDING)
- [ ] Add voice_id auto-default logic to `ModelsTab.tsx`
- [ ] Add validation warning/error
- [ ] Fetch ecosystem default voice_id from API
- [ ] Update `ModelConfigurationTab.tsx` similarly

### Phase 3: API Enhancement (OPTIONAL)
- [ ] Add endpoint: `GET /api/ecosystems/{id}/defaults/voice`
  - Returns: `{ voice_id, voice_model, voice_provider }`
  - Includes cascade (agent → ecosystem → system)
- [ ] Update agent save endpoint to auto-populate voice_id if missing

### Phase 4: Testing
- [ ] Test agent with voice model + voice_id (should work)
- [ ] Test agent with voice model only (should use ecosystem default)
- [ ] Test agent with no voice config (should use ecosystem default)
- [ ] Test voice chat end-to-end

---

## Files Modified

### Backend
- `modules/services/voice_service.py` (lines 121-126) - Fixed voice_id lookup

### Frontend (PENDING)
- `frontend/src/components/agents/tabs/ModelsTab.tsx` - Need to add auto-default
- `frontend/src/components/settings/ModelConfigurationTab.tsx` - Need to add validation

### API (PENDING)
- `modules/api/settings.py` - Could add `GET /ecosystems/{id}/defaults/voice` endpoint

---

## Questions Answered

### Q1: "If the ecosystem has a default voice, or the agent, will those values be selected in accordance with closeness to the agent?"
**A**: ✅ YES. The code already implements cascading:
1. Agent voice settings (closest) - Line 128-171
2. Ecosystem voice_config - Line 119
3. Ecosystem provider config - Lines 121-126
4. Error if none found

### Q2: "Is that seeded into ecosystem 1 along with the voice model info?"
**A**: ✅ YES. Verified in database:
```
ecosystem 1 → settings.provider_configs.elevenlabs.connection_config.default_voice_id = "Rachel"
```

### Q3: "Should the capabilities based model selection component... prevent a voice model from saving without a selected voice id?"
**A**: ⚠️ **PARTIALLY**. Current behavior:
- **Backend**: Has fallback (uses ecosystem/system default) ✅
- **Frontend**: No validation (can save without voice_id) ❌
- **Recommendation**: Add frontend auto-default (Option C above)

### Q4: "Fallback here is better than failure because the cascading setting paradigm exists but we should also avoid this from happening."
**A**: ✅ **AGREED**. The backend already has fallback. Frontend should:
1. Auto-populate voice_id from ecosystem default when voice model is selected
2. Show the defaulted value in the UI (so user knows what's being used)
3. Allow manual override
4. Never let the field be truly empty if a voice model is selected

### Q5: "If there's a model selected higher up it should be the default selected when none exists at the settings level, but if there's a value saved then that's the one used."
**A**: ✅ **EXACTLY**. This describes cascading config perfectly:
- **No value at agent level**: Use ecosystem's value (default)
- **Value exists at agent level**: Use that value (override)

The backend does this. Frontend should **visualize** this by:
1. Showing ecosystem default in placeholder/helper text
2. Pre-populating the field if empty
3. Showing "(default)" badge if using inherited value

---

## Next Steps

1. **Test voice chat now** - The backend fix should allow voice audio to work
2. **Decide on frontend approach** - Option A, B, or C?
3. **Implement frontend changes** - I can do this now if you want Option C
4. **Test end-to-end** - Voice model + voice_id cascading

Would you like me to implement the frontend auto-default (Option C) now?

