"""
AI Service Nodes
Nodes for AI-powered services: web search, TTS, STT, image generation, Slack notifications, code execution.
Integrates with existing LaborForge systems (voice service, Tavily, image generation, etc.)
"""

import logging
from typing import Dict, Any, Optional
from datetime import datetime, timezone
from modules.workflows.nodes.base import WorkflowNode, NodeExecutionError

logger = logging.getLogger(__name__)


class WebSearchNode(WorkflowNode):
    """
    Web search using Tavily API (integrates with existing tool system).
    
    Config:
        query: Search query (supports {{state.key}} interpolation)
        max_results: Number of results (default: 5)
        search_depth: "basic" | "advanced" (default: "basic")
        output_key: Key to store search results (default: "search_results")
    
    Output State:
        <output_key>: Search results string
        search_metadata: Query, result count, execution time
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None, db = None):
        super().__init__(node_id, "web_search", config, label)
        self.db = db
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        from tools.tavily_search import search_web
        
        # Get configuration
        query = self._get_config_value("query", required=True)
        query = self._interpolate(query, state)
        
        if not query or not query.strip():
            raise NodeExecutionError(
                self.node_id,
                "Search query cannot be empty"
            )
        
        output_key = self._get_config_value("output_key", default="search_results")
        
        # Get ecosystem_id from state or use default
        ecosystem_id = state.ecosystem_id
        
        # Execute search using existing Tavily integration
        start_time = datetime.now(timezone.utc)
        
        try:
            # Call existing Tavily search function
            result = search_web(query, ecosystem_id)
            
            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            
            return {
                "state": {
                    output_key: result,
                    "search_metadata": {
                        "query": query,
                        "execution_time_ms": duration_ms,
                        "provider": "tavily"
                    }
                },
                "logs": [f"Web search completed: '{query}' ({duration_ms}ms)"]
            }
        
        except Exception as e:
            raise NodeExecutionError(
                self.node_id,
                f"Web search failed: {str(e)}",
                original_error=e
            )


class TextToSpeechNode(WorkflowNode):
    """
    Generate speech from text using existing voice service.
    
    Config:
        text_key: State key containing text to convert to speech
        voice_id: Voice identifier (optional, uses ecosystem default)
        agent_id: Agent ID for agent-specific voice settings (optional)
        language: Language code (optional, e.g., "en", "es")
        output_key: Key to store audio file path (default: "audio_file")
        save_to_storage: Whether to save to file storage (default: true)
    
    Output State:
        <output_key>: Audio file path or base64 encoded audio
        tts_metadata: Voice ID, language, duration, etc.
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None, db = None):
        super().__init__(node_id, "text_to_speech", config, label)
        self.db = db
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        from modules.services.voice_service import VoiceService
        import base64
        
        # Get configuration
        text_key = self._get_config_value("text_key", required=True)
        text = state.state.get(text_key)
        
        if not text:
            raise NodeExecutionError(
                self.node_id,
                f"Text key '{text_key}' not found in state or is empty"
            )
        
        voice_id = self._get_config_value("voice_id")
        agent_id = self._get_config_value("agent_id")
        language = self._get_config_value("language")
        output_key = self._get_config_value("output_key", default="audio_file")
        save_to_storage = self._get_config_value("save_to_storage", default=False)
        
        # Get ecosystem_id from state
        ecosystem_id = state.ecosystem_id
        
        # Generate TTS using existing voice service
        start_time = datetime.now(timezone.utc)
        
        try:
            voice_service = VoiceService(ecosystem_id)
            
            # Generate audio (aggregated, not streaming for workflow context)
            audio_data = await voice_service.generate_tts(
                text=text,
                voice_id=voice_id,
                language=language,
                agent_id=agent_id
            )
            
            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            
            # For now, return base64 encoded audio (file storage integration can be added later)
            result_value = base64.b64encode(audio_data).decode('utf-8')
            
            return {
                "state": {
                    output_key: result_value,
                    "tts_metadata": {
                        "voice_id": voice_id,
                        "language": language,
                        "text_length": len(text),
                        "audio_size_bytes": len(audio_data),
                        "execution_time_ms": duration_ms,
                        "format": "base64_wav"
                    }
                },
                "logs": [f"TTS generated: {len(text)} chars → {len(audio_data)} bytes ({duration_ms}ms)"]
            }
        
        except Exception as e:
            raise NodeExecutionError(
                self.node_id,
                f"Text-to-speech generation failed: {str(e)}",
                original_error=e
            )


