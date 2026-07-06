# Video Provider + MCP Integration Development Roadmap

## Executive Summary

This roadmap integrates video generation capabilities (starting with HeyGen MCP) into LaborForge following the **exact same patterns** as existing model providers (LLM, voice, embedding). The architecture makes MCP integration **reusable for all future providers**, not just video.

**Core Principle**: Users configure capabilities, not implementations. Whether a provider uses MCP or traditional code is transparent.

---

## Architecture Overview

### Existing Provider Pattern (Voice Example)

```
Provider Registration:
  imports/system/provider_configs.yaml → Database → API → Frontend
    
Capability Registration:
  ProviderCapabilities → CapabilityModelSelector → Model Configuration Tab
  
Runtime:
  Agent needs voice → Resolve provider → Create client → Execute
```

### New: Unified Provider System (MCP + Traditional)

```
Provider Sources:
  ├─ Traditional: provider_configs.yaml (Python modules)
  └─ MCP: mcp_server_definitions.yaml + MCPServerInstance (external servers)
  
Unified Registry:
  VideoCapabilityRegistry → Merges both sources → Single provider list
  
Frontend:
  CapabilityModelSelector shows ALL video providers (transparent)
  
Runtime:
  Auto-route to MCP or traditional based on provider type
```

---

## Phase 1: Foundation (Backend Infrastructure)

### 1.1 Database Schema Extension

**Goal**: Add capability metadata to MCP server definitions

**Files**:
- `alembic/versions/[new]_add_mcp_capability_metadata.py`

**Changes**:
```python
# Add to MCPServerDefinition
capability_metadata = Column(JSON, nullable=True)

# Structure:
# {
#   "type": "video_generation" | "audio_synthesis" | "tool",
#   "capabilities": {
#     "video_generation": true,
#     "text_to_video": true,
#     "avatar_generation": true
#   },
#   "ui_integration": {
#     "enabled": true,
#     "conditional": true,  # Show UI only if configured
#     "components": ["video_player", "cost_dashboard"]
#   },
#   "cost_tracking": { "enabled": true, "unit": "video" }
# }
```

**Implementation**:
1. Create migration adding `capability_metadata` column
2. No breaking changes (nullable, defaults to null)
3. Existing MCP servers continue working

**Deliverables**:
- [ ] Migration script
- [ ] Test migration on dev database
- [ ] Documentation of new schema field

---

### 1.2 Extend ProviderCapabilities for Video

**Goal**: Add video-specific capabilities to provider system

**Files**:
- `modules/providers/capabilities.py`

**Changes**:
```python
class ProviderCapabilities(BaseModel):
    # ... existing fields ...
    
    # Video capabilities (NEW)
    video_generation: bool = False
    text_to_video: bool = False
    image_to_video: bool = False
    avatar_generation: bool = False
    voice_to_avatar: bool = False
    video_models: List[str] = Field(default_factory=list)
    max_video_length: Optional[int] = None  # seconds
    supported_resolutions: List[str] = Field(default_factory=list)
```

**Implementation**:
1. Add video fields to `ProviderCapabilities`
2. Update serialization/deserialization
3. Add video capability validators

**Deliverables**:
- [ ] Extended capabilities model
- [ ] Unit tests for new fields
- [ ] Documentation

---

### 1.3 Unified Capability Registry

**Goal**: Create single registry that discovers both MCP and traditional video providers

**Files**:
- `modules/capabilities/video_generation.py` (NEW)
- `modules/capabilities/__init__.py` (NEW)

**Implementation**:
```python
# modules/capabilities/video_generation.py

class VideoCapabilityRegistry:
    """Unified registry for all video generation providers"""
    
    def __init__(self, db: Session):
        self.db = db
        self.config_manager = CascadingConfigManager()
    
    def get_available_providers(self, ecosystem_id: int) -> List[VideoProvider]:
        """
        Get ALL video providers (MCP + traditional).
        Returns unified list for Model Configuration UI.
        """
        providers = []
        
        # 1. Find MCP servers with video capability
        mcp_providers = self._discover_mcp_video_providers(ecosystem_id)
        providers.extend(mcp_providers)
        
        # 2. Find traditional providers with video capability
        traditional_providers = self._discover_traditional_video_providers()
        providers.extend(traditional_providers)
        
        return providers
    
    def _discover_mcp_video_providers(self, ecosystem_id: int):
        """Find MCP servers marked as video providers"""
        instances = self.db.query(MCPServerInstance).join(
            MCPServerDefinition
        ).filter(
            or_(
                MCPServerInstance.ecosystem_id == ecosystem_id,
                MCPServerInstance.ecosystem_id == None  # Platform-wide
            ),
            MCPServerInstance.enabled == True,
            # Check capability_metadata
            MCPServerDefinition.capability_metadata['type'].astext.in_([
                'video_generation', 'avatar_generation'
            ])
        ).all()
        
        providers = []
        for instance in instances:
            if self._is_configured(instance, ecosystem_id):
                providers.append({
                    "provider_id": f"mcp_{instance.id}",
                    "provider_name": instance.definition.display_name,
                    "provider_type": "mcp",
                    "implementation_type": "mcp_server",
                    "capability": "video_generation",
                    "mcp_server_instance_id": instance.id,
                    "capabilities": instance.definition.capability_metadata.get("capabilities", {}),
                    "configured": True,
                    "display_name": instance.definition.display_name,
                    "description": instance.definition.description
                })
        
        return providers
    
    def _discover_traditional_video_providers(self):
        """Find traditional providers with video capabilities"""
        # Load from provider_configs.yaml
        providers_data = self.config_manager.load_provider_configs()
        
        video_providers = []
        for provider_name, config in providers_data.items():
            capabilities = config.get("capabilities", {})
            if capabilities.get("video_generation"):
                video_providers.append({
                    "provider_id": provider_name,
                    "provider_name": config.get("display_name", provider_name),
                    "provider_type": "traditional",
                    "implementation_type": "python_module",
                    "capability": "video_generation",
                    "module_path": config.get("client_class"),
                    "capabilities": capabilities,
                    "configured": self._is_traditional_configured(provider_name),
                    "display_name": config.get("display_name"),
                    "description": config.get("description", "")
                })
        
        return video_providers
    
    def _is_configured(self, mcp_instance: MCPServerInstance, ecosystem_id: int) -> bool:
        """Check if MCP server is configured with required secrets"""
        required_secrets = mcp_instance.definition.required_secrets or []
        if not required_secrets:
            return True  # No secrets required
        
        # Check if secrets are present
        instance_secrets = mcp_instance.secrets or {}
        return all(instance_secrets.get(key) for key in required_secrets)
    
    def _is_traditional_configured(self, provider_name: str) -> bool:
        """Check if traditional provider has API key configured"""
        # Check ecosystem settings for API key
        settings = self.config_manager.get_ecosystem_provider_config(1, provider_name)
        return bool(settings.get("api_key"))


def get_video_capability_registry(db: Session) -> VideoCapabilityRegistry:
    """Get video capability registry instance"""
    return VideoCapabilityRegistry(db)
```

