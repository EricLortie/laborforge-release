"""
Quality Evaluation Service for Reflection/Retry Patterns

Provides multi-dimensional quality evaluation for agent responses,
enabling self-correction loops in conversation graphs.
"""

import logging
from typing import Dict, Any, Optional, Tuple, List
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from modules.agents.confidence_utils import extract_confidence_score
from modules.conversations.analysis_models import QualityMetrics

logger = logging.getLogger(__name__)


def evaluate_response_quality(
    response: AIMessage,
    user_query: str,
    conversation_history: List[BaseMessage],
    agent_provider: str = "unknown",
    response_mode: str = "text_required"
) -> QualityMetrics:
    """
    Multi-dimensional quality evaluation of agent response.

    Evaluates:
    - Accuracy: Factual correctness
    - Completeness: Addresses all parts of query
    - Clarity: Well-structured and clear
    - Relevance: On-topic and appropriate

    Response mode affects evaluation:
    - "text_required": Full quality evaluation (user-facing conversations)
    - "tool_outputs_only": Returns perfect quality (internal/workflow conversations
      where tool-only outputs are expected behavior, not an error)

    Args:
        response: Agent's AIMessage response
        user_query: Original user query (extracted from conversation history)
        conversation_history: Previous messages for context
        agent_provider: LLM provider name (for confidence extraction)
        response_mode: Expected response mode ("text_required" or "tool_outputs_only")

    Returns:
        QualityMetrics with scores (0-10 scale) and reasoning
    """
    # For internal/workflow conversations, tool-only outputs are expected behavior
    # Return perfect quality since this is the intended outcome, not an error
    if response_mode == "tool_outputs_only":
        return QualityMetrics(
            response_quality=10.0,
            relevance=10.0,
            helpfulness=10.0,
            clarity=10.0,
            overall_quality=10.0,
            quality_reasoning="Tool-only response mode: behavior as expected for internal conversation"
        )

    content = response.content if hasattr(response, "content") else str(response)

    if not content:
        return QualityMetrics(
            response_quality=0.0,
            relevance=0.0,
            helpfulness=0.0,
            clarity=0.0,
            overall_quality=0.0,
            quality_reasoning="Empty response"
        )
    
    # 1. Extract confidence (reuse existing utility)
    confidence = extract_confidence_score(response, agent_provider)
    
    # 2. Evaluate each dimension
    accuracy = _evaluate_accuracy(content, conversation_history)
    completeness = _evaluate_completeness(content, user_query)
    clarity = _evaluate_clarity(content)
    relevance = _evaluate_relevance(content, user_query)
    
    # 3. Calculate overall quality (weighted average)
    # Weights: accuracy (30%), completeness (30%), clarity (20%), relevance (20%)
    overall = (
        accuracy * 0.3 +
        completeness * 0.3 +
        clarity * 0.2 +
        relevance * 0.2
    )
    
    # 4. Adjust based on confidence (blend with overall score)
    # Higher confidence = boost overall, lower confidence = reduce overall
    overall = (overall * 0.7) + (confidence * 0.3)
    
    # Convert to 0-10 scale for QualityMetrics
    return QualityMetrics(
        response_quality=overall * 10,
        relevance=relevance * 10,
        helpfulness=completeness * 10,  # Helpfulness = completeness in this context
        clarity=clarity * 10,
        overall_quality=overall * 10,
        quality_reasoning=(
            f"Accuracy: {accuracy:.2f}, Completeness: {completeness:.2f}, "
            f"Clarity: {clarity:.2f}, Relevance: {relevance:.2f}, "
            f"Confidence: {confidence:.2f}"
        )
    )


def _evaluate_accuracy(content: str, conversation_history: List[BaseMessage]) -> float:
    """
    Evaluate factual accuracy of response.
    
    Heuristics:
    - Check for contradictions with previous messages
    - Check for unsupported claims (hallucination indicators)
    - Check for explicit error indicators
    
    Args:
        content: Response content
        conversation_history: Previous messages for context
    
    Returns:
        Accuracy score (0.0-1.0)
    """
    score = 1.0
    content_lower = content.lower()
    
    # Check for explicit error indicators
    error_phrases = [
        "i don't know", "i cannot", "i'm unable", "error", "failed",
        "i'm not sure", "i may be wrong", "this might be incorrect"
    ]
    error_count = sum(1 for phrase in error_phrases if phrase in content_lower)
    if error_count > 0:
        score -= min(error_count * 0.1, 0.3)  # Deduct up to 0.3 for errors
    
    # Check for unsupported claims (hallucination indicators)
    # Phrases that suggest making things up
    unsupported_phrases = [
        "i believe", "i think", "probably", "likely", "might be",
        "could be", "perhaps", "maybe"
    ]
    unsupported_count = sum(1 for phrase in unsupported_phrases if phrase in content_lower)
    if unsupported_count > 3:  # More than 3 = too many hedges
        score -= 0.2
    
    # Check for contradictions with previous messages
    # (Simplified: check for explicit contradictions)
    contradiction_phrases = [
        "actually, that's wrong", "correction", "i was mistaken",
        "let me correct that", "that's not right"
    ]
    if any(phrase in content_lower for phrase in contradiction_phrases):
        score -= 0.3
    
    # Ensure bounds
    return max(0.0, min(1.0, score))