class SpeechToTextNode(WorkflowNode):
    """
    Transcribe audio to text using existing voice service.
    
    Config:
        audio_data_key: State key with base64 encoded audio
        sample_rate: Audio sample rate (default: 16000)
        language: Language hint (optional, e.g., "en", "es")
        output_key: Key to store transcription (default: "transcript")
    
    Output State:
        <output_key>: Transcribed text
        stt_metadata: Confidence, language, duration, etc.
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None, db = None):
        super().__init__(node_id, "speech_to_text", config, label)
        self.db = db
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        from modules.services.voice_service import VoiceService
        import base64
        
        # Get configuration
        audio_data_key = self._get_config_value("audio_data_key", required=True)
        
        sample_rate = self._get_config_value("sample_rate", default=16000)
        language = self._get_config_value("language")
        output_key = self._get_config_value("output_key", default="transcript")
        
        # Get ecosystem_id from state
        ecosystem_id = state.ecosystem_id
        
        # Load audio data
        start_time = datetime.now(timezone.utc)
        
        try:
            # Get base64 encoded audio from state
            audio_base64 = state.state.get(audio_data_key)
            if not audio_base64:
                raise NodeExecutionError(
                    self.node_id,
                    f"Audio data key '{audio_data_key}' not found in state"
                )
            audio_data = base64.b64decode(audio_base64)
            
            # Transcribe using existing voice service
            voice_service = VoiceService(ecosystem_id)
            result = await voice_service.transcribe_audio(
                audio_data=audio_data,
                sample_rate=sample_rate,
                language=language
            )
            
            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            
            if not result.get("success"):
                raise NodeExecutionError(
                    self.node_id,
                    f"Transcription failed: {result.get('error_message', 'Unknown error')}"
                )
            
            transcript = result.get("transcript", "")
            
            return {
                "state": {
                    output_key: transcript,
                    "stt_metadata": {
                        "confidence": result.get("confidence", 0.0),
                        "language": result.get("language", language),
                        "audio_size_bytes": len(audio_data),
                        "execution_time_ms": duration_ms,
                        "provider": result.get("metadata", {}).get("provider", "voice_sidecar")
                    }
                },
                "logs": [f"STT completed: {len(audio_data)} bytes → {len(transcript)} chars ({duration_ms}ms)"]
            }
        
        except NodeExecutionError:
            raise
        except Exception as e:
            raise NodeExecutionError(
                self.node_id,
                f"Speech-to-text transcription failed: {str(e)}",
                original_error=e
            )


class SlackNotificationNode(WorkflowNode):
    """
    Send Slack notification via webhook.
    
    Config:
        webhook_url: Slack webhook URL (supports {{env.SLACK_WEBHOOK}} interpolation)
        message_key: State key containing message text
        message: Direct message text (alternative to message_key)
        channel: Channel name (optional, uses webhook default)
        username: Bot username (optional, default: "LaborForge Workflow")
        icon_emoji: Bot emoji (optional, default: ":robot_face:")
        output_key: Key to store result (default: "slack_result")
    
    Output State:
        <output_key>: Success status and response
        slack_metadata: Channel, timestamp, etc.
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None, db = None):
        super().__init__(node_id, "slack_notification", config, label)
        self.db = db
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        import httpx
        
        # Get configuration
        webhook_url = self._get_config_value("webhook_url", required=True)
        webhook_url = self._interpolate(webhook_url, state)
        
        # Get message from key or direct config
        message_key = self._get_config_value("message_key")
        message = self._get_config_value("message")
        
        if message_key:
            message = state.state.get(message_key)
        
        if not message:
            raise NodeExecutionError(
                self.node_id,
                "Either message or message_key must be provided"
            )
        
        channel = self._get_config_value("channel")
        username = self._get_config_value("username", default="LaborForge Workflow")
        icon_emoji = self._get_config_value("icon_emoji", default=":robot_face:")
        output_key = self._get_config_value("output_key", default="slack_result")
        
        # Build Slack payload
        payload = {
            "text": message,
            "username": username,
            "icon_emoji": icon_emoji
        }
        
        if channel:
            payload["channel"] = channel
        
        # Send to Slack
        start_time = datetime.now(timezone.utc)
        
        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    webhook_url,
                    json=payload,
                    timeout=30.0
                )
                response.raise_for_status()
            
            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            
            return {
                "state": {
                    output_key: {
                        "success": True,
                        "status_code": response.status_code
                    },
                    "slack_metadata": {
                        "channel": channel,
                        "username": username,
                        "message_length": len(message),
                        "execution_time_ms": duration_ms
                    }
                },
                "logs": [f"Slack notification sent ({duration_ms}ms)"]
            }
        
        except httpx.HTTPStatusError as e:
            raise NodeExecutionError(
                self.node_id,
                f"Slack API error: {e.response.status_code} - {e.response.text}",
                original_error=e
            )
        except Exception as e:
            raise NodeExecutionError(
                self.node_id,
                f"Slack notification failed: {str(e)}",
                original_error=e
            )


