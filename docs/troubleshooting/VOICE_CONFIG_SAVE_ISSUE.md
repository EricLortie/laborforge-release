# Voice Configuration Save Issue - IDENTIFIED

**Date**: October 26, 2025

---

## 🔴 **CRITICAL BUG: Frontend calls non-existent endpoint**

### User Report
> "I couldn't save the voice provider, model, and default voice when I tried."

**Screenshot evidence**:
- Selected: `elevenlabs` / `eleven_v3` / `Eric` (voice name, not ID!)
- Logs show: `POST /api/settings HTTP/1.1" 405` (Method Not Allowed)

### Root Cause

**File**: `frontend/src/components/settings/ModelConfigurationTab.tsx` (Line 194)

```typescript
// ❌ WRONG - This endpoint doesn't exist
await api.post('/api/settings', {
  provider_configs: {
    ...providerConfigs,
    [provider]: {
      ...providerConfig,
      default_voice_id: audioVoice
    }
  }
});
```

**What's happening**:
1. User selects audio model (`elevenlabs:eleven_v3`)
2. User selects voice (`Eric`)
3. User clicks Save
4. Frontend sends `POST /api/settings` with `provider_configs`
5. Backend returns `405 Method Not Allowed` (POST not allowed on `/api/settings`)

### Available Backend Endpoints

**Option 1**: Voice-specific endpoint (already exists)
```
POST /api/analytics/ecosystem/{ecosystem_id}/voice-config
Body: { defaultVoiceId, defaultTtsModel, apiKey, voiceSettings, etc. }
```