**Deliverables**:
- [ ] VideoCapabilityRegistry class
- [ ] MCP provider discovery
- [ ] Traditional provider discovery
- [ ] Configuration checking
- [ ] Unit tests
- [ ] Integration tests

---

### 1.4 API Endpoints for Capability Management

**Goal**: Create REST API for unified provider discovery

**Files**:
- `modules/api/capabilities.py` (NEW)

**Implementation**:
```python
# modules/api/capabilities.py

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from modules.database import get_db_session
from modules.api.auth import current_active_user
from modules.capabilities.video_generation import get_video_capability_registry
from typing import List, Dict, Any

router = APIRouter(prefix="/capabilities", tags=["capabilities"])


@router.get("/video-generation/providers")
async def get_video_providers(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """
    Get ALL video generation providers (MCP + traditional).
    Returns unified list for Model Configuration UI.
    """
    registry = get_video_capability_registry(db)
    providers = registry.get_available_providers(ecosystem_id)
    
    # Get current selection
    from modules.cascading_config import CascadingConfigManager
    config_manager = CascadingConfigManager()
    settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
    selected_provider = settings.get("default_models", {}).get("video_generation", {}).get("provider")
    
    return {
        "capability": "video_generation",
        "providers": providers,
        "selected": selected_provider
    }


@router.post("/video-generation/configure")
async def configure_video_provider(
    config: Dict[str, Any],
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """
    Configure video provider for ecosystem.
    Works for both MCP and traditional providers.
    """
    provider_id = config.get("provider_id")
    provider_type = config.get("provider_type")
    
    if provider_type == "mcp":
        # MCP provider - store reference to server instance
        return await _configure_mcp_video_provider(config, ecosystem_id, db)
    else:
        # Traditional provider - store in provider_configs
        return await _configure_traditional_video_provider(config, ecosystem_id, db)


async def _configure_mcp_video_provider(config: Dict, ecosystem_id: int, db: Session):
    """Configure MCP video provider"""
    from modules.models import Ecosystem
    
    ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    
    # Update ecosystem settings
    settings = ecosystem.settings or {}
    if "default_models" not in settings:
        settings["default_models"] = {}
    
    settings["default_models"]["video_generation"] = {
        "provider": config["provider_id"],
        "provider_type": "mcp",
        "mcp_server_instance_id": config["mcp_server_instance_id"],
        "model": config.get("model", "default"),
        "config": config.get("config", {})
    }
    
    ecosystem.settings = settings
    db.commit()
    
    return {"success": True, "provider": config["provider_id"]}


async def _configure_traditional_video_provider(config: Dict, ecosystem_id: int, db: Session):
    """Configure traditional video provider"""
    from modules.models import Ecosystem
    
    ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    
    # Update ecosystem settings
    settings = ecosystem.settings or {}
    if "default_models" not in settings:
        settings["default_models"] = {}
    
    settings["default_models"]["video_generation"] = {
        "provider": config["provider_id"],
        "provider_type": "traditional",
        "module_path": config["module_path"],
        "model": config.get("model", "default"),
        "config": config.get("config", {})
    }
    
    # Store API key in provider_configs if provided
    if config.get("api_key"):
        if "provider_configs" not in settings:
            settings["provider_configs"] = {}
        settings["provider_configs"][config["provider_id"]] = {
            "api_key": config["api_key"],
            "enabled": True
        }
    
    ecosystem.settings = settings
    db.commit()
    
    return {"success": True, "provider": config["provider_id"]}


@router.get("/{capability}/providers")
async def get_capability_providers(
    capability: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """
    Generic capability provider endpoint.
    Routes to specific capability registries.
    """
    if capability == "video_generation":
        return await get_video_providers(ecosystem_id, db, user)
    else:
        # Future: audio_synthesis, image_generation, etc.
        raise HTTPException(status_code=404, detail=f"Capability {capability} not supported")
```

**Deliverables**:
- [ ] Capabilities API router
- [ ] Video provider discovery endpoint
- [ ] Video provider configuration endpoint
- [ ] Generic capability endpoint (extensible)
- [ ] API documentation
- [ ] Integration tests

---

### 1.5 HeyGen MCP Server Definition

**Goal**: Define HeyGen as a video capability MCP server

**Files**:
- `imports/system/mcp_server_definitions.yaml`

**Implementation**:
```yaml
# imports/system/mcp_server_definitions.yaml

mcp_servers:
  heygen:
    display_name: "HeyGen Video Generation"
    description: "AI avatar video generation with HeyGen's official MCP server"
    transport_type: "streamable-http"
    scope: "ecosystem"
    is_official: true
    is_internal: false
    required_secrets:
      - HEYGEN_API_KEY
    
    config_schema:
      type: "object"
      properties:
        api_key:
          type: "string"
          description: "HeyGen API key"
        region:
          type: "string"
          enum: ["us", "eu", "asia"]
          default: "us"
    
    default_permissions:
      permission_level: "read"
      rate_limit_per_minute: 10
    
    # NEW: Capability metadata
    capability_metadata:
      type: "video_generation"
      
      # Provider capabilities
      capabilities:
        video_generation: true
        text_to_video: true
        avatar_generation: true
        voice_to_avatar: true
        supports_multiple_voices: true
        max_video_length: 300  # 5 minutes
        supported_resolutions: ["720p", "1080p"]
      
      # UI integration requirements
      ui_integration:
        enabled: true
        conditional: true  # Show UI only if ecosystem configured
        components:
          - name: "video_player"
            location: "chat_message"
            required: true
          - name: "video_button"
            location: "chat_input"
            required: true
          - name: "cost_dashboard"
            location: "settings_video"
            required: false
          - name: "avatar_library"
            location: "settings_video"
            required: false
      
      # Cost tracking configuration
      cost_tracking:
        enabled: true
        unit: "video"
        estimated_cost_per_unit: 0.50
        pricing_tiers:
          - name: "standard"
            cost_per_second: 0.02
          - name: "premium"
            cost_per_second: 0.05
      
      # Library/asset management
      library_ui:
        enabled: true
        asset_types: ["avatar", "voice"]
        cache_duration: 3600  # 1 hour
      
      # MCP-specific configuration
      mcp_connection:
        command: "npx"
        args: ["-y", "@heygen-com/heygen-mcp"]
        env_mapping:
          HEYGEN_API_KEY: "api_key"
      
      # Available MCP tools (for documentation)
      mcp_tools:
        - name: "create_video"
          description: "Generate avatar video with text and voice"
          required_params: ["text"]
          optional_params: ["avatar_id", "voice_id", "title"]
        - name: "list_avatars"
          description: "Get available HeyGen avatars"
          required_params: []
        - name: "list_voices"
          description: "Get available HeyGen voices"
          required_params: []
        - name: "check_credits"
          description: "Check remaining API credits"
          required_params: []
        - name: "get_video_status"
          description: "Check status of video generation job"
          required_params: ["video_id"]
```

