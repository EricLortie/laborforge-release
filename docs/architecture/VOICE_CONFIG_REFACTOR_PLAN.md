# Voice Configuration Refactor - Option 3 (Full Architectural Fix)

**Date**: October 26, 2025  
**Goal**: Make voice configuration consistent with other provider settings

---

## 🎯 **OBJECTIVE**

**Standardize provider configuration across ALL providers**:
- Move voice config from `/api/admin/analytics/` to `/api/settings/providers/`
- Create unified provider config endpoint pattern
- Ensure consistency with OpenAI, Gemini, Anthropic, etc.
- Scale to future providers (video, search, etc.)

---

## 📋 **CURRENT STATE vs. DESIRED STATE**

### **CURRENT (Inconsistent)**

```
Provider Configuration Endpoints:
├── LLM Providers
│   ├── POST /api/settings/providers/{provider}/api-key  ← API key
│   ├── GET  /api/settings/providers/{provider}/config   ← Config (exists)
│   └── GET  /api/settings/providers/{provider}/models   ← Models
├── Email Providers
│   ├── POST /api/email-providers/                       ← Create
│   └── GET  /api/email-providers/                       ← List
├── Storage Providers
│   └── GET  /api/storage/                               ← List
└── Voice Providers (INCONSISTENT!)
    ├── GET  /api/admin/analytics/ecosystem/{id}/voice-config  ← Get config
    ├── POST /api/admin/analytics/ecosystem/{id}/voice-config  ← Update config
    ├── GET  /api/settings/providers/elevenlabs/voices         ← Get voices (exists)
    └── GET  /api/settings/providers/elevenlabs/config         ← Get config (exists)
```

### **DESIRED (Consistent)**

```
Unified Provider Configuration Pattern:
└── /api/settings/providers/{provider}/
    ├── POST   /api-key                    ← Set API key (exists)
    ├── GET    /config                     ← Get provider config (exists)
    ├── PATCH  /config                     ← Update provider config (NEW!)
    ├── GET    /models                     ← List models (exists)
    ├── GET    /voices                     ← List voices (exists, voice-specific)
    ├── GET    /avatars                    ← List avatars (video-specific)
    └── POST   /test-connection            ← Test provider (exists)
```

**All providers follow the same pattern** - Voice, Video, LLM, Email, etc.

---

## 🏗️ **ARCHITECTURE CHANGES**

### **Phase 1: Backend - New Unified Endpoint**

**File**: `modules/api/settings.py`

#### **NEW ENDPOINT**: `PATCH /api/settings/providers/{provider}/config`

**Purpose**: Universal provider config update endpoint

**Implementation**:
```python
class ProviderConfigUpdate(BaseModel):
    """Schema for provider config updates"""
    connection_config: Optional[Dict[str, Any]] = None
    voice_settings: Optional[Dict[str, Any]] = None
    audio_settings: Optional[Dict[str, Any]] = None
    video_settings: Optional[Dict[str, Any]] = None
    rate_limits: Optional[Dict[str, Any]] = None
    capabilities: Optional[Dict[str, Any]] = None
    is_enabled: Optional[bool] = None
    is_default: Optional[bool] = None

@router.patch("/providers/{provider_name}/config")
@performance_logger("update_provider_config")
async def update_provider_config(
    provider_name: str,
    config_update: ProviderConfigUpdate,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """
    Update provider-specific configuration.
    
    This endpoint handles ALL provider types:
    - LLM providers (OpenAI, Anthropic, Gemini, etc.)
    - Voice providers (ElevenLabs, Deepgram, etc.)
    - Video providers (HeyGen, Runway, etc.)
    - Email providers (SendGrid, Mailgun, etc.)
    - Storage providers (S3, Azure, GCS, etc.)
    
    The config is stored in:
    ecosystem.settings.provider_configs.{provider_name}
    
    Usage:
    PATCH /api/settings/providers/elevenlabs/config
    {
      "connection_config": {
        "default_voice_id": "Eric",
        "default_tts_model": "eleven_v3"
      }
    }
    """
    try:
        # Verify ecosystem exists
        ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")
        
        # Check user permissions (only superusers or ecosystem 1 can configure providers)
        if not user.is_superuser and ecosystem_id != 1:
            raise HTTPException(
                status_code=403, 
                detail="Only superusers or ecosystem 1 can configure providers"
            )
        
        # Initialize settings structure if needed
        if not ecosystem.settings:
            ecosystem.settings = {}
        if "provider_configs" not in ecosystem.settings:
            ecosystem.settings["provider_configs"] = {}
        if provider_name not in ecosystem.settings["provider_configs"]:
            ecosystem.settings["provider_configs"][provider_name] = {}
        
        # Get current provider config
        provider_config = ecosystem.settings["provider_configs"][provider_name]
        
        # Deep merge updates (only update provided fields)
        update_dict = config_update.dict(exclude_unset=True)
        
        for key, value in update_dict.items():
            if isinstance(value, dict) and key in provider_config and isinstance(provider_config[key], dict):
                # Deep merge nested dicts (e.g., connection_config)
                provider_config[key] = {**provider_config[key], **value}
            else:
                # Direct update for non-dict values
                provider_config[key] = value
        
        # Update the provider config
        ecosystem.settings["provider_configs"][provider_name] = provider_config
        
        # Mark as modified for JSONB tracking
        from sqlalchemy.orm.attributes import flag_modified
        flag_modified(ecosystem, "settings")
        
        db.commit()
        
        # Invalidate cached provider data
        _invalidate_provider_cache(provider_name, ecosystem_id)
        
        logger.info(f"Updated {provider_name} config for ecosystem {ecosystem_id}")
        
        return {
            "message": f"Provider {provider_name} configuration updated successfully",
            "provider": provider_name,
            "ecosystem_id": ecosystem_id,
            "updated_fields": list(update_dict.keys())
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating provider {provider_name} config: {e}")
        db.rollback()
        raise HTTPException(
            status_code=500, 
            detail=f"Failed to update provider configuration: {str(e)}"
        )
```

