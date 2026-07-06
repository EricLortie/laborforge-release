# Sprite-Based Avatar System Design

**Date**: 2025-01-03  
**Status**: New pragmatic approach (replacing Live2D complexity)  
**Priority**: Complete implementation, not quick wins

---

## 🎯 Problem Statement

**Live2D Reality**: 
- ❌ Requires manual rigging in Cubism Editor GUI
- ❌ No programmatic generation available
- ❌ Complex parameter system
- ❌ Not feasible for agent self-design

**Solution**: **Sprite-based multi-layer avatar system**
- ✅ Fully programmatic generation
- ✅ AI image generation for layers
- ✅ Simple composition and animation
- ✅ Agent-configurable end-to-end

---

## 🏗️ Architecture

### Layer-Based Avatar System

```
Avatar = {
  base_layer: "body.png",           # Full body/torso
  face_layer: "face_neutral.png",   # Face base
  eyes_open: "eyes_open.png",       # Eyes open state
  eyes_closed: "eyes_closed.png",   # Eyes closed state  
  mouth_closed: "mouth_closed.png", # Mouth closed
  mouth_a: "mouth_a.png",           # "Ah" viseme
  mouth_e: "mouth_e.png",           # "Ee" viseme
  mouth_o: "mouth_o.png",           # "Oh" viseme
  mouth_u: "mouth_u.png",           # "Oo" viseme
  hair_layer: "hair.png",           # Hair/accessories
  
  metadata: {
    layer_positions: {...},         # x, y offsets
    anchor_points: {...},           # Alignment points
    scale: 1.0                      # Base scale
  }
}
```

### Generation Pipeline

```
1. Agent Self-Design
   ↓ (LLM analyzes persona)
   
2. Design Description
   "Professional anime-style character, business casual, friendly expression"
   ↓
   
3. Layer Generation (AI Image Gen)
   - Generate body layer (full image)
   - Generate face variations (neutral, happy, sad)
   - Generate mouth shapes (5 visemes)
   - Generate eye states (open, closed, half)
   ↓
   
4. Image Processing
   - Remove backgrounds (transparent PNG)
   - Align layers to anchor points
   - Optimize sizes (256x256 for layers)
   ↓
   
5. Avatar Package Creation
   - Store all layers in ecosystem storage
   - Generate sprite manifest JSON
   - Create preview composite
   ↓
   
6. Database Storage
   - Save avatar_id, agent_id, layer_urls
   - Store metadata (positions, expressions)
   - Enable avatar for agent
```

---

## 🎨 Frontend Rendering

### Canvas-Based Compositor

**Replace**: `Live2DAvatarCanvas` (PixiJS + pixi-live2d-display)  
**With**: `SpriteAvatarCanvas` (HTML5 Canvas + vanilla JS)

**Features**:
- Layer-based compositing
- Real-time viseme switching
- Blinking animation
- Expression transitions
- Breathing idle animation

**Implementation**:
```typescript
class SpriteAvatarRenderer {
  layers: {
    body: HTMLImageElement,
    face: HTMLImageElement,
    eyes: HTMLImageElement,
    mouth: HTMLImageElement,
    hair: HTMLImageElement
  };
  
  currentViseme: 'A' | 'E' | 'I' | 'O' | 'U' | 'closed';
  eyesOpen: boolean;
  
  render() {
    // Clear canvas
    ctx.clearRect(0, 0, width, height);
    
    // Composite layers
    ctx.drawImage(this.layers.body, 0, 0);
    ctx.drawImage(this.layers.face, faceX, faceY);
    
    // Draw eyes (current state)
    if (this.eyesOpen) {
      ctx.drawImage(this.layers.eyes_open, eyesX, eyesY);
    } else {
      ctx.drawImage(this.layers.eyes_closed, eyesX, eyesY);
    }
    
    // Draw mouth (current viseme)
    const mouthImage = this.getMouthImage(this.currentViseme);
    ctx.drawImage(mouthImage, mouthX, mouthY);
    
    // Draw hair (top layer)
    ctx.drawImage(this.layers.hair, hairX, hairY);
  }
  
  updateFromAudio(frequencyData: Uint8Array) {
    // Same viseme detection as before
    const viseme = this.analyzeAudioForViseme(frequencyData);
    this.currentViseme = viseme;
    this.render();
  }
}
```

---

## 🤖 Agent Self-Design Workflow

### Step 1: Design Intent (LLM)