**Deliverables**:
- [ ] HeyGen MCP definition in YAML
- [ ] Capability metadata structure
- [ ] UI integration requirements
- [ ] MCP tool documentation
- [ ] Validation of YAML structure

---

### 1.6 Seeding Script Enhancement

**Goal**: Seed HeyGen MCP definition into database

**Files**:
- `modules/seed_mcp_definitions.py` (enhance existing or create)

**Implementation**:
```python
# modules/seed_mcp_definitions.py

import yaml
import logging
from pathlib import Path
from sqlalchemy.orm import Session
from modules.models import MCPServerDefinition

logger = logging.getLogger(__name__)


def seed_mcp_definitions(db: Session):
    """Load MCP server definitions from YAML and seed database."""
    definitions_file = Path("imports/system/mcp_server_definitions.yaml")
    
    if not definitions_file.exists():
        logger.warning(f"MCP definitions file not found: {definitions_file}")
        return
    
    logger.info("Loading MCP server definitions from YAML...")
    
    with open(definitions_file) as f:
        data = yaml.safe_load(f)
    
    for server_key, config in data.get("mcp_servers", {}).items():
        existing = db.query(MCPServerDefinition).filter(
            MCPServerDefinition.name == server_key
        ).first()
        
        if existing:
            # Update existing definition (including new capability_metadata)
            existing.display_name = config["display_name"]
            existing.description = config.get("description")
            existing.transport_type = config["transport_type"]
            existing.scope = config["scope"]
            existing.is_official = config["is_official"]
            existing.is_internal = config["is_internal"]
            existing.required_secrets = config.get("required_secrets", [])
            existing.config_schema = config.get("config_schema", {})
            existing.default_permissions = config.get("default_permissions", {})
            existing.capability_metadata = config.get("capability_metadata")  # NEW
            
            logger.info(f"Updated MCP definition: {config['display_name']}")
        else:
            # Create new definition
            definition = MCPServerDefinition(
                name=server_key,
                display_name=config["display_name"],
                description=config.get("description"),
                transport_type=config["transport_type"],
                scope=config["scope"],
                is_official=config["is_official"],
                is_internal=config["is_internal"],
                required_secrets=config.get("required_secrets", []),
                config_schema=config.get("config_schema", {}),
                default_permissions=config.get("default_permissions", {}),
                capability_metadata=config.get("capability_metadata")  # NEW
            )
            
            db.add(definition)
            logger.info(f"Added MCP definition: {config['display_name']}")
    
    db.commit()
    logger.info("MCP definitions seeding complete")


# Hook into main seeding
if __name__ == "__main__":
    from modules.database import SessionLocal
    db = SessionLocal()
    try:
        seed_mcp_definitions(db)
    finally:
        db.close()
```

**Deliverables**:
- [ ] MCP seeding script
- [ ] Update main seeding to call this script
- [ ] Test seeding on dev database
- [ ] Verify HeyGen definition loads correctly

---

## Phase 2: Frontend Infrastructure

### 2.1 Video Capability Hook

**Goal**: Create React hook for video capability detection

**Files**:
- `frontend/src/hooks/useVideoCapability.ts` (NEW)

**Implementation**:
```typescript
// frontend/src/hooks/useVideoCapability.ts

import { useQuery } from '@tanstack/react-query';
import { api } from '../api/client';
import { useEcosystem } from '../components/EcosystemProvider';

interface VideoProvider {
  provider_id: string;
  provider_name: string;
  provider_type: 'mcp' | 'traditional';
  implementation_type: string;
  configured: boolean;
  capabilities: Record<string, any>;
}

interface VideoCapability {
  enabled: boolean;
  provider: string | null;
  providerName: string | null;
  providerType: 'mcp' | 'traditional' | null;
  capabilities: Record<string, any>;
  providers: VideoProvider[];
}

export function useVideoCapability(): VideoCapability {
  const { id: ecosystemId } = useEcosystem();
  
  const { data: videoData, isLoading } = useQuery({
    queryKey: ['capability', 'video-generation', ecosystemId],
    queryFn: async () => {
      const response = await api.get(`/api/capabilities/video-generation/providers`);
      return response.data;
    },
    enabled: !!ecosystemId
  });
  
  if (isLoading || !videoData) {
    return {
      enabled: false,
      provider: null,
      providerName: null,
      providerType: null,
      capabilities: {},
      providers: []
    };
  }
  
  // Find configured provider
  const configuredProvider = videoData.providers?.find((p: VideoProvider) => p.configured);
  
  return {
    enabled: !!configuredProvider,
    provider: configuredProvider?.provider_id || null,
    providerName: configuredProvider?.provider_name || null,
    providerType: configuredProvider?.provider_type || null,
    capabilities: configuredProvider?.capabilities || {},
    providers: videoData.providers || []
  };
}


// Generic capability hook (extensible)
export function useCapability(capability: string) {
  const { id: ecosystemId } = useEcosystem();
  
  const { data, isLoading } = useQuery({
    queryKey: ['capability', capability, ecosystemId],
    queryFn: async () => {
      const response = await api.get(`/api/capabilities/${capability}/providers`);
      return response.data;
    },
    enabled: !!ecosystemId
  });
  
  if (isLoading || !data) {
    return { enabled: false, provider: null, providers: [] };
  }
  
  const configuredProvider = data.providers?.find((p: any) => p.configured);
  
  return {
    enabled: !!configuredProvider,
    provider: configuredProvider?.provider_id || null,
    providerType: configuredProvider?.provider_type || null,
    providers: data.providers || []
  };
}
```

