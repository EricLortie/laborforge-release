# Live2D Avatar Integration - Implementation Map

**Version**: 0.1.0  
**Status**: Planning  
**Last Updated**: 2025-10-30

---

## 🎯 Executive Summary

Integrate Live2D animated avatars as an optional element for chat that ties into the TTS (Text-to-Speech) functionality. The avatar will be accessible via a modal on the `/chat` page, similar to the existing audio chat option. Agents can design their own avatars using AI generation, and users can customize agent avatars through the agent edit form.

### Key Features
- ✅ Optional Live2D avatar display in voice chat modal
- ✅ Avatar configuration in agent edit form
- ✅ Agent self-design capability using AI image generation
- ✅ Multi-tenant support with ecosystem-level configuration
- ✅ Cascading configuration (system → ecosystem → agent)
- ✅ Lip-sync integration with TTS audio output
- ✅ Expression system tied to conversation context
- ✅ Avatar library management per ecosystem

---

## 📐 Architecture Overview

### Integration Points

```
┌─────────────────────────────────────────────────────────┐
│                     Chat Page (/chat)                    │
│  ┌──────────────────────────────────────────────────┐  │
│  │              ChatWindow Component                 │  │
│  │  ┌──────────────────────────────────────────┐   │  │
│  │  │   Voice Chat Button (existing)            │   │  │
│  │  │   Opens VoiceModal with Avatar Option     │   │  │
│  │  └──────────────────────────────────────────┘   │  │
│  └──────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────┘
                         │
                         ▼
┌─────────────────────────────────────────────────────────┐
│              VoiceModal (Enhanced)                       │
│  ┌──────────────────────────────────────────────────┐  │
│  │  Avatar Toggle Switch                             │  │
│  │  ┌────────────────────────────────────────┐     │  │
│  │  │  Live2DAvatarCanvas (NEW)              │     │  │
│  │  │  - Displays Live2D model               │     │  │
│  │  │  - Lip-sync with TTS audio             │     │  │
│  │  │  - Expression changes                  │     │  │
│  │  │  - Idle animations                     │     │  │
│  │  └────────────────────────────────────────┘     │  │
│  │  VoiceInline Component (existing)                │  │
│  └──────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────┘
                         │
                         ▼
┌─────────────────────────────────────────────────────────┐
│              Agent Edit Form (Enhanced)                  │
│  ┌──────────────────────────────────────────────────┐  │
│  │  Avatar Configuration Tab (NEW)                   │  │
│  │  - Upload custom Live2D model                     │  │
│  │  - Select from ecosystem library                  │  │
│  │  - AI-generate avatar (Agent Self-Design)         │  │
│  │  - Configure expressions mapping                  │  │
│  │  │  Configure lip-sync parameters                 │  │
│  │  │  Preview avatar with test audio                │  │
│  └──────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────┘
```

### Technology Stack

