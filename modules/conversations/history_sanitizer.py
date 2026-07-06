"""
Conversation History Sanitizer

Ensures conversation history integrity before passing to LangGraph.
Fixes broken tool_use/tool_result pairs and enforces valid conversation boundaries.

This is a pipeline invariant: history MUST be valid before LLM sees it.
"""

from typing import List, Dict, Any, Optional
from langchain_core.messages import BaseMessage, AIMessage, ToolMessage, HumanMessage, SystemMessage
from datetime import datetime, timezone
import json
import logging
import re
import hashlib

logger = logging.getLogger(__name__)


class HistorySanitizer:
    """
    Sanitizes conversation history to ensure tool_use/tool_result pairing integrity.
    
    Idempotent: Can be run multiple times safely.
    
    Modes:
    - "repair": Fix broken tool pairs with placeholders (default)
    - "collapse": Remove entire malformed tool sequences (for scaling)
    """
    
    def __init__(
        self, 
        mode: str = "repair",
        max_scratchpad_size: int = 10000,
        max_scratchpad_entries: int = 100
    ):
        """
        Args:
            mode: "repair" (add placeholders) or "collapse" (remove sequences)
            max_scratchpad_size: Maximum total size in characters (default: 10000)
            max_scratchpad_entries: Maximum number of entries (default: 100)
        """
        if mode not in ["repair", "collapse"]:
            raise ValueError(f"Invalid mode: {mode}. Must be 'repair' or 'collapse'")
        self.mode = mode
        self.max_scratchpad_size = max_scratchpad_size
        self.max_scratchpad_entries = max_scratchpad_entries
    
    def sanitize(
        self, 
        history: List[BaseMessage],
        track_repairs: bool = True
    ) -> tuple[List[BaseMessage], Dict[str, Any]]:
        """
        Sanitize history to ensure valid tool sequences.
        
        Rules:
        1. Every tool_use must have a corresponding tool_result
        2. Orphaned tool_use messages are either:
           - Merged with nearest valid tool_result
           - Dropped with placeholder message (repair mode)
           - Removed entirely (collapse mode)
        3. Forces valid conversation boundaries (human → ai → tool → ai)
        
        Args:
            history: List of messages (may contain broken tool pairs)
            track_repairs: If True, track repair metadata for observability
            
        Returns:
            Tuple of (sanitized list with valid tool sequences, repair metadata)
        """
        if not history:
            return [], {}
        
        # Track repair state for observability
        repair_metadata = {
            "repair_count": 0,
            "repairs": [],
            "collapse_count": 0,
            "collapses": [],
            "orphaned_results_dropped": 0,
            "boundary_fixes": 0
        } if track_repairs else {}
        
        # Work with a copy to avoid mutating input
        history_copy = list(history)
        sanitized: List[BaseMessage] = []
        pending_tool_calls: Dict[str, Dict[str, Any]] = {}  # tool_call_id -> tool_call_info
        consumed_indices: set[int] = set()  # Track indices we've already processed
        
        i = 0
        while i < len(history_copy):
            # Skip indices we've already consumed (from look-ahead tool results)
            if i in consumed_indices:
                i += 1
                continue
            
            msg = history_copy[i]
            msg_type = getattr(msg, "type", None)
            
            # Human message: Always valid, add it
            if msg_type == "human" or isinstance(msg, HumanMessage):
                sanitized.append(msg)
                i += 1
                continue
            
            # AI message: Check for tool_calls
            if msg_type == "ai" or isinstance(msg, AIMessage):
                # Extract tool_calls if present
                tool_calls = getattr(msg, "tool_calls", None) or []
                
                if tool_calls:
                    # Track all tool_calls from this AI message
                    for tc in tool_calls:
                        tool_call_id = tc.get("id") if isinstance(tc, dict) else getattr(tc, "id", None)
                        if tool_call_id:
                            pending_tool_calls[tool_call_id] = {
                                "ai_message": msg,
                                "tool_call": tc,
                                "index": i
                            }
                    
                    # Add AI message with tool_calls
                    sanitized.append(msg)
                    i += 1
                    
                    # Look ahead for tool results
                    found_results = []
                    j = i
                    
                    while j < len(history_copy):
                        next_msg = history_copy[j]
                        next_type = getattr(next_msg, "type", None)
                        
                        # Found a tool result
                        if next_type == "tool" or isinstance(next_msg, ToolMessage):
                            tool_call_id = getattr(next_msg, "tool_call_id", None)
                            
                            if tool_call_id and tool_call_id in pending_tool_calls:
                                found_results.append((j, next_msg))
                                del pending_tool_calls[tool_call_id]
                                j += 1
                            else:
                                # Not for our tool_call, stop looking
                                break
                        elif next_type == "ai" or isinstance(next_msg, AIMessage):
                            # Next AI message - tool sequence complete
                            break
                        elif next_type == "human" or isinstance(next_msg, HumanMessage):
                            # Human message - tool sequence complete
                            break
                        else:
                            j += 1
                            continue
                    
                    # Add all found tool results (in order) and mark as consumed
                    for result_idx, result_msg in found_results:
                        sanitized.append(result_msg)
                        consumed_indices.add(result_idx)
                    
                    # Advance past consumed tool results
                    # j is where we stopped looking ahead, so we continue from there
                    # But we need to skip any consumed indices
                    i = j
                    while i < len(history_copy) and i in consumed_indices:
                        i += 1
                    
                    # Check for orphaned tool_calls
                    if pending_tool_calls:
                        if self.mode == "collapse":
                            # Remove entire malformed tool sequence
                            logger.warning(
                                f"Found {len(pending_tool_calls)} orphaned tool_calls. "
                                f"Collapsing entire tool sequence (mode=collapse)."
                            )
                            
                            # Track collapse for observability
                            if track_repairs:
                                collapse_info = {
                                    "tool_calls": [
                                        {
                                            "tool_call_id": tc_id,
                                            "tool_name": info["tool_call"].get("name") if isinstance(info["tool_call"], dict) else getattr(info["tool_call"], "name", "unknown")
                                        }
                                        for tc_id, info in pending_tool_calls.items()
                                    ],
                                    "timestamp": datetime.now(timezone.utc).isoformat()
                                }
                                repair_metadata["collapse_count"] += 1
                                repair_metadata["collapses"].append(collapse_info)
                            
                            # Remove the AI message with tool_calls (last added message)
                            if sanitized and isinstance(sanitized[-1], AIMessage):
                                sanitized.pop()
                            
                            # Also remove any orphaned tool results we might have added
                            while sanitized and isinstance(sanitized[-1], ToolMessage):
                                sanitized.pop()
                            
                            pending_tool_calls.clear()
                        else:
                            # Repair mode: Add placeholder results
                            logger.warning(
                                f"Found {len(pending_tool_calls)} orphaned tool_calls. "
                                f"Adding placeholder results (mode=repair)."
                            )
                            
                            for tool_call_id, tool_info in pending_tool_calls.items():
                                # Create placeholder tool result with structured metadata
                                tool_name = tool_info["tool_call"].get("name") if isinstance(tool_info["tool_call"], dict) else getattr(tool_info["tool_call"], "name", "unknown")
                                
                                placeholder_content = json.dumps({
                                    "placeholder": True,
                                    "reason": "missing_tool_result_after_trimming",
                                    "original_tool_name": tool_name,
                                    "tool_call_id": tool_call_id,
                                    "sanitizer_mode": self.mode,
                                    "timestamp": datetime.now(timezone.utc).isoformat()
                                })
                                
                                placeholder_result = ToolMessage(
                                    content=placeholder_content,
                                    tool_call_id=tool_call_id
                                )
                                sanitized.append(placeholder_result)
                                
                                # Track repair for observability
                                if track_repairs:
                                    repair_metadata["repair_count"] += 1
                                    repair_metadata["repairs"].append({
                                        "tool_call_id": tool_call_id,
                                        "tool_name": tool_name,
                                        "reason": "missing_tool_result_after_trimming",
                                        "mode": self.mode,
                                        "timestamp": datetime.now(timezone.utc).isoformat()
                                    })
                            
                            pending_tool_calls.clear()
                else:
                    # AI message without tool_calls - add it
                    sanitized.append(msg)
                    i += 1
                    continue
            
            # Tool message: Should have been handled above, but handle orphaned ones
            elif msg_type == "tool" or isinstance(msg, ToolMessage):
                tool_call_id = getattr(msg, "tool_call_id", None)
                
                if tool_call_id in pending_tool_calls:
                    # This is a result for a pending tool_call - add it
                    sanitized.append(msg)
                    del pending_tool_calls[tool_call_id]
                    i += 1
                else:
                    # Orphaned tool result (no matching tool_call)
                    logger.warning(f"Found orphaned tool result for tool_call_id={tool_call_id}. Dropping.")
                    if track_repairs:
                        repair_metadata["orphaned_results_dropped"] += 1
                    i += 1  # Skip orphaned result
                    continue
            
            else:
                # Unknown message type - add it as-is
                sanitized.append(msg)
                i += 1
        
        # Final check: Any remaining orphaned tool_calls?
        if pending_tool_calls:
            if self.mode == "collapse":
                # Remove entire malformed tool sequence
                logger.warning(
                    f"History ended with {len(pending_tool_calls)} orphaned tool_calls. "
                    f"Collapsing entire tool sequence (mode=collapse)."
                )
                
                # Track collapse for observability
                if track_repairs:
                    collapse_info = {
                        "tool_calls": [
                            {
                                "tool_call_id": tc_id,
                                "tool_name": info["tool_call"].get("name") if isinstance(info["tool_call"], dict) else getattr(info["tool_call"], "name", "unknown")
                            }
                            for tc_id, info in pending_tool_calls.items()
                        ],
                        "reason": "history_ended_with_orphaned_calls",
                        "timestamp": datetime.now(timezone.utc).isoformat()
                    }
                    repair_metadata["collapse_count"] += 1
                    repair_metadata["collapses"].append(collapse_info)
                
                # Remove the AI message with tool_calls (last added message)
                while sanitized and isinstance(sanitized[-1], (AIMessage, ToolMessage)):
                    sanitized.pop()
            else:
                # Repair mode: Add placeholder results
                logger.warning(
                    f"History ended with {len(pending_tool_calls)} orphaned tool_calls. "
                    f"Adding placeholder results (mode=repair)."
                )
                
                for tool_call_id, tool_info in pending_tool_calls.items():
                    # Create placeholder tool result with structured metadata
                    tool_name = tool_info["tool_call"].get("name") if isinstance(tool_info["tool_call"], dict) else getattr(tool_info["tool_call"], "name", "unknown")
                    
                    placeholder_content = json.dumps({
                        "placeholder": True,
                        "reason": "missing_tool_result_history_ended",
                        "original_tool_name": tool_name,
                        "tool_call_id": tool_call_id,
                        "sanitizer_mode": self.mode,
                        "timestamp": datetime.now(timezone.utc).isoformat()
                    })
                    
                    placeholder_result = ToolMessage(
                        content=placeholder_content,
                        tool_call_id=tool_call_id
                    )
                    sanitized.append(placeholder_result)
                    
                    # Track repair for observability
                    if track_repairs:
                        repair_metadata["repair_count"] += 1
                        repair_metadata["repairs"].append({
                            "tool_call_id": tool_call_id,
                            "tool_name": tool_name,
                            "reason": "missing_tool_result_history_ended",
                            "mode": self.mode,
                            "timestamp": datetime.now(timezone.utc).isoformat()
                        })
        
        return sanitized, repair_metadata
    
    def ensure_conversation_boundaries(
        self, 
        history: List[BaseMessage],
        track_repairs: bool = True
    ) -> tuple[List[BaseMessage], int]:
        """
        Ensure history starts and ends on valid conversation boundaries.
        
        Rules:
        - Must start with human message (or system)
        - Must end with human or ai message (not tool)
        - No tool messages at start or end
        
        Returns:
            Tuple of (sanitized history, number of boundary fixes)
        """
        if not history:
            return [], 0
        
        sanitized = list(history)
        boundary_fixes = 0
        
        # Remove tool messages from start
        while sanitized:
            first = sanitized[0]
            first_type = getattr(first, "type", None)
            if first_type == "tool" or isinstance(first, ToolMessage):
                logger.warning("History started with tool message. Removing.")
                sanitized.pop(0)
                boundary_fixes += 1
            else:
                break
        
        # Remove tool messages from end
        while sanitized:
            last = sanitized[-1]
            last_type = getattr(last, "type", None)
            if last_type == "tool" or isinstance(last, ToolMessage):
                logger.warning("History ended with tool message. Removing.")
                sanitized.pop()
                boundary_fixes += 1
            else:
                break
        
        return sanitized, boundary_fixes
    
    def sanitize_scratchpad(
        self,
        scratchpad: List[SystemMessage],
        track_caps: bool = True
    ) -> tuple[List[SystemMessage], Dict[str, Any]]:
        """
        Enforce scratchpad caps to prevent runaway agents.
        
        Rules:
        - Max total size (characters)
        - Max entries
        - Remove duplicate state dumps
        - Strip internal tool signatures
        
        Args:
            scratchpad: List of SystemMessage representing working notes
            track_caps: If True, track cap metadata for observability
            
        Returns:
            Tuple of (sanitized scratchpad, cap metadata)
        """
        if not scratchpad:
            return [], {}
        
        # Track cap state for observability
        cap_metadata = {
            "original_size": 0,
            "original_entries": len(scratchpad),
            "deduplicated_entries": 0,
            "size_capped": False,
            "entries_capped": False,
            "signatures_stripped": 0,
            "final_size": 0,
            "final_entries": 0
        } if track_caps else {}
        
        # Step 1: Strip internal tool signatures
        sanitized = []
        signatures_stripped = 0
        
        # Patterns for internal tool signatures that should be stripped
        # These are patterns that leak implementation details
        internal_patterns = [
            r'<function\s+\w+\.\w+',  # Function references
            r'<class\s+\'[\w\.]+\'',  # Class references
            r'at\s+0x[0-9a-f]+>',  # Memory addresses
            r'<bound method',  # Bound method references
            r'<unbound method',  # Unbound method references
        ]
        
        for msg in scratchpad:
            if not isinstance(msg, SystemMessage):
                continue
            
            content = msg.content
            original_content = content
            
            # Strip internal signatures
            for pattern in internal_patterns:
                content = re.sub(pattern, '', content, flags=re.IGNORECASE)
            
            # Clean up extra whitespace
            content = ' '.join(content.split())
            
            if content != original_content:
                signatures_stripped += 1
            
            if content:  # Only add non-empty entries
                sanitized.append(SystemMessage(content=content))
        
        if track_caps:
            cap_metadata["signatures_stripped"] = signatures_stripped
        
        # Step 2: Remove duplicates (based on content hash)
        seen = set()
        deduplicated = []
        deduplicated_count = 0
        
        for msg in sanitized:
            # Create hash of content (normalized)
            content_normalized = ' '.join(msg.content.split()).lower()
            content_hash = hashlib.sha256(content_normalized.encode()).hexdigest()
            
            if content_hash not in seen:
                seen.add(content_hash)
                deduplicated.append(msg)
            else:
                deduplicated_count += 1
        
        if track_caps:
            cap_metadata["deduplicated_entries"] = deduplicated_count
        
        # Step 3: Enforce entry cap (trim oldest entries)
        if len(deduplicated) > self.max_scratchpad_entries:
            logger.warning(
                f"Scratchpad has {len(deduplicated)} entries, "
                f"capping at {self.max_scratchpad_entries} (trimming oldest)"
            )
            deduplicated = deduplicated[-self.max_scratchpad_entries:]
            if track_caps:
                cap_metadata["entries_capped"] = True
        
        # Step 4: Enforce size cap (trim oldest entries)
        total_size = sum(len(msg.content) for msg in deduplicated)
        
        if track_caps:
            cap_metadata["original_size"] = total_size
        
        if total_size > self.max_scratchpad_size:
            logger.warning(
                f"Scratchpad size is {total_size} characters, "
                f"capping at {self.max_scratchpad_size} (trimming oldest)"
            )
            
            # Trim oldest entries until under size limit
            while total_size > self.max_scratchpad_size and deduplicated:
                removed = deduplicated.pop(0)
                total_size -= len(removed.content)
            
            if track_caps:
                cap_metadata["size_capped"] = True
        
        if track_caps:
            cap_metadata["final_size"] = sum(len(msg.content) for msg in deduplicated)
            cap_metadata["final_entries"] = len(deduplicated)
            cap_metadata["last_cap"] = datetime.now(timezone.utc).isoformat()
        
        return deduplicated, cap_metadata