**Deliverables**:
- [ ] useVideoCapability hook
- [ ] Generic useCapability hook
- [ ] TypeScript interfaces
- [ ] React Query integration
- [ ] Unit tests

---

### 2.2 Model Configuration Tab Integration

**Goal**: Add video generation to Model Configuration tab (like voice)

**Files**:
- `frontend/src/components/settings/ModelConfigurationTab.tsx`

**Implementation**:
```typescript
// Add to ModelConfigurationTab.tsx

import { useVideoCapability } from '../../hooks/useVideoCapability';

export default function ModelConfigurationTab() {
  // ... existing code ...
  
  const { providers: videoProviders, enabled: videoEnabled } = useVideoCapability();
  const [selectedVideoProvider, setSelectedVideoProvider] = useState<string>('');
  
  // Load selected video provider from settings
  useEffect(() => {
    const videoConfig = capabilityModels.video_generation;
    if (videoConfig) {
      setSelectedVideoProvider(videoConfig);
    }
  }, [capabilityModels]);
  
  const handleVideoProviderChange = (providerId: string) => {
    setSelectedVideoProvider(providerId);
    setCapabilityModels({
      ...capabilityModels,
      video_generation: providerId
    });
  };
  
  return (
    <Box>
      {/* ... existing model selectors ... */}
      
      {/* Video Generation (NEW) */}
      <Paper elevation={0} variant="outlined" sx={{ p: 3, mb: 3 }}>
        <Box display="flex" alignItems="center" gap={1} mb={2}>
          <VideocamIcon color="primary" />
          <Typography variant="h6">
            Video Generation
          </Typography>
          <Chip 
            label={videoEnabled ? "Configured" : "Not Configured"}
            size="small"
            color={videoEnabled ? "success" : "default"}
          />
        </Box>
        
        <Typography variant="body2" color="text.secondary" mb={2}>
          Select a video generation provider. Both MCP servers and traditional providers are shown.
        </Typography>
        
        <FormControl fullWidth>
          <InputLabel>Video Provider</InputLabel>
          <Select
            value={selectedVideoProvider}
            onChange={(e) => handleVideoProviderChange(e.target.value)}
            label="Video Provider"
          >
            {videoProviders.map((provider) => (
              <MenuItem key={provider.provider_id} value={provider.provider_id}>
                <Box display="flex" alignItems="center" gap={1}>
                  <Typography>{provider.provider_name}</Typography>
                  {provider.provider_type === 'mcp' && (
                    <Chip label="MCP" size="small" color="info" variant="outlined" />
                  )}
                  {!provider.configured && (
                    <Chip label="Not Configured" size="small" color="warning" />
                  )}
                </Box>
              </MenuItem>
            ))}
          </Select>
        </FormControl>
        
        {!videoEnabled && (
          <Alert severity="info" sx={{ mt: 2 }}>
            To enable video generation, configure a provider in Settings → MCP Servers (for MCP) or Provider Configuration (for traditional).
          </Alert>
        )}
      </Paper>
    </Box>
  );
}
```

**Deliverables**:
- [ ] Video section in Model Configuration tab
- [ ] Provider dropdown (MCP + traditional)
- [ ] Configuration status indicators
- [ ] Help text and alerts
- [ ] Save functionality
- [ ] Integration tests

---

### 2.3 Chat UI: Video Button

**Goal**: Add video generation button to chat input (conditional)

**Files**:
- `frontend/src/components/chat/ChatInput.tsx` (or equivalent)

**Implementation**:
```typescript
// ChatInput.tsx

import { useVideoCapability } from '../../hooks/useVideoCapability';
import VideocamIcon from '@mui/icons-material/Videocam';

export default function ChatInput({ onSendMessage }: ChatInputProps) {
  const { enabled: videoEnabled } = useVideoCapability();
  const [message, setMessage] = useState('');
  
  const handleVideoRequest = () => {
    // Inject video generation prompt
    setMessage(prev => prev + ' [Generate a video about this]');
    // Or open video generation dialog
  };
  
  return (
    <Box display="flex" alignItems="center" gap={1}>
      <TextField
        value={message}
        onChange={(e) => setMessage(e.target.value)}
        placeholder="Type a message..."
        fullWidth
      />
      
      {/* Conditional video button */}
      {videoEnabled && (
        <Tooltip title="Generate Video">
          <IconButton onClick={handleVideoRequest} color="primary">
            <VideocamIcon />
          </IconButton>
        </Tooltip>
      )}
      
      <Button onClick={() => onSendMessage(message)}>
        Send
      </Button>
    </Box>
  );
}
```

**Deliverables**:
- [ ] Video button in chat input
- [ ] Conditional rendering based on capability
- [ ] Video generation trigger
- [ ] UI/UX design
- [ ] Accessibility

---

### 2.4 Chat UI: Video Player Component

**Goal**: Display videos inline in chat messages

**Files**:
- `frontend/src/components/chat/VideoPlayer.tsx` (NEW)
- `frontend/src/components/chat/MessageDisplay.tsx`

**Implementation**:
```typescript
// VideoPlayer.tsx

interface VideoPlayerProps {
  videoUrl: string;
  videoId: string;
  thumbnail?: string;
  provider: string;
  status?: 'processing' | 'complete' | 'error';
}

export default function VideoPlayer({
  videoUrl,
  videoId,
  thumbnail,
  provider,
  status = 'complete'
}: VideoPlayerProps) {
  
  if (status === 'processing') {
    return (
      <Box sx={{ p: 2, textAlign: 'center' }}>
        <CircularProgress size={24} />
        <Typography variant="body2" color="text.secondary" mt={1}>
          Generating video...
        </Typography>
      </Box>
    );
  }
  
  if (status === 'error') {
    return (
      <Alert severity="error">
        Video generation failed
      </Alert>
    );
  }
  
  return (
    <Box sx={{ maxWidth: '100%', borderRadius: 2, overflow: 'hidden' }}>
      <video
        src={videoUrl}
        controls
        poster={thumbnail}
        style={{ width: '100%', maxHeight: '400px' }}
      />
      <Box display="flex" justifyContent="space-between" p={1} bgcolor="grey.100">
        <Typography variant="caption" color="text.secondary">
          Generated by {provider}
        </Typography>
        <Typography variant="caption" color="text.secondary">
          Video ID: {videoId}
        </Typography>
      </Box>
    </Box>
  );
}


// MessageDisplay.tsx enhancement

import VideoPlayer from './VideoPlayer';

export default function MessageDisplay({ message }: MessageDisplayProps) {
  // Detect video generation result
  const videoData = message.metadata?.video;
  
  return (
    <Box>
      <Typography>{message.content}</Typography>
      
      {/* Display video if present */}
      {videoData && (
        <Box mt={2}>
          <VideoPlayer
            videoUrl={videoData.url}
            videoId={videoData.video_id}
            thumbnail={videoData.thumbnail}
            provider={videoData.provider}
            status={videoData.status}
          />
        </Box>
      )}
    </Box>
  );
}
```