```python
# Agent calls: design_my_avatar(style_preferences=["anime", "professional"])

prompt = f"""
You are designing your own visual appearance based on your role and persona.

Agent Name: {agent.name}
Agent Persona: {agent.persona}
Agent Role: {agent.instructions[:200]}
Style Preferences: {style_preferences}

Describe your ideal visual appearance as a 2D character:
- Overall aesthetic (anime, realistic, cartoon, etc.)
- Color palette (dominant colors, accent colors)
- Clothing/attire (casual, business, formal, creative)
- Facial features (friendly, serious, playful, wise)
- Hair style and color
- Accessories or distinguishing features
- Expression range (how you emote)

Generate a detailed character design description that will be used for AI image generation.
Output as JSON:
{{
  "design_description": "...",
  "reasoning": "why this design matches my persona",
  "color_palette": ["#hexcode1", "#hexcode2", ...],
  "key_features": ["feature1", "feature2", ...],
  "style_tags": ["tag1", "tag2", ...]
}}
"""

design = await llm_provider.generate(prompt)
```

### Step 2: Layer Image Generation

```python
async def generate_avatar_layers(design: Dict, ecosystem_id: int) -> Dict:
    """Generate all avatar layer images using AI image generation."""
    
    base_prompt = design["design_description"]
    style_tags = ", ".join(design["style_tags"])
    
    # Generate each layer
    layers = {}
    
    # 1. Body layer (full character)
    body_prompt = f"{base_prompt}, full body portrait, standing pose, transparent background, {style_tags}"
    layers["body"] = await generate_image(body_prompt, size="512x768")
    
    # 2. Face neutral
    face_prompt = f"Close-up face from {base_prompt}, neutral expression, transparent background, {style_tags}"
    layers["face_neutral"] = await generate_image(face_prompt, size="256x256")
    
    # 3. Face expressions
    for expression in ["happy", "sad", "thinking", "excited"]:
        expr_prompt = f"Close-up face from {base_prompt}, {expression} expression, transparent background, {style_tags}"
        layers[f"face_{expression}"] = await generate_image(expr_prompt, size="256x256")
    
    # 4. Mouth shapes (visemes)
    for viseme in ["closed", "a", "e", "i", "o", "u"]:
        mouth_prompt = f"Mouth only from {base_prompt}, saying '{viseme}' sound, transparent background, {style_tags}"
        layers[f"mouth_{viseme}"] = await generate_image(mouth_prompt, size="128x128")
    
    # 5. Eye states
    for eye_state in ["open", "closed", "half"]:
        eye_prompt = f"Eyes only from {base_prompt}, {eye_state}, transparent background, {style_tags}"
        layers[f"eyes_{eye_state}"] = await generate_image(eye_prompt, size="128x128")
    
    # 6. Hair layer
    hair_prompt = f"Hair only from {base_prompt}, transparent background, {style_tags}"
    layers["hair"] = await generate_image(hair_prompt, size="256x256")
    
    return layers
```

### Step 3: Post-Processing

```python
async def process_avatar_layers(layers: Dict) -> Dict:
    """Post-process generated images for optimal compositing."""
    
    from PIL import Image
    from rembg import remove  # Background removal
    
    processed_layers = {}
    
    for layer_name, image_data in layers.items():
        # Load image
        img = Image.open(io.BytesIO(image_data))
        
        # Remove background (make transparent)
        img_no_bg = remove(img)
        
        # Resize if needed
        if "body" in layer_name:
            target_size = (400, 600)
        elif "face" in layer_name or "hair" in layer_name:
            target_size = (256, 256)
        else:  # mouth, eyes
            target_size = (128, 128)
        
        img_resized = img_no_bg.resize(target_size, Image.LANCZOS)
        
        # Save as optimized PNG
        buffer = io.BytesIO()
        img_resized.save(buffer, format="PNG", optimize=True)
        processed_layers[layer_name] = buffer.getvalue()
    
    return processed_layers
```

### Step 4: Avatar Package Creation

