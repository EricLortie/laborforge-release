#!/usr/bin/env python3
"""
Voice Chat System Analysis Compiler
Compiles all voice chat related files into a single comprehensive analysis document
for LLM review and end-to-end analysis.
"""

import os
import sys
import json
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Any

def get_project_root():
    """Get the project root directory"""
    return Path(__file__).parent.parent

def read_file_content(file_path: Path) -> str:
    """Read file content with error handling"""
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            return f.read()
    except Exception as e:
        return f"ERROR: Could not read file - {e}"

def get_file_info(file_path: Path) -> Dict[str, Any]:
    """Get file metadata"""
    try:
        stat = file_path.stat()
        return {
            "path": str(file_path.relative_to(get_project_root())),
            "size": stat.st_size,
            "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
            "lines": len(read_file_content(file_path).splitlines())
        }
    except Exception as e:
        return {"path": str(file_path), "error": str(e)}

def compile_voice_chat_analysis():
    """Compile comprehensive voice chat analysis"""
    
    project_root = get_project_root()
    
    # Define all voice chat related files
    voice_chat_files = {
        "Frontend Components": [
            "frontend/src/components/voice/VoiceChatModal.tsx",
            "frontend/src/components/voice/RealtimeVoiceChatModal.tsx",
            "frontend/src/components/voice/RealTimeVoiceChat.tsx",
            "frontend/src/components/ChatWindow.tsx",
        ],
        "Frontend Services": [
            "frontend/src/services/elevenLabsRealTimeService.ts",
            "frontend/src/services/realtimeVoiceChatService.ts",
            "frontend/src/services/voiceApi.ts",
        ],
        "Frontend Hooks": [
            "frontend/src/hooks/useElevenLabsRealTimeConversation.ts",
            "frontend/src/hooks/useVoiceChatModal.ts",
        ],
        "Backend API": [
            "modules/api/elevenlabs_realtime.py",
            "modules/api/realtime_voice_chat.py",  # May not exist
        ],
        "Backend Services": [
            "modules/services/realtime_voice_chat_service.py",
            "modules/services/elevenlabs_realtime_service.py",
            "modules/services/voice_service.py",
        ],
        "Voice Tools": [
            "tools/voice/base.py",
            "tools/voice/transcribe_audio.py",
            "tools/voice/speak_text.py",
        ],
        "Configuration": [
            "docker/docker-compose.dev.yml",
            "docker/nginx-https.conf",
        ],
        "Core System Integration": [
            "modules/api/conversations.py",
            "modules/langchain_agents.py",
            "modules/message_processor.py",
            "modules/streaming/unified_manager.py",
            "modules/cascading_config.py",
            "modules/ecosystem_api_keys.py",
            "modules/providers/factory.py",
            "modules/providers/registry.py",
        ],
        "Database Models": [
            "modules/models.py",
        ],
        "Analytics": [
            "modules/analytics/tool_analytics.py",
        ],
        "Documentation": [
            "docs/architecture/CONVERSATION_FLOW_ANALYSIS.md",
        ]
    }
    
    analysis_content = []
    
    # Header
    analysis_content.append("# LaborForge Voice Chat System - Comprehensive Analysis")
    analysis_content.append(f"Generated: {datetime.now().isoformat()}")
    analysis_content.append("=" * 80)
    analysis_content.append("")
    
    # Executive Summary
    analysis_content.append("## Executive Summary")
    analysis_content.append("")
    analysis_content.append("This document contains a comprehensive analysis of the LaborForge voice chat system.")
    analysis_content.append("The system implements real-time voice chat using LaborForge agents with ElevenLabs TTS/STT.")
    analysis_content.append("")
    analysis_content.append("### Current Status")
    analysis_content.append("- ✅ Frontend infrastructure complete")
    analysis_content.append("- ✅ WebSocket communication working")
    analysis_content.append("- ✅ Authentication and session management")
    analysis_content.append("- ❌ ElevenLabs STT API integration (400 Bad Request)")
    analysis_content.append("- ❌ Agent integration gap")
    analysis_content.append("- ❌ Audio format pipeline issues")
    analysis_content.append("")
    
    # System Architecture Overview
    analysis_content.append("## System Architecture Overview")
    analysis_content.append("")
    analysis_content.append("```")
    analysis_content.append("Frontend (React + WebSocket)")
    analysis_content.append("    ↓")
    analysis_content.append("WebSocket API (/api/elevenlabs/realtime)")
    analysis_content.append("    ↓")
    analysis_content.append("Voice Chat Service")
    analysis_content.append("    ↓")
    analysis_content.append("ElevenLabs STT API ← ❌ BROKEN")
    analysis_content.append("    ↓")
    analysis_content.append("Agent Processing ← ❌ NOT INTEGRATED")
    analysis_content.append("    ↓")
    analysis_content.append("ElevenLabs TTS API")
    analysis_content.append("    ↓")
    analysis_content.append("Audio Response to Frontend")
    analysis_content.append("```")
    analysis_content.append("")
    
    # File Analysis
    for category, files in voice_chat_files.items():
        analysis_content.append(f"## {category}")
        analysis_content.append("")
        
        for file_path_str in files:
            file_path = project_root / file_path_str
            
            if not file_path.exists():
                analysis_content.append(f"### ❌ {file_path_str} (FILE NOT FOUND)")
                analysis_content.append("")
                continue
            
            file_info = get_file_info(file_path)
            content = read_file_content(file_path)
            
            analysis_content.append(f"### {file_info['path']}")
            analysis_content.append(f"**Size:** {file_info['size']} bytes | **Lines:** {file_info['lines']} | **Modified:** {file_info['modified']}")
            analysis_content.append("")
            analysis_content.append("```")
            analysis_content.append(content)
            analysis_content.append("```")
            analysis_content.append("")
    
    # Integration Points Analysis
    analysis_content.append("## Critical Integration Points")
    analysis_content.append("")
    analysis_content.append("### 1. Frontend → Backend WebSocket")
    analysis_content.append("- **File:** `frontend/src/services/realtimeVoiceChatService.ts`")
    analysis_content.append("- **Endpoint:** `wss://laborforge.local:8080/api/elevenlabs/realtime/{ecosystemId}/{conversationId}`")
    analysis_content.append("- **Status:** ✅ Working")
    analysis_content.append("")
    
    analysis_content.append("### 2. Backend WebSocket → Voice Service")
    analysis_content.append("- **File:** `modules/api/elevenlabs_realtime.py`")
    analysis_content.append("- **Service:** `modules/services/realtime_voice_chat_service.py`")
    analysis_content.append("- **Status:** ✅ Working")
    analysis_content.append("")
    
    analysis_content.append("### 3. Voice Service → ElevenLabs STT")
    analysis_content.append("- **File:** `tools/voice/transcribe_audio.py`")
    analysis_content.append("- **API:** `https://api.elevenlabs.io/v1/speech-to-text`")
    analysis_content.append("- **Status:** ❌ BROKEN (400 Bad Request)")
    analysis_content.append("")
    
    analysis_content.append("### 4. Voice Service → Agent System")
    analysis_content.append("- **File:** `modules/services/realtime_voice_chat_service.py`")
    analysis_content.append("- **Integration:** Missing connection to `modules/api/conversations.py`")
    analysis_content.append("- **Status:** ❌ NOT INTEGRATED")
    analysis_content.append("")
    
    analysis_content.append("### 5. Agent System → TTS")
    analysis_content.append("- **File:** `tools/voice/speak_text.py`")
    analysis_content.append("- **Status:** ❌ NOT INTEGRATED")
    analysis_content.append("")
    
    # Error Analysis
    analysis_content.append("## Error Analysis")
    analysis_content.append("")
    analysis_content.append("### Current Errors")
    analysis_content.append("")
    analysis_content.append("1. **ElevenLabs STT API 400 Bad Request**")
    analysis_content.append("   - **Location:** `tools/voice/transcribe_audio.py:_transcribe_audio()`")
    analysis_content.append("   - **Cause:** Incorrect audio format or request parameters")
    analysis_content.append("   - **Impact:** Blocks all voice transcription")
    analysis_content.append("")
    analysis_content.append("2. **Agent Integration Missing**")
    analysis_content.append("   - **Location:** `modules/services/realtime_voice_chat_service.py`")
    analysis_content.append("   - **Cause:** Voice service doesn't integrate with existing agent system")
    analysis_content.append("   - **Impact:** No agent responses even if transcription worked")
    analysis_content.append("")
    analysis_content.append("3. **Analytics Foreign Key Constraint**")
    analysis_content.append("   - **Location:** `tools/voice/base.py:_track_voice_analytics()`")
    analysis_content.append("   - **Cause:** Using invalid agent_id=0")
    analysis_content.append("   - **Impact:** Analytics tracking fails")
    analysis_content.append("")
    
    # Recommended Fixes
    analysis_content.append("## Recommended Fixes")
    analysis_content.append("")
    analysis_content.append("### Priority 1: Fix ElevenLabs STT API")
    analysis_content.append("1. Debug audio format conversion (Browser → WAV → ElevenLabs)")
    analysis_content.append("2. Verify request parameters match ElevenLabs API spec")
    analysis_content.append("3. Add proper error handling and logging")
    analysis_content.append("")
    
    analysis_content.append("### Priority 2: Integrate with Agent System")
    analysis_content.append("1. Connect voice service to existing conversation system")
    analysis_content.append("2. Use `_generate_agent_response()` for processing")
    analysis_content.append("3. Integrate voice messages with chat history")
    analysis_content.append("")
    
    analysis_content.append("### Priority 3: Complete TTS Integration")
    analysis_content.append("1. Connect agent responses to TTS service")
    analysis_content.append("2. Stream audio responses back to frontend")
    analysis_content.append("3. Implement proper audio playback")
    analysis_content.append("")
    
    # Alternative Approaches
    analysis_content.append("## Alternative Approaches")
    analysis_content.append("")
    analysis_content.append("### Option A: Fix Current Implementation")
    analysis_content.append("- **Effort:** High")
    analysis_content.append("- **Risk:** High")
    analysis_content.append("- **Result:** Complex, isolated voice system")
    analysis_content.append("")
    
    analysis_content.append("### Option B: Integrate with Existing Chat")
    analysis_content.append("- **Effort:** Medium")
    analysis_content.append("- **Risk:** Low")
    analysis_content.append("- **Result:** Voice overlay on existing chat system")
    analysis_content.append("")
    
    analysis_content.append("### Option C: Simplified Voice Chat")
    analysis_content.append("- **Effort:** Low")
    analysis_content.append("- **Risk:** Low")
    analysis_content.append("- **Result:** Basic voice input/output with existing agents")
    analysis_content.append("")
    
    # Testing Strategy
    analysis_content.append("## Testing Strategy")
    analysis_content.append("")
    analysis_content.append("### Unit Tests Needed")
    analysis_content.append("1. Audio format conversion")
    analysis_content.append("2. ElevenLabs API request format")
    analysis_content.append("3. WebSocket message handling")
    analysis_content.append("4. Agent integration")
    analysis_content.append("")
    
    analysis_content.append("### Integration Tests Needed")
    analysis_content.append("1. End-to-end voice chat flow")
    analysis_content.append("2. Error handling and recovery")
    analysis_content.append("3. Performance under load")
    analysis_content.append("")
    
    # Conclusion
    analysis_content.append("## Conclusion")
    analysis_content.append("")
    analysis_content.append("The LaborForge voice chat system has a solid foundation but requires significant")
    analysis_content.append("integration work to be functional. The main issues are:")
    analysis_content.append("")
    analysis_content.append("1. **ElevenLabs STT API integration is broken**")
    analysis_content.append("2. **Voice service is isolated from existing agent system**")
    analysis_content.append("3. **Audio format pipeline needs debugging**")
    analysis_content.append("")
    analysis_content.append("**Recommendation:** Fix the STT API integration first, then integrate with")
    analysis_content.append("the existing agent system for a proper end-to-end voice chat experience.")
    analysis_content.append("")
    
    return "\n".join(analysis_content)

def main():
    """Main function"""
    print("🔍 Compiling LaborForge Voice Chat Analysis...")
    
    try:
        analysis = compile_voice_chat_analysis()
        
        # Write to file
        output_file = get_project_root() / "voice_chat_analysis.md"
        with open(output_file, 'w', encoding='utf-8') as f:
            f.write(analysis)
        
        print(f"✅ Analysis compiled successfully!")
        print(f"📄 Output file: {output_file}")
        print(f"📊 Size: {len(analysis)} characters")
        print(f"📝 Lines: {len(analysis.splitlines())}")
        
        # Also create a JSON summary
        summary = {
            "generated_at": datetime.now().isoformat(),
            "output_file": str(output_file),
            "size_chars": len(analysis),
            "size_lines": len(analysis.splitlines()),
            "status": "READY_FOR_LLM_ANALYSIS"
        }
        
        summary_file = get_project_root() / "voice_chat_summary.json"
        with open(summary_file, 'w', encoding='utf-8') as f:
            json.dump(summary, f, indent=2)
        
        print(f"📋 Summary: {summary_file}")
        
    except Exception as e:
        print(f"❌ Error compiling analysis: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()