**Deliverables**:
- [ ] VideoPlayer component
- [ ] MessageDisplay integration
- [ ] Status indicators (processing, complete, error)
- [ ] Polling mechanism for video status
- [ ] Thumbnail support
- [ ] Download option
- [ ] Accessibility

---

## Phase 3: Execution Layer (Backend Runtime)

### 3.1 Video Generation Executor

**Goal**: Unified video generation execution (routes to MCP or traditional)

**Files**:
- `modules/agents/video_executor.py` (NEW)

**Implementation**:
```python
# modules/agents/video_executor.py

import logging
import asyncio
import importlib
from typing import Dict, Any, Optional
from dataclasses import dataclass
from modules.cascading_config import CascadingConfigManager
from modules.mcp.client_manager import get_mcp_client_manager
from modules.database import SessionLocal
from modules.models import MCPServerInstance

logger = logging.getLogger(__name__)


@dataclass
class VideoResult:
    """Result of video generation"""
    video_id: str
    video_url: Optional[str]
    thumbnail_url: Optional[str]
    status: str  # 'processing', 'complete', 'error'
    provider: str
    provider_type: str
    duration_seconds: Optional[int] = None
    metadata: Dict[str, Any] = None


class VideoGenerationExecutor:
    """Unified video generation executor (MCP + traditional)"""
    
    def __init__(self):
        self.config_manager = CascadingConfigManager()
        self.mcp_manager = get_mcp_client_manager()
    
    async def generate_video(
        self,
        ecosystem_id: int,
        text: str,
        agent_id: Optional[int] = None,
        **kwargs
    ) -> VideoResult:
        """
        Generate video using configured provider.
        Automatically routes to MCP or traditional.
        """
        # Get ecosystem's video provider config
        video_config = self._get_video_config(ecosystem_id)
        
        if not video_config:
            raise ValueError("No video provider configured for this ecosystem")
        
        provider_type = video_config.get("provider_type")
        
        logger.info(f"Generating video via {provider_type} provider: {video_config.get('provider')}")
        
        if provider_type == "mcp":
            return await self._generate_via_mcp(video_config, text, agent_id, **kwargs)
        else:
            return await self._generate_via_traditional(video_config, text, agent_id, **kwargs)
    
    def _get_video_config(self, ecosystem_id: int) -> Optional[Dict[str, Any]]:
        """Get video provider configuration for ecosystem"""
        settings = self.config_manager.get_all_settings_for_ecosystem(ecosystem_id)
        return settings.get("default_models", {}).get("video_generation")
    
    async def _generate_via_mcp(
        self,
        config: Dict[str, Any],
        text: str,
        agent_id: Optional[int],
        **kwargs
    ) -> VideoResult:
        """Generate video via MCP server"""
        mcp_server_id = config["mcp_server_instance_id"]
        
        # Call create_video tool
        result = await self.mcp_manager.call_tool(
            server_id=mcp_server_id,
            tool_name="create_video",
            arguments={
                "text": text,
                "avatar_id": kwargs.get("avatar_id"),
                "voice_id": kwargs.get("voice_id"),
                "title": kwargs.get("title", text[:50])
            }
        )
        
        if not result["success"]:
            raise RuntimeError(f"MCP video generation failed: {result.get('error')}")
        
        # Extract video ID from result
        video_id = self._extract_video_id(result)
        
        # Poll for completion
        video_url, thumbnail = await self._poll_video_status(mcp_server_id, video_id)
        
        return VideoResult(
            video_id=video_id,
            video_url=video_url,
            thumbnail_url=thumbnail,
            status="complete",
            provider=config["provider"],
            provider_type="mcp",
            metadata={"mcp_server_id": mcp_server_id}
        )
    
    async def _generate_via_traditional(
        self,
        config: Dict[str, Any],
        text: str,
        agent_id: Optional[int],
        **kwargs
    ) -> VideoResult:
        """Generate video via traditional provider"""
        module_path = config["module_path"]
        
        # Dynamic import
        module_name, class_name = module_path.rsplit(":", 1)
        module = importlib.import_module(module_name)
        client_class = getattr(module, class_name)
        
        # Create client
        api_key = config.get("config", {}).get("api_key")
        client = client_class(api_key=api_key)
        
        # Generate video
        result = await client.generate_video(
            text=text,
            **kwargs
        )
        
        return VideoResult(
            video_id=result["video_id"],
            video_url=result.get("video_url"),
            thumbnail_url=result.get("thumbnail"),
            status=result["status"],
            provider=config["provider"],
            provider_type="traditional",
            metadata=result.get("metadata", {})
        )
    
    def _extract_video_id(self, mcp_result: Dict) -> str:
        """Extract video ID from MCP result"""
        # HeyGen MCP returns video ID in content
        if mcp_result.get("content"):
            for item in mcp_result["content"]:
                if item.get("type") == "text":
                    # Parse JSON or extract ID
                    import json
                    try:
                        data = json.loads(item["text"])
                        return data.get("video_id", item["text"])
                    except:
                        return item["text"]
        
        raise ValueError("Could not extract video ID from MCP result")
    
    async def _poll_video_status(
        self,
        mcp_server_id: int,
        video_id: str,
        max_attempts: int = 60,
        poll_interval: int = 3
    ) -> tuple[str, Optional[str]]:
        """Poll video status until complete"""
        for attempt in range(max_attempts):
            result = await self.mcp_manager.call_tool(
                server_id=mcp_server_id,
                tool_name="get_video_status",
                arguments={"video_id": video_id}
            )
            
            if result["success"]:
                status_data = self._parse_status_result(result)
                
                if status_data["status"] == "complete":
                    return status_data["url"], status_data.get("thumbnail")
                elif status_data["status"] == "error":
                    raise RuntimeError("Video generation failed")
            
            await asyncio.sleep(poll_interval)
        
        raise TimeoutError("Video generation timed out")
    
    def _parse_status_result(self, result: Dict) -> Dict:
        """Parse status result from MCP"""
        import json
        
        if result.get("content"):
            for item in result["content"]:
                if item.get("type") == "text":
                    try:
                        return json.loads(item["text"])
                    except:
                        pass
        
        return {"status": "processing"}


# Global executor instance
_video_executor = VideoGenerationExecutor()


def get_video_executor() -> VideoGenerationExecutor:
    """Get global video executor"""
    return _video_executor
```

