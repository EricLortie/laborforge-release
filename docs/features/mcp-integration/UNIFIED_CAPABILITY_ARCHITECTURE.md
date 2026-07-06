# Unified Capability Architecture: MCP + Traditional Providers

## The Unification Principle

**User-facing capabilities** (like video generation) should work **identically** regardless of implementation method:
- HeyGen (MCP server)
- Google Video API (traditional provider)
- Runway (traditional provider)
- D-ID (traditional provider)

All should:
✅ Appear in Settings > Model Configuration under "Video Generation" capability  
✅ Be selectable as the ecosystem's video provider  
✅ Enable the same UI (video button, player, cost dashboard)  
✅ Follow the same configuration flow

---

## Current Architecture Pattern (Voice)

This already exists for voice providers:

```
Settings > Model Configuration > "Voice Model (TTS)"

Dropdown shows:
├─ ElevenLabs (traditional provider)
├─ OpenAI (traditional provider)
├─ Deepgram (traditional provider)
└─ [Future: Voice MCP servers if they exist]

All enable: Voice button in chat, audio playback
```

**Key Point**: Users don't care HOW it's implemented, just that it works.

---

## Proposed Architecture (Video)

```
Settings > Model Configuration > "Video Generation"

Dropdown should show:
├─ HeyGen (via MCP)           ← Implementation: MCP server
├─ Google Video API           ← Implementation: Traditional provider
├─ Runway Gen-4               ← Implementation: Traditional provider
└─ D-ID Avatars              ← Implementation: Traditional provider

All enable: Video button in chat, video player, cost tracking
```

---

## Unified Capability Detection

### Backend: Capability Registry

```python
# modules/capabilities/video_generation.py

class VideoCapabilityRegistry:
    """Unified registry for all video generation providers"""
    
    def get_available_providers(self, ecosystem_id: int) -> List[VideoProvider]:
        """Get ALL video providers (MCP + traditional)"""
        providers = []
        
        # 1. Check MCP servers with video capability
        mcp_video_servers = self._get_mcp_video_servers(ecosystem_id)
        for server in mcp_video_servers:
            if self._is_configured(server, ecosystem_id):
                providers.append({
                    "provider_id": f"mcp_{server.id}",
                    "provider_name": server.display_name,
                    "provider_type": "mcp",
                    "capability": "video_generation",
                    "configured": True,
                    "implementation": "mcp_server",
                    "server_instance_id": server.id
                })
        
        # 2. Check traditional providers with video capability
        traditional_providers = self._get_traditional_video_providers()
        for provider in traditional_providers:
            if self._is_configured_traditional(provider, ecosystem_id):
                providers.append({
                    "provider_id": provider.name,
                    "provider_name": provider.display_name,
                    "provider_type": "traditional",
                    "capability": "video_generation",
                    "configured": True,
                    "implementation": "python_module",
                    "module_path": provider.module_path
                })
        
        return providers
    
    def _get_mcp_video_servers(self, ecosystem_id: int):
        """Find MCP servers with video generation capability"""
        return db.query(MCPServerInstance).join(MCPServerDefinition).filter(
            or_(
                MCPServerInstance.ecosystem_id == ecosystem_id,
                MCPServerInstance.ecosystem_id == None  # Platform-wide
            ),
            MCPServerInstance.enabled == True,
            # Check capability_metadata for video_generation
            MCPServerDefinition.capability_metadata['type'].astext == 'video_generation'
        ).all()
    
    def _get_traditional_video_providers(self):
        """Find traditional providers with video capability"""
        # From provider_configs.yaml
        return [
            p for p in load_provider_configs() 
            if p.get('capabilities', {}).get('video_generation')
        ]
```

### Provider Config YAML (Unified)

```yaml
# imports/system/provider_configs.yaml

# Traditional provider example
google_video:
  client_class: "modules.providers.google_video:Client"
  display_name: "Google Video Generation"
  provider_type: "video"
  api_key_env: "GOOGLE_API_KEY"
  capabilities:
    video_generation: true
    text_to_video: true
    avatar_generation: false
  config_data:
    model_version: "veo-2"
    default_resolution: "1080p"
  is_enabled: false
  priority: 100

runway:
  client_class: "modules.providers.runway:Client"
  display_name: "Runway Gen-4"
  provider_type: "video"
  api_key_env: "RUNWAY_API_KEY"
  capabilities:
    video_generation: true
    text_to_video: true
    image_to_video: true
    avatar_generation: false
  is_enabled: false
  priority: 101
```

