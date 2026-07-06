# ElevenLabs Voice Integration - Integration Guide

## Overview

This guide explains how the ElevenLabs voice integration connects with existing LaborForge systems, ensuring seamless operation while maintaining the platform's multi-tenant architecture and provider-agnostic design.

## System Integration Points

### 1. Provider Configuration Integration

#### 1.1 Existing Provider System
The voice integration leverages LaborForge's existing provider configuration system:

**Integration Point**: `modules/providers/registry.py`
```python
# Voice providers are registered alongside existing providers
PROVIDER_CAPABILITIES = {
    # ... existing providers (openai, anthropic, gemini, etc.)
    "elevenlabs": {
        "text_to_speech": True,
        "speech_to_text": True,
        "voice_cloning": False,  # Future feature
        "real_time": True,
        "languages": ["en", "es", "fr", "de", "it", "pt", "pl", "tr", "ru", "nl", "cs", "ar", "zh", "ja", "hu", "ko"],
        "voice_models": ["eleven_multilingual_v2", "eleven_turbo_v2"],
        "stt_models": ["scribe_v1", "whisper_large_v3_turbo"]
    }
}
```

#### 1.2 YAML Configuration Integration
Voice providers follow the same YAML seeding pattern as existing providers:

**File**: `imports/system/voice_providers.yaml`
```yaml
providers:
  elevenlabs:
    display_name: "ElevenLabs"
    provider_type: "voice"  # New provider type
    connection_config:
      api_key_env: "ELEVENLABS_API_KEY"
      base_url: "https://api.elevenlabs.io/v1"
    # ... rest of configuration
```

**Integration Point**: `modules/seed_complete_database.py`
```python
# Voice providers are seeded alongside existing providers
async def seed_providers():
    # ... existing provider seeding
    await seed_voice_providers()  # New function
```

### 2. Tool System Integration

#### 2.1 Tool Registry Integration
Voice tools are registered using the existing `ToolRegistry` system:

**Integration Point**: `modules/seed_complete_database.py`
```python
# Voice tools are added to existing tool seeding
async def seed_tool_registry():
    tools = [
        # ... existing tools
        {
            'tool_id': 'speak_text',
            'name': 'Text to Speech',
            'category': 'voice',  # New category
            'provider': 'elevenlabs',
            # ... tool configuration
        },
        {
            'tool_id': 'transcribe_audio',
            'name': 'Speech to Text',
            'category': 'voice',
            'provider': 'elevenlabs',
            # ... tool configuration
        }
    ]
```

#### 2.2 Tool Execution Integration
Voice tools use the existing tool execution framework:

**Integration Point**: `modules/tools/langchain_adapter.py`
```python
# Voice tools are executed through existing tool execution system
class LangChainToolAdapter:
    async def execute_tool(self, tool_name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        # ... existing tool execution logic
        
        # Voice tools are handled the same way as other tools
        if tool_name in ['speak_text', 'transcribe_audio']:
            return await self._execute_voice_tool(tool_name, args)
```

### 3. File Storage Integration

#### 3.1 Audio File Storage
Voice tools use the existing `FileStorageService` for audio file management:

**Integration Point**: `tools/voice/speak_text.py`
```python
# TTS audio files are stored using existing file storage system
from modules.services.file_storage_service import FileStorageService

async def _execute(self, args: Dict[str, Any]) -> Dict[str, Any]:
    # ... generate audio with ElevenLabs API
    
    # Store audio file using existing storage service
    storage_service = FileStorageService(db, self.ecosystem_id)
    result = await storage_service.upload_file(
        file_data=audio_file,
        filename=audio_file.name,
        content_type=f"audio/{audio_format}",
        agent_id=None,  # Voice tools are ecosystem-level
        user_id=None
    )
```

#### 3.2 Audio File Retrieval
STT tools retrieve audio files using existing storage mechanisms:

**Integration Point**: `tools/voice/transcribe_audio.py`
```python
# Audio files are retrieved using existing storage system
from modules.storage import fetch_to_bytes

async def _execute(self, args: Dict[str, Any]) -> Dict[str, Any]:
    audio_url = args["audio_url"]
    
    # Fetch audio file using existing storage service
    audio_bytes, mime_type = await fetch_to_bytes(audio_url)
    
    # ... process with ElevenLabs STT API
```

### 4. Analytics Integration

#### 4.1 Tool Usage Analytics
Voice tools are tracked using the existing `ToolCallAnalyticsService`:

**Integration Point**: `tools/voice/base.py`
```python
# Voice tools use existing analytics tracking
from modules.analytics.tool_analytics import get_tool_analytics_service

async def _track_voice_analytics(self, tool_name: str, success: bool, 
                               response_time_ms: int, metadata: Dict[str, Any]):
    analytics_service = get_tool_analytics_service()
    await analytics_service.track_tool_call(
        ecosystem_id=self.ecosystem_id,
        tool_name=tool_name,
        tool_id=f"{tool_name}_{uuid.uuid4()}",
        success=success,
        response_time_ms=response_time_ms,
        metadata=metadata
    )
```