**Deliverables**:
- [ ] VideoGenerationExecutor class
- [ ] MCP routing logic
- [ ] Traditional provider routing
- [ ] Video status polling
- [ ] Error handling
- [ ] Logging
- [ ] Unit tests
- [ ] Integration tests

---

### 3.2 Agent Tool Integration

**Goal**: Add video generation as an agent tool

**Files**:
- `modules/tools/video_generation_tool.py` (NEW)
- `modules/seed_complete_database.py` (update tool registry)

**Implementation**:
```python
# modules/tools/video_generation_tool.py

from langchain_core.tools import tool
from modules.agents.video_executor import get_video_executor
import asyncio

@tool
async def generate_video_tool(text: str, avatar_id: str = None, voice_id: str = None) -> str:
    """
    Generate an AI avatar video with specified text.
    
    Args:
        text: The text content for the video
        avatar_id: Optional avatar identifier
        voice_id: Optional voice identifier
    
    Returns:
        Video generation result with URL
    """
    executor = get_video_executor()
    
    # Get ecosystem_id from context (passed via kwargs or thread-local)
    # For now, hardcode to 1, but should be context-aware
    ecosystem_id = 1  # TODO: Get from execution context
    
    try:
        result = await executor.generate_video(
            ecosystem_id=ecosystem_id,
            text=text,
            avatar_id=avatar_id,
            voice_id=voice_id
        )
        
        return f"Video generated successfully! Video ID: {result.video_id}, URL: {result.video_url}"
    except Exception as e:
        return f"Error generating video: {str(e)}"


# Register in tool registry (seed_complete_database.py)
{
    'tool_id': 'generate_video',
    'name': 'Generate Video',
    'description': 'Generate an AI avatar video with text and voice',
    'category': 'media',
    'provider': 'system',
    'permission_level': 'ecosystem',
    'ecosystem_restricted': False,
    'requires_permissions': ['video_generation'],
    'implemented': True,
    'implementation_module': 'modules.tools.video_generation_tool',
    'implementation_function': 'generate_video_tool',
    'config_schema': {
        'text': {'type': 'string', 'required': True},
        'avatar_id': {'type': 'string', 'required': False},
        'voice_id': {'type': 'string', 'required': False}
    },
    'prompt_template': 'Use to generate AI avatar videos with custom text and voice.',
    'system_level_enabled': True,
    'ecosystem_level_enabled': True,
    'agent_level_enabled': True,
    'async_support': True
}
```

**Deliverables**:
- [ ] Video generation tool
- [ ] Tool registry entry
- [ ] LangChain tool wrapper
- [ ] Context handling (ecosystem_id)
- [ ] Error handling
- [ ] Tests

---

## Phase 4: Cost Tracking & Analytics

### 4.1 Cost Logging

**Goal**: Log video generation costs for both MCP and traditional

**Files**:
- `modules/costs/video_cost_tracker.py` (NEW)
- `modules/models.py` (add VideoGenerationCost table)

**Implementation**:
```python
# Add to modules/models.py

class VideoGenerationCost(Base):
    """Track costs for video generation across all providers"""
    __tablename__ = "video_generation_costs"
    
    id = Column(BigInteger, primary_key=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True)
    
    # Provider info
    provider = Column(String(100), nullable=False)  # "mcp_heygen", "google_video", etc.
    provider_type = Column(String(20), nullable=False)  # "mcp" or "traditional"
    
    # Video details
    video_id = Column(String(500), nullable=False)
    video_url = Column(Text, nullable=True)
    duration_seconds = Column(Integer, nullable=True)
    resolution = Column(String(20), nullable=True)
    
    # Cost details
    estimated_cost = Column(Numeric(10, 4), nullable=False)
    actual_cost = Column(Numeric(10, 4), nullable=True)
    currency = Column(String(10), default="USD")
    
    # Metadata
    metadata = Column(JSON, default={})
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    
    # Relationships
    ecosystem = relationship("Ecosystem")
    agent = relationship("Agent")
    conversation = relationship("Conversation")


# modules/costs/video_cost_tracker.py

def log_video_cost(
    ecosystem_id: int,
    video_result: VideoResult,
    agent_id: Optional[int] = None,
    conversation_id: Optional[int] = None
):
    """Log video generation cost"""
    from modules.database import SessionLocal
    from modules.models import VideoGenerationCost
    
    db = SessionLocal()
    try:
        # Calculate cost based on duration and provider
        estimated_cost = calculate_video_cost(
            provider=video_result.provider,
            duration=video_result.duration_seconds
        )
        
        cost_record = VideoGenerationCost(
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            provider=video_result.provider,
            provider_type=video_result.provider_type,
            video_id=video_result.video_id,
            video_url=video_result.video_url,
            duration_seconds=video_result.duration_seconds,
            estimated_cost=estimated_cost,
            metadata=video_result.metadata or {}
        )
        
        db.add(cost_record)
        db.commit()
        
        logger.info(f"Logged video cost: ${estimated_cost:.2f} for {video_result.provider}")
        
    finally:
        db.close()


def calculate_video_cost(provider: str, duration: Optional[int]) -> float:
    """Calculate video generation cost"""
    # Load pricing from config
    from modules.cascading_config import CascadingConfigManager
    config = CascadingConfigManager()
    
    # Get provider's cost_tracking metadata
    # For now, use simple estimates
    if "heygen" in provider.lower():
        base_cost = 0.50
        if duration:
            return base_cost + (duration * 0.02)
        return base_cost
    
    # Default
    return 1.00
```

**Deliverables**:
- [ ] VideoGenerationCost model
- [ ] Migration for new table
- [ ] Cost tracking functions
- [ ] Cost calculation logic
- [ ] Integration with executor
- [ ] Tests

---

### 4.2 Cost Dashboard

**Goal**: UI for viewing video generation costs

**Files**:
- `frontend/src/components/settings/VideoCostDashboard.tsx` (NEW)