# Global instances (one per mode for efficiency)
# Scratchpad caps can be configured via environment variables
import os
_max_scratchpad_size = int(os.getenv("MAX_SCRATCHPAD_SIZE", "10000"))
_max_scratchpad_entries = int(os.getenv("MAX_SCRATCHPAD_ENTRIES", "100"))

_history_sanitizer_repair = HistorySanitizer(
    mode="repair",
    max_scratchpad_size=_max_scratchpad_size,
    max_scratchpad_entries=_max_scratchpad_entries
)
_history_sanitizer_collapse = HistorySanitizer(
    mode="collapse",
    max_scratchpad_size=_max_scratchpad_size,
    max_scratchpad_entries=_max_scratchpad_entries
)


def sanitize_conversation_history(
    history: List[BaseMessage], 
    mode: str = "repair",
    track_repairs: bool = True
) -> tuple[List[BaseMessage], Dict[str, Any]]:
    """
    Public API for sanitizing conversation history.
    
    This is a pipeline invariant: history MUST be valid before LLM sees it.
    
    Args:
        history: List of messages (may contain broken tool pairs)
        mode: "repair" (add placeholders) or "collapse" (remove sequences)
            - "repair": Fix broken tool pairs with placeholder results (default)
            - "collapse": Remove entire malformed tool sequences (for scaling)
        track_repairs: If True, return repair metadata for observability
    
    Returns:
        Tuple of (sanitized list with valid tool sequences, repair metadata)
        If track_repairs=False, metadata will be empty dict
    """
    if mode == "collapse":
        sanitizer = _history_sanitizer_collapse
    else:
        sanitizer = _history_sanitizer_repair
    
    # Step 1: Fix tool_use/tool_result pairs
    sanitized, repair_metadata = sanitizer.sanitize(history, track_repairs=track_repairs)
    
    # Step 2: Ensure conversation boundaries
    sanitized, boundary_fixes = sanitizer.ensure_conversation_boundaries(sanitized, track_repairs=track_repairs)
    
    if track_repairs:
        repair_metadata["boundary_fixes"] = boundary_fixes
        repair_metadata["last_repair"] = datetime.now(timezone.utc).isoformat()
    
    return sanitized, repair_metadata