**Location in file**: After line 1318 (after `get_full_provider_config`)

---

### **Phase 2: Backend - Deprecate Old Voice Endpoints**

**File**: `modules/api/admin.py`

#### **Mark endpoints as DEPRECATED** (lines 2021-2119)

```python
@router.get("/analytics/ecosystem/{ecosystem_id}/voice-config", tags=["admin"], deprecated=True)
async def get_voice_config(
    ecosystem_id: int,
    user: User = Depends(get_current_superuser)
):
    """
    ⚠️ DEPRECATED: Use GET /api/settings/providers/elevenlabs/config instead
    
    Get voice configuration for an ecosystem.
    This endpoint is maintained for backward compatibility only.
    """
    logger.warning(
        f"DEPRECATED ENDPOINT CALLED: /analytics/ecosystem/{ecosystem_id}/voice-config"
        " - Use /api/settings/providers/elevenlabs/config instead"
    )
    
    # Redirect to new endpoint logic
    from modules.api.settings import get_full_provider_config
    return await get_full_provider_config(
        provider_name="elevenlabs",
        ecosystem_id=ecosystem_id,
        user=user
    )

@router.post("/analytics/ecosystem/{ecosystem_id}/voice-config", tags=["admin"], deprecated=True)
async def update_voice_config(
    ecosystem_id: int,
    config: Dict[str, Any] = Body(...),
    user: User = Depends(get_current_superuser)
):
    """
    ⚠️ DEPRECATED: Use PATCH /api/settings/providers/elevenlabs/config instead
    
    Update voice configuration for an ecosystem.
    This endpoint is maintained for backward compatibility only.
    """
    logger.warning(
        f"DEPRECATED ENDPOINT CALLED: /analytics/ecosystem/{ecosystem_id}/voice-config"
        " - Use PATCH /api/settings/providers/elevenlabs/config instead"
    )
    
    # Transform old format to new format
    from modules.api.settings import update_provider_config, ProviderConfigUpdate
    
    new_config = ProviderConfigUpdate(
        connection_config={
            "default_voice_id": config.get("defaultVoiceId"),
            "default_tts_model": config.get("defaultTtsModel"),
            "default_stt_model": config.get("defaultSttModel"),
        },
        voice_settings=config.get("voiceSettings"),
        audio_settings=config.get("audioSettings"),
    )
    
    return await update_provider_config(
        provider_name="elevenlabs",
        config_update=new_config,
        ecosystem_id=ecosystem_id,
        user=user
    )
```

**Add deprecation notice** to docstrings and logs.

---

### **Phase 3: Frontend - Update ModelConfigurationTab**

**File**: `frontend/src/components/settings/ModelConfigurationTab.tsx`

#### **CHANGE**: Lines 184-204 (Voice saving logic)

