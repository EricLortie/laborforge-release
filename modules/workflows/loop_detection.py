"""
Loop Detection for Workflow Execution

Detects repetitive tool call patterns that indicate infinite loops or
unproductive retry cycles in workflow execution.
"""

import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


def hash_params(params: Dict[str, Any]) -> str:
    """Create a stable hash of tool parameters for comparison."""
    try:
        content = json.dumps(params, sort_keys=True, default=str)
        return hashlib.sha256(content.encode()).hexdigest()[:12]
    except Exception:
        return "unhashable"


def record_tool_call(
    history: List[Dict[str, Any]],
    tool_name: str,
    params: Dict[str, Any],
    node_id: str,
    max_history: int = 50,
) -> List[Dict[str, Any]]:
    """
    Record a tool call in history for loop detection.

    Args:
        history: Current tool call history
        tool_name: Name of the tool being called
        params: Tool parameters
        node_id: ID of the node making the call
        max_history: Maximum history entries to keep

    Returns:
        Updated history list
    """
    entry = {
        "tool": tool_name,
        "params_hash": hash_params(params),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "node_id": node_id,
    }

    # Append and trim
    new_history = list(history)
    new_history.append(entry)
    if len(new_history) > max_history:
        new_history = new_history[-max_history:]

    return new_history


def detect_loop(
    history: List[Dict[str, Any]],
    tool_name: str,
    params: Dict[str, Any],
    window: int = 5,
    threshold: int = 3,
) -> Tuple[bool, Optional[str]]:
    """
    Detect if a tool call pattern indicates a loop.

    Checks if the same tool with same params has been called
    multiple times within a sliding window.

    Args:
        history: Tool call history
        tool_name: Name of tool about to be called
        params: Tool parameters
        window: Number of recent calls to check
        threshold: How many matching calls indicate a loop

    Returns:
        Tuple of (is_loop, message)
    """
    if not history:
        return False, None

    params_hash = hash_params(params)
    recent = history[-window:] if len(history) >= window else history

    matching = sum(
        1 for call in recent
        if call["tool"] == tool_name and call["params_hash"] == params_hash
    )

    if matching >= threshold:
        message = (
            f"Loop detected: {tool_name} called {matching} times "
            f"with same params in last {len(recent)} calls"
        )
        logger.warning(message)
        return True, message

    return False, None


def detect_circular_pattern(
    history: List[Dict[str, Any]],
    window: int = 10,
    min_pattern_length: int = 2,
) -> Tuple[bool, Optional[str]]:
    """
    Detect circular patterns in tool call sequences.

    Looks for repeating sequences like A->B->A->B or A->B->C->A->B->C.

    Args:
        history: Tool call history
        window: Number of recent calls to analyze
        min_pattern_length: Minimum length of pattern to detect

    Returns:
        Tuple of (is_circular, message)
    """
    if len(history) < min_pattern_length * 2:
        return False, None

    recent = history[-window:] if len(history) >= window else history
    tool_sequence = [call["tool"] for call in recent]

    # Check for repeating patterns of various lengths
    for pattern_len in range(min_pattern_length, len(tool_sequence) // 2 + 1):
        pattern = tool_sequence[-pattern_len:]
        preceding = tool_sequence[-(pattern_len * 2):-pattern_len]

        if pattern == preceding:
            pattern_str = " -> ".join(pattern)
            message = f"Circular pattern detected: {pattern_str} repeated"
            logger.warning(message)
            return True, message

    return False, None


class LoopDetector:
    """
    Loop detector for workflow execution.

    Tracks tool calls and provides loop detection with configurable
    sensitivity and actions.
    """

    def __init__(
        self,
        enabled: bool = True,
        window: int = 5,
        threshold: int = 3,
        action: str = "break",
    ):
        """
        Initialize loop detector.

        Args:
            enabled: Whether detection is active
            window: Sliding window size for detection
            threshold: Number of matches to trigger detection
            action: Action on detection - "break", "warn", or "escalate"
        """
        self.enabled = enabled
        self.window = window
        self.threshold = threshold
        self.action = action
        self.history: List[Dict[str, Any]] = []
        self.warnings: List[str] = []

    def check_and_record(
        self,
        tool_name: str,
        params: Dict[str, Any],
        node_id: str,
    ) -> Tuple[bool, Optional[str]]:
        """
        Check for loop and record the tool call.

        Args:
            tool_name: Name of tool being called
            params: Tool parameters
            node_id: ID of calling node

        Returns:
            Tuple of (should_continue, warning_message)
        """
        if not self.enabled:
            return True, None

        # Check for same-tool-same-params loop
        is_loop, loop_msg = detect_loop(
            self.history,
            tool_name,
            params,
            self.window,
            self.threshold,
        )

        # Check for circular patterns
        is_circular, circular_msg = detect_circular_pattern(
            self.history,
            self.window,
        )

        # Record this call
        self.history = record_tool_call(
            self.history, tool_name, params, node_id
        )

        # Handle detection
        if is_loop or is_circular:
            warning = loop_msg or circular_msg
            self.warnings.append(warning)

            if self.action == "break":
                return False, warning
            elif self.action == "warn":
                return True, warning
            elif self.action == "escalate":
                # Could trigger escalation workflow here
                return False, warning

        return True, None

    def get_history(self) -> List[Dict[str, Any]]:
        """Get the current tool call history."""
        return list(self.history)

    def get_warnings(self) -> List[str]:
        """Get accumulated warnings."""
        return list(self.warnings)

    def reset(self):
        """Reset detector state."""
        self.history = []
        self.warnings = []
