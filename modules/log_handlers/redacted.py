"""
Redacted Logging Utilities
Provides secure logging for sensitive data like API keys and tokens.
"""

import json
import logging
from typing import Any, Dict, List, Union

logger = logging.getLogger(__name__)

# Keys that contain sensitive information
PII_KEYS = {
    "api_key", "authorization", "cookie", "password", "token", 
    "secret", "key", "credential", "auth", "access_token", 
    "refresh_token", "session_id", "jwt", "bearer"
}

def redact(obj: Any) -> Any:
    """Recursively redact sensitive information from an object."""
    if isinstance(obj, dict):
        return {k: ("***" if k.lower() in PII_KEYS else redact(v)) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [redact(v) for v in obj]
    elif isinstance(obj, str) and len(obj) > 50:
        # Redact long strings that might contain sensitive data
        return obj[:20] + "..." + obj[-10:] if len(obj) > 30 else obj
    else:
        return obj

def log_messages(logger: logging.Logger, provider: str, model: str, messages: List[Any]) -> None:
    """Log messages in a redacted format for debugging."""
    try:
        # Convert messages to dict format if they're LangChain messages
        if hasattr(messages[0], 'dict'):
            wire = [msg.dict() for msg in messages]
        else:
            wire = messages
        
        # Redact sensitive information
        redacted_wire = redact(wire)
        
        # Log with truncation to avoid huge logs
        log_data = json.dumps(redacted_wire, ensure_ascii=False, indent=2)
        if len(log_data) > 8000:
            log_data = log_data[:8000] + "... [truncated]"
        
        logger.debug(f"[{provider}:{model}] messages => {log_data}")
        
    except Exception as e:
        logger.warning(f"Failed to log messages: {e}")

def log_tool_call(logger: logging.Logger, tool_name: str, args: Dict[str, Any], result: str, success: bool = True) -> None:
    """Log tool call execution with redacted arguments."""
    try:
        redacted_args = redact(args)
        status = "SUCCESS" if success else "FAILED"
        
        # Truncate result if too long
        result_preview = result[:200] + "..." if len(result) > 200 else result
        
        logger.info(f"Tool call {status}: {tool_name}({redacted_args}) => {result_preview}")
        
    except Exception as e:
        logger.warning(f"Failed to log tool call: {e}")

def log_provider_call(logger: logging.Logger, provider: str, model: str, kwargs: Dict[str, Any]) -> None:
    """Log provider call parameters with redacted sensitive data."""
    try:
        redacted_kwargs = redact(kwargs)
        logger.debug(f"Provider call: {provider}:{model} with {redacted_kwargs}")
        
    except Exception as e:
        logger.warning(f"Failed to log provider call: {e}")

