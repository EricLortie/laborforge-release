# Live2D Avatar Integration - Quick Start Guide

**Version**: 0.1.0  
**Last Updated**: 2025-10-30

---

## 🚀 Quick Start

This guide will help you quickly understand and begin implementing Live2D avatar support in LaborForge.

---

## 📖 What is this feature?

**Live2D avatars** add visual representation to AI agents during voice chat:
- **Optional**: Users can enable/disable avatars
- **Voice-synced**: Avatars lip-sync with TTS audio
- **Expressive**: Avatars show emotions during conversation
- **AI-generated**: Agents can design their own appearance
- **Multi-tenant**: Each ecosystem manages its own avatars

---

## 🎯 5-Minute Overview

### User Flow

```
1. User clicks "Voice Chat" on /chat page
   ↓
2. VoiceModal opens with avatar toggle
   ↓
3. User enables avatar → Live2D model loads
   ↓
4. Agent speaks → Avatar lips move in sync
   ↓
5. Conversation continues → Avatar shows expressions
```

### Admin Flow

```
1. Admin edits agent in /agents/{id}/edit
   ↓
2. Opens "Avatar" tab (new)
   ↓
3. Chooses option:
   - Upload custom Live2D model
   - Generate with AI
   - Agent self-design
   - Select from ecosystem library
   ↓
4. Avatar ready → Available in voice chat
```

---

## 📦 Key Components

### Frontend (React/TypeScript)

| Component | Purpose |
|-----------|---------|
| `Live2DAvatarCanvas.tsx` | Renders Live2D model with PixiJS |
| `VoiceModal.tsx` (enhanced) | Shows avatar during voice chat |
| `AvatarConfigurationTab.tsx` | Avatar settings in agent edit form |
| `AvatarGenerationDialog.tsx` | UI for AI generation |
| `AgentSelfDesignDialog.tsx` | Agent self-design workflow |

### Backend (Python/FastAPI)

| Module | Purpose |
|--------|---------|
| `modules/api/agents_avatar.py` | API routes for avatars |
| `modules/services/avatar_self_design_service.py` | Agent self-design logic |
| `modules/services/avatar_generation_service.py` | AI generation integration |
| `modules/services/live2d_conversion_service.py` | Image → Live2D conversion |

### Database

| Table | Purpose |
|-------|---------|
| `agent_avatars` | Avatar configurations per agent |
| `ecosystem_avatar_library` | Shared avatars within ecosystem |
| `avatar_generation_costs` | Track AI generation costs |

---

## 🛠️ Implementation Checklist

### Phase 1: Database & Storage (Week 1)

- [ ] **Run migration**: `alembic upgrade head`
  - Adds `agent_avatars` table
  - Adds `ecosystem_avatar_library` table
  - Adds `avatar_enabled` to agents table

- [ ] **Set up storage**:
  ```python
  # Configure in ecosystem settings
  {
    "avatars": {
      "enabled": true,
      "storage_provider": "minio",
      "max_file_size_mb": 50
    }
  }
  ```

- [ ] **Test storage**:
  ```bash
  # Upload test avatar
  curl -X POST http://localhost:8000/api/agents/1/avatar/upload \
    -H "Authorization: Bearer $TOKEN" \
    -F "model_file=@test_model.json" \
    -F "texture_files=@texture.png"
  ```

### Phase 2: Frontend Canvas (Week 2-3)

- [ ] **Install dependencies**:
  ```bash
  docker exec -it frontend-1 npm install pixi.js@7.x
  docker exec -it frontend-1 npm install pixi-live2d-display@0.5.0
  ```

- [ ] **Create `Live2DAvatarCanvas.tsx`**:
  - Copy implementation from `LIVE2D_TECHNICAL_IMPLEMENTATION.md`
  - Test with sample Live2D model

- [ ] **Enhance `VoiceModal.tsx`**:
  - Add avatar toggle switch
  - Integrate `Live2DAvatarCanvas`
  - Connect audio stream to lip-sync

- [ ] **Test rendering**:
  - Load sample Live2D model
  - Verify WebGL performance
  - Test on mobile devices

### Phase 3: Agent Configuration (Week 4-5)