def sanitize_scratchpad(
    scratchpad: List[SystemMessage],
    max_scratchpad_size: Optional[int] = None,
    max_scratchpad_entries: Optional[int] = None,
    track_caps: bool = True
) -> tuple[List[SystemMessage], Dict[str, Any]]:
    """
    Public API for sanitizing scratchpad content.
    
    This is a pipeline invariant: scratchpad MUST be capped before LLM sees it.
    
    Args:
        scratchpad: List of SystemMessage representing working notes
        max_scratchpad_size: Maximum total size in characters (default: from env or 10000)
        max_scratchpad_entries: Maximum number of entries (default: from env or 100)
        track_caps: If True, return cap metadata for observability
    
    Returns:
        Tuple of (sanitized scratchpad, cap metadata)
        If track_caps=False, metadata will be empty dict
    """
    # Use provided caps or defaults
    size_cap = max_scratchpad_size if max_scratchpad_size is not None else _max_scratchpad_size
    entries_cap = max_scratchpad_entries if max_scratchpad_entries is not None else _max_scratchpad_entries
    
    # Use repair mode sanitizer (scratchpad caps are independent of history repair mode)
    sanitizer = _history_sanitizer_repair
    
    # Create temporary sanitizer with custom caps if needed
    if size_cap != sanitizer.max_scratchpad_size or entries_cap != sanitizer.max_scratchpad_entries:
        sanitizer = HistorySanitizer(
            mode="repair",
            max_scratchpad_size=size_cap,
            max_scratchpad_entries=entries_cap
        )
    
    return sanitizer.sanitize_scratchpad(scratchpad, track_caps=track_caps)