def _evaluate_completeness(content: str, user_query: str) -> float:
    """
    Evaluate if response addresses all parts of the query.
    
    Heuristics:
    - Check response length (very short = likely incomplete)
    - Check for question marks (if user asked questions, response should answer them)
    - Check for "and" in user query (multiple parts)
    
    Args:
        content: Response content
        user_query: Original user query
    
    Returns:
        Completeness score (0.0-1.0)
    """
    score = 1.0
    content_lower = content.lower()
    query_lower = user_query.lower()
    
    # Check response length
    if len(content) < 50:
        score -= 0.3  # Very short responses often incomplete
    elif len(content) < 100:
        score -= 0.1
    
    # Check if user asked questions
    question_count = user_query.count("?")
    if question_count > 0:
        # Response should answer questions (fewer questions in response = better)
        response_questions = content.count("?")
        if response_questions > question_count:
            score -= 0.2  # Too many questions back = incomplete
    
    # Check for "and" in query (multiple parts)
    if " and " in query_lower or "," in query_lower:
        # Query has multiple parts - check if response addresses them
        # Simple heuristic: response should be longer if query has multiple parts
        if len(content) < len(user_query) * 2:
            score -= 0.1
    
    # Check for explicit incompleteness indicators
    incomplete_phrases = [
        "i'll need more information", "can you clarify", "i don't have enough",
        "partially", "somewhat", "to some extent"
    ]
    if any(phrase in content_lower for phrase in incomplete_phrases):
        score -= 0.2
    
    # Ensure bounds
    return max(0.0, min(1.0, score))


def _evaluate_clarity(content: str) -> float:
    """
    Evaluate clarity and structure of response.
    
    Heuristics:
    - Check for proper formatting (paragraphs, lists)
    - Check for logical flow (sentence structure)
    - Check for excessive repetition
    
    Args:
        content: Response content
    
    Returns:
        Clarity score (0.0-1.0)
    """
    score = 1.0
    
    # Check for proper paragraph breaks (clarity indicator)
    paragraph_count = content.count("\n\n")
    if paragraph_count == 0 and len(content) > 200:
        score -= 0.1  # Long response without paragraphs = less clear
    
    # Check for lists (structured = clearer)
    if "\n- " in content or "\n* " in content or "\n1. " in content:
        score += 0.1  # Lists improve clarity
        score = min(1.0, score)  # Cap at 1.0
    
    # Check for excessive repetition (unclear)
    words = content.lower().split()
    if len(words) > 0:
        unique_words = len(set(words))
        repetition_ratio = unique_words / len(words)
        if repetition_ratio < 0.5:  # Less than 50% unique words
            score -= 0.2
    
    # Check for run-on sentences (unclear)
    sentences = content.split(".")
    long_sentences = [s for s in sentences if len(s) > 150]
    if len(long_sentences) > 2:
        score -= 0.1
    
    # Check for proper capitalization (structure indicator)
    if content and content[0].islower():
        score -= 0.05  # Should start with capital
    
    # Ensure bounds
    return max(0.0, min(1.0, score))


def _evaluate_relevance(content: str, user_query: str) -> float:
    """
    Evaluate if response is relevant to the query.
    
    Heuristics:
    - Check for keyword overlap
    - Check for off-topic content
    - Check for direct addressing of query
    
    Args:
        content: Response content
        user_query: Original user query
    
    Returns:
        Relevance score (0.0-1.0)
    """
    score = 1.0
    content_lower = content.lower()
    query_lower = user_query.lower()
    
    # Extract key terms from query (simple: non-stop words)
    stop_words = {"the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for", "of", "with", "by", "is", "are", "was", "were", "be", "been", "being", "have", "has", "had", "do", "does", "did", "will", "would", "should", "could", "may", "might", "must", "can", "this", "that", "these", "those", "i", "you", "he", "she", "it", "we", "they", "what", "which", "who", "where", "when", "why", "how"}
    query_words = [w for w in query_lower.split() if w not in stop_words and len(w) > 2]
    
    if query_words:
        # Check keyword overlap
        matching_words = sum(1 for word in query_words if word in content_lower)
        overlap_ratio = matching_words / len(query_words)
        
        if overlap_ratio < 0.3:  # Less than 30% keyword overlap
            score -= 0.3
        elif overlap_ratio < 0.5:  # Less than 50% overlap
            score -= 0.1
    
    # Check for off-topic phrases
    off_topic_phrases = [
        "by the way", "unrelated", "off topic", "changing the subject",
        "speaking of which"
    ]
    if any(phrase in content_lower for phrase in off_topic_phrases):
        score -= 0.2
    
    # Check if response directly addresses query
    # (Simple: check if response starts with addressing the query)
    if query_words:
        first_sentence = content_lower.split(".")[0] if "." in content_lower else content_lower[:100]
        if not any(word in first_sentence for word in query_words[:3]):  # First 3 key words
            score -= 0.1
    
    # Ensure bounds
    return max(0.0, min(1.0, score))


