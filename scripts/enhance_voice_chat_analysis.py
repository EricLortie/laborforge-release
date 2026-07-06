#!/usr/bin/env python3
"""
Enhanced Voice Chat Analysis Compiler
Adds missing critical information for complete LLM analysis
"""

import os
import sys
import json
import subprocess
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Any

def get_project_root():
    """Get the project root directory"""
    return Path(__file__).parent.parent

def get_docker_logs():
    """Get recent Docker logs for API container"""
    try:
        result = subprocess.run([
            "docker", "logs", "--tail", "50", "laborforge-dev-api-1"
        ], capture_output=True, text=True, timeout=30)
        return result.stdout
    except Exception as e:
        return f"ERROR: Could not get Docker logs - {e}"

def get_environment_info():
    """Get environment and configuration information"""
    try:
        env_info = {}
        
        # Docker compose status
        try:
            result = subprocess.run([
                "docker-compose", "-f", "docker/docker-compose.dev.yml", "ps"
            ], capture_output=True, text=True, timeout=30, cwd=get_project_root())
            env_info["docker_status"] = result.stdout
        except:
            env_info["docker_status"] = "Could not get Docker status"
        
        # Environment variables (safe ones)
        safe_env_vars = [
            "AUTH_SECRET", "DATABASE_URL", "REDIS_URL", 
            "VITE_API_URL", "VITE_HTTPS_ENABLED"
        ]
        env_info["environment_variables"] = {
            var: os.environ.get(var, "NOT_SET") 
            for var in safe_env_vars
        }
        
        return env_info
    except Exception as e:
        return {"error": str(e)}

def get_api_endpoints():
    """Get API endpoint information"""
    try:
        api_file = get_project_root() / "runtime" / "api.py"
        if api_file.exists():
            content = api_file.read_text(encoding='utf-8')
            # Extract router includes
            lines = content.split('\n')
            routers = []
            for line in lines:
                if 'include_router' in line or 'app.include_router' in line:
                    routers.append(line.strip())
            return routers
        return []
    except Exception as e:
        return [f"ERROR: {e}"]

def get_database_schema():
    """Get relevant database schema information"""
    try:
        models_file = get_project_root() / "modules" / "models.py"
        if models_file.exists():
            content = models_file.read_text(encoding='utf-8')
            # Extract relevant model definitions
            lines = content.split('\n')
            relevant_models = []
            in_model = False
            current_model = []
            
            for line in lines:
                if 'class' in line and ('Conversation' in line or 'Message' in line or 'Agent' in line or 'User' in line or 'Ecosystem' in line):
                    if current_model:
                        relevant_models.append('\n'.join(current_model))
                    current_model = [line]
                    in_model = True
                elif in_model and line.strip() and not line.startswith(' '):
                    relevant_models.append('\n'.join(current_model))
                    current_model = []
                    in_model = False
                elif in_model:
                    current_model.append(line)
            
            if current_model:
                relevant_models.append('\n'.join(current_model))
            
            return relevant_models
        return []
    except Exception as e:
        return [f"ERROR: {e}"]