**BEFORE** (Broken):
```typescript
// Save voice settings if audio voice is configured
if (audioVoice) {
  const audioModel = capabilityModels.audio_generation || '';
  const provider = audioModel.includes(':') ? audioModel.split(':')[0] : '';
  
  if (provider) {
    const providerConfig = providerConfigs[provider] || {};
    
    await api.post('/api/settings', {  // ← WRONG ENDPOINT
      provider_configs: {
        ...providerConfigs,
        [provider]: {
          ...providerConfig,
          default_voice_id: audioVoice
        }
      }
    });
  }
}
```

**AFTER** (Fixed):
```typescript
// Save voice settings if audio voice is configured
if (audioVoice) {
  const audioModel = capabilityModels.audio_generation || '';
  const provider = audioModel.includes(':') ? audioModel.split(':')[0] : '';
  const model = audioModel.includes(':') ? audioModel.split(':')[1] : audioModel;
  
  if (provider) {
    // Use unified provider config endpoint
    await api.patch(`/api/settings/providers/${provider}/config`, {
      connection_config: {
        default_voice_id: audioVoice,
        default_tts_model: model
      }
    });
    
    console.log(`Updated ${provider} voice config: ${audioVoice} (model: ${model})`);
  }
}
```

---

### **Phase 4: Frontend - Update API Client**

**File**: `frontend/src/api/index.ts`

#### **ADD**: New API method for provider config updates

```typescript
// Provider configuration
export const updateProviderConfig = async (
  provider: string,
  config: {
    connection_config?: Record<string, any>;
    voice_settings?: Record<string, any>;
    audio_settings?: Record<string, any>;
    video_settings?: Record<string, any>;
    rate_limits?: Record<string, any>;
    is_enabled?: boolean;
    is_default?: boolean;
  }
) => {
  return api.patch(`/api/settings/providers/${provider}/config`, config);
};

// Convenience methods for specific provider types
export const updateVoiceConfig = async (
  provider: string,
  voiceId: string,
  model?: string
) => {
  return updateProviderConfig(provider, {
    connection_config: {
      default_voice_id: voiceId,
      ...(model && { default_tts_model: model })
    }
  });
};

export const updateVideoConfig = async (
  provider: string,
  avatarId: string,
  voiceId?: string
) => {
  return updateProviderConfig(provider, {
    connection_config: {
      default_avatar_id: avatarId,
      ...(voiceId && { default_voice_id: voiceId })
    }
  });
};
```

---

### **Phase 5: Extend Pattern to Video & Other Providers**

**Same pattern for ALL providers**:

#### **Video Providers** (HeyGen, Runway, etc.)
```typescript
// Save avatar video settings
if (videoAvatar || videoVoice) {
  const videoModel = capabilityModels.avatar_video_generation || '';
  const provider = videoModel.includes(':') ? videoModel.split(':')[0] : '';
  
  if (provider) {
    await api.patch(`/api/settings/providers/${provider}/config`, {
      connection_config: {
        default_avatar_id: videoAvatar,
        default_voice_id: videoVoice
      }
    });
  }
}
```

#### **Search Providers** (Tavily, Serper, etc.)
```typescript
// Save search provider settings
await api.patch(`/api/settings/providers/tavily/config`, {
  connection_config: {
    search_depth: "advanced",
    max_results: 10
  }
});
```

#### **Email Providers** (SendGrid, Mailgun, etc.)
```typescript
// Save email provider settings
await api.patch(`/api/settings/providers/sendgrid/config`, {
  connection_config: {
    from_email: "noreply@example.com",
    from_name: "LaborForge"
  }
});
```

**ONE ENDPOINT PATTERN FOR ALL PROVIDERS!**

---

## 🗺️ **MIGRATION PATH**

### **Backward Compatibility**

**Keep old endpoints** for 2-3 releases:
1. Mark as `deprecated=True` in OpenAPI/Swagger
2. Add warning logs when called
3. Internally redirect to new endpoints
4. Update frontend to use new endpoints
5. Remove old endpoints after deprecation period

**Example Migration Timeline**:
- **v1.0.0**: Introduce new endpoints, deprecate old
- **v1.1.0**: Update frontend to use new endpoints
- **v1.2.0**: Add deprecation warnings in API responses
- **v2.0.0**: Remove deprecated endpoints (breaking change)

---

## 📝 **IMPLEMENTATION CHECKLIST**