**Implementation**:
```typescript
// VideoCostDashboard.tsx

export default function VideoCostDashboard() {
  const { id: ecosystemId } = useEcosystem();
  
  const { data: costData } = useQuery({
    queryKey: ['video-costs', ecosystemId],
    queryFn: async () => {
      const response = await api.get(`/api/costs/video?ecosystem_id=${ecosystemId}`);
      return response.data;
    }
  });
  
  return (
    <Box>
      <Typography variant="h5" gutterBottom>
        Video Generation Costs
      </Typography>
      
      <Grid container spacing={3}>
        <Grid item xs={12} md={4}>
          <Card>
            <CardContent>
              <Typography variant="h3">
                ${costData?.total_cost?.toFixed(2) || '0.00'}
              </Typography>
              <Typography color="text.secondary">
                Total This Month
              </Typography>
            </CardContent>
          </Card>
        </Grid>
        
        <Grid item xs={12} md={4}>
          <Card>
            <CardContent>
              <Typography variant="h3">
                {costData?.video_count || 0}
              </Typography>
              <Typography color="text.secondary">
                Videos Generated
              </Typography>
            </CardContent>
          </Card>
        </Grid>
        
        <Grid item xs={12} md={4}>
          <Card>
            <CardContent>
              <Typography variant="h3">
                ${costData?.avg_cost?.toFixed(2) || '0.00'}
              </Typography>
              <Typography color="text.secondary">
                Average Cost Per Video
              </Typography>
            </CardContent>
          </Card>
        </Grid>
      </Grid>
      
      {/* Cost breakdown chart */}
      {/* Recent videos table */}
      {/* Cost by provider chart */}
    </Box>
  );
}
```

**Deliverables**:
- [ ] Cost dashboard component
- [ ] API endpoint for cost data
- [ ] Cost aggregation queries
- [ ] Charts and visualizations
- [ ] Export functionality
- [ ] Integration into settings

---

## Phase 5: Extensibility & Future Providers

### 5.1 Generic Capability System

**Goal**: Make capability system work for any provider type

**Files**:
- `modules/capabilities/base.py` (NEW)
- `modules/capabilities/registry.py` (NEW)

**Implementation**:
```python
# modules/capabilities/base.py

from abc import ABC, abstractmethod
from typing import List, Dict, Any
from sqlalchemy.orm import Session

class CapabilityRegistry(ABC):
    """Base class for capability registries"""
    
    def __init__(self, db: Session):
        self.db = db
    
    @abstractmethod
    def get_capability_name(self) -> str:
        """Return capability name (e.g., 'video_generation')"""
        pass
    
    @abstractmethod
    def discover_mcp_providers(self, ecosystem_id: int) -> List[Dict]:
        """Discover MCP servers for this capability"""
        pass
    
    @abstractmethod
    def discover_traditional_providers(self) -> List[Dict]:
        """Discover traditional providers for this capability"""
        pass
    
    def get_all_providers(self, ecosystem_id: int) -> List[Dict]:
        """Get all providers (MCP + traditional)"""
        providers = []
        providers.extend(self.discover_mcp_providers(ecosystem_id))
        providers.extend(self.discover_traditional_providers())
        return providers


# modules/capabilities/registry.py

_REGISTRIES: Dict[str, CapabilityRegistry] = {}

def register_capability_registry(capability: str, registry: CapabilityRegistry):
    """Register a capability registry"""
    _REGISTRIES[capability] = registry

def get_capability_registry(capability: str, db: Session) -> Optional[CapabilityRegistry]:
    """Get registry for capability"""
    registry_class = _REGISTRIES.get(capability)
    if registry_class:
        return registry_class(db)
    return None

def get_all_capabilities() -> List[str]:
    """Get all registered capabilities"""
    return list(_REGISTRIES.keys())


# Usage: Register video capability
from modules.capabilities.video_generation import VideoCapabilityRegistry
register_capability_registry("video_generation", VideoCapabilityRegistry)

# Future: Register audio capability
# from modules.capabilities.audio_synthesis import AudioCapabilityRegistry
# register_capability_registry("audio_synthesis", AudioCapabilityRegistry)
```

**Deliverables**:
- [ ] Base capability registry
- [ ] Registration system
- [ ] Video registry implementation
- [ ] Documentation
- [ ] Examples for future capabilities

---

### 5.2 Audio Synthesis Pattern (Example)

**Goal**: Show how to add audio synthesis using same pattern

**Files**:
- `modules/capabilities/audio_synthesis.py` (EXAMPLE)

**Implementation**:
```python
# modules/capabilities/audio_synthesis.py
# This is an EXAMPLE showing how to add future capabilities

class AudioSynthesisCapabilityRegistry(CapabilityRegistry):
    """Registry for audio synthesis providers"""
    
    def get_capability_name(self) -> str:
        return "audio_synthesis"
    
    def discover_mcp_providers(self, ecosystem_id: int) -> List[Dict]:
        """Find MCP servers with audio capability"""
        instances = self.db.query(MCPServerInstance).join(
            MCPServerDefinition
        ).filter(
            MCPServerInstance.enabled == True,
            MCPServerDefinition.capability_metadata['type'].astext == 'audio_synthesis'
        ).all()
        
        # Same pattern as video
        return [self._format_mcp_provider(i) for i in instances]
    
    def discover_traditional_providers(self) -> List[Dict]:
        """Find traditional audio providers"""
        # Check provider_configs.yaml for audio_synthesis capability
        # Same pattern as video
        pass

# Register
register_capability_registry("audio_synthesis", AudioSynthesisCapabilityRegistry)
```

**Deliverables**:
- [ ] Example audio registry
- [ ] Documentation on adding new capabilities
- [ ] Template files
- [ ] Developer guide

---

## Phase 6: Testing & Documentation

### 6.1 Integration Tests

**Files**:
- `tests/integration/test_video_capability.py` (NEW)
- `tests/integration/test_mcp_provider_discovery.py` (NEW)

**Test Coverage**:
- [ ] MCP provider discovery
- [ ] Traditional provider discovery
- [ ] Unified provider list
- [ ] Video generation via MCP
- [ ] Video generation via traditional (mock)
- [ ] Cost tracking
- [ ] Frontend capability detection
- [ ] Model Configuration tab integration

---

### 6.2 End-to-End Tests

**Files**:
- `tests/e2e/test_video_generation_flow.py` (NEW)

**Test Scenarios**:
- [ ] Admin configures HeyGen MCP server
- [ ] Admin selects HeyGen in Model Configuration
- [ ] User sees video button in chat
- [ ] Agent generates video via chat
- [ ] Video appears in message
- [ ] Cost is tracked
- [ ] Cost dashboard shows data

---

### 6.3 Documentation