#### 4.2 Voice-Specific Analytics
Additional voice metrics are tracked in the new `voice_usage_analytics` table:

**Integration Point**: `modules/analytics/voice_analytics.py`
```python
# Voice-specific analytics service
class VoiceAnalyticsService:
    async def track_voice_usage(self, ecosystem_id: int, voice_type: str, 
                              metadata: Dict[str, Any]):
        # Track voice-specific metrics like duration, audio size, etc.
        # Integrates with existing analytics infrastructure
```

### 5. Streaming Integration

#### 5.1 Tool Call Streaming
Voice tools integrate with the existing streaming system:

**Integration Point**: `modules/api/conversations.py`
```python
# Voice tools are streamed like other tools
async def generate_stream():
    # ... existing streaming logic
    
    # Voice tools emit tool_usage_details events
    if 'tools' in chunk:
        # ... existing tool processing
        
        # Voice tools are handled the same way
        if tool_name in ['speak_text', 'transcribe_audio']:
            await emit_tool_usage_event(tool_name, tool_call_id, status, metadata)
```

#### 5.2 Frontend Streaming Integration
Voice tools are displayed using the existing `ToolCallCard` component:

**Integration Point**: `frontend/src/components/ToolCallCard.tsx`
```tsx
// Voice tools are rendered using existing tool card system
const renderToolContent = () => {
  // ... existing tool rendering logic
  
  // Voice tools are handled as special cases
  if (call.name === 'speak_text') {
    return <VoiceToolContent call={call} />;
  }
  
  if (call.name === 'transcribe_audio') {
    return <TranscriptionContent call={call} />;
  }
  
  // ... fallback for other tools
};
```

### 6. Settings Integration

#### 6.1 Ecosystem Settings
Voice settings are integrated into existing ecosystem configuration:

**Integration Point**: `frontend/src/pages/EcosystemSettingsPage.tsx`
```tsx
// Voice settings are added to existing settings tabs
const SettingsTabs = () => {
  return (
    <Tabs value={activeTab}>
      {/* ... existing tabs */}
      <Tab label="Voice" value="voice" />
    </Tabs>
  );
};

// Voice settings component
const VoiceSettingsTab = () => {
  // Voice configuration UI
  // Integrates with existing settings system
};
```

#### 6.2 Tool Management Integration
Voice tools are managed through existing tool management interface:

**Integration Point**: `frontend/src/components/settings/ToolManagementTab.tsx`
```tsx
// Voice tools are displayed alongside other tools
const ToolManagementTab = () => {
  const tools = useToolRegistry();
  
  // Voice tools are filtered and displayed with other tools
  const voiceTools = tools.filter(tool => tool.category === 'voice');
  
  return (
    <Box>
      {/* ... existing tool management UI */}
      <VoiceToolsSection tools={voiceTools} />
    </Box>
  );
};
```

### 7. Database Integration

#### 7.1 Migration Integration
Voice tables are added to the existing migration system:

**Integration Point**: `alembic/versions/967bb658e90d_create_complete_database.py`
```python
# Voice tables are added alongside existing tables
def upgrade():
    # ... existing table creation
    
    # Voice-specific tables
    op.create_table('voice_configurations', ...)
    op.create_table('voice_usage_analytics', ...)
    
    # Add voice fields to existing tables
    op.add_column('tool_usage_analytics', sa.Column('voice_type', sa.String(10)))
    op.add_column('tool_usage_analytics', sa.Column('voice_id', sa.String(100)))
```

#### 7.2 Model Integration
Voice models are added to existing ORM structure:

**Integration Point**: `modules/models.py`
```python
# Voice models are added alongside existing models
class VoiceConfiguration(Base):
    """Voice configuration for ecosystems."""
    __tablename__ = "voice_configurations"
    
    # ... voice configuration fields
    
    # Relationships to existing models
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

class VoiceUsageAnalytics(Base):
    """Analytics for voice usage."""
    __tablename__ = "voice_usage_analytics"
    
    # ... voice analytics fields
    
    # Relationships to existing models
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    conversation = relationship("Conversation", foreign_keys=[conversation_id])
    message = relationship("Message", foreign_keys=[message_id])
```

### 8. API Integration

#### 8.1 Voice API Endpoints
Voice-specific endpoints are added to existing API structure:

**Integration Point**: `modules/api/admin.py`
```python
# Voice endpoints are added to existing admin API
@admin_router.get("/analytics/ecosystem/{ecosystem_id}/voice-usage")
async def get_voice_usage_analytics(ecosystem_id: int):
    # Voice analytics endpoint
    # Follows existing API patterns

@admin_router.post("/analytics/ecosystem/{ecosystem_id}/voice-config")
async def update_voice_config(ecosystem_id: int, config: VoiceConfigUpdate):
    # Voice configuration endpoint
    # Follows existing API patterns
```

#### 8.2 User API Integration
User-level voice endpoints are added to existing user API:

**Integration Point**: `modules/api/analytics.py`
```python
# Voice endpoints are added to existing user API
@analytics_router.get("/conversations/{conversation_id}/voice-calls")
async def get_conversation_voice_calls(conversation_id: int):
    # Voice call history endpoint
    # Follows existing API patterns
```