### MCP Server Definition (Unified)

```yaml
# imports/system/mcp_server_definitions.yaml

heygen:
  display_name: "HeyGen Video Generation"
  transport_type: "streamable-http"
  scope: "ecosystem"
  is_official: true
  required_secrets: [HEYGEN_API_KEY]
  
  # Marks this as a video generation capability
  capability_metadata:
    type: "video_generation"
    capabilities:
      video_generation: true
      text_to_video: true
      avatar_generation: true
      voice_to_avatar: true
    ui_integration:
      enabled: true
      conditional: true  # Show UI only if configured
      components: ["video_player", "cost_dashboard"]
    cost_tracking:
      enabled: true
      unit: "video"
```

---

## Model Configuration Tab Integration

### Current (Voice Example)

```typescript
// Settings > Model Configuration > Voice Model selector

const { data: voiceProviders } = useQuery({
  queryKey: ['providers', 'voice'],
  queryFn: () => api.get('/api/providers?capability=voice_synthesis')
});

// Shows: ElevenLabs, OpenAI, Deepgram (all traditional)
```

### New (Video - Unified)

```typescript
// Settings > Model Configuration > Video Generation selector

const { data: videoProviders } = useQuery({
  queryKey: ['providers', 'video'],
  queryFn: () => api.get('/api/capabilities/video-generation/providers')
  // Returns BOTH MCP and traditional providers
});

// Shows:
// - HeyGen (MCP)
// - Google Video (traditional)
// - Runway (traditional)
// - D-ID (traditional)

<CapabilityModelSelector
  capability="video_generation"
  label="Video Generation Provider"
  providers={videoProviders}  // Mixed: MCP + traditional
  value={selectedVideoProvider}
  onChange={handleVideoProviderChange}
/>
```

---

## Backend API Endpoint

```python
# modules/api/capabilities.py

@router.get("/capabilities/video-generation/providers")
async def get_video_providers(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db)
):
    """
    Get ALL video generation providers (MCP + traditional).
    Returns unified list for Model Configuration UI.
    """
    registry = VideoCapabilityRegistry(db)
    providers = registry.get_available_providers(ecosystem_id)
    
    return {
        "capability": "video_generation",
        "providers": providers,
        "selected": get_ecosystem_video_provider(ecosystem_id, db)
    }


@router.post("/capabilities/video-generation/configure")
async def configure_video_provider(
    config: VideoProviderConfig,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db)
):
    """
    Configure video provider for ecosystem.
    Works for both MCP and traditional providers.
    """
    if config.provider_type == "mcp":
        # Configure MCP server
        return configure_mcp_video_provider(config, ecosystem_id, db)
    else:
        # Configure traditional provider
        return configure_traditional_video_provider(config, ecosystem_id, db)
```

---

## Ecosystem Settings (Unified Storage)

```python
# Ecosystem.settings structure

{
  "default_models": {
    "text_generation": "gpt-4",
    "embedding": "text-embedding-3-large",
    "voice_synthesis": "elevenlabs",
    
    # NEW: Video generation (works for both MCP and traditional)
    "video_generation": {
      "provider": "mcp_heygen",  # or "google_video" or "runway"
      "provider_type": "mcp",    # or "traditional"
      "model": "default",         # Provider-specific model
      
      # If MCP
      "mcp_server_instance_id": 5,
      
      # If traditional
      "module_path": "modules.providers.google_video",
      
      # Common config
      "config": {
        "default_avatar": "professional_male",
        "default_voice": "en-US-Neural",
        "quality": "1080p"
      }
    }
  },
  
  "provider_configs": {
    # Traditional providers
    "google_video": {
      "api_key": "...",
      "enabled": true
    },
    
    # MCP servers are in separate table, referenced by ID
  }
}
```

---

## Frontend Capability Hook (Unified)

