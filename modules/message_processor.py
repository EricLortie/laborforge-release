"""
Centralized Message Processing System
Handles all agent responses through a unified pipeline for consistent metadata and cleanup.
"""

import logging
from typing import Dict, Any, Optional, List
from datetime import datetime

logger = logging.getLogger(__name__)

class MessageProcessor:
    """Centralized message processor for all agent responses."""
    
    def __init__(self):
        self.processors = []
        self._register_default_processors()
    
    def _register_default_processors(self):
        """Register default message processors."""
        self.processors = [
            self._extract_tool_usage,
            self._extract_reasoning,
            self._extract_raw_response,
            self._clean_response_content,
            self._add_metadata_flags
        ]
    
    def process_agent_response(self, 
                             raw_response: str, 
                             intermediate_steps: Optional[List] = None,
                             agent_config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Process an agent response through the unified pipeline.
        
        Args:
            raw_response: The raw response from the agent
            intermediate_steps: Any intermediate steps from the agent execution
            agent_config: Agent configuration for context
            
        Returns:
            Processed message with enhanced metadata
        """
        logger.info("Processing agent response through unified pipeline")
        
        # Initialize processed message
        processed_message = {
            'content': raw_response,
            'raw_response': raw_response,
            'timestamp': datetime.now(),
            'tool_usage_details': [],
            'reasoning_details': '',
            'has_tool_usage': False,
            'has_reasoning': False,
            'metadata': {}
        }
        
        # Process through all processors
        for processor in self.processors:
            try:
                processed_message = processor(processed_message, intermediate_steps, agent_config)
            except Exception as e:
                logger.error(f"Error in processor {processor.__name__}: {e}")
        
        logger.info(f"Message processing complete. Tool usage: {processed_message['has_tool_usage']}, Reasoning: {processed_message['has_reasoning']}")
        return processed_message
    
    def _extract_tool_usage(self, message: Dict[str, Any], intermediate_steps: Optional[List], agent_config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Extract tool usage information from intermediate steps."""
        if not intermediate_steps:
            return message
        
        tool_usage_details = []
        
        for step in intermediate_steps:
            if isinstance(step, tuple) and len(step) == 2:
                action, observation = step
                
                if hasattr(action, 'tool'):
                    tool_detail = {
                        'tool_name': action.tool,
                        'tool_input': getattr(action, 'tool_input', ''),
                        'tool_output': observation,
                        'status': 'completed',
                        'meta': {
                            'tool_name': action.tool,
                            'tool_input': getattr(action, 'tool_input', ''),
                            'tool_output': observation,
                            'raw_results': observation
                        }
                    }
                    tool_usage_details.append(tool_detail)
                    logger.info(f"Extracted tool usage: {action.tool}")
        
        message['tool_usage_details'] = tool_usage_details
        message['has_tool_usage'] = len(tool_usage_details) > 0
        
        return message
    
    def _extract_reasoning(self, message: Dict[str, Any], intermediate_steps: Optional[List], agent_config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Extract reasoning/chain-of-thought information."""
        import re
        reasoning_parts = []

        # Extract reasoning from intermediate steps (for tool usage)
        if intermediate_steps:
            for step in intermediate_steps:
                if isinstance(step, tuple) and len(step) == 2:
                    action, observation = step

                    # Extract reasoning from action log
                    if hasattr(action, 'log') and action.log:
                        reasoning_parts.append(f"Thought: {action.log}")

                    # Extract action information
                    if hasattr(action, 'tool'):
                        reasoning_parts.append(f"Action: {action.tool}")
                        if hasattr(action, 'tool_input'):
                            reasoning_parts.append(f"Input: {action.tool_input}")

                    # Add observation
                    reasoning_parts.append(f"Observation: {observation}")

        # Also extract reasoning from raw response (for simple responses)
        raw_response = message.get('raw_response', message.get('content', ''))
        if raw_response and not intermediate_steps:
            # Check for chain-of-thought format with analysis/assistantcommentary markers
            # This format is used by some OpenRouter models
            cot_extracted = self._extract_cot_reasoning(raw_response)
            if cot_extracted:
                reasoning_parts.extend(cot_extracted)
            else:
                # Fall back to standard Thought/Reasoning pattern extraction
                # Look for "Thought:" patterns in the raw response
                thought_patterns = re.findall(r'Thought:\s*(.*?)(?=\n(?:AI:|Action:|Final Answer:|$)|$)', raw_response, re.IGNORECASE | re.DOTALL)
                if thought_patterns:
                    for thought in thought_patterns:
                        reasoning_parts.append(f"Thought: {thought.strip()}")
                    logger.info(f"Extracted {len(thought_patterns)} reasoning patterns from raw response")
                else:
                    # Also try to extract any reasoning-like content
                    reasoning_sections = re.findall(r'(?:Thought|Reasoning|Analysis):\s*(.*?)(?=\n(?:AI:|Action:|Final Answer:|$)|$)', raw_response, re.IGNORECASE | re.DOTALL)
                    if reasoning_sections:
                        for section in reasoning_sections:
                            reasoning_parts.append(f"Reasoning: {section.strip()}")
                        logger.info(f"Extracted {len(reasoning_sections)} reasoning sections from raw response")

        if reasoning_parts:
            reasoning_text = "\n".join(reasoning_parts)
            message['reasoning_details'] = reasoning_text
            message['has_reasoning'] = True
            logger.info("Extracted reasoning from intermediate steps")

        return message

    def _extract_cot_reasoning(self, content: str) -> List[str]:
        """
        Extract chain-of-thought reasoning from models using structured CoT format.

        Handles format like:
        - `analysis...` - internal reasoning blocks
        - `assistantcommentary to=functions.XXX json{...}` - tool call attempts
        - `assistantcommentary{...}` - tool responses
        - `assistantfinal...` - final response (not extracted here, just for reference)

        Returns list of reasoning parts, or empty list if not this format.
        """
        import re

        # Check if this is the CoT format
        if 'assistantfinal' not in content.lower() and 'assistantcommentary' not in content.lower():
            return []

        reasoning_parts = []

        # Extract all 'analysis' blocks
        analysis_blocks = re.findall(r'analysis\s*(.*?)(?=assistant(?:commentary|final|analysis)|$)', content, re.IGNORECASE | re.DOTALL)
        for i, block in enumerate(analysis_blocks):
            block = block.strip()
            if block:
                reasoning_parts.append(f"[Analysis {i+1}] {block}")

        # Extract tool call attempts (assistantcommentary to=functions.XXX)
        tool_calls = re.findall(r'assistantcommentary\s+to=functions\.(\S+)\s+json\s*(\{[^}]*\})', content, re.IGNORECASE)
        for tool_name, tool_input in tool_calls:
            reasoning_parts.append(f"[Tool Call] {tool_name}: {tool_input}")

        # Extract tool responses (assistantcommentary{...})
        tool_responses = re.findall(r'assistantcommentary\s*(\{[^}]*\})', content, re.IGNORECASE)
        for response in tool_responses:
            # Skip if it looks like a tool call (has "to=functions")
            if 'error' in response.lower() or 'success' in response.lower():
                reasoning_parts.append(f"[Tool Response] {response}")

        if reasoning_parts:
            logger.info(f"[COT_REASONING] Extracted {len(reasoning_parts)} reasoning parts from CoT format")

        return reasoning_parts
    
    def _extract_raw_response(self, message: Dict[str, Any], intermediate_steps: Optional[List], agent_config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Extract raw response for debugging."""
        # The raw response is already captured in the initial message
        # This processor ensures it's properly formatted
        message['raw_response'] = message.get('raw_response', message.get('content', ''))
        return message
    
    def _clean_response_content(self, message: Dict[str, Any], intermediate_steps: Optional[List], agent_config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Clean and format the response content."""
        content = message.get('content', '')
        
        # Remove common LLM artifacts
        content = self._remove_llm_artifacts(content)
        
        # Ensure proper formatting
        content = content.strip()
        
        message['content'] = content
        return message
    
    def _remove_llm_artifacts(self, content: str) -> str:
        """Remove common LLM response artifacts."""
        import re

        # Handle models that output chain-of-thought with special markers
        # Format: analysis...assistantcommentary to=functions...assistantfinal<actual content>
        # This is used by some OpenRouter models (e.g., openai/gpt-oss-120b)
        content = self._extract_final_from_cot_format(content)

        # Remove common prefixes
        prefixes_to_remove = [
            "Final Answer:",
            "Answer:",
            "Response:",
            "Here's the answer:",
            "Based on my search:",
            "AI:"
        ]

        for prefix in prefixes_to_remove:
            if content.startswith(prefix):
                content = content[len(prefix):].strip()

        # Remove common suffixes
        suffixes_to_remove = [
            "I hope this helps!",
            "Let me know if you need anything else!",
            "Is there anything else you'd like to know?"
        ]

        for suffix in suffixes_to_remove:
            if content.endswith(suffix):
                content = content[:-len(suffix)].strip()

        return content

    def _extract_final_from_cot_format(self, content: str) -> str:
        """
        Extract final response from chain-of-thought format used by some models.

        Some models (especially via OpenRouter) output reasoning in a structured format:
        - `analysis...` - internal reasoning
        - `assistantcommentary to=functions.XXX json{...}` - tool call attempts
        - `assistantcommentary{...}` - tool responses
        - `assistantfinal...` - the actual final response

        This method extracts only the final response portion.
        """
        import re

        # Check if content contains the assistantfinal marker
        if 'assistantfinal' not in content.lower():
            # Also check for other common CoT markers that should be stripped
            # even if there's no explicit "final" marker
            cot_markers = ['analysis', 'assistantcommentary', 'assistantthought']
            has_cot_markers = any(marker in content.lower() for marker in cot_markers)
            if not has_cot_markers:
                return content

        # Try to extract content after 'assistantfinal' marker (case-insensitive)
        final_match = re.search(r'assistantfinal\s*(.*)', content, re.IGNORECASE | re.DOTALL)
        if final_match:
            extracted = final_match.group(1).strip()
            if extracted:
                logger.info(
                    "[COT_CLEANUP] Extracted final response from chain-of-thought format "
                    "(original length: %d, extracted length: %d)",
                    len(content), len(extracted)
                )
                return extracted

        # If no assistantfinal but has CoT markers, try to find the last coherent response
        # Look for patterns that indicate the start of actual response content
        # This handles cases where the model doesn't use "assistantfinal" explicitly
        response_patterns = [
            r'\*\*Actions taken\*\*',  # Markdown bold header
            r'\*\*Summary\*\*',
            r'\*\*Response\*\*',
            r'\*\*Result\*\*',
            r'(?:^|\n)(?:Here is|I have|I\'ve|Based on|After)',  # Common response starters
        ]

        for pattern in response_patterns:
            match = re.search(pattern, content, re.IGNORECASE | re.MULTILINE)
            if match:
                # Extract from this point onwards
                extracted = content[match.start():].strip()
                # Verify it's not just more CoT by checking it doesn't start with markers
                if not any(extracted.lower().startswith(m) for m in ['analysis', 'assistantcommentary']):
                    logger.info(
                        "[COT_CLEANUP] Extracted response using pattern '%s' "
                        "(original length: %d, extracted length: %d)",
                        pattern, len(content), len(extracted)
                    )
                    return extracted

        # Last resort: if content has CoT markers, log a warning
        # The content may still be malformed but we can't safely extract
        logger.warning(
            "[COT_CLEANUP] Content appears to contain chain-of-thought markers but "
            "could not extract final response. Content preview: %s...",
            content[:200].replace('\n', ' ')
        )
        return content
    
    def _add_metadata_flags(self, message: Dict[str, Any], intermediate_steps: Optional[List], agent_config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Add metadata flags for frontend display."""
        # Add flags for easy frontend detection
        message['has_tool_usage'] = len(message.get('tool_usage_details', [])) > 0
        message['has_reasoning'] = bool(message.get('reasoning_details'))
        message['has_raw_response'] = bool(message.get('raw_response'))
        
        # Add metadata summary
        message['metadata'] = {
            'tool_count': len(message.get('tool_usage_details', [])),
            'has_reasoning': message['has_reasoning'],
            'has_raw_response': message['has_raw_response'],
            'processed_at': datetime.now().isoformat()
        }
        
        return message

# Global message processor instance
message_processor = MessageProcessor()

def process_agent_response(raw_response: str, 
                         intermediate_steps: Optional[List] = None,
                         agent_config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Convenience function to process agent responses.
    
    Args:
        raw_response: The raw response from the agent
        intermediate_steps: Any intermediate steps from the agent execution
        agent_config: Agent configuration for context
        
    Returns:
        Processed message with enhanced metadata
    """
    return message_processor.process_agent_response(raw_response, intermediate_steps, agent_config) 