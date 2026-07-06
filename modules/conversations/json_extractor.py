"""
Centralized JSON extraction for LLM responses.

This module provides robust JSON extraction from LLM responses that may
accidentally output JSON when they shouldn't. It's used by both:
- graph_executor.py (streaming content cleaning)
- message_converter.py (database content extraction)

This ensures consistency between what users see during streaming and
what gets saved to the database.
"""

import logging
import re
from typing import Any, Optional

logger = logging.getLogger(__name__)

# Content fields we care about (priority order)
PREFERRED_CONTENT_FIELDS = [
    "content", "message", "text", "answer", "response", 
    "assistant", "output", "result"
]

# Metadata fields we should NEVER extract as content
METADATA_INDICATORS = [
    "id", "uuid", "ecosystem", "agent", "conversation",
    "task", "thread", "session", "user", "state", "context",
    "intent", "action", "metadata"
]


def extract_conversational_text(obj: Any, min_length: int = 20) -> Optional[str]:
    """
    Extract human-readable text from potentially nested JSON.
    
    Strategy (breadth-first with early stop):
    1. Direct content fields (content, message, text)
    2. Stop once we find a candidate ≥ min_length chars
    3. Nested objects (but skip metadata keys)
    4. NEVER: IDs, UUIDs, metadata strings
    
    Args:
        obj: Parsed JSON object or string
        min_length: Minimum length for early stop (default 20)
    
    Returns:
        Extracted text or None
    """
    # Already a string - validate it's conversational
    if isinstance(obj, str):
        return obj if _is_conversational(obj) else None
    
    # Not a dict - can't extract
    if not isinstance(obj, dict):
        return None
    
    # Priority 1: Direct content fields (with length preference for early stop)
    candidates = []
    for field in PREFERRED_CONTENT_FIELDS:
        if field in obj:
            value = obj[field]
            if isinstance(value, str) and _is_conversational(value):
                # If long enough, return immediately (avoid metadata leaks)
                if len(value) >= min_length:
                    logger.debug(f"Extracted from field '{field}': {value[:50]}... (len={len(value)})")
                    return value
                else:
                    candidates.append((field, value))
            elif isinstance(value, dict):
                # Recurse into nested content objects
                nested = extract_conversational_text(value, min_length)
                if nested and len(nested) >= min_length:
                    logger.debug(f"Extracted from nested field '{field}'")
                    return nested
    
    # Return best candidate if we found any (even if <min_length)
    if candidates:
        # Sort by length, prefer longer
        candidates.sort(key=lambda x: len(x[1]), reverse=True)
        field, value = candidates[0]
        logger.debug(f"Best candidate from '{field}': {value}")
        return value
    
    # Priority 2: Recurse into nested objects (skip metadata keys)
    for key, value in obj.items():
        if _is_metadata_key(key):
            continue
        
        if isinstance(value, dict):
            nested = extract_conversational_text(value, min_length)
            if nested:
                return nested
    
    # Priority 3: Any sentence-like string (but not metadata)
    for key, value in obj.items():
        if _is_metadata_key(key):
            continue
        if isinstance(value, str) and _is_conversational(value):
            return value
    
    # No conversational text found
    logger.warning(f"Could not extract conversational text from JSON keys: {list(obj.keys())}")
    return None


def _is_conversational(text: str) -> bool:
    """
    Check if text looks like human conversation, not metadata.
    
    Criteria (ANY of):
    - Has 3+ letters (any Unicode script: Latin, CJK, Arabic, etc.)
    - Has 12+ visible characters (terse but meaningful)
    - Contains code fence (markdown)
    - Not an ID/UUID pattern
    """
    if not text or len(text) < 2:
        return False
    
    # Reject IDs and metadata
    if _looks_like_id(text):
        return False
    
    # Check for code fences (markdown)
    if re.search(r'^```[\s\S]+?```$', text.strip(), re.MULTILINE):
        logger.debug("Accepted as conversational: code fence detected")
        return True
    
    # Count letters in any Unicode script
    letter_count = sum(1 for ch in text if ch.isalpha())
    
    # Accept if has 3+ letters (covers multilingual: "Oui.", "はい。", "好的，明白了。")
    if letter_count >= 3:
        return True
    
    # Accept if 12+ visible chars (covers terse technical replies: "Status: OK (200)")
    visible_chars = len(text.strip())
    if visible_chars >= 12:
        return True
    
    # Reject short non-conversational strings
    return False


def _is_metadata_key(key: str) -> bool:
    """Check if dictionary key indicates metadata field."""
    key_lower = key.lower()
    return any(indicator in key_lower for indicator in METADATA_INDICATORS)


def _looks_like_id(text: str) -> bool:
    """
    Check if text looks like an ID, UUID, or metadata string.
    
    Patterns:
    - Contains metadata keywords (ecosystem, agent, conversation, etc.)
    - Mostly hex characters (UUID pattern)
    - Short alphanumeric codes
    """
    text_lower = text.lower()
    
    # Check for metadata keywords in the text itself
    if any(indicator in text_lower for indicator in METADATA_INDICATORS):
        return True
    
    # Check for UUID/hex patterns (but allow normal words)
    if len(text) <= 64:
        cleaned = text.replace("-", "").replace("_", "").replace(":", "")
        if len(cleaned) > 0:
            hex_chars = sum(1 for c in cleaned.lower() if c in "0123456789abcdef")
            hex_ratio = hex_chars / len(cleaned)
            # If 80%+ hex chars, probably an ID
            if hex_ratio > 0.8:
                return True
    
    return False