def enhance_analysis():
    """Enhance the existing analysis with missing critical information"""
    
    project_root = get_project_root()
    analysis_file = project_root / "voice_chat_analysis.md"
    
    if not analysis_file.exists():
        print("❌ Original analysis file not found. Run the main script first.")
        return
    
    # Read existing analysis
    with open(analysis_file, 'r', encoding='utf-8') as f:
        content = f.read()
    
    # Add missing sections
    enhancements = []
    
    # Recent Error Logs
    enhancements.append("\n## Recent Error Logs")
    enhancements.append("")
    enhancements.append("### Docker API Container Logs (Last 50 lines)")
    enhancements.append("```")
    enhancements.append(get_docker_logs())
    enhancements.append("```")
    enhancements.append("")
    
    # Environment Configuration
    enhancements.append("## Environment Configuration")
    enhancements.append("")
    env_info = get_environment_info()
    enhancements.append("### Docker Status")
    enhancements.append("```")
    enhancements.append(env_info.get("docker_status", "Unknown"))
    enhancements.append("```")
    enhancements.append("")
    enhancements.append("### Environment Variables")
    enhancements.append("```json")
    enhancements.append(json.dumps(env_info.get("environment_variables", {}), indent=2))
    enhancements.append("```")
    enhancements.append("")
    
    # API Endpoints
    enhancements.append("## API Endpoint Configuration")
    enhancements.append("")
    enhancements.append("### Router Registration")
    endpoints = get_api_endpoints()
    for endpoint in endpoints:
        enhancements.append(f"- {endpoint}")
    enhancements.append("")
    
    # Database Schema
    enhancements.append("## Database Schema (Relevant Models)")
    enhancements.append("")
    schema_models = get_database_schema()
    for model in schema_models[:5]:  # Limit to avoid huge file
        enhancements.append("```python")
        enhancements.append(model)
        enhancements.append("```")
        enhancements.append("")
    
    # Configuration Files
    enhancements.append("## Configuration Files")
    enhancements.append("")
    
    config_files = [
        "config/api_keys.yaml",
        "config/tools/example_tool_registry.yaml",
        "imports/system/providers.yaml",
        "imports/system/vector_providers.yaml"
    ]
    
    for config_file in config_files:
        file_path = project_root / config_file
        if file_path.exists():
            enhancements.append(f"### {config_file}")
            enhancements.append("```yaml")
            try:
                content_text = file_path.read_text(encoding='utf-8')
                # Limit size to avoid huge files
                if len(content_text) > 2000:
                    content_text = content_text[:2000] + "\n... (truncated)"
                enhancements.append(content_text)
            except Exception as e:
                enhancements.append(f"ERROR: Could not read file - {e}")
            enhancements.append("```")
            enhancements.append("")
    
    # Integration Dependencies
    enhancements.append("## Integration Dependencies")
    enhancements.append("")
    enhancements.append("### ElevenLabs API Requirements")
    enhancements.append("- **STT Endpoint:** `https://api.elevenlabs.io/v1/speech-to-text`")
    enhancements.append("- **TTS Endpoint:** `https://api.elevenlabs.io/v1/text-to-speech/{voice_id}`")
    enhancements.append("- **Authentication:** `xi-api-key` header")
    enhancements.append("- **Audio Format:** WAV, MP3, or M4A")
    enhancements.append("- **Max File Size:** 25MB")
    enhancements.append("- **Rate Limits:** Based on subscription plan")
    enhancements.append("")
    
    enhancements.append("### LaborForge Agent Integration Points")
    enhancements.append("- **Conversation API:** `/api/conversations/{id}/messages`")
    enhancements.append("- **Agent Factory:** `modules/agents/factory.py`")
    enhancements.append("- **Message Processing:** `modules/message_processor.py`")
    enhancements.append("- **Streaming:** `modules/streaming/unified_manager.py`")
    enhancements.append("")
    
    # Testing Information
    enhancements.append("## Testing Information")
    enhancements.append("")
    enhancements.append("### Manual Test Steps")
    enhancements.append("1. Open voice chat modal")
    enhancements.append("2. Check WebSocket connection status")
    enhancements.append("3. Start recording audio")
    enhancements.append("4. Monitor backend logs for errors")
    enhancements.append("5. Check ElevenLabs API response")
    enhancements.append("6. Verify agent integration")
    enhancements.append("")
    
    enhancements.append("### Expected Error Messages")
    enhancements.append("- `Transcription failed: Voice processing error: Client error '400 Bad Request'`")
    enhancements.append("- `Failed to track voice analytics: ForeignKeyViolation`")
    enhancements.append("- `ElevenLabs voice is not enabled for this ecosystem`")
    enhancements.append("")
    
    # Specific Code Issues
    enhancements.append("## Specific Code Issues")
    enhancements.append("")
    enhancements.append("### 1. Audio Format Conversion")
    enhancements.append("**Problem:** Browser audio chunks need proper WAV format conversion")
    enhancements.append("**Location:** `frontend/src/services/realtimeVoiceChatService.ts:processRecording()`")
    enhancements.append("**Issue:** `MediaRecorder` output format may not match ElevenLabs requirements")
    enhancements.append("")
    
    enhancements.append("### 2. WebSocket Message Flow")
    enhancements.append("**Problem:** Message types and data structures not fully aligned")
    enhancements.append("**Location:** `modules/api/elevenlabs_realtime.py:handle_websocket_message()`")
    enhancements.append("**Issue:** Frontend and backend message format mismatch")
    enhancements.append("")
    
    enhancements.append("### 3. Agent Context Integration")
    enhancements.append("**Problem:** Voice service doesn't use existing conversation context")
    enhancements.append("**Location:** `modules/services/realtime_voice_chat_service.py:process_audio_input()`")
    enhancements.append("**Issue:** Missing integration with `_generate_agent_response()`")
    enhancements.append("")
    
    # Performance Considerations
    enhancements.append("## Performance Considerations")
    enhancements.append("")
    enhancements.append("### Audio Processing")
    enhancements.append("- **Chunk Size:** 1-second audio chunks for real-time processing")
    enhancements.append("- **Memory Usage:** Audio buffers and temporary storage")
    enhancements.append("- **Network:** WebSocket bandwidth for audio streaming")
    enhancements.append("")
    
    enhancements.append("### API Rate Limits")
    enhancements.append("- **ElevenLabs STT:** Based on subscription tier")
    enhancements.append("- **ElevenLabs TTS:** Character limits per request")
    enhancements.append("- **LaborForge:** Agent processing timeouts")
    enhancements.append("")
    
    # Security Considerations
    enhancements.append("## Security Considerations")
    enhancements.append("")
    enhancements.append("### Authentication")
    enhancements.append("- **WebSocket Auth:** JWT token validation")
    enhancements.append("- **API Keys:** Encrypted storage in database")
    enhancements.append("- **HTTPS:** Required for microphone access")
    enhancements.append("")
    
    enhancements.append("### Data Privacy")
    enhancements.append("- **Audio Data:** Temporary processing only")
    enhancements.append("- **Transcriptions:** Stored in conversation history")
    enhancements.append("- **Voice Settings:** User-configurable preferences")
    enhancements.append("")
    
    # Append enhancements to content
    enhanced_content = content + "\n".join(enhancements)
    
    # Write enhanced analysis
    enhanced_file = project_root / "voice_chat_analysis_enhanced.md"
    with open(enhanced_file, 'w', encoding='utf-8') as f:
        f.write(enhanced_content)
    
    print(f"✅ Enhanced analysis created: {enhanced_file}")
    print(f"📊 Original size: {len(content)} characters")
    print(f"📊 Enhanced size: {len(enhanced_content)} characters")
    print(f"📈 Added: {len(enhanced_content) - len(content)} characters")

if __name__ == "__main__":
    enhance_analysis()

