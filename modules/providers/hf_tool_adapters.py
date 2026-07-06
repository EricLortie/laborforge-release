"""
HuggingFace Tool Calling Adapters

This module provides HF-specific tool calling adapters for different backends:
- OpenAI-compatible (vLLM, TGI)
- Transformers local
- HF Inference API
"""

import json
import logging
import re
from typing import Dict, List, Any, Optional, Set
from dataclasses import dataclass
from enum import Enum

from langchain_core.messages import BaseMessage, SystemMessage, AIMessage, ToolMessage
from modules.providers.capability_system import Capability, Transport
from modules.providers.hf_model_discovery import HFBackend

logger = logging.getLogger(__name__)

class HFToolCallFormat(Enum):
    """Tool call format types for HF models."""
    OPENAI_NATIVE = "openai_native"  # Native OpenAI format
    PROMPT_JSON = "prompt_json"      # Prompt-driven JSON format
    FUNCTIONARY = "functionary"      # Functionary-specific format

@dataclass
class HFToolCall:
    """Standardized tool call representation."""
    id: str
    name: str
    arguments: Dict[str, Any]
    format: HFToolCallFormat

class HFToolAdapter:
    """Base class for HF tool calling adapters."""
    
    def __init__(self, backend: HFBackend, model_id: str):
        self.backend = backend
        self.model_id = model_id
        self.logger = logging.getLogger(__name__)
    
    def supports_tools(self) -> bool:
        """Check if this backend supports tool calling."""
        return self.backend in {HFBackend.OPENAI_COMPAT, HFBackend.TRANSFORMERS}
    
    def prepare_messages(self, messages: List[BaseMessage], tools: List[Dict[str, Any]]) -> List[BaseMessage]:
        """Prepare messages for this backend."""
        return messages
    
    def prepare_tool_schemas(self, tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Prepare tool schemas for this backend."""
        return tools
    
    def extract_tool_calls(self, ai_message: AIMessage) -> List[HFToolCall]:
        """Extract tool calls from AI message."""
        return []
    
    def create_tool_message(self, tool_call_id: str, content: str) -> ToolMessage:
        """Create a tool message response."""
        return ToolMessage(tool_call_id=tool_call_id, content=content)

class HFOpenAICompatAdapter(HFToolAdapter):
    """Adapter for OpenAI-compatible HF backends (vLLM, TGI)."""
    
    def __init__(self, model_id: str):
        super().__init__(HFBackend.OPENAI_COMPAT, model_id)
        self.tool_call_format = HFToolCallFormat.OPENAI_NATIVE
    
    def supports_tools(self) -> bool:
        return True
    
    def prepare_tool_schemas(self, tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Convert tools to OpenAI format."""
        openai_tools = []
        for tool in tools:
            openai_tool = {
                "type": "function",
                "function": {
                    "name": tool["name"],
                    "description": tool.get("description", ""),
                    "parameters": tool.get("parameters", {})
                }
            }
            openai_tools.append(openai_tool)
        return openai_tools
    
    def extract_tool_calls(self, ai_message: AIMessage) -> List[HFToolCall]:
        """Extract tool calls from OpenAI-compatible response."""
        tool_calls = []
        
        if hasattr(ai_message, 'tool_calls') and ai_message.tool_calls:
            for tool_call in ai_message.tool_calls:
                try:
                    # Parse tool call format
                    if isinstance(tool_call, dict):
                        call_id = tool_call.get("id", "")
                        
                        # Handle different formats
                        if "function" in tool_call:
                            # OpenAI format
                            function = tool_call.get("function", {})
                            name = function.get("name", "")
                            arguments_str = function.get("arguments", "{}")
                            
                            # Parse arguments JSON
                            try:
                                arguments = json.loads(arguments_str)
                            except json.JSONDecodeError:
                                self.logger.warning(f"Invalid tool call arguments: {arguments_str}")
                                arguments = {}
                        else:
                            # Direct format (name, args)
                            name = tool_call.get("name", "")
                            arguments = tool_call.get("args", {})
                        
                        tool_calls.append(HFToolCall(
                            id=call_id,
                            name=name,
                            arguments=arguments,
                            format=HFToolCallFormat.OPENAI_NATIVE
                        ))
                except Exception as e:
                    self.logger.error(f"Error parsing tool call: {e}")
                    continue
        
        return tool_calls

class HFTransformersAdapter(HFToolAdapter):
    """Adapter for local transformers backend with prompted tool calling."""
    
    def __init__(self, model_id: str):
        super().__init__(HFBackend.TRANSFORMERS, model_id)
        self.tool_call_format = HFToolCallFormat.PROMPT_JSON
        self.tool_instruction = self._build_tool_instruction()
    
    def _build_tool_instruction(self) -> str:
        """Build tool calling instruction for the model."""
        return (
            "You are a helpful assistant that can use tools. "
            "When you need to use a tool, output ONLY a JSON object with the following format:\n"
            '{"tool_name": "<tool_name>", "arguments": {"param1": "value1", "param2": "value2"}}\n'
            "Do not include any other text or explanation. "
            "If no tool is needed, respond normally in natural language."
        )
    
    def supports_tools(self) -> bool:
        return True
    
    def prepare_messages(self, messages: List[BaseMessage], tools: List[Dict[str, Any]]) -> List[BaseMessage]:
        """Prepare messages with tool instruction and available tools."""
        if not tools:
            return messages
        
        # Build tool list for the prompt
        tool_list = []
        for tool in tools:
            tool_desc = f"- {tool['name']}: {tool.get('description', 'No description')}"
            if 'parameters' in tool and 'properties' in tool['parameters']:
                params = tool['parameters']['properties']
                if params:
                    param_list = [f"{name}: {param.get('type', 'string')}" for name, param in params.items()]
                    tool_desc += f" (Parameters: {', '.join(param_list)})"
            tool_list.append(tool_desc)
        
        # Create system message with tools
        tool_instruction = f"{self.tool_instruction}\n\nAvailable tools:\n" + "\n".join(tool_list)
        system_msg = SystemMessage(content=tool_instruction)
        
        # Insert system message at the beginning
        return [system_msg] + messages
    
    def extract_tool_calls(self, ai_message: AIMessage) -> List[HFToolCall]:
        """Extract tool calls from prompted JSON response."""
        tool_calls = []
        
        if not ai_message.content:
            return tool_calls
        
        content = ai_message.content.strip()
        
        # Try to extract JSON from the response - use a more flexible pattern
        json_matches = re.findall(r'\{[^{}]*"tool_name"[^{}]*\}', content, re.DOTALL)
        
        # If no matches, try to find any JSON object and filter for tool_name
        if not json_matches:
            # Use a more sophisticated approach to find JSON objects
            import json as json_module
            # Try to find JSON objects by looking for balanced braces
            start = 0
            while True:
                start_brace = content.find('{', start)
                if start_brace == -1:
                    break
                
                # Find matching closing brace
                brace_count = 0
                end_brace = start_brace
                for i, char in enumerate(content[start_brace:], start_brace):
                    if char == '{':
                        brace_count += 1
                    elif char == '}':
                        brace_count -= 1
                        if brace_count == 0:
                            end_brace = i
                            break
                
                if brace_count == 0:  # Found balanced braces
                    json_str = content[start_brace:end_brace + 1]
                    try:
                        # Try to parse as JSON
                        json_module.loads(json_str)
                        if '"tool_name"' in json_str:
                            json_matches.append(json_str)
                    except:
                        pass
                
                start = end_brace + 1
        
        for json_str in json_matches:
            try:
                tool_data = json.loads(json_str)
                
                if "tool_name" in tool_data and "arguments" in tool_data:
                    tool_calls.append(HFToolCall(
                        id=f"call_{len(tool_calls)}",  # Generate ID
                        name=tool_data["tool_name"],
                        arguments=tool_data["arguments"],
                        format=HFToolCallFormat.PROMPT_JSON
                    ))
            except json.JSONDecodeError:
                self.logger.debug(f"Failed to parse tool call JSON: {json_str}")
                continue
        
        return tool_calls

class HFInferenceAPIAdapter(HFToolAdapter):
    """Adapter for HF Inference API (serverless) with prompted tool calling."""
    
    def __init__(self, model_id: str):
        super().__init__(HFBackend.INFERENCE_API, model_id)
        self.tool_call_format = HFToolCallFormat.PROMPT_JSON
    
    def supports_tools(self) -> bool:
        # Inference API doesn't have native tool calling
        return False
    
    def prepare_messages(self, messages: List[BaseMessage], tools: List[Dict[str, Any]]) -> List[BaseMessage]:
        """Prepare messages for inference API (no tool support)."""
        # For inference API, we can't use tools, so just return messages as-is
        return messages

class HFFunctionaryAdapter(HFToolAdapter):
    """Adapter for Functionary models with specialized tool calling."""
    
    def __init__(self, model_id: str):
        super().__init__(HFBackend.TRANSFORMERS, model_id)
        self.tool_call_format = HFToolCallFormat.FUNCTIONARY
    
    def supports_tools(self) -> bool:
        return True
    
    def prepare_messages(self, messages: List[BaseMessage], tools: List[Dict[str, Any]]) -> List[BaseMessage]:
        """Prepare messages for Functionary models."""
        # Functionary models have their own tool calling format
        # This would need to be implemented based on Functionary's specific requirements
        return messages
    
    def extract_tool_calls(self, ai_message: AIMessage) -> List[HFToolCall]:
        """Extract tool calls from Functionary response."""
        # Functionary-specific tool call extraction
        # This would need to be implemented based on Functionary's format
        return []

def create_hf_tool_adapter(backend: HFBackend, model_id: str) -> HFToolAdapter:
    """Create the appropriate HF tool adapter for the backend."""
    if backend == HFBackend.OPENAI_COMPAT:
        return HFOpenAICompatAdapter(model_id)
    elif backend == HFBackend.TRANSFORMERS:
        # Check if it's a Functionary model
        if "functionary" in model_id.lower():
            return HFFunctionaryAdapter(model_id)
        else:
            return HFTransformersAdapter(model_id)
    elif backend == HFBackend.INFERENCE_API:
        return HFInferenceAPIAdapter(model_id)
    else:
        # Default to transformers adapter
        return HFTransformersAdapter(model_id)

def get_hf_tool_adapter(model_id: str, backend: Optional[HFBackend] = None) -> HFToolAdapter:
    """Get HF tool adapter for a model."""
    if backend is None:
        # Try to determine backend from model ID
        if any(term in model_id.lower() for term in ["vllm", "tgi", "text-generation-inference"]):
            backend = HFBackend.OPENAI_COMPAT
        elif any(term in model_id.lower() for term in ["inference", "serverless"]):
            backend = HFBackend.INFERENCE_API
        else:
            backend = HFBackend.TRANSFORMERS
    
    return create_hf_tool_adapter(backend, model_id)