**Files**:
- `docs/features/video-generation/USER_GUIDE.md` (NEW)
- `docs/features/video-generation/ADMIN_GUIDE.md` (NEW)
- `docs/features/video-generation/DEVELOPER_GUIDE.md` (NEW)

**Content**:
- [ ] User guide: How to generate videos in chat
- [ ] Admin guide: Configuring video providers
- [ ] Developer guide: Adding new video providers
- [ ] Developer guide: Adding new capabilities (audio, images)
- [ ] API documentation
- [ ] Troubleshooting guide

---

## Implementation Timeline

### Sprint 1 (Week 1-2): Foundation
- [x] Architecture documentation complete
- [ ] Phase 1.1: Database schema extension
- [ ] Phase 1.2: Extend ProviderCapabilities
- [ ] Phase 1.3: Unified capability registry (backend)
- [ ] Phase 1.4: API endpoints
- [ ] Phase 1.5: HeyGen MCP definition
- [ ] Phase 1.6: Seeding script

**Deliverables**: Backend infrastructure ready, HeyGen defined

---

### Sprint 2 (Week 3-4): Frontend Integration
- [ ] Phase 2.1: Video capability hooks
- [ ] Phase 2.2: Model Configuration tab integration
- [ ] Phase 2.3: Chat UI video button
- [ ] Phase 2.4: Video player component

**Deliverables**: Frontend can detect and configure video providers

---

### Sprint 3 (Week 5-6): Execution & Runtime
- [ ] Phase 3.1: Video generation executor
- [ ] Phase 3.2: Agent tool integration
- [ ] Testing and debugging
- [ ] End-to-end flow working

**Deliverables**: Video generation fully functional

---

### Sprint 4 (Week 7): Cost Tracking
- [ ] Phase 4.1: Cost logging
- [ ] Phase 4.2: Cost dashboard
- [ ] Cost reporting and analytics

**Deliverables**: Cost tracking and dashboard complete

---

### Sprint 5 (Week 8): Extensibility
- [ ] Phase 5.1: Generic capability system
- [ ] Phase 5.2: Audio synthesis example
- [ ] Documentation for adding capabilities
- [ ] Templates and guides

**Deliverables**: Pattern established for future capabilities

---

### Sprint 6 (Week 9-10): Testing & Documentation
- [ ] Phase 6.1: Integration tests
- [ ] Phase 6.2: End-to-end tests
- [ ] Phase 6.3: Documentation
- [ ] Bug fixes and polish

**Deliverables**: Production-ready, fully documented

---

## Success Criteria

### Technical
- ✅ HeyGen MCP server integrates seamlessly
- ✅ Traditional video providers can be added without code duplication
- ✅ UI shows MCP and traditional providers identically
- ✅ Cost tracking works for all provider types
- ✅ Pattern is reusable for future capabilities (audio, images)
- ✅ No breaking changes to existing provider system

### User Experience
- ✅ Users configure video providers in Model Configuration (consistent with voice)
- ✅ Video button appears in chat when provider configured
- ✅ Videos display inline in chat messages
- ✅ Cost dashboard shows video generation costs
- ✅ Users don't know/care if provider is MCP or traditional

### Business
- ✅ Architecture scales to multiple video providers
- ✅ Architecture scales to other capabilities (audio, images, etc.)
- ✅ MCP integration pattern established for future growth
- ✅ Cost tracking enables billing and budgeting
- ✅ Documentation enables developer contributions

---

## Risk Mitigation

### Risk 1: HeyGen MCP Server Changes
**Mitigation**: 
- HeyGen maintains their MCP server
- Monitor their changelog
- Capability metadata allows configuration changes without code changes

### Risk 2: Performance of Video Generation
**Mitigation**:
- Async execution with polling
- Status indicators show progress
- Timeout handling
- Error recovery

### Risk 3: Cost Overruns
**Mitigation**:
- Cost tracking from day one
- Rate limiting per agent
- Budget alerts
- Ecosystem-level quotas

### Risk 4: Complexity of Unified System
**Mitigation**:
- Incremental rollout
- Extensive testing at each phase
- Clear documentation
- Fallback to traditional-only if needed

---

## Future Enhancements

### Post-MVP Features
1. **Avatar/Voice Library**: Browse and select avatars/voices with previews
2. **Video Library**: Store and browse generated videos
3. **Video Editing**: Trim, merge, add captions to generated videos
4. **Batch Generation**: Generate multiple videos from a list
5. **Templates**: Pre-configured video generation templates
6. **Analytics**: Video engagement tracking, view counts
7. **Webhooks**: Notifications when video generation completes

### Additional Capabilities
1. **Audio Synthesis**: TTS beyond voice chat (podcast generation, audiobooks)
2. **Image Generation**: DALL-E, Midjourney, Stable Diffusion integration
3. **Document Generation**: PDF, DOCX from templates
4. **Data Visualization**: Chart/graph generation from data

### MCP Expansion
1. **MCP Server Marketplace**: Browse and install MCP servers from catalog
2. **Custom MCP Servers**: Build and deploy custom MCP servers
3. **MCP Server Templates**: Boilerplate for creating new MCP servers
4. **MCP Analytics**: Track MCP server usage, performance, costs

---

## Appendix: HeyGen MCP Tools Reference

### Tool: `create_video`
**Description**: Generate avatar video with text and voice

**Parameters**:
- `text` (required): The script text for the avatar to speak
- `avatar_id` (optional): ID of avatar to use
- `voice_id` (optional): ID of voice to use
- `title` (optional): Title for the video

**Returns**: Video generation job ID

---

### Tool: `list_avatars`
**Description**: Get available HeyGen avatars

**Parameters**: None

**Returns**: Array of avatar objects with IDs, names, thumbnails

---

### Tool: `list_voices`
**Description**: Get available HeyGen voices

**Parameters**: None

**Returns**: Array of voice objects with IDs, names, languages, samples

---

### Tool: `check_credits`
**Description**: Check remaining API credits

**Parameters**: None

**Returns**: Credit balance information

---

### Tool: `get_video_status`
**Description**: Check status of video generation job

**Parameters**:
- `video_id` (required): Video generation job ID

**Returns**: Status (`processing`, `complete`, `error`) and video URL when complete

---

## Contact & Support

**Questions**: Refer to `docs/features/mcp-integration/` for detailed architecture
**Issues**: Track implementation issues in project management system
**Updates**: Document all changes in CHANGELOG.md

---

**Next Step**: Begin Sprint 1 with database schema extension and capability registry implementation.

