"""
Confidence extraction utilities for agent responses.

Provides methods to extract or estimate confidence scores from LLM responses.
Supports multiple providers with provider-specific extraction methods.
"""

import logging
import re
from typing import Dict, Any, Optional, Tuple, List
from langchain_core.messages import AIMessage

logger = logging.getLogger(__name__)


def extract_confidence_score(
    response: AIMessage,
    provider: str = "unknown"
) -> float:
    """
    Extract confidence score from LLM response.
    
    Different providers return confidence in different ways:
    - OpenAI: logprobs or response_metadata
    - Anthropic: response_metadata['usage'] or tool_use confidence
    - Local models: May not provide confidence
    
    Args:
        response: AIMessage from LLM
        provider: Provider name (openai, anthropic, ollama, etc.)
    
    Returns:
        Float between 0.0 and 1.0, or estimated score if unavailable
    """
    # Check for explicit confidence in response metadata
    if hasattr(response, "response_metadata") and response.response_metadata:
        metadata = response.response_metadata
        
        # OpenAI logprobs
        if "logprobs" in metadata and metadata["logprobs"]:
            return _extract_openai_confidence(metadata["logprobs"])
        
        # Anthropic confidence
        if provider.lower() == "anthropic":
            return _extract_anthropic_confidence(metadata)
    
    # Check for confidence in additional_kwargs
    if hasattr(response, "additional_kwargs") and response.additional_kwargs:
        kwargs = response.additional_kwargs
        if "confidence" in kwargs:
            try:
                return float(kwargs["confidence"])
            except (ValueError, TypeError):
                pass
    
    # Heuristic: estimate based on response content
    content = response.content if hasattr(response, "content") else ""
    return _estimate_confidence_heuristic(content)


def _extract_openai_confidence(logprobs: Dict) -> float:
    """
    Extract confidence from OpenAI logprobs.
    
    Averages token probabilities to get overall confidence.
    
    Args:
        logprobs: OpenAI logprobs object
    
    Returns:
        Confidence score (0.0-1.0)
    """
    if not logprobs or "content" not in logprobs:
        return 1.0
    
    # Average token probabilities
    token_probs = []
    for token in logprobs.get("content", []):
        if "logprob" in token:
            # Convert log probability to probability (logprob is log base e)
            try:
                prob = 2 ** token["logprob"]
                token_probs.append(prob)
            except (ValueError, TypeError, OverflowError):
                continue
    
    if token_probs:
        avg_prob = sum(token_probs) / len(token_probs)
        return min(max(avg_prob, 0.0), 1.0)
    
    return 1.0


def _extract_anthropic_confidence(metadata: Dict) -> float:
    """
    Extract confidence from Anthropic response metadata.
    
    Anthropic doesn't provide explicit confidence, so we use stop_reason as a proxy.
    
    Args:
        metadata: Anthropic response metadata
    
    Returns:
        Confidence score (0.0-1.0)
    """
    # Anthropic doesn't provide explicit confidence scores
    # Use stop_reason as a proxy
    stop_reason = metadata.get("stop_reason", "end_turn")
    
    if stop_reason == "end_turn":
        return 0.9  # Normal completion - high confidence
    elif stop_reason == "max_tokens":
        return 0.6  # Truncated response - lower confidence
    elif stop_reason == "stop_sequence":
        return 0.8  # Stopped at specified sequence
    
    return 0.75  # Default for unknown reasons