```python
async def create_avatar_package(agent_id: int, ecosystem_id: int, layers: Dict, design: Dict) -> int:
    """Create complete avatar package and save to database."""
    
    from modules.services.storage_service import StorageService
    from modules.models import AgentAvatar
    
    storage = StorageService(ecosystem_id)
    
    # Upload all layers to storage
    layer_urls = {}
    for layer_name, image_data in layers.items():
        url = await storage.upload(
            file_data=image_data,
            filename=f"avatar_{agent_id}_{layer_name}.png",
            folder="avatars"
        )
        layer_urls[layer_name] = url
    
    # Create avatar manifest
    avatar_config = {
        "type": "sprite",
        "version": "1.0",
        "layers": layer_urls,
        "metadata": {
            "design_description": design["design_description"],
            "color_palette": design["color_palette"],
            "style_tags": design["style_tags"],
            "layer_positions": {
                "body": {"x": 0, "y": 0, "z_index": 1},
                "face": {"x": 150, "y": 50, "z_index": 3},
                "eyes": {"x": 170, "y": 80, "z_index": 4},
                "mouth": {"x": 180, "y": 120, "z_index": 5},
                "hair": {"x": 140, "y": 30, "z_index": 6}
            },
            "anchor_points": {
                "face_anchor": {"x": 200, "y": 150},
                "mouth_anchor": {"x": 200, "y": 180},
                "eyes_anchor": {"x": 200, "y": 160}
            }
        },
        "expressions": {
            "neutral": "face_neutral",
            "happy": "face_happy",
            "sad": "face_sad",
            "thinking": "face_thinking",
            "excited": "face_excited"
        },
        "visemes": {
            "closed": "mouth_closed",
            "A": "mouth_a",
            "E": "mouth_e",
            "I": "mouth_i",
            "O": "mouth_o",
            "U": "mouth_u"
        },
        "eye_states": {
            "open": "eyes_open",
            "closed": "eyes_closed",
            "half": "eyes_half"
        }
    }
    
    # Create database record
    avatar = AgentAvatar(
        agent_id=agent_id,
        ecosystem_id=ecosystem_id,
        avatar_type="sprite",
        avatar_config=avatar_config,
        preview_url=layer_urls["body"],  # Use body as preview
        processing_status="ready",
        designed_by_agent=True
    )
    
    db.add(avatar)
    db.commit()
    
    return avatar.id
```

---

## 📦 Dependencies

### Python Packages
```python
# Add to requirements.txt or pyproject.toml
rembg>=2.0.0           # Background removal (ML-based)
pillow>=10.0.0         # Image processing
aiohttp>=3.9.0         # Async HTTP (already have)
```

### Frontend Packages
```typescript
// No additional packages needed!
// Use native Canvas API (no PixiJS, no pixi-live2d-display)
```

**Benefit**: Simpler, lighter, no complex deps!

---

## 🛠️ Implementation Plan

### Phase 1: Core Avatar Tools (2-3 hours)

**File**: `modules/tools/avatar_self_modification_tools.py`

**Fix ALL 4 tools**:
1. `design_my_avatar` - Actually generates avatar
2. `update_my_avatar_expression` - Updates expression mapping
3. `enable_my_avatar` - Toggles avatar on/off
4. `get_my_avatar_status` - Returns current avatar state

**Pattern**: Use `InjectedState` from `langgraph.types`

### Phase 2: Sprite Avatar Service (3-4 hours)

**File**: `modules/services/sprite_avatar_service.py`

**Methods**:
- `execute_self_design()` - Full pipeline (LLM → images → package)
- `generate_design_description()` - LLM-based design
- `generate_avatar_layers()` - Multi-layer image generation
- `process_layers()` - Background removal, optimization
- `create_avatar_package()` - Save to DB and storage
- `get_avatar_manifest()` - Retrieve avatar config

### Phase 3: Frontend Sprite Renderer (2-3 hours)

**File**: `frontend/src/components/avatar/SpriteAvatarCanvas.tsx`

**Replace**: `Live2DAvatarCanvas` (449 lines) with simpler sprite renderer

**Features**:
- Canvas-based layer composition
- Audio-driven lip-sync (same viseme detection)
- Blinking animation
- Expression transitions
- Idle animations

### Phase 4: Seed Data (1 hour)

**File**: `imports/ecosystems/admin/agents.yaml`

**Add**:
```yaml
- name: Admin Agent
  # ... existing config ...
  avatar_enabled: false  # Will be enabled via self-design workflow
  avatar_config:
    style_preferences: ["anime", "professional", "friendly"]
    auto_design_on_first_interaction: true
```

**File**: `imports/system/avatars/library.yaml` (new)

**Add pre-generated avatar library**:
```yaml
avatars:
  - id: "professional_anime_male_1"
    name: "Professional Anime Male"
    style_tags: ["anime", "professional", "business"]
    preview_url: "system://avatars/library/prof_anime_male_1_preview.png"
    layers:
      body: "system://avatars/library/prof_anime_male_1_body.png"
      # ... all layers
    
  - id: "friendly_anime_female_1"
    name: "Friendly Anime Female"
    # ... similar structure
```

### Phase 5: MCP Exposure (30 min)

**File**: `modules/mcp/tool_discovery.py`

**Verify**:
- Avatar tools are discoverable
- External agents can call them
- MCP server exposes them

### Phase 6: Workflow Integration (1 hour)

**File**: `imports/system/workflows/agent-avatar-self-design.yaml`

**Update**: Use actual tool names and parameters