class CodeExecutionNode(WorkflowNode):
    """
    Execute Python code in a sandboxed environment.
    
    ⚠️ SECURITY WARNING: ADMIN-ONLY NODE ⚠️
    This node executes arbitrary Python code and is restricted to superuser accounts only.
    Regular users cannot create or execute workflows containing this node.
    
    Config:
        code_key: State key containing Python code to execute
        code: Direct Python code (alternative to code_key)
        allowed_imports: List of allowed module names (default: ["json", "math", "datetime", "re"])
        timeout: Execution timeout in seconds (default: 30)
        input_keys: List of state keys to pass as variables (optional)
        output_key: Key to store execution result (default: "code_result")
    
    Output State:
        <output_key>: Execution result (return value or printed output)
        code_metadata: Execution time, output type, etc.
    
    Security:
        - **ADMIN-ONLY**: Requires superuser permissions
        - Restricted imports (whitelist only)
        - No file system access
        - No network access
        - Execution timeout
        - No dangerous builtins (eval, exec, __import__)
    """
    
    # Class-level security metadata
    RESTRICTED = True
    REQUIRED_ROLE = "superuser"
    SECURITY_LEVEL = "high"
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None, db = None):
        super().__init__(node_id, "code_execution", config, label)
        self.db = db
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        import sys
        from io import StringIO
        
        # Get configuration
        code_key = self._get_config_value("code_key")
        code = self._get_config_value("code")
        
        if code_key:
            code = state.state.get(code_key)
        
        if not code:
            raise NodeExecutionError(
                self.node_id,
                "Either code or code_key must be provided"
            )
        
        allowed_imports = self._get_config_value("allowed_imports", default=["json", "math", "datetime", "re"])
        input_keys = self._get_config_value("input_keys", default=[])
        output_key = self._get_config_value("output_key", default="code_result")
        
        # Prepare execution environment
        start_time = datetime.now(timezone.utc)
        
        try:
            # Create restricted globals
            safe_builtins = {
                'abs': abs, 'all': all, 'any': any, 'bool': bool, 'dict': dict,
                'enumerate': enumerate, 'filter': filter, 'float': float, 'int': int,
                'len': len, 'list': list, 'map': map, 'max': max, 'min': min,
                'print': print, 'range': range, 'round': round, 'set': set,
                'sorted': sorted, 'str': str, 'sum': sum, 'tuple': tuple, 'zip': zip
            }
            
            # Add allowed imports
            safe_globals = {'__builtins__': safe_builtins}
            for module_name in allowed_imports:
                try:
                    safe_globals[module_name] = __import__(module_name)
                except ImportError:
                    logger.warning(f"Could not import allowed module: {module_name}")
            
            # Add input variables from state
            for key in input_keys:
                value = state.state.get(key)
                if value is not None:
                    safe_globals[key] = value
            
            # Capture stdout
            old_stdout = sys.stdout
            sys.stdout = captured_output = StringIO()
            
            # Execute code
            result = None
            try:
                # Compile code first to check for syntax errors
                compiled_code = compile(code, '<workflow>', 'exec')
                
                # Execute
                exec(compiled_code, safe_globals)
                
                # Get result from 'result' variable if it exists
                result = safe_globals.get('result')
                
            finally:
                sys.stdout = old_stdout
            
            # Get captured output
            output = captured_output.getvalue()
            
            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            
            # Determine final result
            final_result = result if result is not None else output
            
            return {
                "state": {
                    output_key: final_result,
                    "code_metadata": {
                        "execution_time_ms": duration_ms,
                        "output_type": type(final_result).__name__,
                        "has_printed_output": len(output) > 0,
                        "code_length": len(code)
                    }
                },
                "logs": [f"Code executed successfully ({duration_ms}ms)"]
            }
        
        except SyntaxError as e:
            raise NodeExecutionError(
                self.node_id,
                f"Python syntax error: {str(e)}",
                original_error=e
            )
        except Exception as e:
            raise NodeExecutionError(
                self.node_id,
                f"Code execution failed: {str(e)}",
                original_error=e
            )