def _estimate_confidence_heuristic(content: str) -> float:
    """
    Estimate confidence based on response content heuristics.
    
    Lower confidence for responses containing:
    - Hedge words (maybe, perhaps, might, could)
    - Uncertainty phrases (I'm not sure, I don't know)
    - Very short responses (< 20 characters)
    - Excessive qualifiers
    
    Args:
        content: Response content text
    
    Returns:
        Estimated confidence score (0.0-1.0)
    """
    if not content:
        return 0.0
    
    confidence = 1.0
    content_lower = content.lower()
    
    # Check for hedge words
    hedge_words = [
        "maybe", "perhaps", "possibly", "might", "could",
        "probably", "seems", "appears", "likely"
    ]
    hedge_count = sum(1 for word in hedge_words if word in content_lower)
    confidence -= hedge_count * 0.05
    
    # Check for explicit uncertainty
    uncertainty_phrases = [
        "i'm not sure", "i don't know", "i cannot say",
        "unclear", "uncertain", "not confident", "i may be wrong",
        "this is just a guess", "i'm not qualified"
    ]
    uncertainty_count = sum(1 for phrase in uncertainty_phrases if phrase in content_lower)
    confidence -= uncertainty_count * 0.15
    
    # Check response length
    if len(content) < 20:
        confidence -= 0.1  # Very short responses often lack confidence
    
    # Check for excessive questions back to user (sign of uncertainty)
    question_count = content.count("?")
    if question_count > 2:
        confidence -= 0.1
    
    # Check for disclaimers or warnings
    warning_phrases = [
        "you should verify", "please confirm", "consult a professional",
        "i recommend checking", "to be safe"
    ]
    warning_count = sum(1 for phrase in warning_phrases if phrase in content_lower)
    confidence -= warning_count * 0.1
    
    # Ensure bounds
    return min(max(confidence, 0.0), 1.0)


def should_flag_for_review(
    confidence_score: float,
    agent_threshold: float,
    response_content: str,
    tool_calls: Optional[List[Dict]] = None,
    sensitive_tools: Optional[List[str]] = None
) -> Tuple[bool, str]:
    """
    Determine if response should be flagged for human review.
    
    Flags responses for:
    - Confidence below threshold
    - Sensitive tool calls
    - Explicit disclaimers/warnings
    
    Args:
        confidence_score: Extracted/estimated confidence (0.0-1.0)
        agent_threshold: Agent's configured threshold
        response_content: The response text
        tool_calls: List of tool calls (if any)
        sensitive_tools: List of sensitive tool names
    
    Returns:
        (should_flag, reason) tuple
    """
    # Check confidence threshold
    if confidence_score < agent_threshold:
        return True, f"Confidence {confidence_score:.2f} below threshold {agent_threshold:.2f}"
    
    # Check for sensitive tool calls
    if tool_calls and sensitive_tools:
        called_tools = []
        for tc in tool_calls:
            # Handle different tool call formats
            if isinstance(tc, dict):
                name = tc.get("name") or tc.get("function", {}).get("name")
                if name:
                    called_tools.append(name)
        
        sensitive_called = [t for t in called_tools if t in sensitive_tools]
        if sensitive_called:
            return True, f"Sensitive tool call: {', '.join(sensitive_called)}"
    
    # Check for explicit disclaimers or warnings
    warning_phrases = [
        "i may be wrong", "this is just a guess", "i'm not qualified",
        "you should verify", "please confirm", "consult a professional"
    ]
    for phrase in warning_phrases:
        if phrase in response_content.lower():
            return True, f"Response contains disclaimer: '{phrase}'"
    
    return False, ""


def get_confidence_color(confidence: float) -> str:
    """
    Get color code for confidence visualization in UI.
    
    Args:
        confidence: Confidence score (0.0-1.0)
    
    Returns:
        Color name ("success", "warning", or "error")
    """
    if confidence >= 0.85:
        return "success"  # Green
    elif confidence >= 0.70:
        return "warning"  # Yellow
    elif confidence >= 0.50:
        return "warning"  # Orange (mapped to warning)
    else:
        return "error"  # Red


def calculate_priority_from_confidence(
    confidence_score: float,
    review_type: str = "low_confidence"
) -> Tuple[str, float]:
    """
    Calculate review priority and SLA hours based on confidence score.
    
    Lower confidence = higher priority = shorter SLA
    
    Args:
        confidence_score: Confidence score (0.0-1.0)
        review_type: Type of review (affects priority calculation)
    
    Returns:
        (priority, sla_hours) tuple
    """
    if review_type == "policy_violation":
        # Policy violations always urgent
        return "urgent", 0.25  # 15 minutes
    
    if review_type == "sensitive_tool":
        # Sensitive tools are high priority
        return "high", 0.5  # 30 minutes
    
    # For low_confidence and user_escalation, use confidence score
    if confidence_score < 0.3:
        return "urgent", 0.25  # 15 minutes
    elif confidence_score < 0.5:
        return "high", 1.0  # 1 hour
    elif confidence_score < 0.7:
        return "medium", 4.0  # 4 hours
    else:
        return "low", 8.0  # 8 hours