**Test**: Execute workflow end-to-end

### Phase 7: Testing & Documentation (2 hours)

**Create**:
- `tests/test_sprite_avatar_system.py`
- `docs/features/SPRITE_AVATAR_USER_GUIDE.md`
- Update `README.md` with avatar feature

---

## 🎯 Success Criteria

### Functional Requirements
- [ ] Agent calls `design_my_avatar()` → generates sprite-based avatar
- [ ] AI generates 15+ layer images (body, faces, mouths, eyes, hair)
- [ ] Background removal works (transparent PNGs)
- [ ] Avatar saved to database with all layers
- [ ] Frontend displays sprite avatar with lip-sync
- [ ] Blinking and idle animations work
- [ ] Expression changes work (happy, sad, thinking)
- [ ] Seed data creates test avatars
- [ ] Workflow executes without errors
- [ ] MCP exposes avatar tools

### Agent Configurability
- [ ] Agent describes its own appearance (LLM-based)
- [ ] Agent controls style preferences
- [ ] Agent can enable/disable avatar
- [ ] Agent can update expressions
- [ ] Agent can query avatar status
- [ ] Agent receives feedback on generation progress

### User Experience
- [ ] Avatar appears in chat within 5 seconds
- [ ] Lip-sync is smooth (30+ FPS)
- [ ] Expressions transition naturally (300ms blend)
- [ ] Clear error messages when generation fails
- [ ] Preview available during generation
- [ ] "Design in progress" indicator

---

## 💰 Cost Estimation

### Per Avatar Generation

**AI Image Generation** (15 images):
- Body (512x768): ~$0.02
- Face variations (5x 256x256): ~$0.05
- Mouth shapes (6x 128x128): ~$0.03
- Eye states (3x 128x128): ~$0.015
- Hair (256x256): ~$0.01

**Total per avatar**: ~$0.125 (12.5 cents)

**LLM Design Generation**: ~$0.001 (negligible)

**Storage** (per avatar): ~5MB = ~$0.001/month (S3)

**Total cost for 1000 agents with avatars**: ~$125 + $1/month storage

**Very affordable!**

---

## 📊 Comparison: Sprite vs. Live2D

| Feature | Live2D | Sprite System |
|---------|--------|---------------|
| **Generation** | ❌ Manual (Cubism Editor) | ✅ Fully programmatic |
| **Agent control** | ❌ No | ✅ Yes |
| **Complexity** | ❌ High (rigging, physics) | ✅ Low (layer composition) |
| **Dependencies** | ❌ PixiJS + pixi-live2d-display | ✅ Native Canvas API |
| **File size** | ❌ Large (.model3.json + textures) | ✅ Small (optimized PNGs) |
| **Cost** | ❌ $15-50/model (manual) | ✅ $0.125/model (AI) |
| **Quality** | ✅ Very smooth | ✅ Good (layered sprites) |
| **Lip-sync** | ✅ Excellent | ✅ Good (viseme switching) |
| **Expressions** | ✅ Smooth blending | ✅ Discrete switching |
| **Idle animations** | ✅ Physics-based | ✅ Programmatic |
| **3D depth** | ✅ Simulated 3D | ❌ Pure 2D |
| **Maintenance** | ❌ Complex | ✅ Simple |

**Winner for LaborForge**: **Sprite System** (agent-configurable, programmatic, affordable)

---

## 🚀 Timeline

### Week 1 (Now)
- **Day 1**: Implement avatar tools + sprite service (Phase 1-2)
- **Day 2**: Implement frontend sprite renderer (Phase 3)
- **Day 3**: Create seed data + library (Phase 4)
- **Day 4**: MCP exposure + workflow integration (Phase 5-6)
- **Day 5**: Testing + documentation (Phase 7)

### Week 2
- Polish expression transitions
- Add more library avatars
- Performance optimization
- User testing

### Week 3
- Advanced features:
  - Multiple outfit layers
  - Accessory system
  - Color palette customization
  - Animation presets

---

## 📝 Conclusion

**The sprite-based approach is**:
- ✅ Fully programmatic (no manual rigging)
- ✅ Agent-configurable end-to-end
- ✅ Affordable ($0.125 per avatar)
- ✅ Simple to implement and maintain
- ✅ Lightweight (no heavy deps)
- ✅ Scalable (1000s of avatars)

**This is the right solution for LaborForge's "agents design themselves" vision.**

---

**Status**: Ready to implement  
**Estimated time**: 12-15 hours for complete system  
**Cost**: ~$125 for 1000 avatars  
**Complexity**: Medium (manageable with existing tools)  
**Agent control**: ✅ Full (from intent to output)

