# Live2D Avatar System - Quick Start Guide

**Status**: Phase 1 Complete - Backend Ready  
**Branch**: `feature/live2d-avatar-integration`  
**Prerequisites**: Docker unpause required for database migration

---

## 🚀 Quick Start

### For Developers

**1. Unpause Docker and Run Migration:**
```bash
# Unpause Docker Desktop first
docker exec api-1 alembic revision --autogenerate -m "add_live2d_avatar_system"
docker exec api-1 alembic upgrade head
```

**2. Test API Endpoints:**
```bash
# Get agent's avatar
curl http://localhost:8000/api/avatars/agents/1/avatar?ecosystem_id=1 \
  -H "Authorization: Bearer YOUR_TOKEN"

# Trigger agent self-design
curl -X POST http://localhost:8000/api/avatars/agents/1/avatar/self-design \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "agent_id": 1,
    "style_preferences": ["anime", "professional"],
    "approval_required": false,
    "auto_enable": true
  }' \
  "?ecosystem_id=1"
```

**3. Test Frontend API Client:**
```typescript
import avatarApi from '@/services/avatarApi';

// Trigger agent self-design
const result = await avatarApi.triggerAgentSelfDesign(ecosystemId, {
  agent_id: agentId,
  style_preferences: ['anime', 'professional'],
  approval_required: false,
  auto_enable: true
});

console.log(result.design.design_description);
console.log(result.design.reasoning);
```

---

## 📋 What's Available Now

### Backend (✅ Complete)

**Database Schema:**
- `agent_avatars` table - Avatar configurations
- `ecosystem_avatar_library` table - Shared avatar library
- `avatar_generation_costs` table - Cost tracking
- Agent model extended with `avatar_config` and `avatar_enabled`

**API Endpoints:**
| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/api/avatars/agents/{id}/avatar` | GET | Get active avatar |
| `/api/avatars/agents/{id}/avatars` | GET | List all avatars |
| `/api/avatars/agents/{id}/avatar` | POST | Create avatar |
| `/api/avatars/agents/{id}/avatar/self-design` | POST | **Agent self-design** ⭐ |
| `/api/avatars/avatars/{id}` | PUT | Update config |
| `/api/avatars/avatars/{id}` | DELETE | Delete avatar |
| `/api/avatars/agents/{id}/avatar/toggle` | PATCH | Enable/disable |

**Agent Tools:**
- `design_my_avatar()` - Agent designs itself
- `update_my_avatar_expression()` - Update expressions
- `enable_my_avatar()` - Toggle avatar
- `get_my_avatar_status()` - Check status

**Workflow Nodes:**
- `generate_avatar` - Generate avatars in workflows
- `agent_self_design` - Agent self-design in workflows
- `apply_avatar_to_agent` - Apply avatar
- `update_avatar_config` - Update settings

**Sample Workflow:**
- `imports/system/workflows/agent-avatar-self-design.yaml`

**Frontend API Client:**
- `frontend/src/services/avatarApi.ts` - Full TypeScript client

### Frontend (⏳ TODO)

**Phase 2 (Weeks 3-4) - Voice Chat Integration:**
- [ ] `Live2DAvatarCanvas` component (PixiJS + pixi-live2d-display)
- [ ] Enhanced VoiceModal with avatar display
- [ ] Lip-sync from TTS audio
- [ ] Expression system

**Phase 3 (Weeks 5-6) - Configuration UI:**
- [ ] AvatarConfigurationTab in agent edit form
- [ ] Avatar library browser
- [ ] Expression mapping UI
- [ ] Upload custom Live2D models

**Phase 4 (Weeks 7-8) - AI Generation:**
- [ ] Image generation integration (Stability AI, DALL-E)
- [ ] Live2D conversion pipeline
- [ ] Generation progress tracking
- [ ] Cost tracking UI

---

## 🤖 Agent Self-Design Example

**How it works:**

1. **Agent analyzes itself:**
   ```
   Agent: "Technical Support Specialist"
   Persona: "I am patient and knowledgeable"
   ```

2. **Agent generates design:**
   ```json
   {
     "design_description": "Professional character with business casual 
     attire, wire-rimmed glasses, warm smile. Blue color scheme represents 
     reliability and trust, which is important for my role.",
     
     "reasoning": "As a technical support specialist, I should appear 
     professional yet approachable. I'll choose business casual attire 
     with glasses to convey competence, and a warm smile to show 
     friendliness.",
     
     "generation_prompt": "Character portrait, anime style, professional 
     male character, business casual attire, wire-rimmed glasses, short 
     neat hair, friendly smile, blue color palette, standing pose, clean 
     background, high quality",
     
     "style": "anime",
     "color_palette": ["#2196F3", "#1976D2", "#0D47A1"]
   }
   ```

3. **System generates avatar:**
   - Calls image generation API (Stability AI/DALL-E)
   - Converts image to Live2D model
   - Saves to database with full configuration

4. **Result:**
   - Avatar reflects agent's personality
   - Agent explains its design choices
   - User can approve or request changes

---

## 🔧 Configuration

### Ecosystem Settings

Add to `ecosystem.settings` JSONB:
```json
{
  "avatars": {
    "enabled": true,
    "generation_budget_per_month": 100.00,
    "max_generations_per_day": 10,
    "default_style": "anime",
    "allowed_providers": ["stability_ai", "dalle"],
    "library_enabled": true
  }
}
```

### Agent Configuration

Avatar config structure (`agent.avatar_config` JSONB):
```json
{
  "expressions": {
    "neutral": "exp_neutral",
    "happy": "exp_smile",
    "sad": "exp_sad",
    "thinking": "exp_thinking"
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
    "smoothing": 0.3
  },
  "idle_animation": {
    "enabled": true,
    "blink_interval_ms": 3000,
    "breathing_speed": 1.0
  },
  "position": {
    "x": 0,
    "y": 0,
    "scale": 1.0
  }
}
```

---

## 📊 Cost Tracking

**Avatar Generation Costs:**
- Image generation: ~$0.40-0.60 (Stability AI)
- Model conversion: ~$0.20-0.30
- **Total: ~$0.60-0.90 per avatar**

**Budget Management:**
- Ecosystem-level monthly budget
- Per-day generation limits
- Cost tracking in `avatar_generation_costs` table
- Alerts at 80% budget

---

## 🎯 Use Cases

### 1. Agent Onboarding
```yaml
workflow:
  - create_agent
  - agent_self_design (auto-approve)
  - enable_avatar