### **Backend**
- [x] Create `ProviderConfigUpdate` schema (settings.py)
- [ ] Implement `PATCH /api/settings/providers/{provider}/config` (settings.py)
- [ ] Add deep merge logic for nested configs
- [ ] Add permission checks (superuser or ecosystem 1)
- [ ] Add cache invalidation after updates
- [ ] Mark old voice-config endpoints as deprecated (admin.py)
- [ ] Add backward compatibility layer
- [ ] Add deprecation warning logs
- [ ] Update OpenAPI documentation

### **Frontend**
- [ ] Update `ModelConfigurationTab.tsx` (lines 184-204)
- [ ] Add `updateProviderConfig()` to `api/index.ts`
- [ ] Add convenience methods (`updateVoiceConfig`, `updateVideoConfig`)
- [ ] Update video configuration saving logic
- [ ] Test voice config save/load
- [ ] Test video config save/load
- [ ] Update error handling

### **Testing**
- [ ] Test voice config update (ElevenLabs)
- [ ] Test video config update (HeyGen)
- [ ] Test backward compatibility (old endpoints)
- [ ] Test cascading (System → Ecosystem → Agent)
- [ ] Test permission checks (non-superuser)
- [ ] Test deep merge logic (partial updates)
- [ ] Test cache invalidation

### **Documentation**
- [ ] Update API documentation
- [ ] Add deprecation notices
- [ ] Update changelog
- [ ] Document new endpoint pattern
- [ ] Provide migration guide

---

## 🎯 **SUCCESS CRITERIA**

1. ✅ **Voice config saves correctly** via new endpoint
2. ✅ **All providers follow same pattern** (voice, video, email, etc.)
3. ✅ **Backward compatibility maintained** (old endpoints work)
4. ✅ **Frontend uses new endpoints** (no more `/analytics/` calls)
5. ✅ **Cascading works correctly** (System → Ecosystem → Agent)
6. ✅ **No breaking changes** for existing users

---

## 🚀 **IMPLEMENTATION ORDER**

### **Step 1**: Backend - New Endpoint (30 min)
1. Add `ProviderConfigUpdate` schema to `settings.py`
2. Implement `PATCH /providers/{provider}/config`
3. Test with Postman/curl

### **Step 2**: Backend - Deprecation Layer (15 min)
1. Mark old endpoints as deprecated
2. Add backward compatibility redirects
3. Add warning logs

### **Step 3**: Frontend - Update ModelConfigurationTab (15 min)
1. Replace `POST /api/settings` with `PATCH /api/settings/providers/{provider}/config`
2. Update error handling
3. Test in UI

### **Step 4**: Frontend - API Client (10 min)
1. Add `updateProviderConfig()` to `api/index.ts`
2. Add convenience methods
3. Update imports in ModelConfigurationTab

### **Step 5**: Testing (20 min)
1. Test voice config save/load
2. Test video config save/load
3. Test backward compatibility
4. Test cascading

### **Step 6**: Documentation (10 min)
1. Update changelog
2. Add deprecation notices
3. Document new pattern

**Total Time**: ~100 minutes

---

## 📊 **BEFORE & AFTER COMPARISON**

### **BEFORE** (Inconsistent)
```typescript
// Voice config (BROKEN)
await api.post('/api/settings', { ... });

// Video config (DOESN'T EXIST)
await api.post('/api/admin/analytics/ecosystem/{id}/video-config', { ... });

// Email config (DIFFERENT PATTERN)
await api.post('/api/email-providers/', { ... });
```

### **AFTER** (Consistent)
```typescript
// Voice config
await api.patch('/api/settings/providers/elevenlabs/config', {
  connection_config: { default_voice_id: "Eric" }
});

// Video config
await api.patch('/api/settings/providers/heygen/config', {
  connection_config: { default_avatar_id: "Daisy" }
});

// Email config
await api.patch('/api/settings/providers/sendgrid/config', {
  connection_config: { from_email: "noreply@example.com" }
});
```

**ONE PATTERN FOR EVERYTHING!**

---

## 🎉 **BENEFITS**

1. **Consistency**: All providers use same endpoint pattern
2. **Scalability**: New providers automatically follow pattern
3. **Maintainability**: Less code duplication
4. **Discoverability**: Predictable API structure
5. **Type Safety**: Unified schema for all providers
6. **Testing**: Easier to write consistent tests
7. **Documentation**: Clearer API docs

---

**READY TO IMPLEMENT?** Let me know and I'll start with the backend endpoint!