```typescript
// frontend/src/hooks/useVideoCapability.ts

export function useVideoCapability() {
  const { ecosystemId } = useEcosystem();
  
  // Fetch ecosystem's video provider configuration
  const { data: videoConfig } = useQuery({
    queryKey: ['capability', 'video', ecosystemId],
    queryFn: async () => {
      const response = await api.get(`/api/capabilities/video-generation`);
      return response.data;
    }
  });
  
  // Check if ANY video provider is configured
  const isConfigured = videoConfig?.provider !== null;
  const providerName = videoConfig?.provider_name;
  const providerType = videoConfig?.provider_type; // "mcp" or "traditional"
  
  return {
    enabled: isConfigured,
    provider: providerName,
    type: providerType,
    // Frontend doesn't care about implementation details
  };
}

// Usage in Chat UI
function ChatInput() {
  const { enabled: videoEnabled } = useVideoCapability();
  
  return (
    <Box>
      <TextField {...} />
      
      {/* Show video button if ANY provider configured */}
      {videoEnabled && (
        <IconButton onClick={handleVideoRequest}>
          <VideoIcon />
        </IconButton>
      )}
    </Box>
  );
}
```

---

## Agent Video Generation (Unified Execution)

```python
# modules/agents/video_execution.py

async def generate_video(
    ecosystem_id: int,
    text: str,
    agent_id: int,
    **kwargs
) -> VideoResult:
    """
    Generate video using configured provider.
    Automatically routes to MCP or traditional based on ecosystem config.
    """
    # Get ecosystem's video provider config
    video_config = get_ecosystem_capability_config(ecosystem_id, "video_generation")
    
    if not video_config:
        raise ValueError("No video provider configured for this ecosystem")
    
    provider_type = video_config["provider_type"]
    
    if provider_type == "mcp":
        # Route to MCP server
        return await generate_video_via_mcp(
            mcp_server_id=video_config["mcp_server_instance_id"],
            text=text,
            agent_id=agent_id,
            **kwargs
        )
    else:
        # Route to traditional provider
        provider_module = importlib.import_module(video_config["module_path"])
        client = provider_module.Client(
            api_key=video_config["api_key"],
            **video_config.get("config", {})
        )
        return await client.generate_video(text=text, **kwargs)


async def generate_video_via_mcp(
    mcp_server_id: int,
    text: str,
    agent_id: int,
    **kwargs
) -> VideoResult:
    """Generate video via MCP server"""
    from modules.mcp.client_manager import get_mcp_client_manager
    
    client_manager = get_mcp_client_manager()
    
    result = await client_manager.call_tool(
        server_id=mcp_server_id,
        tool_name="create_video",
        arguments={
            "text": text,
            "avatar_id": kwargs.get("avatar_id"),
            "voice_id": kwargs.get("voice_id")
        }
    )
    
    # Poll for completion
    video_id = result["content"][0]["text"]  # Extract video ID
    video_url = await poll_video_status(mcp_server_id, video_id)
    
    return VideoResult(
        video_id=video_id,
        video_url=video_url,
        provider="mcp",
        mcp_server_id=mcp_server_id
    )
```

---

## Cost Tracking (Unified)

```python
# modules/costs/video_tracking.py

def log_video_generation_cost(
    ecosystem_id: int,
    agent_id: int,
    provider: str,
    provider_type: str,  # "mcp" or "traditional"
    video_duration: int,
    estimated_cost: float
):
    """
    Log video cost regardless of implementation.
    Works for both MCP and traditional providers.
    """
    cost_record = VideoGenerationCost(
        ecosystem_id=ecosystem_id,
        agent_id=agent_id,
        provider=provider,
        provider_type=provider_type,
        duration_seconds=video_duration,
        estimated_cost=estimated_cost,
        timestamp=datetime.utcnow()
    )
    db.add(cost_record)
    db.commit()
    
    # If MCP, also log in mcp_tool_call_logs
    if provider_type == "mcp":
        log_mcp_tool_call(...)
```

---

## Comparison: Before vs After

