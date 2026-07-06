"""
Agent Response Validator

System-level validation for agent responses across all conversation types,
workflows, and tool calls. Detects quality issues, reasoning-only responses,
and other patterns that indicate agent execution problems.

This module provides centralized validation that can be used by:
- ConversationGraphExecutor (main agent loop)
- Workflow agent nodes
- Tool execution handlers
- Any code that processes agent responses
"""

import re
import logging
from typing import Dict, Any, List, Optional, Tuple
from dataclasses import dataclass
from enum import Enum

logger = logging.getLogger(__name__)


class ResponseIssueType(Enum):
    """Types of issues detected in agent responses."""
    EMPTY_RESPONSE = "empty_response"
    REASONING_ONLY = "reasoning_only"
    TOOL_CALL_MISSING = "tool_call_missing"
    LOW_QUALITY = "low_quality"
    REPETITIVE = "repetitive"
    REFUSAL = "refusal"
    HALLUCINATION_MARKER = "hallucination_marker"


@dataclass
class ValidationResult:
    """Result of response validation."""
    is_valid: bool
    issues: List[ResponseIssueType]
    details: Dict[str, Any]
    suggested_action: Optional[str] = None

    def __bool__(self):
        return self.is_valid


class AgentResponseValidator:
    """
    Validates agent responses for quality and completeness.

    Usage:
        validator = AgentResponseValidator()
        result = validator.validate(
            response_text="...",
            tool_calls=[...],
            expected_tools=["create_summary"],
            conversation_type="workflow"
        )
        if not result:
            logger.warning(f"Response issues: {result.issues}")
    """

    # Patterns that indicate reasoning-only responses (model explains but doesn't act)
    REASONING_PATTERNS = [
        (r"i would (call|use|invoke|execute)", "stated_intention"),
        (r"i will (call|use|invoke|execute)", "stated_intention"),
        (r"i('d| would) (need to|have to|want to)", "conditional_intention"),
        (r"let me (analyze|summarize|review|examine)", "analysis_statement"),
        (r"based on (my|the) analysis", "analysis_conclusion"),
        (r"the (summary|result|output) (would be|is|should be)", "hypothetical_output"),
        (r"here('s| is) (what|how) i would", "hypothetical_description"),
        (r"to (accomplish|complete|do) this,? i would", "plan_without_action"),
    ]

    # Patterns that indicate refusal or inability
    REFUSAL_PATTERNS = [
        (r"i (cannot|can't|am unable to|am not able to)", "direct_refusal"),
        (r"i('m| am) (sorry|afraid),? (but )?(i )?(cannot|can't)", "apologetic_refusal"),
        (r"this (is not|isn't) (something|within)", "scope_refusal"),
        (r"i (don't|do not) have (access|permission|the ability)", "capability_refusal"),
    ]

    # Patterns that may indicate hallucination
    HALLUCINATION_MARKERS = [
        (r"as (an ai|a language model),? i", "ai_identity_statement"),
        (r"i (don't|do not) have (real-time|current|live) (access|data)", "data_limitation"),
        (r"my (knowledge|training) (cutoff|data)", "training_cutoff"),
    ]

    # Minimum response lengths by context
    MIN_RESPONSE_LENGTH = {
        "workflow": 10,
        "tool_only": 0,  # Tool-only agents may have no text response
        "chat": 5,
        "default": 5,
    }

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """
        Initialize validator with optional configuration.

        Args:
            config: Optional configuration overrides:
                - min_response_length: Minimum response text length
                - reasoning_detection_enabled: Whether to detect reasoning-only responses
                - strict_tool_validation: Whether to require expected tools
        """
        self.config = config or {}

    def validate(
        self,
        response_text: Optional[str],
        tool_calls: Optional[List[Dict[str, Any]]] = None,
        expected_tools: Optional[List[str]] = None,
        conversation_type: str = "default",
        is_tool_only_agent: bool = False,
    ) -> ValidationResult:
        """
        Validate an agent response.

        Args:
            response_text: The agent's text response
            tool_calls: List of tool calls made by the agent
            expected_tools: Tools that should have been called (if any)
            conversation_type: Type of conversation (workflow, chat, etc.)
            is_tool_only_agent: Whether this agent is tool-only (no chat expected)

        Returns:
            ValidationResult with issues and suggested actions
        """
        issues = []
        details = {}

        # Normalize inputs
        response_text = (response_text or "").strip()
        tool_calls = self._normalize_tool_calls(tool_calls)
        expected_tools = expected_tools or []

        # Check for empty response
        empty_result = self._check_empty_response(
            response_text, tool_calls, conversation_type, is_tool_only_agent
        )
        if empty_result:
            issues.append(ResponseIssueType.EMPTY_RESPONSE)
            details["empty_response"] = empty_result

        # Check for reasoning-only response (has text but no required actions)
        if expected_tools and not self._has_expected_tools(tool_calls, expected_tools):
            reasoning_result = self._check_reasoning_only(response_text, tool_calls)
            if reasoning_result:
                issues.append(ResponseIssueType.REASONING_ONLY)
                details["reasoning_only"] = reasoning_result

            # Also flag missing tool call
            issues.append(ResponseIssueType.TOOL_CALL_MISSING)
            details["missing_tools"] = {
                "expected": expected_tools,
                "actual": [self._get_tool_name(tc) for tc in tool_calls],
            }

        # Check for refusal patterns
        refusal_result = self._check_refusal(response_text)
        if refusal_result:
            issues.append(ResponseIssueType.REFUSAL)
            details["refusal"] = refusal_result

        # Check for hallucination markers
        hallucination_result = self._check_hallucination_markers(response_text)
        if hallucination_result:
            issues.append(ResponseIssueType.HALLUCINATION_MARKER)
            details["hallucination_marker"] = hallucination_result

        # Check for repetitive content
        repetitive_result = self._check_repetitive(response_text)
        if repetitive_result:
            issues.append(ResponseIssueType.REPETITIVE)
            details["repetitive"] = repetitive_result

        # Determine suggested action
        suggested_action = self._suggest_action(issues, details)

        return ValidationResult(
            is_valid=len(issues) == 0,
            issues=issues,
            details=details,
            suggested_action=suggested_action,
        )

    def _normalize_tool_calls(self, tool_calls: Any) -> List[Dict[str, Any]]:
        """Normalize tool_calls to a list of dicts."""
        if tool_calls is None or tool_calls == "None":
            return []
        if isinstance(tool_calls, list):
            return tool_calls
        return []

    def _get_tool_name(self, tool_call: Any) -> Optional[str]:
        """Extract tool name from various tool call formats."""
        if isinstance(tool_call, dict):
            return tool_call.get("tool") or tool_call.get("name")
        elif hasattr(tool_call, "tool"):
            return getattr(tool_call, "tool", None)
        elif hasattr(tool_call, "name"):
            return getattr(tool_call, "name", None)
        return None

    def _has_expected_tools(
        self, tool_calls: List[Dict[str, Any]], expected_tools: List[str]
    ) -> bool:
        """Check if any expected tools were called."""
        called_tools = set()
        for tc in tool_calls:
            name = self._get_tool_name(tc)
            if name:
                called_tools.add(name)
                # Also add base name (without mcp_ prefix) for matching
                if name.startswith("mcp_") and "_" in name[4:]:
                    base_name = name.split("_")[-1]
                    called_tools.add(base_name)

        for expected in expected_tools:
            # Check exact match or suffix match (for MCP tools)
            if expected in called_tools:
                return True
            for called in called_tools:
                if called.endswith(f"_{expected}") or called == expected:
                    return True

        return False

    def _check_empty_response(
        self,
        response_text: str,
        tool_calls: List[Dict[str, Any]],
        conversation_type: str,
        is_tool_only_agent: bool,
    ) -> Optional[Dict[str, Any]]:
        """Check for problematic empty responses."""
        min_length = self.MIN_RESPONSE_LENGTH.get(
            conversation_type, self.MIN_RESPONSE_LENGTH["default"]
        )

        # Tool-only agents or agents that made tool calls can have empty text
        if is_tool_only_agent or (tool_calls and len(tool_calls) > 0):
            return None

        if len(response_text) < min_length:
            return {
                "response_length": len(response_text),
                "min_expected": min_length,
                "conversation_type": conversation_type,
            }

        return None

    def _check_reasoning_only(
        self, response_text: str, tool_calls: List[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        """Check for reasoning-only responses (explains but doesn't act)."""
        if not response_text or tool_calls:
            return None

        response_lower = response_text.lower()
        detected_patterns = []

        for pattern, pattern_name in self.REASONING_PATTERNS:
            if re.search(pattern, response_lower):
                detected_patterns.append(pattern_name)

        # Only flag if response is substantial (>200 chars) with reasoning patterns
        if detected_patterns and len(response_text) > 200:
            return {
                "patterns_detected": detected_patterns,
                "response_length": len(response_text),
                "preview": response_text[:200] + "..." if len(response_text) > 200 else response_text,
            }

        # Also flag very long responses with no tool calls
        if len(response_text) > 500 and not tool_calls:
            return {
                "patterns_detected": ["long_response_no_action"],
                "response_length": len(response_text),
                "preview": response_text[:200] + "...",
            }

        return None

    def _check_refusal(self, response_text: str) -> Optional[Dict[str, Any]]:
        """Check for refusal patterns."""
        if not response_text:
            return None

        response_lower = response_text.lower()
        detected_patterns = []

        for pattern, pattern_name in self.REFUSAL_PATTERNS:
            if re.search(pattern, response_lower):
                detected_patterns.append(pattern_name)

        if detected_patterns:
            return {
                "patterns_detected": detected_patterns,
                "preview": response_text[:200] + "..." if len(response_text) > 200 else response_text,
            }

        return None

    def _check_hallucination_markers(self, response_text: str) -> Optional[Dict[str, Any]]:
        """Check for common hallucination markers."""
        if not response_text:
            return None

        response_lower = response_text.lower()
        detected_patterns = []

        for pattern, pattern_name in self.HALLUCINATION_MARKERS:
            if re.search(pattern, response_lower):
                detected_patterns.append(pattern_name)

        if detected_patterns:
            return {
                "patterns_detected": detected_patterns,
            }

        return None

    def _check_repetitive(self, response_text: str) -> Optional[Dict[str, Any]]:
        """Check for repetitive content."""
        if not response_text or len(response_text) < 100:
            return None

        # Check for repeated sentences
        sentences = re.split(r'[.!?]+', response_text)
        sentences = [s.strip().lower() for s in sentences if s.strip()]

        if len(sentences) > 3:
            unique_sentences = set(sentences)
            repetition_ratio = 1 - (len(unique_sentences) / len(sentences))

            if repetition_ratio > 0.3:  # More than 30% repetition
                return {
                    "total_sentences": len(sentences),
                    "unique_sentences": len(unique_sentences),
                    "repetition_ratio": round(repetition_ratio, 2),
                }

        return None

    def _suggest_action(
        self, issues: List[ResponseIssueType], details: Dict[str, Any]
    ) -> Optional[str]:
        """Suggest an action based on detected issues."""
        if not issues:
            return None

        if ResponseIssueType.REASONING_ONLY in issues:
            return "retry_with_tool_enforcement"

        if ResponseIssueType.TOOL_CALL_MISSING in issues:
            return "retry_with_explicit_instruction"

        if ResponseIssueType.EMPTY_RESPONSE in issues:
            return "retry_or_escalate"

        if ResponseIssueType.REFUSAL in issues:
            return "escalate_to_human"

        return "log_and_continue"


# Global validator instance
_validator: Optional[AgentResponseValidator] = None


def get_ecosystem_validation_config(ecosystem_id: Optional[int] = None) -> Dict[str, Any]:
    """
    Get response validation configuration from ecosystem settings.

    Uses CascadingConfigManager to get settings with proper inheritance.
    Falls back to sensible defaults if no settings are found.

    Args:
        ecosystem_id: Ecosystem ID to get settings for

    Returns:
        Dict with validation configuration
    """
    defaults = {
        "enabled": True,
        "log_level": "warning",
        "detect_issues": {
            "empty_response": True,
            "reasoning_only": True,
            "tool_call_missing": True,
            "low_quality": True,
            "repetitive": True,
            "refusal": True,
            "hallucination_marker": True,
        },
        "strictness": {
            "min_response_length": 5,
            "reasoning_detection_threshold": 200,
            "repetition_threshold": 0.3,
            "include_metadata": True,
        },
        "workflow": {
            "enabled": True,
            "validate_expected_tools": True,
        },
    }

    if ecosystem_id is None:
        return defaults

    try:
        from modules.database import SessionLocal
        from modules.cascading_config import CascadingConfigManager

        db = SessionLocal()
        try:
            config_manager = CascadingConfigManager(db)
            validation_config = config_manager.get_setting(
                ecosystem_id, "response_validation"
            )
            if validation_config and isinstance(validation_config, dict):
                # Deep merge with defaults
                merged = defaults.copy()
                for key, value in validation_config.items():
                    if isinstance(value, dict) and key in merged and isinstance(merged[key], dict):
                        merged[key] = {**merged[key], **value}
                    else:
                        merged[key] = value
                return merged
        finally:
            db.close()
    except Exception as e:
        logger.debug(f"Failed to load ecosystem validation config: {e}")

    return defaults


def get_response_validator(config: Optional[Dict[str, Any]] = None) -> AgentResponseValidator:
    """Get the global response validator instance."""
    global _validator
    if _validator is None:
        _validator = AgentResponseValidator(config)
    return _validator


def validate_agent_response(
    response_text: Optional[str],
    tool_calls: Optional[List[Dict[str, Any]]] = None,
    expected_tools: Optional[List[str]] = None,
    conversation_type: str = "default",
    is_tool_only_agent: bool = False,
    ecosystem_id: Optional[int] = None,
) -> ValidationResult:
    """
    Convenience function to validate an agent response.

    Args:
        response_text: The agent's text response
        tool_calls: List of tool calls made by the agent
        expected_tools: Tools that should have been called (if any)
        conversation_type: Type of conversation (workflow, chat, etc.)
        is_tool_only_agent: Whether this agent is tool-only
        ecosystem_id: Ecosystem ID for loading ecosystem-specific settings

    Returns:
        ValidationResult with validation status and details
    """
    # Get ecosystem-specific validation config
    eco_config = get_ecosystem_validation_config(ecosystem_id)

    # Check if validation is disabled for this ecosystem
    if not eco_config.get("enabled", True):
        return ValidationResult(
            is_valid=True,
            issues=[],
            details={"validation_disabled": True},
            suggested_action=None,
        )

    # Check workflow-specific settings
    if conversation_type == "workflow":
        workflow_config = eco_config.get("workflow", {})
        if not workflow_config.get("enabled", True):
            return ValidationResult(
                is_valid=True,
                issues=[],
                details={"workflow_validation_disabled": True},
                suggested_action=None,
            )

    validator = get_response_validator(eco_config)
    return validator.validate(
        response_text=response_text,
        tool_calls=tool_calls,
        expected_tools=expected_tools,
        conversation_type=conversation_type,
        is_tool_only_agent=is_tool_only_agent,
    )


def log_validation_issues(
    result: ValidationResult,
    context: Dict[str, Any],
    level: str = "warning"
) -> None:
    """
    Log validation issues with context.

    Args:
        result: ValidationResult from validation
        context: Additional context (conversation_id, agent_id, etc.)
        level: Log level (debug, info, warning, error)
    """
    if result.is_valid:
        return

    log_fn = getattr(logger, level, logger.warning)

    issue_names = [issue.value for issue in result.issues]
    log_fn(
        "[RESPONSE_VALIDATION] Issues detected: %s | context=%s | details=%s | action=%s",
        issue_names,
        context,
        result.details,
        result.suggested_action,
    )
