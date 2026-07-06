# Voice Chat Integration with LaborForge Architecture

## Executive Summary

This document provides a production-ready plan for integrating voice chat into LaborForge's existing LangGraph stack, multi-tenant system, and agent infrastructure. The plan leverages all existing components while adding the refined voice capabilities identified in the previous analysis.

## Existing LaborForge Architecture Analysis

### Current LangGraph Integration Points

#### 1. **UnifiedAgent System** (`modules/agents/unified_agent.py`)
- **LangGraph StateGraph** with tool integration
- **Provider factory integration** via `get_llm_client()`
- **Cascading configuration** for ecosystem/agent settings
- **Tool adapter system** via `LaborForgeToolAdapter`
- **Memory integration** with conversation history

#### 2. **Conversation API** (`modules/api/conversations.py`)
- **Streaming support** via `unified_streaming_manager`
- **Message processing** with `_generate_agent_response()`
- **Agent creation** with ecosystem context
- **Tool execution** with retry logic and analytics
- **Cost tracking** and token counting

#### 3. **Streaming System** (`modules/streaming/unified_manager.py`)
- **Provider adapters** for different LLM providers
- **Unified streaming state** management
- **Ecosystem context** injection
- **Tool configuration** handling

#### 4. **Voice Tool Infrastructure** (`tools/voice/base.py`)
- **BaseVoiceTool** class with ecosystem integration
- **API key management** via `EcosystemAPIKeyManager`
- **Analytics tracking** with `get_tool_analytics_service`
- **Configuration inheritance** via `CascadingConfigManager`

## Integration Strategy

### Phase 1: Extend Existing Voice Tools for Real-time

#### 1.1 Enhance BaseVoiceTool for Real-time Support

```python
# tools/voice/realtime_base.py
from tools.voice.base import BaseVoiceTool
from typing import Dict, Any, Optional, Callable, AsyncGenerator
import asyncio
import json

class RealtimeVoiceTool(BaseVoiceTool):
    """Enhanced base class for real-time voice tools"""
    
    def __init__(self, tool_id: str, name: str, description: str, ecosystem_id: int):
        super().__init__(tool_id, name, description, ecosystem_id)
        self.streaming_callbacks: Dict[str, Callable] = {}
    
    async def _execute_realtime(
        self,
        input_data: Any,
        on_partial_result: Optional[Callable[[Any], None]] = None,
        on_final_result: Optional[Callable[[Any], None]] = None,
        on_error: Optional[Callable[[str], None]] = None
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """Execute real-time processing with callbacks"""
        try:
            # Register callbacks
            self.streaming_callbacks = {
                'partial': on_partial_result,
                'final': on_final_result,
                'error': on_error
            }
            
            # Process with streaming
            async for result in self._process_realtime_stream(input_data):
                yield result
                
        except Exception as e:
            if on_error:
                on_error(str(e))
            raise
    
    async def _process_realtime_stream(self, input_data: Any) -> AsyncGenerator[Dict[str, Any], None]:
        """Override in subclasses for real-time processing"""
        raise NotImplementedError
```

#### 1.2 Create Real-time STT Tool

```python
# tools/voice/realtime_transcribe.py
from tools.voice.realtime_base import RealtimeVoiceTool
from typing import Dict, Any, AsyncGenerator
import asyncio
import base64

class RealtimeTranscribeTool(RealtimeVoiceTool):
    """Real-time speech-to-text using ElevenLabs WebSocket"""
    
    def __init__(self, ecosystem_id: int):
        super().__init__(
            tool_id="realtime_transcribe",
            name="Real-time Speech to Text",
            description="Convert speech to text in real-time using ElevenLabs STT",
            ecosystem_id=ecosystem_id
        )
        self.elevenlabs_proxy = None
    
    async def _execute(self, args: Dict[str, Any]) -> Dict[str, Any]:
        """Execute real-time transcription"""
        # This will be called by the existing tool system
        # For real-time, we'll use the WebSocket handler instead
        return {"status": "real_time_mode", "message": "Use WebSocket for real-time processing"}
    
    async def _process_realtime_stream(self, pcm_chunks: list) -> AsyncGenerator[Dict[str, Any], None]:
        """Process PCM chunks in real-time"""
        try:
            # Initialize ElevenLabs proxy if not already done
            if not self.elevenlabs_proxy:
                await self._initialize_proxy()
            
            # Send PCM chunks to ElevenLabs
            for chunk in pcm_chunks:
                await self.elevenlabs_proxy.send_pcm_chunk(chunk)
                
                # Yield partial results if available
                if hasattr(self.elevenlabs_proxy, 'latest_transcript'):
                    yield {
                        "type": "partial_transcript",
                        "text": self.elevenlabs_proxy.latest_transcript,
                        "is_final": False
                    }
            
            # Commit audio for final processing
            await self.elevenlabs_proxy.commit_audio()
            
            # Wait for final transcript
            final_transcript = await self.elevenlabs_proxy.get_final_transcript()
            
            yield {
                "type": "final_transcript",
                "text": final_transcript,
                "is_final": True
            }
            
        except Exception as e:
            yield {
                "type": "error",
                "error": str(e)
            }
    
    async def _initialize_proxy(self):
        """Initialize ElevenLabs proxy with ecosystem configuration"""
        from modules.services.elevenlabs_realtime_proxy import ElevenLabsRealtimeProxy
        
        voice_config = await self._get_voice_config()
        self.elevenlabs_proxy = ElevenLabsRealtimeProxy(self.ecosystem_id)
        await self.elevenlabs_proxy.initialize(voice_config)
```

#### 1.3 Create Real-time TTS Tool

```python
# tools/voice/realtime_speak.py
from tools.voice.realtime_base import RealtimeVoiceTool
from typing import Dict, Any, AsyncGenerator

class RealtimeSpeakTool(RealtimeVoiceTool):
    """Real-time text-to-speech using ElevenLabs WebSocket"""
    
    def __init__(self, ecosystem_id: int):
        super().__init__(
            tool_id="realtime_speak",
            name="Real-time Text to Speech",
            description="Convert text to speech in real-time using ElevenLabs TTS",
            ecosystem_id=ecosystem_id
        )
        self.elevenlabs_proxy = None
    
    async def _process_realtime_stream(self, text: str) -> AsyncGenerator[Dict[str, Any], None]:
        """Process text to speech in real-time"""
        try:
            # Initialize ElevenLabs proxy if not already done
            if not self.elevenlabs_proxy:
                await self._initialize_proxy()
            
            # Request TTS generation
            await self.elevenlabs_proxy.request_tts(text)
            
            # Stream audio chunks as they arrive
            async for audio_chunk in self.elevenlabs_proxy.get_audio_stream():
                yield {
                    "type": "audio_chunk",
                    "data": audio_chunk,
                    "format": "pcm"
                }
            
            yield {
                "type": "tts_complete",
                "message": "TTS generation completed"
            }
            
        except Exception as e:
            yield {
                "type": "error",
                "error": str(e)
            }
```

### Phase 2: Integrate with Existing Conversation System

... (remaining content unchanged)