```

### 2. Brand Consistency
```yaml
workflow:
  - generate_avatar (with company style guide)
  - add_to_ecosystem_library
  - apply_to_multiple_agents
```

### 3. Agent Evolution
```yaml
workflow:
  - agent_self_assessment
  - update_persona
  - regenerate_avatar (with new context)
```

---

## 🚧 Known Limitations (Phase 1)

- ⚠️ No actual Live2D rendering yet (Phase 2)
- ⚠️ No image generation integration (Phase 4)
- ⚠️ No Live2D conversion pipeline (Phase 4)
- ⚠️ Placeholder URLs for generated assets
- ⚠️ No frontend UI components (Phase 2-3)

**But:** Full API, database schema, tools, and workflow nodes are ready!

---

## 📚 Documentation

- **Phase 1 Summary**: `docs/features/LIVE2D_AVATAR_PHASE1_IMPLEMENTATION.md`
- **Full Planning**: `docs/features/LIVE2D_INTEGRATION_SUMMARY.md`
- **API Spec**: `docs/features/LIVE2D_API_SPECIFICATION.md`
- **Technical Details**: `docs/features/LIVE2D_AVATAR_INTEGRATION_MAP.md`

---

## 🎉 What Makes This Special

**Only AI platform where:**
- ✅ Agents design their own appearance
- ✅ Agents explain their design choices
- ✅ Tools and workflows for agent self-modification
- ✅ Full multi-tenant support from day one
- ✅ Enterprise-ready cost tracking and budgets

---

## 🔜 Next Steps

**Immediate:**
1. Unpause Docker
2. Run database migration
3. Test API endpoints

**Phase 2 (Weeks 3-4):**
1. Install PixiJS dependencies
2. Build Live2DAvatarCanvas component
3. Integrate with VoiceModal
4. Implement lip-sync

**Phase 3 (Weeks 5-6):**
1. Build avatar configuration UI
2. Create avatar library browser
3. Add to agent edit form

Ready to build the future of AI agents! 🚀