**Option 2**: Update ecosystem settings directly (doesn't exist yet)
```
PATCH /api/ecosystems/{ecosystem_id}/settings
Body: { provider_configs: { elevenlabs: { default_voice_id: "Eric" }}}
```

---

## ❓ **Design Question: What should the fix be?**

### Approach A: Use existing voice-config endpoint

**Pro**:
- Already exists
- Designed for this exact purpose

**Con**:
- Hardcoded to `elevenlabs`
- Doesn't scale to other voice providers (Deepgram, OpenAI TTS, etc.)

**Implementation**:
```typescript
// frontend/src/components/settings/ModelConfigurationTab.tsx
const audioModel = capabilityModels.audio_generation || '';
const provider = audioModel.includes(':') ? audioModel.split(':')[0] : '';

if (provider === 'elevenlabs' && audioVoice) {
  await api.post(`/api/analytics/ecosystem/${ecosystemId}/voice-config`, {
    defaultVoiceId: audioVoice,
    defaultTtsModel: capabilityModels.audio_generation?.split(':')[1] || 'eleven_multilingual_v2'
  });
}
```

### Approach B: Create generic ecosystem settings PATCH endpoint

**Pro**:
- Scalable to any provider config
- Follows RESTful principles
- Works for voice, video, any future provider settings

**Con**:
- Requires new backend endpoint
- More complex (but cleaner)

**Implementation (Backend)**:
```python
# modules/api/admin.py or modules/api/settings.py
@router.patch("/ecosystems/{ecosystem_id}/settings")
async def update_ecosystem_settings(
    ecosystem_id: int,
    settings_update: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    
    # Deep merge settings
    if not ecosystem.settings:
        ecosystem.settings = {}
    
    # Update only the keys provided
    for key, value in settings_update.items():
        if key == "provider_configs" and isinstance(value, dict):
            if "provider_configs" not in ecosystem.settings:
                ecosystem.settings["provider_configs"] = {}
            # Deep merge provider_configs
            for provider, config in value.items():
                if provider not in ecosystem.settings["provider_configs"]:
                    ecosystem.settings["provider_configs"][provider] = {}
                ecosystem.settings["provider_configs"][provider].update(config)
        else:
            ecosystem.settings[key] = value
    
    flag_modified(ecosystem, "settings")
    db.commit()
    return {"message": "Ecosystem settings updated successfully"}
```

**Implementation (Frontend)**:
```typescript
// frontend/src/components/settings/ModelConfigurationTab.tsx
const audioModel = capabilityModels.audio_generation || '';
const provider = audioModel.includes(':') ? audioModel.split(':')[0] : '';

if (provider && audioVoice) {
  await api.patch(`/api/ecosystems/${ecosystemId}/settings`, {
    provider_configs: {
      [provider]: {
        connection_config: {
          default_voice_id: audioVoice
        }
      }
    }
  });
}
```

---

## 🤔 **Voice ID: String or Int?**

### User Correction
> "That voice id is the name of the voice, and voice id should be an int?"

**CHECKED THE ACTUAL API**: Voice IDs are **strings** (voice names).

**Evidence**:
- `imports/system/voice_providers.yaml` line 12: `default_voice_id: "Rachel"` (string)
- `imports/system/voice_providers.yaml` lines 62-93: All voice IDs are strings (`"Rachel"`, `"Drew"`, `"Eric"`, etc.)
- ElevenLabs API uses voice names as IDs (not integers)

**Conclusion**: Voice IDs are **strings**, not integers. User was correct about the UI showing voice names, but incorrect about them needing to be integers.

---

## ⚙️ **Cascading Configuration - User Clarification**

### User Statement
> "The default provider should be the ecosystem 1 voice providers voice id. In this case it's actually a circular issue because ecosystem 1 doesn't have a value set. There can't be a system default voice provider in the way you've imagined it because admin ecosystem is the system default."

**User is CORRECT**. The cascading is:
1. **Ecosystem 1 (Admin)** = System default
2. **Other Ecosystems** = Inherit from Ecosystem 1 if not set

There is NO separate "system" config above Ecosystem 1.

**Current State**:
- Ecosystem 1 has `default_voice_id: "Rachel"` (from YAML seed)
- But user wants to change it to `"Eric"`
- This change should be saved to `ecosystem 1` → `settings.provider_configs.elevenlabs.connection_config.default_voice_id`

---

## ✅ **Recommended Fix: Approach B (Generic PATCH endpoint)**

**Why**:
1. Scalable to any provider
2. Works for voice, video, any future provider settings
3. Cleaner architecture
4. Follows RESTful conventions

**What needs to be done**:
1. **Backend**: Create `PATCH /api/ecosystems/{ecosystem_id}/settings` endpoint
2. **Frontend**: Update `ModelConfigurationTab.tsx` line 194 to use new endpoint
3. **Test**: Verify voice ID saves correctly to `ecosystem.settings.provider_configs.elevenlabs.connection_config.default_voice_id`

---

## 📋 **Implementation Checklist**

### Backend
- [ ] Create `PATCH /api/ecosystems/{ecosystem_id}/settings` in `modules/api/admin.py` or `modules/api/settings.py`
- [ ] Handle deep merge of `provider_configs`
- [ ] Use `flag_modified(ecosystem, "settings")` to trigger JSONB update
- [ ] Invalidate cached provider data after update
- [ ] Return success message

### Frontend
- [ ] Update `ModelConfigurationTab.tsx` line 194
- [ ] Change from `POST /api/settings` to `PATCH /api/ecosystems/${ecosystemId}/settings`
- [ ] Ensure payload structure matches backend expectations:
  ```typescript
  {
    provider_configs: {
      [provider]: {
        connection_config: {
          default_voice_id: audioVoice
        }
      }
    }
  }
  ```
- [ ] Handle errors gracefully
- [ ] Show success/error toast

### Testing
- [ ] Test saving voice ID for ElevenLabs
- [ ] Verify voice ID is saved to correct path in database
- [ ] Test cascading: Agent without voice ID should inherit from ecosystem
- [ ] Test with other voice providers (Deepgram, OpenAI TTS)

---

## 🎯 **Next Steps**

1. **Implement Backend Endpoint** (Approach B)
2. **Fix Frontend API Call**
3. **Test End-to-End**
4. **Document in changelog**

**ETA**: 30-45 minutes for implementation + testing

