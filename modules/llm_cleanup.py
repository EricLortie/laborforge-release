"""
LLM Response Cleanup Utilities
Centralized functions for cleaning up LLM output artifacts and formatting.
"""

import re
from typing import List, Optional, Dict, Any
from langchain_core.output_parsers import StrOutputParser
import logging

logger = logging.getLogger(__name__)

class LLMCleanupUtils:
    """Utility class for cleaning LLM responses."""
    
    # Common model artifacts and tokens to remove
    ARTIFACT_PATTERNS = [
        # End tokens
        r'<end_of_turn>',
        r'<\|end_of_turn\|>',
        r'<eot>',
        r'<\|eot\|>',
        r'<end>',
        r'<\|end\|>',
        r'<stop>',
        r'<\|stop\|>',
        
        # BOS/EOS tokens
        r'<s>',
        r'</s>',
        r'<bos>',
        r'<\|bos\|>',
        
        # Special tokens
        r'<pad>',
        r'<\|pad\|>',
        r'<unk>',
        r'<\|unk\|>',
        r'<mask>',
        r'<\|mask\|>',
        
        # Model-specific tokens
        r'<\|im_start\|>',
        r'<\|im_end\|>',
        r'<\|system\|>',
        r'<\|user\|>',
        r'<\|assistant\|>',
        
        # Common formatting artifacts
        r'^\s*Assistant:\s*',
        r'^\s*Human:\s*',
        r'^\s*System:\s*',
        r'^\s*AI:\s*',
        r'^\s*User:\s*',
    ]
    
    @classmethod
    def clean_response(cls, content: str, model_name: Optional[str] = None) -> str:
        """
        Clean up LLM response content.
        
        Args:
            content: The raw response content
            model_name: Optional model name for model-specific cleaning
            
        Returns:
            Cleaned response content
        """
        if not content:
            return content
        
        # Use LangChain's StrOutputParser for basic cleaning
        try:
            parser = StrOutputParser()
            cleaned = parser.parse(content)
        except Exception:
            # Fallback to original content if parser fails
            cleaned = content
        
        # Apply regex patterns for artifact removal
        for pattern in cls.ARTIFACT_PATTERNS:
            cleaned = re.sub(pattern, '', cleaned, flags=re.IGNORECASE)
        
        # Model-specific cleaning
        if model_name:
            cleaned = cls._apply_model_specific_cleaning(cleaned, model_name)
        
        # Final cleanup
        cleaned = cls._final_cleanup(cleaned)
        
        return cleaned
    
    @classmethod
    def _apply_model_specific_cleaning(cls, content: str, model_name: str) -> str:
        """Apply model-specific cleaning rules."""
        model_lower = model_name.lower()
        
        # Llama models
        if 'llama' in model_lower:
            # Remove Llama-specific tokens
            llama_patterns = [
                r'<\|im_start\|>',
                r'<\|im_end\|>',
                r'<\|system\|>',
                r'<\|user\|>',
                r'<\|assistant\|>',
            ]
            for pattern in llama_patterns:
                content = re.sub(pattern, '', content)
        
        # GPT models
        elif 'gpt' in model_lower:
            # GPT models usually have cleaner output, minimal cleaning needed
            pass
        
        # Claude models
        elif 'claude' in model_lower:
            # Claude models are generally clean, minimal cleaning needed
            pass
        
        # Gemma models
        elif 'gemma' in model_lower:
            # Remove Gemma-specific tokens
            gemma_patterns = [
                r'<start_of_turn>',
                r'<end_of_turn>',
            ]
            for pattern in gemma_patterns:
                content = re.sub(pattern, '', content)
        
        # Gemini models
        elif 'gemini' in model_lower:
            # Gemini models are generally clean, but remove any potential artifacts
            gemini_patterns = [
                r'<\|im_start\|>',
                r'<\|im_end\|>',
                r'<\|system\|>',
                r'<\|user\|>',
                r'<\|assistant\|>',
            ]
            for pattern in gemini_patterns:
                content = re.sub(pattern, '', content)
        
        return content
    
    @classmethod
    def _final_cleanup(cls, content: str) -> str:
        """Apply final cleanup steps."""
        # Remove excessive whitespace
        content = re.sub(r'\n\s*\n\s*\n', '\n\n', content)  # Max 2 consecutive newlines
        content = re.sub(r' +', ' ', content)  # Multiple spaces to single space
        
        # Remove leading/trailing whitespace
        content = content.strip()
        
        return content
    
    @classmethod
    def clean_streaming_response(cls, content: str, model_name: Optional[str] = None) -> str:
        """
        Clean streaming response content (optimized for character-by-character processing).
        
        Args:
            content: The streaming response content
            model_name: Optional model name for model-specific cleaning
            
        Returns:
            Cleaned streaming response content
        """
        if not content:
            return content
        
        # For streaming, we do minimal cleaning to avoid breaking the stream
        # Only remove the most common artifacts
        streaming_patterns = [
            r'<end_of_turn>',
            r'<\|end_of_turn\|>',
            r'<eot>',
            r'<\|eot\|>',
        ]
        
        cleaned = content
        for pattern in streaming_patterns:
            cleaned = re.sub(pattern, '', cleaned, flags=re.IGNORECASE)
        
        return cleaned.strip()
    
    @classmethod
    def extract_json_from_response(cls, content: str) -> Optional[Dict[str, Any]]:
        """
        Extract JSON from LLM response if present.
        
        Args:
            content: The response content
            
        Returns:
            Parsed JSON dict or None if no valid JSON found
        """
        import json
        
        # Look for JSON patterns in the response
        json_patterns = [
            r'```json\s*(\{.*?\})\s*```',  # JSON in code blocks
            r'```\s*(\{.*?\})\s*```',      # JSON in generic code blocks
            r'(\{.*\})',                    # Any JSON object
        ]
        
        for pattern in json_patterns:
            matches = re.findall(pattern, content, re.DOTALL)
            for match in matches:
                try:
                    return json.loads(match)
                except json.JSONDecodeError:
                    continue
        
        return None
    
    @classmethod
    def extract_code_blocks(cls, content: str) -> List[str]:
        """
        Extract code blocks from LLM response.
        
        Args:
            content: The response content
            
        Returns:
            List of code block contents
        """
        code_pattern = r'```(?:[\w-]+)?\s*\n(.*?)\n```'
        matches = re.findall(code_pattern, content, re.DOTALL)
        return [match.strip() for match in matches]

# Convenience functions for easy use
def clean_llm_response(content: str, model_name: Optional[str] = None) -> str:
    """Clean LLM response content."""
    return LLMCleanupUtils.clean_response(content, model_name)



def clean_streaming_llm_response(content: str, model_name: Optional[str] = None) -> str:
    """Clean streaming LLM response content."""
    return LLMCleanupUtils.clean_streaming_response(content, model_name)

def extract_json_from_llm_response(content: str) -> Optional[Dict[str, Any]]:
    """Extract JSON from LLM response."""
    return LLMCleanupUtils.extract_json_from_response(content)

def extract_code_from_llm_response(content: str) -> List[str]:
    """Extract code blocks from LLM response."""
    return LLMCleanupUtils.extract_code_blocks(content) 