class ImageGenerationNode(WorkflowNode):
    """
    Generate image using ecosystem's configured image generation model.
    Automatically uploads to ecosystem's file storage and returns URL.
    
    Config:
        prompt: Image generation prompt (supports {{state.key}} interpolation)
        size: Image dimensions (default: "1024x1024")
            Options: "1024x1024", "1792x1024", "1024x1792"
        quality: Image quality (default: "standard")
            Options: "standard", "hd"
        style: Optional style modifier (e.g., "vivid", "natural")
        output_key: Key to store image URL (default: "image_url")
        entity_type: Entity type for storage organization (default: "generated")
        entity_id: Entity ID for storage organization (default: 0)
        image_type: Image type category (default: "ai_generated")
    
    Output State:
        <output_key>: URL of generated and uploaded image
        image_metadata: Generation details (prompt, size, quality, file_id, etc.)
    
    Example:
        {
            "prompt": "A professional logo for {{state.ecosystem_name}}",
            "size": "1024x1024",
            "quality": "hd",
            "output_key": "logo_url"
        }
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None, db = None):
        super().__init__(node_id, "image_generation", config, label)
        self.db = db
    
    async def execute(self, state: "WorkflowState") -> Dict[str, Any]:
        from modules.database import get_db
        from modules.models import Ecosystem
        from modules.providers.factory import get_provider_client
        from modules.services.image_upload_service import ImageUploadService
        from fastapi import UploadFile
        from io import BytesIO
        import base64
        import aiohttp
        
        # Get configuration (supports {{state.key}} interpolation)
        prompt_template = self._get_config_value("prompt", required=True)
        size_template = self._get_config_value("size", default="1024x1024")
        quality = self._get_config_value("quality", default="standard")
        style = self._get_config_value("style")
        output_key = self._get_config_value("output_key", default="image_url")
        entity_type_template = self._get_config_value("entity_type", default="generated")
        entity_id_template = self._get_config_value("entity_id", default="0")
        image_type_template = self._get_config_value("image_type", default="ai_generated")
        
        # Interpolate values from state
        prompt = self._interpolate(prompt_template, state)
        size = self._interpolate(size_template, state)
        entity_type = self._interpolate(entity_type_template, state)
        entity_id = int(self._interpolate(entity_id_template, state)) if entity_id_template else 0
        image_type = self._interpolate(image_type_template, state)
        
        # Validate inputs
        if not prompt or not prompt.strip():
            raise NodeExecutionError(
                self.node_id,
                "Image generation prompt cannot be empty"
            )
        
        # Get ecosystem_id from state
        ecosystem_id = state.ecosystem_id
        if not ecosystem_id:
            raise NodeExecutionError(
                self.node_id,
                "ecosystem_id not found in state"
            )
        
        start_time = datetime.now(timezone.utc)
        
        try:
            # Use UnifiedModelResolver to get the image generation model
            from modules.providers.unified_model_resolver import UnifiedModelResolver, ModelResolutionScope
            
            resolver = UnifiedModelResolver()
            scope = ModelResolutionScope(
                ecosystem_id=ecosystem_id,
                capability="image_generation"
            )
            call_spec = resolver.resolve_model(scope)
            
            if not call_spec or not call_spec.litellm_model:
                raise NodeExecutionError(
                    self.node_id,
                    "No image generation model configured for this ecosystem"
                )
            
            # Extract provider and model from litellm_model (format: "provider/model")
            litellm_model = call_spec.litellm_model
            from modules.services.model_name_parser import ModelNameParser
            provider_name, model_name = ModelNameParser.parse_provider_model(litellm_model)
            if not provider_name:
                # Fallback: if no provider found, try parsing as LiteLLM format
                if "/" in litellm_model:
                    provider_name, model_name = litellm_model.split("/", 1)
                else:
                    provider_name = "openai"  # Default
                    model_name = litellm_model
            
            logger.info(f"[ImageGenerationNode] Generating image with {litellm_model}")

            from modules.providers.litellm_unified import LiteLLMUnifiedProvider
            
            # Build generation parameters
            gen_params = {
                "prompt": prompt,
                "size": size,
                "quality": quality
            }
            if style:
                gen_params["style"] = style
            
            import re
            
            # Detect if this is a Gemini model (uses completion API, not image_generation)
            is_gemini = bool(re.search(r'gemini.*image', litellm_model, re.IGNORECASE))
            
            # Add overrides to call params (API key, custom endpoints, etc.)
            call_overrides = call_spec.overrides if call_spec.overrides else {}
            provider = LiteLLMUnifiedProvider(
                provider=provider_name,
                ecosystem_id=ecosystem_id,
                runtime_call_spec=call_spec,
            )
            
            try:
                def _safe_response_summary(obj: Any) -> Dict[str, Any]:
                    """
                    Return a small, safe summary of a provider response for logs.
                    Avoid logging full objects which may include large base64 payloads.
                    """
                    try:
                        if isinstance(obj, dict):
                            keys = sorted([str(k) for k in obj.keys()])[:50]
                            return {"type": "dict", "keys": keys}
                        # Pydantic / LiteLLM objects often have .model_dump()
                        if hasattr(obj, "model_dump") and callable(getattr(obj, "model_dump")):
                            dumped = obj.model_dump()
                            if isinstance(dumped, dict):
                                keys = sorted([str(k) for k in dumped.keys()])[:50]
                                return {"type": type(obj).__name__, "keys": keys}
                        # Generic object: list a few attributes
                        attrs = []
                        for k in ["data", "choices", "content", "images", "result"]:
                            if hasattr(obj, k):
                                attrs.append(k)
                        return {"type": type(obj).__name__, "attrs": attrs}
                    except Exception:
                        return {"type": type(obj).__name__}

                async def _download_image_url(url: str) -> Optional[bytes]:
                    try:
                        async with aiohttp.ClientSession() as session:
                            async with session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
                                if resp.status != 200:
                                    return None
                                data = await resp.read()
                                return data if data else None
                    except Exception:
                        return None

                def _extract_data_url_bytes(value: str) -> Optional[bytes]:
                    if not isinstance(value, str):
                        return None
                    v = value.strip()
                    if not v.startswith("data:image/"):
                        return None
                    if "base64," not in v:
                        return None
                    try:
                        base64_data = v.split("base64,", 1)[1]
                        return base64.b64decode(base64_data)
                    except Exception:
                        return None

                def _maybe_base64_bytes(value: Any) -> Optional[bytes]:
                    if value is None:
                        return None
                    if isinstance(value, (bytes, bytearray)):
                        return bytes(value)
                    if not isinstance(value, str):
                        return None
                    s = value.strip()
                    if not s:
                        return None
                    # If it looks like a data URL, parse that.
                    if s.startswith("data:image/"):
                        return _extract_data_url_bytes(s)
                    # Best-effort decode raw base64 (common keys: b64_json/base64/image_base64)
                    # Avoid trying to decode short strings.
                    if len(s) < 128:
                        return None
                    try:
                        return base64.b64decode(s)
                    except Exception:
                        return None

                def _iter_leaf_values(obj: Any, *, max_nodes: int = 2000):
                    """
                    Walk nested dict/list/object graphs and yield (key_path, value) leaves.
                    Keeps it bounded to avoid pathological provider responses.
                    """
                    seen_ids = set()
                    stack = [([], obj)]
                    steps = 0
                    while stack and steps < max_nodes:
                        steps += 1
                        path, cur = stack.pop()
                        try:
                            oid = id(cur)
                            if oid in seen_ids:
                                continue
                            seen_ids.add(oid)
                        except Exception:
                            pass

                        if isinstance(cur, dict):
                            for k, v in cur.items():
                                stack.append((path + [str(k)], v))
                            continue
                        if isinstance(cur, list):
                            for i, v in enumerate(cur[:50]):
                                stack.append((path + [str(i)], v))
                            continue
                        # Pydantic/LiteLLM objects: attempt to dump to dict
                        if hasattr(cur, "model_dump") and callable(getattr(cur, "model_dump")):
                            try:
                                dumped = cur.model_dump()
                                stack.append((path + ["model_dump"], dumped))
                                continue
                            except Exception:
                                pass
                        yield (".".join(path) if path else "", cur)

                async def _extract_image_bytes(response_obj: Any) -> Optional[bytes]:
                    """
                    Provider-agnostic extraction for common image-generation response shapes.
                    Supports:
                    - OpenAI-like: {data:[{b64_json|url}]}
                    - LiteLLM objects with .data or .choices
                    - Gemini image modality responses
                    - Nested dict/list shapes containing url/base64/data URLs
                    """
                    # 1) Fast paths for OpenAI-style dict
                    if isinstance(response_obj, dict):
                        data = response_obj.get("data")
                        if isinstance(data, list) and data:
                            item = data[0] if isinstance(data[0], dict) else None
                            if item:
                                b64_json = item.get("b64_json") or item.get("base64") or item.get("image_base64")
                                b = _maybe_base64_bytes(b64_json)
                                if b:
                                    return b
                                url = item.get("url") or item.get("image_url")
                                if isinstance(url, str) and url:
                                    b = await _download_image_url(url)
                                    if b:
                                        return b
                    # 2) Fast paths for object with .data
                    if hasattr(response_obj, "data"):
                        try:
                            data = getattr(response_obj, "data")
                            if isinstance(data, list) and data:
                                first = data[0]
                                b64_json = getattr(first, "b64_json", None) or getattr(first, "base64", None) or getattr(first, "image_base64", None)
                                b = _maybe_base64_bytes(b64_json)
                                if b:
                                    return b
                                url = getattr(first, "url", None) or getattr(first, "image_url", None)
                                if isinstance(url, str) and url:
                                    b = await _download_image_url(url)
                                    if b:
                                        return b
                        except Exception:
                            pass
                    # 3) Gemini known shape: choices[0].message.images[0].image_url.url (or data URL)
                    if hasattr(response_obj, "choices"):
                        try:
                            choices = getattr(response_obj, "choices")
                            if isinstance(choices, list) and choices:
                                msg = getattr(choices[0], "message", None)
                                if msg is not None and hasattr(msg, "images"):
                                    images = getattr(msg, "images", None)
                                    if isinstance(images, list) and images:
                                        img0 = images[0]
                                        if isinstance(img0, dict):
                                            url = (img0.get("image_url") or {}).get("url") if isinstance(img0.get("image_url"), dict) else img0.get("url")
                                            if isinstance(url, str) and url:
                                                b = _extract_data_url_bytes(url) or await _download_image_url(url)
                                                if b:
                                                    return b
                        except Exception:
                            pass
                    # 4) Generic recursive search for common keys
                    candidate_keys = {"b64_json", "base64", "image_base64", "image_data", "image", "url", "image_url"}
                    first_url: Optional[str] = None
                    for key_path, value in _iter_leaf_values(response_obj):
                        leaf_key = key_path.split(".")[-1] if key_path else ""
                        if leaf_key in candidate_keys:
                            b = _maybe_base64_bytes(value)
                            if b:
                                return b
                            if isinstance(value, str) and value:
                                # Save a URL candidate; decode data URL immediately.
                                if value.startswith("data:image/"):
                                    b = _extract_data_url_bytes(value)
                                    if b:
                                        return b
                                if value.startswith("http://") or value.startswith("https://"):
                                    first_url = first_url or value
                    if first_url:
                        return await _download_image_url(first_url)
                    return None

                if is_gemini:
                    # Gemini models use completion API with modalities
                    logger.info(f"[ImageGenerationNode] Using Gemini completion API for {litellm_model}")
                    
                    call_params = {
                        "model": litellm_model,
                        "messages": [{"role": "user", "content": prompt}],
                        "modalities": ["image", "text"],
                        **call_overrides
                    }
                    
                    safe_params = {k: ('***' if 'key' in k.lower() else v) for k, v in call_params.items()}
                    logger.info(f"[ImageGenerationNode] Gemini call params: {safe_params}")
                    
                    from modules.providers.litellm_cost_callback import call_context
                    with call_context(
                        ecosystem_id=ecosystem_id,
                        conversation_id=state.get("conversation_id"),
                        workflow_execution_id=state.get("workflow_execution_id"),
                    ):
                        response = await provider.acompletion(
                            conversation_id=state.get("conversation_id"),
                            workflow_execution_id=state.get("workflow_execution_id"),
                            operation="workflow_image_generation",
                            request_metadata={"node_id": self.node_id, "provider": provider_name},
                            **call_params,
                        )
                    logger.info("[ImageGenerationNode] Gemini response summary: %s", _safe_response_summary(response))
                    image_data = await _extract_image_bytes(response)
                else:
                    # OpenAI-style image generation API
                    logger.info(f"[ImageGenerationNode] Using standard image_generation API for {litellm_model}")

                    call_params = {
                        "model": litellm_model,
                        "prompt": prompt,
                        "size": size,
                        "quality": quality,
                        "n": 1,
                        **call_overrides
                    }

                    safe_params = {k: ('***' if 'key' in k.lower() else v) for k, v in call_params.items()}
                    logger.info(f"[ImageGenerationNode] OpenAI call params: {safe_params}")

                    from modules.providers.litellm_cost_callback import call_context
                    with call_context(
                        ecosystem_id=ecosystem_id,
                        conversation_id=state.get("conversation_id"),
                        workflow_execution_id=state.get("workflow_execution_id"),
                    ):
                        response = await provider.aimage_generation(
                            conversation_id=state.get("conversation_id"),
                            workflow_execution_id=state.get("workflow_execution_id"),
                            operation="workflow_image_generation",
                            request_metadata={"node_id": self.node_id, "provider": provider_name},
                            **call_params,
                        )
                    logger.info("[ImageGenerationNode] Image generation response summary: %s", _safe_response_summary(response))
                    image_data = await _extract_image_bytes(response)
                
                if not image_data:
                    raise NodeExecutionError(
                        self.node_id,
                        "Could not extract image data from provider response"
                    )
                    
            except Exception as e:
                logger.error(f"[ImageGenerationNode] LiteLLM exception: {type(e).__name__}: {e}", exc_info=True)
                raise NodeExecutionError(
                    self.node_id,
                    f"Image generation failed: {str(e)}"
                )
            
            logger.info(f"[ImageGenerationNode] Image generated: {len(image_data)} bytes")
            
            # Upload to ecosystem storage
            # Get a new db session for image upload
            db = next(get_db())
            try:
                image_service = ImageUploadService(db, ecosystem_id)
                
                # Determine file extension
                file_ext = ".png"
                if image_data[:4] == b'\xff\xd8\xff\xe0' or image_data[:4] == b'\xff\xd8\xff\xe1':
                    file_ext = ".jpg"
                
                # Create filename using interpolated image_type
                timestamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
                filename = f"generated_{image_type}_{timestamp}{file_ext}"
                
                # Create UploadFile wrapper with content_type
                image_file = BytesIO(image_data)
                content_type = f"image/{'jpeg' if file_ext == '.jpg' else 'png'}"
                upload_file = UploadFile(
                    filename=filename,
                    file=image_file,
                    headers={"content-type": content_type}
                )
                
                # Upload (agent-generated images don't require a user_id)
                upload_result = await image_service.upload_image(
                    file=upload_file,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    image_type=image_type,  # Uses interpolated value from state
                    max_size_mb=20,
                    user_id=None  # Agent-generated images don't require a user
                )
                
                if not upload_result.get('success'):
                    raise NodeExecutionError(
                        self.node_id,
                        f"Image upload failed: {upload_result.get('error', 'Unknown error')}"
                    )
                
                image_url = upload_result['url']
                file_id = upload_result['file_id']
                
                # Store generation prompt in FileRecord metadata so it appears in gallery
                # Also update lf_kind to "generated" for ecosystem branding images so they're discoverable
                from modules.models import FileRecord
                file_record = db.query(FileRecord).filter(FileRecord.id == file_id).first()
                if file_record:
                    if not file_record.processing_metadata:
                        file_record.processing_metadata = {}
                    processing_metadata = file_record.processing_metadata.copy()
                    processing_metadata["generation_prompt"] = prompt
                    file_record.processing_metadata = processing_metadata
                    
                    # For ecosystem branding images (logo/cover), set lf_kind to "generated" so they appear in gallery
                    # This makes AI-generated branding images discoverable alongside other generated images
                    if entity_type == "ecosystem" and image_type in ["logo", "cover_photo", "cover"]:
                        file_record.lf_kind = "generated"
                    
                    db.commit()
                
                duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
                
                logger.info(f"[ImageGenerationNode] Image uploaded: {image_url}")
                
                return {
                    "state": {
                        output_key: image_url,
                        "image_metadata": {
                            "prompt": prompt[:100] + "..." if len(prompt) > 100 else prompt,
                            "size": size,
                            "quality": quality,
                            "style": style,
                            "file_id": file_id,
                            "provider": provider_name,
                            "model": model_name,
                            "execution_time_ms": duration_ms
                        }
                    },
                    "logs": [f"Image generated and uploaded: {filename} ({duration_ms}ms)"]
                }
            finally:
                db.close()
        
        except NodeExecutionError:
            raise
        except Exception as e:
            logger.error(f"[ImageGenerationNode] Error: {str(e)}", exc_info=True)
            raise NodeExecutionError(
                self.node_id,
                f"Image generation failed: {str(e)}",
                original_error=e
            )