def should_retry_response(
    quality_metrics: QualityMetrics,
    reflection_count: int,
    max_reflections: int,
    agent_threshold: float,
    response: AIMessage,
    response_mode: str = "text_required"
) -> Tuple[bool, str]:
    """
    Decide if response should be retried based on quality.

    Response mode affects retry logic:
    - "text_required": Full retry logic for user-facing conversations
    - "tool_outputs_only": Never retry (internal conversations where tool-only is expected)

    Args:
        quality_metrics: QualityMetrics from evaluation
        reflection_count: Current number of reflection attempts
        max_reflections: Maximum allowed reflection attempts
        agent_threshold: Agent's quality threshold (0.0-1.0)
        response: The AIMessage response
        response_mode: Expected response mode ("text_required" or "tool_outputs_only")

    Returns:
        (should_retry: bool, reason: str)
    """
    # For internal/workflow conversations, never retry - tool-only is expected
    if response_mode == "tool_outputs_only":
        return False, "Tool-only response mode: no retry needed for internal conversation"

    # Check max reflections
    if reflection_count >= max_reflections:
        return False, f"Max reflections ({max_reflections}) reached"
    
    # Convert overall_quality to 0-1 scale
    quality_score = quality_metrics.overall_quality / 10.0
    
    # Check quality threshold
    if quality_score < agent_threshold:
        return True, (
            f"Quality {quality_score:.2f} below threshold {agent_threshold:.2f}. "
            f"Issues: {quality_metrics.quality_reasoning}"
        )
    
    # Check for explicit errors in response
    content = response.content if hasattr(response, "content") else str(response)
    content_lower = content.lower()
    
    error_indicators = [
        "error occurred", "failed to", "unable to", "cannot",
        "i don't know how", "i'm not able"
    ]
    if any(indicator in content_lower for indicator in error_indicators):
        return True, "Response contains error indicators"
    
    # Check for very low quality (even if above threshold)
    if quality_score < 0.5:
        return True, f"Very low quality score: {quality_score:.2f}"
    
    # Check for critical dimension failures
    if quality_metrics.accuracy < 5.0:  # Less than 5/10
        return True, f"Low accuracy: {quality_metrics.accuracy:.1f}/10"
    
    if quality_metrics.completeness < 4.0:  # Less than 4/10
        return True, f"Low completeness: {quality_metrics.completeness:.1f}/10"
    
    return False, "Quality acceptable"


def generate_improved_prompt(
    original_prompt: str,
    quality_metrics: QualityMetrics,
    user_query: str,
    previous_response: str
) -> str:
    """
    Generate improved prompt based on quality issues.
    
    Analyzes quality dimensions and adds specific guidance for retry.
    
    Args:
        original_prompt: Original system prompt/instructions
        quality_metrics: QualityMetrics from evaluation
        user_query: Original user query
        previous_response: Previous response that failed quality check
    
    Returns:
        Improved prompt with specific guidance
    """
    improvements = []
    
    # Analyze quality issues and generate specific improvements
    if quality_metrics.accuracy < 7.0:  # Less than 7/10
        improvements.append(
            "Be more accurate and verify facts before stating them. "
            "Avoid unsupported claims or speculation."
        )
    
    if quality_metrics.completeness < 7.0:  # Less than 7/10
        improvements.append(
            f"Ensure you address ALL parts of the user's query: {user_query[:200]}. "
            "Be thorough and comprehensive in your response."
        )
    
    if quality_metrics.clarity < 7.0:  # Less than 7/10
        improvements.append(
            "Improve the clarity and structure of your response. "
            "Use paragraphs, lists, or clear sections to organize your answer."
        )
    
    if quality_metrics.relevance < 7.0:  # Less than 7/10
        improvements.append(
            "Stay focused on the user's query and avoid off-topic content. "
            "Directly address what was asked."
        )
    
    # Build improved prompt
    improved = original_prompt
    
    if improvements:
        improved += "\n\n**IMPORTANT: Your previous response did not meet quality standards. Please improve:**\n"
        for i, imp in enumerate(improvements, 1):
            improved += f"{i}. {imp}\n"
        
        improved += "\n**Previous response (for reference - do NOT repeat these issues):**\n"
        improved += previous_response[:500]  # First 500 chars
        improved += "\n\n**User's original query (ensure you address this fully):**\n"
        improved += user_query
    
    return improved


def extract_user_query(conversation_history: List[BaseMessage]) -> str:
    """
    Extract the most recent user query from conversation history.
    
    Args:
        conversation_history: List of messages
    
    Returns:
        Most recent user query, or empty string if not found
    """
    # Find last HumanMessage
    for message in reversed(conversation_history):
        if isinstance(message, HumanMessage):
            content = message.content if hasattr(message, "content") else str(message)
            return content
    
    return ""