| Component | Technology | Purpose |
|-----------|-----------|---------|
| **Live2D Rendering** | [pixi-live2d-display](https://github.com/guansss/pixi-live2d-display) | Live2D model rendering in browser |
| **Canvas Framework** | PixiJS | WebGL rendering engine |
| **Lip-sync** | [rhubarb-lip-sync](https://github.com/DanielSWolf/rhubarb-lip-sync) or OVRLipSync | Audio-to-viseme mapping |
| **Avatar Generation** | Stability AI / DALL-E / Midjourney API | AI-generated character images |
| **Model Conversion** | [Live2D Cubism Editor](https://www.live2d.com/en/cubism/) | Convert images to Live2D models |
| **Storage** | MinIO / S3 / Azure Blob | Store Live2D model files |
| **Metadata** | PostgreSQL | Avatar configuration and mappings |

---

## 🗄️ Database Schema Changes

### 1. Agent Table Additions

```sql
-- Add avatar configuration columns to agents table
ALTER TABLE agents ADD COLUMN avatar_config JSONB DEFAULT '{}'::jsonb;
ALTER TABLE agents ADD COLUMN avatar_enabled BOOLEAN DEFAULT false;

-- Example avatar_config structure:
{
  "model_url": "s3://bucket/ecosystems/{ecosystem_id}/avatars/{agent_id}/model.json",
  "texture_url": "s3://bucket/ecosystems/{ecosystem_id}/avatars/{agent_id}/textures/",
  "expressions": {
    "neutral": "exp_neutral",
    "happy": "exp_smile",
    "sad": "exp_sad",
    "angry": "exp_angry",
    "surprised": "exp_surprised",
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

### 2. New Table: `agent_avatars`

```sql
CREATE TABLE agent_avatars (
    id SERIAL PRIMARY KEY,
    agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    ecosystem_id INTEGER NOT NULL REFERENCES ecosystems(id) ON DELETE CASCADE,
    
    -- Model files
    model_url TEXT NOT NULL,  -- Live2D model.json file location
    model_version TEXT DEFAULT '4.0.0',  -- Live2D Cubism version
    
    -- Generation metadata (for AI-generated avatars)
    generation_provider TEXT,  -- 'stability_ai', 'dalle', 'midjourney'
    generation_prompt TEXT,
    generation_config JSONB DEFAULT '{}'::jsonb,
    generation_cost DECIMAL(10, 4),
    
    -- Design metadata
    design_type TEXT NOT NULL DEFAULT 'custom',  -- 'custom', 'ai_generated', 'library', 'user_uploaded'
    designed_by_agent BOOLEAN DEFAULT false,  -- True if agent designed itself
    design_iteration INTEGER DEFAULT 1,
    parent_avatar_id INTEGER REFERENCES agent_avatars(id),  -- For version history
    
    -- Configuration
    avatar_config JSONB NOT NULL DEFAULT '{}'::jsonb,
    
    -- Status
    is_active BOOLEAN DEFAULT true,
    processing_status TEXT DEFAULT 'pending',  -- 'pending', 'processing', 'ready', 'failed'
    processing_error TEXT,
    
    -- Audit
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    created_by_user_id INTEGER REFERENCES users(id),
    
    -- Indexes
    CONSTRAINT unique_active_avatar_per_agent UNIQUE (agent_id, is_active) WHERE is_active = true,
    INDEX idx_agent_avatars_ecosystem (ecosystem_id),
    INDEX idx_agent_avatars_agent (agent_id),
    INDEX idx_agent_avatars_status (processing_status)
);
```

### 3. New Table: `ecosystem_avatar_library`

```sql
CREATE TABLE ecosystem_avatar_library (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER NOT NULL REFERENCES ecosystems(id) ON DELETE CASCADE,
    
    -- Library metadata
    name TEXT NOT NULL,
    description TEXT,
    tags TEXT[] DEFAULT ARRAY[]::TEXT[],
    
    -- Model files
    model_url TEXT NOT NULL,
    thumbnail_url TEXT,
    model_version TEXT DEFAULT '4.0.0',
    
    -- Configuration template
    avatar_config JSONB NOT NULL DEFAULT '{}'::jsonb,
    
    -- Sharing settings
    is_public BOOLEAN DEFAULT false,  -- Share across ecosystems
    usage_count INTEGER DEFAULT 0,
    
    -- Audit
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    created_by_user_id INTEGER REFERENCES users(id),
    
    -- Indexes
    INDEX idx_avatar_library_ecosystem (ecosystem_id),
    INDEX idx_avatar_library_public (is_public) WHERE is_public = true
);
```

### 4. Ecosystem Settings Addition

```sql
-- Add avatar settings to ecosystems.settings JSONB
{
  "avatars": {
    "enabled": true,
    "default_provider": "stability_ai",
    "generation_budget_per_month": 100.00,
    "generation_budget_used": 0.00,
    "allowed_file_formats": ["live2d_v4", "live2d_v3"],
    "max_file_size_mb": 50,
    "storage_provider": "minio",  -- Falls back to ecosystem storage provider
    "library_enabled": true
  }
}
```

---

## 🔌 Backend API Changes

### 1. New Endpoints: Avatar Management

#### `GET /api/agents/{agent_id}/avatar`
Get agent's current avatar configuration.

**Response**:
```json
{
  "avatar_enabled": true,
  "avatar_id": 123,
  "model_url": "https://cdn.example.com/avatars/agent-123/model.json",
  "thumbnail_url": "https://cdn.example.com/avatars/agent-123/thumbnail.png",
  "avatar_config": {
    "expressions": {...},
    "lip_sync": {...},
    "idle_animation": {...}
  },
  "processing_status": "ready"
}
```

#### `POST /api/agents/{agent_id}/avatar/upload`
Upload custom Live2D model files.

**Request** (multipart/form-data):
- `model_file`: model3.json (Live2D model)
- `texture_files[]`: Multiple texture files
- `config`: JSON configuration

**Response**:
```json
{
  "avatar_id": 123,
  "status": "processing",
  "message": "Avatar uploaded successfully. Processing will complete shortly."
}
```

#### `POST /api/agents/{agent_id}/avatar/generate`
AI-generate avatar for agent (self-design capability).

**Request**:
```json
{
  "generation_prompt": "A friendly cartoon robot with blue eyes and a warm smile",
  "provider": "stability_ai",
  "style": "anime",
  "include_agent_context": true,
  "designed_by_agent": true
}
```

**Response**:
```json
{
  "avatar_id": 124,
  "generation_job_id": "gen_abc123",
  "status": "processing",
  "estimated_completion_seconds": 120,
  "cost_estimate": 0.50
}
```

#### `GET /api/agents/{agent_id}/avatar/generate/{job_id}`
Poll generation status.

**Response**:
```json
{
  "job_id": "gen_abc123",
  "status": "completed",
  "avatar_id": 124,
  "result": {
    "image_url": "https://cdn.example.com/generations/abc123.png",
    "model_url": "https://cdn.example.com/avatars/agent-123/model.json"
  },
  "cost": 0.48
}
```

#### `POST /api/agents/{agent_id}/avatar/self-design`
Agent designs its own avatar using conversation context.

**Request**:
```json
{
  "conversation_id": 456,  // Optional: Use conversation context
  "use_persona": true,
  "style_preferences": ["anime", "professional", "friendly"],
  "approval_required": false  // If true, waits for user approval
}
```

**Response**:
```json
{
  "avatar_id": 125,
  "generation_prompt": "Based on my persona as a technical assistant, I should appear professional yet approachable...",
  "status": "pending_approval",
  "preview_url": "https://cdn.example.com/previews/xyz789.png"
}
```

#### `PUT /api/agents/{agent_id}/avatar/{avatar_id}`
Update avatar configuration.

**Request**:
```json
{
  "avatar_config": {
    "expressions": {...},
    "lip_sync": {...}
  },
  "is_active": true
}
```

#### `DELETE /api/agents/{agent_id}/avatar/{avatar_id}`
Delete avatar (soft delete if active).

#### `GET /api/ecosystems/{ecosystem_id}/avatar-library`
List ecosystem's avatar library.

**Response**:
```json
{
  "avatars": [
    {
      "id": 1,
      "name": "Default Assistant",
      "thumbnail_url": "...",
      "tags": ["professional", "neutral"],
      "usage_count": 15
    }
  ]
}
```

#### `POST /api/ecosystems/{ecosystem_id}/avatar-library/{library_id}/apply`
Apply library avatar to agent.

**Request**:
```json
{
  "agent_id": 123
}
```

### 2. Modified Endpoints

#### `POST /api/chat/agent/{agent_id}/chat` (Enhanced)
Add avatar state to streaming response.

**Streaming Events**:
```json
{"type": "avatar_expression", "expression": "thinking"}
{"type": "avatar_lip_sync", "viseme": "A", "duration_ms": 50}
{"type": "avatar_expression", "expression": "happy"}
```

---

## 🎨 Frontend Components

### 1. New Component: `Live2DAvatarCanvas`

**Location**: `frontend/src/components/avatar/Live2DAvatarCanvas.tsx`

**Purpose**: Render Live2D model with lip-sync and expressions.

**Props**:
```typescript
interface Live2DAvatarCanvasProps {
  modelUrl: string;
  textureBaseUrl: string;
  avatarConfig: AvatarConfig;
  audioStream?: MediaStream | HTMLAudioElement;
  expression?: string;
  scale?: number;
  position?: { x: number; y: number };
  onModelLoaded?: () => void;
  onError?: (error: Error) => void;
}
```

**Key Features**:
- WebGL rendering using PixiJS
- Real-time lip-sync from audio analysis
- Expression transitions with easing
- Idle animations (blinking, breathing)
- Touch/drag support for repositioning
- Performance monitoring

### 2. Enhanced Component: `VoiceModal`

**Location**: `frontend/src/components/voice/VoiceModal.tsx`

**Changes**:
```typescript
// Add state
const [avatarEnabled, setAvatarEnabled] = useState(false);
const [avatarConfig, setAvatarConfig] = useState<AvatarConfig | null>(null);

// Load avatar config
useEffect(() => {
  if (open && agentId) {
    getAgentAvatar(agentId).then(data => {
      if (data.avatar_enabled) {
        setAvatarConfig(data.avatar_config);
      }
    });
  }
}, [open, agentId]);

// Render avatar canvas
<Box sx={{ position: 'relative', height: 400, mb: 2 }}>
  {avatarEnabled && avatarConfig && (
    <Live2DAvatarCanvas
      modelUrl={avatarConfig.model_url}
      textureBaseUrl={avatarConfig.texture_url}
      avatarConfig={avatarConfig}
      audioStream={audioStream}
      expression={currentExpression}
    />
  )}
</Box>

// Toggle switch
<FormControlLabel
  control={
    <Switch
      checked={avatarEnabled}
      onChange={(e) => setAvatarEnabled(e.target.checked)}
      disabled={!avatarConfig}
    />
  }
  label="Show Avatar"
/>
```

### 3. New Component: `AvatarConfigurationTab`

**Location**: `frontend/src/components/agents/tabs/AvatarConfigurationTab.tsx`

**Purpose**: Agent avatar configuration in edit form.

**Features**:
- Upload custom Live2D model
- Select from ecosystem library
- AI-generate new avatar
- Agent self-design workflow
- Configure expressions mapping
- Configure lip-sync parameters
- Preview avatar with test audio
- Version history

**Layout**:
```typescript
<TabPanel value={selectedTab} index={4}>
  <AvatarConfigurationTab agentId={agentId} />
</TabPanel>
```

```typescript
export default function AvatarConfigurationTab({ agentId }: Props) {
  return (
    <Grid container spacing={3}>
      {/* Left Column: Avatar Preview */}
      <Grid item xs={12} md={6}>
        <Paper sx={{ p: 3 }}>
          <Typography variant="h6" gutterBottom>
            Avatar Preview
          </Typography>
          <Box sx={{ height: 400, bgcolor: 'grey.100', borderRadius: 1 }}>
            {avatarConfig && (
              <Live2DAvatarCanvas
                modelUrl={avatarConfig.model_url}
                avatarConfig={avatarConfig}
              />
            )}
          </Box>
          <Box sx={{ mt: 2, display: 'flex', gap: 1 }}>
            <Button onClick={testExpression('happy')}>Happy</Button>
            <Button onClick={testExpression('sad')}>Sad</Button>
            <Button onClick={playTestAudio}>Test Audio</Button>
          </Box>
        </Paper>
      </Grid>

      {/* Right Column: Configuration */}
      <Grid item xs={12} md={6}>
        <Stack spacing={3}>
          {/* Avatar Source */}
          <Paper sx={{ p: 3 }}>
            <Typography variant="h6" gutterBottom>
              Avatar Source
            </Typography>
            <Stack spacing={2}>
              <Button
                variant="outlined"
                startIcon={<UploadIcon />}
                component="label"
              >
                Upload Custom Model
                <input type="file" hidden onChange={handleUpload} />
              </Button>
              <Button
                variant="outlined"
                startIcon={<LibraryIcon />}
                onClick={() => setLibraryOpen(true)}
              >
                Choose from Library
              </Button>
              <Button
                variant="contained"
                startIcon={<AutoAwesomeIcon />}
                onClick={() => setGenerateOpen(true)}
              >
                AI Generate Avatar
              </Button>
              <Button
                variant="contained"
                color="secondary"
                startIcon={<SmartToyIcon />}
                onClick={handleAgentSelfDesign}
              >
                Agent Self-Design
              </Button>
            </Stack>
          </Paper>

          {/* Expression Mapping */}
          <Paper sx={{ p: 3 }}>
            <Typography variant="h6" gutterBottom>
              Expression Mapping
            </Typography>
            <ExpressionMappingForm
              expressions={avatarConfig?.expressions || {}}
              onChange={handleExpressionsChange}
            />
          </Paper>

          {/* Lip-Sync Configuration */}
          <Paper sx={{ p: 3 }}>
            <Typography variant="h6" gutterBottom>
              Lip-Sync Settings
            </Typography>
            <LipSyncConfigForm
              lipSync={avatarConfig?.lip_sync || {}}
              onChange={handleLipSyncChange}
            />
          </Paper>
        </Stack>
      </Grid>
    </Grid>
  );
}
```

### 4. New Component: `AvatarGenerationDialog`

**Location**: `frontend/src/components/avatar/AvatarGenerationDialog.tsx`

**Purpose**: UI for AI-generating avatars.

**Features**:
- Prompt input with suggestions
- Style selection (anime, realistic, cartoon)
- Include agent persona in generation
- Cost estimate
- Generation progress
- Preview and approval workflow

### 5. New Component: `AgentSelfDesignDialog`

**Location**: `frontend/src/components/avatar/AgentSelfDesignDialog.tsx`

**Purpose**: Agent self-design workflow.

**Features**:
- Agent analyzes its own persona/instructions
- Generates design prompt automatically
- Shows agent's reasoning for design choices
- Approval workflow (optional)
- Design iteration history

---

## 🤖 Agent Self-Design Capability

### Workflow

```mermaid
sequenceDiagram
    participant User
    participant Frontend
    participant API
    participant Agent
    participant ImageGen
    participant Live2DConverter
    
    User->>Frontend: Click "Agent Self-Design"
    Frontend->>API: POST /agents/{id}/avatar/self-design
    API->>Agent: Execute self-design workflow
    Agent->>Agent: Analyze persona & instructions
    Agent->>Agent: Generate avatar design prompt
    Agent->>API: Return design prompt & reasoning
    API->>User: (Optional) Request approval
    User->>API: Approve design
    API->>ImageGen: Generate character image
    ImageGen->>API: Return generated image
    API->>Live2DConverter: Convert to Live2D model
    Live2DConverter->>API: Return Live2D model
    API->>Frontend: Avatar ready
    Frontend->>User: Show new avatar
```

### Agent Self-Design System Prompt

Add to agent's system prompt when executing self-design:

```
You are designing your own visual appearance as an AI avatar. Based on your:
- Persona: "{agent.persona}"
- Role: "{agent.instructions}"
- Capabilities: {agent.capabilities}

Generate a detailed description of how you should appear visually. Consider:
1. Overall style (anime, realistic, cartoon, abstract)
2. Age/maturity level appropriate to your role
3. Clothing/appearance that reflects your function
4. Color scheme that matches your personality
5. Facial features and expressions
6. Any symbolic elements that represent your purpose

Provide:
1. A detailed visual description (2-3 paragraphs)
2. Reasoning for your design choices
3. Specific prompt for image generation (1 paragraph)

Format your response as JSON:
{
  "design_description": "...",
  "reasoning": "...",
  "generation_prompt": "...",
  "style": "anime|realistic|cartoon",
  "color_palette": ["#hex1", "#hex2", "#hex3"]
}
```

### Backend Implementation

**New Module**: `modules/services/avatar_self_design_service.py`

```python
from typing import Dict, Any, Optional
from modules.conversations.executor import GraphConversationExecutor
from modules.services.image_generation_service import ImageGenerationService
from modules.services.live2d_conversion_service import Live2DConversionService
from modules.models import Agent, AgentAvatar
import json

class AvatarSelfDesignService:
    """Service for agent self-design capability."""
    
    async def execute_self_design(
        self,
        agent: Agent,
        conversation_id: Optional[int] = None,
        user_id: Optional[int] = None,
        approval_required: bool = False
    ) -> Dict[str, Any]:
        """
        Execute agent self-design workflow.
        
        Args:
            agent: Agent to design avatar for
            conversation_id: Optional conversation for context
            user_id: User requesting the design
            approval_required: Whether to wait for user approval
            
        Returns:
            Design result with avatar_id or pending approval
        """
        # Step 1: Agent analyzes itself and generates design
        design_result = await self._generate_design_with_agent(agent, conversation_id)
        
        if approval_required:
            # Save design for approval
            return {
                "status": "pending_approval",
                "design": design_result,
                "preview_url": None  # Will be generated after approval
            }
        
        # Step 2: Generate image from design prompt
        image_url = await self._generate_avatar_image(
            design_result["generation_prompt"],
            design_result.get("style", "anime")
        )
        
        # Step 3: Convert image to Live2D model
        model_url = await self._convert_to_live2d(image_url, agent.id)
        
        # Step 4: Save avatar to database
        avatar = await self._save_avatar(
            agent_id=agent.id,
            ecosystem_id=agent.ecosystem_id,
            model_url=model_url,
            design_result=design_result,
            designed_by_agent=True
        )
        
        return {
            "status": "completed",
            "avatar_id": avatar.id,
            "design": design_result,
            "model_url": model_url
        }
    
    async def _generate_design_with_agent(
        self,
        agent: Agent,
        conversation_id: Optional[int]
    ) -> Dict[str, Any]:
        """Use agent's own LLM to generate design."""
        
        # Create a temporary conversation for self-design
        executor = GraphConversationExecutor(
            agent_id=agent.id,
            conversation_id=conversation_id,
            ecosystem_id=agent.ecosystem_id
        )
        
        # Self-design prompt
        prompt = f"""
        You are designing your own visual appearance as an AI avatar.
        
        Your Persona: {agent.persona or "Not specified"}
        Your Role: {agent.instructions or "General assistant"}
        Your Capabilities: {', '.join(agent.capabilities or [])}
        
        Generate a detailed description of how you should appear visually.
        Return ONLY valid JSON in this exact format:
        {{
          "design_description": "Detailed visual description...",
          "reasoning": "Why I chose this design...",
          "generation_prompt": "Precise prompt for image generation...",
          "style": "anime",
          "color_palette": ["#hex1", "#hex2", "#hex3"]
        }}
        """
        
        result = await executor.execute_turn(prompt)
        
        # Parse JSON response
        try:
            design = json.loads(result["content"])
            return design
        except json.JSONDecodeError:
            # Fallback: extract JSON from text
            import re
            json_match = re.search(r'\{.*\}', result["content"], re.DOTALL)
            if json_match:
                return json.loads(json_match.group())
            raise ValueError("Agent did not return valid JSON design")
    
    async def _generate_avatar_image(
        self,
        prompt: str,
        style: str
    ) -> str:
        """Generate character image using AI."""
        image_gen_service = ImageGenerationService()
        
        # Enhance prompt for avatar generation
        enhanced_prompt = f"""
        Character portrait, {style} style.
        {prompt}
        Full body or upper body shot.
        Clean background.
        Suitable for avatar use.
        High quality, detailed.
        """
        
        result = await image_gen_service.generate(
            prompt=enhanced_prompt,
            provider="stability_ai",  # Or from ecosystem settings
            size="512x512",
            style=style
        )
        
        return result["image_url"]
    
    async def _convert_to_live2d(
        self,
        image_url: str,
        agent_id: int
    ) -> str:
        """Convert image to Live2D model."""
        converter = Live2DConversionService()
        
        result = await converter.convert(
            image_url=image_url,
            agent_id=agent_id,
            auto_rigging=True,  # Automatically create face rigging
            generate_expressions=True  # Generate default expressions
        )
        
        return result["model_url"]
    
    async def _save_avatar(
        self,
        agent_id: int,
        ecosystem_id: int,
        model_url: str,
        design_result: Dict[str, Any],
        designed_by_agent: bool
    ) -> AgentAvatar:
        """Save avatar to database."""
        from modules.database import get_db_session
        
        async with get_db_session() as db:
            # Deactivate current avatar
            current = await db.query(AgentAvatar).filter(
                AgentAvatar.agent_id == agent_id,
                AgentAvatar.is_active == True
            ).first()
            if current:
                current.is_active = False
            
            # Create new avatar
            avatar = AgentAvatar(
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                model_url=model_url,
                design_type='ai_generated',
                designed_by_agent=designed_by_agent,
                generation_provider='stability_ai',
                generation_prompt=design_result.get('generation_prompt'),
                generation_config=design_result,
                avatar_config={
                    'expressions': self._generate_default_expressions(),
                    'lip_sync': self._generate_default_lip_sync(),
                    'idle_animation': {
                        'enabled': True,
                        'blink_interval_ms': 3000,
                        'breathing_speed': 1.0
                    }
                },
                is_active=True,
                processing_status='ready'
            )
            
            db.add(avatar)
            await db.commit()
            await db.refresh(avatar)
            
            return avatar
```

---

## 🔧 Multi-Tenant Configuration

### Configuration Cascade

```
System Level (Admin Ecosystem)
    ├── Default avatar generation provider
    ├── Default model version
    └── Global avatar library
         │
         ▼
Ecosystem Level
    ├── Override generation provider
    ├── Generation budget limits
    ├── Ecosystem-specific avatar library
    └── Avatar settings
         │
         ▼
Agent Level
    ├── Specific avatar configuration
    ├── Expression mappings
    └── Lip-sync parameters
```

### Ecosystem-Scoped Storage

```
/avatars/
  ├── ecosystem-1/
  │   ├── library/
  │   │   ├── avatar-001/
  │   │   │   ├── model.json
  │   │   │   ├── textures/
  │   │   │   └── thumbnail.png
  │   ├── agents/
  │   │   ├── agent-123/
  │   │   │   ├── model.json
  │   │   │   ├── textures/
  │   │   │   └── versions/
  │   │   │       ├── v1/
  │   │   │       └── v2/
  ├── ecosystem-2/
  │   ├── library/
  │   └── agents/
```

### Multi-Tenant Access Control

```python
# Check avatar access permissions
def check_avatar_access(user_id: int, agent_id: int, ecosystem_id: int) -> bool:
    """Verify user can access agent's avatar."""
    
    # Check ecosystem membership
    membership = get_user_ecosystem_membership(user_id, ecosystem_id)
    if not membership:
        return False
    
    # Check agent visibility
    agent = get_agent(agent_id)
    if agent.ecosystem_id != ecosystem_id:
        # System agents are accessible to all ecosystems
        if not agent.is_platform_agent:
            return False
    
    return True
```

---

## 📊 Cost and Resource Management

### Generation Budget Tracking

```python
class AvatarGenerationCost(Base):
    """Track avatar generation costs per ecosystem."""
    __tablename__ = "avatar_generation_costs"
    
    id = Column(Integer, primary_key=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    
    provider = Column(String(50), nullable=False)
    operation = Column(String(50), nullable=False)  # 'image_gen', 'model_conversion'
    cost_usd = Column(Numeric(10, 4), nullable=False)
    
    generation_params = Column(JSONB, default={})
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
```

### Budget Enforcement

```python
async def check_generation_budget(ecosystem_id: int, estimated_cost: float) -> bool:
    """Check if ecosystem has budget for generation."""
    
    from modules.database import get_db_session
    
    async with get_db_session() as db:
        ecosystem = await db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        
        settings = ecosystem.settings or {}
        avatar_settings = settings.get('avatars', {})
        
        monthly_budget = avatar_settings.get('generation_budget_per_month', 100.0)
        used_budget = avatar_settings.get('generation_budget_used', 0.0)
        
        if (used_budget + estimated_cost) > monthly_budget:
            return False
        
        return True
```

---

## 🚀 Implementation Phases

### Phase 1: Foundation (Week 1-2)
- ✅ Database schema implementation
- ✅ Storage provider integration for avatar files
- ✅ Basic API endpoints for avatar CRUD
- ✅ Frontend: `Live2DAvatarCanvas` component (basic rendering)

### Phase 2: Integration (Week 3-4)
- ✅ Enhance `VoiceModal` with avatar display
- ✅ Add avatar toggle to voice chat
- ✅ Implement lip-sync from TTS audio
- ✅ Basic expression system

### Phase 3: Configuration (Week 5-6)
- ✅ `AvatarConfigurationTab` in agent edit form
- ✅ Upload custom Live2D models
- ✅ Ecosystem avatar library
- ✅ Expression and lip-sync configuration UI

### Phase 4: AI Generation (Week 7-8)
- ✅ Integrate image generation providers
- ✅ Live2D model conversion pipeline
- ✅ `AvatarGenerationDialog` component
- ✅ Cost tracking and budget enforcement

### Phase 5: Agent Self-Design (Week 9-10)
- ✅ `AvatarSelfDesignService` implementation
- ✅ Agent self-analysis workflow
- ✅ `AgentSelfDesignDialog` component
- ✅ Approval workflow
- ✅ Design iteration history

### Phase 6: Polish & Optimization (Week 11-12)
- ✅ Performance optimization (lazy loading, caching)
- ✅ Advanced expressions (tied to conversation sentiment)
- ✅ Idle animations
- ✅ Mobile optimization
- ✅ Documentation and testing

---

## 🔐 Security Considerations

### File Upload Security
```python
ALLOWED_LIVE2D_EXTENSIONS = {'.json', '.moc3', '.png', '.jpg', '.jpeg'}
MAX_MODEL_SIZE_MB = 50
MAX_TEXTURE_SIZE_MB = 10

def validate_live2d_upload(file: UploadFile) -> bool:
    """Validate Live2D file uploads."""
    
    # Check file extension
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in ALLOWED_LIVE2D_EXTENSIONS:
        raise ValueError(f"Invalid file type: {ext}")
    
    # Check file size
    file.file.seek(0, 2)  # Seek to end
    size_mb = file.file.tell() / (1024 * 1024)
    file.file.seek(0)  # Reset
    
    if file.filename.endswith('.json') and size_mb > MAX_MODEL_SIZE_MB:
        raise ValueError(f"Model file too large: {size_mb:.2f}MB")
    
    if ext in {'.png', '.jpg', '.jpeg'} and size_mb > MAX_TEXTURE_SIZE_MB:
        raise ValueError(f"Texture file too large: {size_mb:.2f}MB")
    
    # Validate JSON structure (for model.json files)
    if ext == '.json':
        try:
            content = file.file.read()
            data = json.loads(content)
            file.file.seek(0)
            
            # Check required Live2D fields
            if 'Version' not in data or 'FileReferences' not in data:
                raise ValueError("Invalid Live2D model.json structure")
        except json.JSONDecodeError:
            raise ValueError("Invalid JSON file")
    
    return True
```

### Access Control
- Avatar files stored with ecosystem-specific paths
- Signed URLs for avatar model downloads (S3 presigned URLs)
- Rate limiting on AI generation endpoints
- User permissions checked before allowing agent self-design

---

## 📈 Analytics & Monitoring

### Metrics to Track

```python
class AvatarAnalytics(Base):
    """Track avatar usage and performance."""
    __tablename__ = "avatar_analytics"
    
    id = Column(Integer, primary_key=True)
    agent_id = Column(Integer, ForeignKey("agents.id"))
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"))
    
    # Usage metrics
    total_views = Column(Integer, default=0)
    total_voice_sessions = Column(Integer, default=0)
    avg_session_duration_seconds = Column(Float, default=0.0)
    
    # Performance metrics
    avg_load_time_ms = Column(Float, default=0.0)
    avg_fps = Column(Float, default=0.0)
    
    # User engagement
    avatar_enabled_percentage = Column(Float, default=0.0)  # % of sessions with avatar enabled
    
    date = Column(Date, nullable=False)
    
    INDEX idx_avatar_analytics_date (date)
```

### Monitoring Dashboard

Track:
- Avatar load performance
- Generation costs per ecosystem
- Most popular library avatars
- Agent self-design success rate
- User engagement with avatars

---

## 🧪 Testing Strategy

### Unit Tests
- Avatar configuration validation
- Expression mapping logic
- Lip-sync timing calculations
- Cost calculation

### Integration Tests
- Avatar upload and storage
- AI generation workflow
- Agent self-design workflow
- Multi-tenant access control

### E2E Tests
- Complete voice chat with avatar
- Agent creates avatar for itself
- User customizes agent avatar
- Avatar library usage

### Performance Tests
- Avatar loading time
- WebGL rendering performance
- Memory usage with multiple avatars
- Mobile device compatibility

---

## 📚 Documentation Requirements

### User Documentation
- How to enable avatar for agent
- Uploading custom Live2D models
- Using the avatar library
- AI-generating avatars
- Agent self-design feature

### Developer Documentation
- Live2D integration guide
- Adding new expression types
- Customizing lip-sync algorithm
- Extending avatar generation providers

### API Documentation
- All new endpoints with examples
- WebSocket events for real-time avatar updates
- Avatar configuration schema

---

## 🎯 Success Metrics

### Technical Metrics
- ✅ Avatar load time < 3 seconds
- ✅ Smooth animation at 30+ FPS
- ✅ Lip-sync latency < 100ms
- ✅ Mobile compatibility (iOS/Android)

### User Metrics
- 📊 % of agents with avatars enabled
- 📊 % of voice sessions using avatars
- 📊 Agent self-design adoption rate
- 📊 User satisfaction ratings

### Business Metrics
- 💰 Avatar generation costs per ecosystem
- 💰 Average cost per avatar generation
- 📈 Increase in voice chat engagement
- 📈 Feature adoption by ecosystem

---

## 🔗 Related Documentation

- **Voice Chat**: `docs/features/VOICE_CHAT_IMPLEMENTATION.md`
- **Agent System**: `docs/architecture/modules/api/agents.md`
- **Provider Pattern**: `docs/architecture/PROVIDER_PATTERN.md`
- **Multi-Tenancy**: `docs/architecture/MULTI_TENANT_ARCHITECTURE.md`
- **Storage Providers**: `docs/architecture/modules/providers/storage.md`

---

## 📝 Notes

### Live2D Model Requirements
- Models must be Cubism SDK 4.0+ compatible
- Recommended polygon count: < 10,000
- Texture resolution: 512x512 or 1024x1024
- Expressions: Minimum 5 (neutral, happy, sad, angry, surprised)
- Mouth parameters: A, E, I, O, U for lip-sync

### Alternative Approaches Considered
1. **VRM instead of Live2D**: More open standard, but less expressive
2. **3D avatars instead of 2D**: Higher performance cost, overkill for chat
3. **Animated GIFs**: Too simple, no lip-sync capability
4. **Ready Player Me**: Good option, but less customization

### Future Enhancements
- Real-time facial expression detection from user webcam
- Emotion-aware expressions (analyze conversation sentiment)
- Gesture system (waving, nodding, pointing)
- Background customization
- Avatar accessories/clothing system
- Multi-avatar group chat (multiple agents visible)
- VRM format support

---

**Next Steps**:
1. Review and approve this implementation plan
2. Create database migration for schema changes
3. Set up Live2D development environment
4. Begin Phase 1 implementation