- [ ] **Create `AvatarConfigurationTab.tsx`**:
  - Upload custom model UI
  - Expression mapping form
  - Lip-sync configuration
  - Preview with test audio

- [ ] **Add to `AgentEditPage.tsx`**:
  ```typescript
  <Tab label="Avatar" />
  <TabPanel value={4}>
    <AvatarConfigurationTab agentId={agentId} />
  </TabPanel>
  ```

- [ ] **Test configuration**:
  - Upload avatar
  - Map expressions
  - Preview in voice modal

### Phase 4: AI Generation (Week 6-7)

- [ ] **Integrate image generation**:
  - Add Stability AI provider
  - Implement generation service
  - Add cost tracking

- [ ] **Create `AvatarGenerationDialog.tsx`**:
  - Prompt input UI
  - Style selection
  - Cost estimate display
  - Progress tracking

- [ ] **Test generation**:
  - Generate test avatar
  - Verify cost tracking
  - Check budget enforcement

### Phase 5: Agent Self-Design (Week 8-9)

- [ ] **Implement `AvatarSelfDesignService`**:
  - Agent persona analysis
  - Design prompt generation
  - LLM integration

- [ ] **Create `AgentSelfDesignDialog.tsx`**:
  - Agent reasoning display
  - Approval workflow
  - Iteration history

- [ ] **Test self-design**:
  - Agent generates avatar
  - Review design reasoning
  - Approve/reject workflow

### Phase 6: Polish (Week 10)

- [ ] **Optimize performance**:
  - Lazy loading
  - Asset caching
  - Mobile optimization

- [ ] **Add analytics**:
  - Avatar usage tracking
  - Generation cost monitoring
  - User engagement metrics

- [ ] **Documentation**:
  - User guide
  - Admin guide
  - API documentation

---

## 🎨 Sample Live2D Model

For testing, download a free Live2D model:

**Source**: [Live2D Sample Models](https://www.live2d.com/en/download/sample-data/)

**Quick Test**:
```bash
# 1. Download sample model
wget https://cdn.live2d.com/cubism-samples/Haru/Haru.model3.json

# 2. Upload to agent
curl -X POST http://localhost:8000/api/agents/1/avatar/upload \
  -H "Authorization: Bearer $TOKEN" \
  -F "model_file=@Haru.model3.json"

# 3. Test in UI
# Open /chat → Voice Chat → Enable Avatar
```

---

## 🔧 Configuration Examples

### Minimal Avatar Config

```json
{
  "model_url": "https://cdn.example.com/model.json",
  "expressions": {
    "neutral": "exp_00",
    "happy": "exp_01"
  },
  "lip_sync": {
    "enabled": true
  }
}
```

### Full Avatar Config

```json
{
  "model_url": "https://cdn.example.com/avatars/agent-123/model.json",
  "texture_url": "https://cdn.example.com/avatars/agent-123/textures/",
  "expressions": {
    "neutral": "exp_neutral",
    "happy": "exp_smile",
    "sad": "exp_sad",
    "angry": "exp_angry",
    "surprised": "exp_surprised",
    "thinking": "exp_thinking",
    "confused": "exp_confused"
  },
  "lip_sync": {
    "enabled": true,
    "viseme_mapping": {
      "A": "mouth_a",
      "E": "mouth_e",
      "I": "mouth_i",
      "O": "mouth_o",
      "U": "mouth_u"
    },
    "smoothing": 0.3,
    "intensity": 1.0
  },
  "idle_animation": {
    "enabled": true,
    "blink_interval_ms": 3000,
    "breathing_speed": 1.0,
    "head_sway": true,
    "body_movement": true
  },
  "position": {
    "x": 0,
    "y": 0,
    "scale": 1.0,
    "rotation": 0
  },
  "lighting": {
    "ambient": 0.8,
    "directional": 0.5,
    "direction": [0, -1, 0]
  }
}
```

### Ecosystem Settings

```json
{
  "avatars": {
    "enabled": true,
    "default_provider": "stability_ai",
    "generation_budget_per_month": 100.00,
    "allowed_file_formats": ["live2d_v4", "live2d_v3"],
    "max_file_size_mb": 50,
    "storage_provider": "minio",
    "library_enabled": true,
    "self_design_enabled": true,
    "default_style": "anime"
  }
}
```

---

## 🧪 Testing Strategy

### Unit Tests

```python
# Test avatar configuration validation
def test_validate_avatar_config():
    config = {
        "model_url": "https://cdn.example.com/model.json",
        "expressions": {"neutral": "exp_00"}
    }
    assert validate_avatar_config(config) == True

# Test lip-sync smoothing
def test_lip_sync_smoothing():
    assert validate_smoothing(0.3) == True
    with pytest.raises(ValueError):
        validate_smoothing(1.5)
```

### Integration Tests

```python
# Test avatar upload
@pytest.mark.asyncio
async def test_upload_avatar(client, test_agent):
    files = {"model_file": open("test_model.json", "rb")}
    response = await client.post(
        f"/api/agents/{test_agent.id}/avatar/upload",
        files=files
    )
    assert response.status_code == 200
    data = response.json()
    assert "avatar_id" in data
```

### E2E Tests

```javascript
// Test complete workflow
describe('Avatar Self-Design', () => {
  it('should allow agent to design avatar', async () => {
    // 1. Navigate to agent edit
    await page.goto('/agents/1/edit');
    
    // 2. Open avatar tab
    await page.click('[data-testid="avatar-tab"]');
    
    // 3. Click self-design
    await page.click('[data-testid="self-design-button"]');
    
    // 4. Wait for generation
    await page.waitForSelector('[data-testid="avatar-preview"]');
    
    // 5. Verify avatar loaded
    const avatar = await page.$('[data-testid="avatar-canvas"]');
    expect(avatar).toBeTruthy();
  });
});
```

---

## 🐛 Troubleshooting

### Avatar Not Loading

**Symptoms**: Canvas shows loading spinner indefinitely

**Solutions**:
1. Check model URL is accessible
2. Verify Live2D model version (4.0+ required)
3. Check browser console for WebGL errors
4. Ensure CORS headers are set for model files

### Lip-Sync Not Working

**Symptoms**: Avatar doesn't move lips during speech

**Solutions**:
1. Verify `lip_sync.enabled` is `true`
2. Check audio element is connected
3. Verify Live2D model has mouth parameters
4. Check browser audio permissions

### Generation Fails

**Symptoms**: Avatar generation returns error

**Solutions**:
1. Check generation budget: `GET /api/ecosystems/{id}/avatar-costs`
2. Verify API keys for image generation provider
3. Check generation prompt length (max 1000 chars)
4. Review error logs: `docker logs api-1`

### Poor Performance

**Symptoms**: Low FPS, lag during animation

**Solutions**:
1. Reduce model polygon count (< 10,000)
2. Use smaller textures (512x512 or 1024x1024)
3. Disable idle animations if needed
4. Check device GPU capabilities

---

## 📚 Resources

### Documentation

- **Feature Map**: `LIVE2D_AVATAR_INTEGRATION_MAP.md`
- **Technical Guide**: `LIVE2D_TECHNICAL_IMPLEMENTATION.md`
- **API Spec**: `LIVE2D_API_SPECIFICATION.md`

### External Resources

- [Live2D Cubism SDK](https://www.live2d.com/en/cubism/)
- [pixi-live2d-display GitHub](https://github.com/guansss/pixi-live2d-display)
- [PixiJS Documentation](https://pixijs.com/docs)
- [Stability AI API](https://platform.stability.ai/docs)

### Sample Models

- [Live2D Sample Models](https://www.live2d.com/en/download/sample-data/)
- [VRoid Hub](https://hub.vroid.com/) (requires conversion)
- [Booth.pm](https://booth.pm/) (free/paid models)

---

## 🎯 Next Steps

1. **Review Implementation Map**: Read `LIVE2D_AVATAR_INTEGRATION_MAP.md`
2. **Run Database Migration**: `docker exec -it api-1 alembic upgrade head`
3. **Install Frontend Dependencies**: See Phase 2 checklist
4. **Download Test Model**: Use Live2D sample for testing
5. **Implement Canvas Component**: Start with `Live2DAvatarCanvas.tsx`

---

## 💬 Support

- **Questions**: Check `docs/features/LIVE2D_*` documentation
- **Issues**: Search existing issues or create new one
- **Discussion**: Use project Discord/Slack channel

---

**Happy coding! 🎨✨**