## Configuration Integration

### 1. Environment Variables
Voice integration uses existing environment variable patterns:

```bash
# ElevenLabs configuration follows existing provider patterns
ELEVENLABS_API_KEY=your_api_key_here
ELEVENLABS_DEFAULT_VOICE_ID=Rachel
ELEVENLABS_DEFAULT_TTS_MODEL=eleven_multilingual_v2
ELEVENLABS_DEFAULT_STT_MODEL=scribe_v1
```

### 2. Ecosystem Configuration
Voice settings are stored using existing ecosystem configuration system:

**Integration Point**: `modules/cascading_config.py`
```python
# Voice settings are retrieved using existing configuration system
async def get_all_settings_for_ecosystem(ecosystem_id: int):
    settings = {
        # ... existing settings
        "voice_settings": await get_voice_settings(ecosystem_id),
        "provider_configs": {
            # ... existing providers
            "elevenlabs": await get_provider_config("elevenlabs", ecosystem_id)
        }
    }
    return settings
```

### 3. Agent Configuration
Voice tools can be configured at the agent level:

**Integration Point**: `frontend/src/pages/AgentViewPage.tsx`
```tsx
// Voice tools are configured alongside other tools
const AgentToolConfiguration = () => {
  const tools = useAgentTools(agentId);
  const voiceTools = tools.filter(tool => tool.category === 'voice');
  
  return (
    <Box>
      {/* ... existing tool configuration */}
      <VoiceToolConfiguration tools={voiceTools} />
    </Box>
  );
};
```

## Security Integration

### 1. API Key Management
Voice API keys are managed using existing API key system:

**Integration Point**: `modules/services/api_key_service.py`
```python
# Voice API keys are stored using existing API key management
class APIKeyService:
    async def get_provider_api_key(self, provider: str, ecosystem_id: int) -> str:
        # ... existing API key retrieval
        if provider == "elevenlabs":
            return await self._get_voice_api_key(ecosystem_id)
```

### 2. Permission Integration
Voice tools respect existing permission system:

**Integration Point**: `modules/tools/base.py`
```python
# Voice tools check permissions using existing system
class BaseVoiceTool(BaseTool):
    async def _check_permissions(self, user_id: int) -> bool:
        # ... existing permission checking
        return await self._check_voice_permissions(user_id)
```

### 3. Data Isolation
Voice data is isolated using existing multi-tenant system:

**Integration Point**: `tools/voice/base.py`
```python
# Voice tools respect ecosystem isolation
class BaseVoiceTool(BaseTool):
    def __init__(self, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id
        # Voice data is automatically isolated by ecosystem
```

## Monitoring Integration

### 1. Logging Integration
Voice tools use existing logging system:

**Integration Point**: `tools/voice/base.py`
```python
# Voice tools use existing logging infrastructure
import logging

logger = logging.getLogger(__name__)

class BaseVoiceTool(BaseTool):
    async def _execute(self, args: Dict[str, Any]) -> Dict[str, Any]:
        logger.info(f"Executing voice tool {self.name} for ecosystem {self.ecosystem_id}")
        # ... tool execution
```

### 2. Metrics Integration
Voice metrics are integrated with existing monitoring:

**Integration Point**: `modules/analytics/voice_analytics.py`
```python
# Voice metrics are tracked using existing analytics system
class VoiceAnalyticsService:
    async def track_voice_usage(self, ecosystem_id: int, metadata: Dict[str, Any]):
        # ... track voice metrics
        # Integrates with existing metrics collection
```

## Testing Integration

### 1. Unit Test Integration
Voice tools are tested using existing test framework:

**Integration Point**: `tests/tools/test_voice_tools.py`
```python
# Voice tools are tested using existing test patterns
import pytest
from modules.tools.voice.speak_text import SpeakTextTool

class TestSpeakTextTool:
    async def test_execute_success(self):
        # ... test voice tool execution
        # Follows existing test patterns
```

### 2. Integration Test Integration
Voice integration is tested using existing integration test framework:

**Integration Point**: `tests/integration/test_voice_integration.py`
```python
# Voice integration is tested using existing integration test patterns
class TestVoiceIntegration:
    async def test_voice_tool_execution(self):
        # ... test voice tool integration
        # Follows existing integration test patterns
```

## Deployment Integration

### 1. Docker Integration
Voice integration is deployed using existing Docker setup:

**Integration Point**: `docker-compose.dev.yml`
```yaml
# Voice integration uses existing Docker configuration
services:
  api:
    environment:
      # ... existing environment variables
      - ELEVENLABS_API_KEY=${ELEVENLABS_API_KEY}
```

### 2. Seeding Integration
Voice data is seeded using existing seeding system:

**Integration Point**: `modules/seed_complete_database.py`
```python
# Voice data is seeded alongside existing data
async def seed_complete_database():
    # ... existing seeding
    await seed_voice_providers()
    await seed_voice_tools()
    await seed_voice_configurations()
```

This integration guide ensures that the ElevenLabs voice integration seamlessly connects with existing LaborForge systems while maintaining the platform's architectural principles and multi-tenant design.