### Before (Siloed)
```
MCP Servers (Settings > MCP Servers)
├─ HeyGen (configure here)
└─ Different UI flow

Traditional Providers (Settings > Provider Configuration)
├─ Google Video (configure here)
└─ Different UI flow

Model Configuration
├─ No video section
└─ Users confused about where to configure video
```

### After (Unified)
```
Model Configuration (Settings > Model Configuration)
├─ Video Generation dropdown:
│   ├─ HeyGen (MCP)         ← Implementation transparent
│   ├─ Google Video (code)  ← Implementation transparent
│   ├─ Runway (code)        ← Implementation transparent
│   └─ D-ID (code)          ← Implementation transparent
└─ Select one, UI works the same

Backend automatically routes to MCP or traditional provider
Frontend doesn't care about implementation
Cost tracking unified
```

---

## Implementation Checklist

### Backend
- [ ] Create `modules/capabilities/video_generation.py` (unified registry)
- [ ] Add `capability_metadata` to `MCPServerDefinition` schema
- [ ] Create `/api/capabilities/video-generation/providers` endpoint
- [ ] Implement unified provider detection (MCP + traditional)
- [ ] Create video provider configuration endpoint
- [ ] Implement routing logic (MCP vs traditional)
- [ ] Unified cost tracking

### Frontend
- [ ] Create `useVideoCapability()` hook
- [ ] Add "Video Generation" to Model Configuration tab
- [ ] Implement `CapabilityModelSelector` for video (shows all providers)
- [ ] Conditional video button in chat (if ANY provider configured)
- [ ] Video player component (works for all providers)
- [ ] Unified cost dashboard (shows MCP + traditional costs)

### Database
- [ ] Add `capability_metadata` column to `mcp_server_definitions`
- [ ] Migration script
- [ ] Update HeyGen MCP definition with capability metadata

### Configuration
- [ ] Update `provider_configs.yaml` with video provider capabilities
- [ ] Update `mcp_server_definitions.yaml` with HeyGen capability metadata
- [ ] Document unified capability model

---

## Key Insight: Abstraction Layer

```
User Layer (Frontend):
  "I want to generate videos"
  ↓
Capability Layer (Abstract):
  "What video providers are available?"
  ↓
Implementation Layer (Hidden):
  ├─ MCP Server (HeyGen)
  └─ Traditional Provider (Google/Runway)
  ↓
Execution Layer (Automatic):
  Route to correct implementation
  ↓
Result Layer (Unified):
  Video URL + metadata
```

**The user experience is identical regardless of implementation.**

---

## Example User Flow (Unified)

### Admin Configuration
```
1. Admin goes to: Settings > Model Configuration
2. Sees: "Video Generation" capability
3. Dropdown shows:
   - HeyGen (MCP)
   - Google Video API
   - Runway Gen-4
4. Selects "HeyGen"
5. Enters API key
6. Saves

[Backend automatically detects HeyGen is MCP, configures appropriately]
```

### User Video Generation
```
1. User opens chat with agent
2. Sees video button (enabled because HeyGen configured)
3. Clicks video button
4. Types: "Create a video saying hello"
5. Agent generates video
6. Video player appears in chat

[User has no idea HeyGen is MCP vs traditional - it just works]
```

### Admin Cost Tracking
```
1. Admin goes to: Settings > Video Generation > Cost Dashboard
2. Sees unified costs:
   - HeyGen videos: $45.30 (57 videos)
   - Google videos: $0 (0 videos, not configured)
   - Total: $45.30

[Dashboard shows all providers, regardless of implementation]
```

---

## Conclusion

**The implementation method (MCP vs traditional provider) should be completely transparent:**

1. ✅ **Unified configuration** - Model Configuration tab for all video providers
2. ✅ **Unified UI** - Same video button, player, cost dashboard
3. ✅ **Unified execution** - Backend routes automatically
4. ✅ **Unified costs** - Single tracking system
5. ✅ **Unified UX** - Users don't know or care about implementation

**This is exactly how voice providers work today** - ElevenLabs, OpenAI, Deepgram all appear in Model Configuration, all enable voice UI, implementation is hidden.

**HeyGen via MCP** should work the **exact same way from the user's perspective** as **Google Video via traditional provider**.

The only difference is in the backend plumbing - but that's our problem, not the user's.

