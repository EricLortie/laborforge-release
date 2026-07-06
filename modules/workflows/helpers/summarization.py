"""
Summarization Workflow Helpers

Functions to support hierarchical and map-reduce summarization workflows.
Based on 2026 best practices for LLM-driven document summarization.

Patterns implemented:
- Direct summarization (for short content)
- Map-reduce summarization (parallel chunk processing)
- Hierarchical summarization (multi-level for very long documents)
"""

import logging
import re
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime, timezone

from modules.workflows.helpers.summary_tool_results import parse_summary_id_from_tool_result

logger = logging.getLogger(__name__)

# Token estimation: ~4 chars per token (conservative)
CHARS_PER_TOKEN = 4

# Thresholds for routing
SHORT_CONTENT_TOKENS = 2000      # Direct summarization
MEDIUM_CONTENT_TOKENS = 8000    # Map-reduce
LONG_CONTENT_TOKENS = 32000     # Hierarchical


def estimate_tokens(text: str) -> int:
    """Estimate token count from text length."""
    return len(text) // CHARS_PER_TOKEN


def assess_summarization_strategy(
    content: str,
    content_type: Optional[str] = None,
    target_length: Optional[str] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Determine the optimal summarization strategy based on content characteristics.

    Strategies:
    - direct: Content fits in context window, single-pass summarization
    - map_reduce: Parallel chunk summarization, then combine
    - hierarchical: Multi-level summarization for very long documents

    Args:
        content: The content to summarize
        content_type: Type of content (document, conversation, social_thread, etc.)
        target_length: Desired summary length (brief, standard, comprehensive)

    Returns:
        Dict with strategy, chunk_config, and reasoning
    """
    token_count = estimate_tokens(content)

    # Determine strategy based on length
    if token_count <= SHORT_CONTENT_TOKENS:
        strategy = "direct"
        chunk_count = 1
        reasoning = f"Content is short ({token_count} tokens), direct summarization suitable"
    elif token_count <= MEDIUM_CONTENT_TOKENS:
        strategy = "map_reduce"
        chunk_count = max(2, token_count // 1500)  # ~1500 tokens per chunk
        reasoning = f"Content is medium length ({token_count} tokens), map-reduce with {chunk_count} chunks"
    elif token_count <= LONG_CONTENT_TOKENS:
        strategy = "map_reduce"
        chunk_count = max(4, token_count // 2000)
        reasoning = f"Content is long ({token_count} tokens), map-reduce with {chunk_count} chunks"
    else:
        strategy = "hierarchical"
        chunk_count = max(8, token_count // 2000)
        levels = 2 if token_count < 64000 else 3
        reasoning = f"Content is very long ({token_count} tokens), hierarchical with {levels} levels"

    # Adjust for content type
    if content_type == "conversation":
        # Conversations benefit from preserving turn structure
        strategy = "map_reduce" if strategy == "hierarchical" else strategy
        reasoning += "; adjusted for conversation structure"
    elif content_type == "social_thread":
        # Social threads need sentiment and engagement tracking
        reasoning += "; will include sentiment analysis"

    # Target length affects final compression
    compression_target = {
        "brief": 0.05,      # 5% of original
        "standard": 0.15,   # 15% of original
        "comprehensive": 0.30,  # 30% of original
    }.get(target_length, 0.15)

    return {
        "strategy": strategy,
        "token_count": token_count,
        "chunk_count": chunk_count,
        "compression_target": compression_target,
        "reasoning": reasoning,
        "content_type": content_type or "document",
    }


def chunk_content_for_summarization(
    content: str,
    chunk_count: int,
    preserve_structure: bool = True,
    **kwargs,
) -> Dict[str, Any]:
    """
    Split content into chunks for map-reduce summarization.

    Uses semantic boundaries (paragraphs, sections) when possible.

    Args:
        content: Content to chunk
        chunk_count: Target number of chunks
        preserve_structure: Try to split at natural boundaries

    Returns:
        Dict with chunks list and metadata
    """
    if chunk_count <= 1:
        return {
            "chunks": [{"index": 0, "content": content, "char_count": len(content)}],
            "chunk_count": 1,
            "total_chars": len(content),
        }

    chunks = []

    if preserve_structure:
        # Try to split at section boundaries first
        section_patterns = [
            r'\n#{1,3}\s+',  # Markdown headers
            r'\n\d+\.\s+',   # Numbered sections
            r'\n\n\n+',      # Multiple blank lines
            r'\n\n',         # Paragraph breaks
        ]

        parts = [content]
        for pattern in section_patterns:
            if len(parts) >= chunk_count:
                break
            new_parts = []
            for part in parts:
                split = re.split(pattern, part)
                new_parts.extend([s for s in split if s.strip()])
            parts = new_parts

        # Merge small parts to reach target chunk count
        if len(parts) > chunk_count:
            # Combine adjacent parts to reduce to target
            target_size = len(content) // chunk_count
            merged = []
            current = ""
            for part in parts:
                if len(current) + len(part) < target_size * 1.5 or not current:
                    current += "\n\n" + part if current else part
                else:
                    merged.append(current)
                    current = part
            if current:
                merged.append(current)
            parts = merged

        # Create chunk objects
        for i, part in enumerate(parts):
            chunks.append({
                "index": i,
                "content": part.strip(),
                "char_count": len(part),
            })
    else:
        # Simple character-based splitting
        chunk_size = len(content) // chunk_count
        for i in range(chunk_count):
            start = i * chunk_size
            end = start + chunk_size if i < chunk_count - 1 else len(content)
            chunk_content = content[start:end]
            chunks.append({
                "index": i,
                "content": chunk_content,
                "char_count": len(chunk_content),
            })

    return {
        "chunks": chunks,
        "chunk_count": len(chunks),
        "total_chars": len(content),
    }


def merge_chunk_summaries(
    chunk_summaries: List[Dict[str, Any]],
    merge_strategy: str = "concatenate",
    **kwargs,
) -> Dict[str, Any]:
    """
    Merge individual chunk summaries for the reduce step.

    Args:
        chunk_summaries: List of summaries from map step
        merge_strategy: How to combine (concatenate, hierarchical)

    Returns:
        Dict with merged content ready for final summarization
    """
    if not chunk_summaries:
        return {
            "merged_content": "",
            "source_count": 0,
            "merge_strategy": merge_strategy,
        }

    # Sort by index if available
    sorted_summaries = sorted(
        chunk_summaries,
        key=lambda x: x.get("index", 0)
    )

    if merge_strategy == "concatenate":
        # Simple concatenation with section markers
        parts = []
        for i, summary in enumerate(sorted_summaries):
            content = summary.get("summary", summary.get("content", ""))
            if content:
                parts.append(f"[Section {i + 1}]\n{content}")
        merged = "\n\n".join(parts)
    else:
        # Hierarchical - just concatenate for now, agent will synthesize
        merged = "\n\n---\n\n".join(
            s.get("summary", s.get("content", ""))
            for s in sorted_summaries
            if s.get("summary") or s.get("content")
        )

    return {
        "merged_content": merged,
        "source_count": len(sorted_summaries),
        "merge_strategy": merge_strategy,
        "total_tokens": estimate_tokens(merged),
    }


def extract_key_points(
    summary: str,
    max_points: int = 7,
    **kwargs,
) -> Dict[str, Any]:
    """
    Extract structured key points from a summary.

    Parses bullet points, numbered lists, or generates from text.

    Args:
        summary: The summary text
        max_points: Maximum number of key points

    Returns:
        Dict with key_points list and metadata
    """
    key_points = []

    # Try to find existing bullet points or numbered items
    patterns = [
        r'[-•*]\s*(.+?)(?=\n[-•*]|\n\n|$)',  # Bullet points
        r'\d+[.)]\s*(.+?)(?=\n\d+[.)]|\n\n|$)',  # Numbered lists
        r'\*\*(.+?)\*\*',  # Bold items
    ]

    for pattern in patterns:
        matches = re.findall(pattern, summary, re.DOTALL)
        if matches:
            key_points = [m.strip() for m in matches if m.strip()]
            break

    # If no structured points found, split by sentences and take key ones
    if not key_points:
        sentences = re.split(r'[.!?]+\s+', summary)
        # Prioritize sentences with key indicators
        priority_words = ['important', 'key', 'main', 'significant', 'critical', 'essential']
        scored = []
        for s in sentences:
            score = sum(1 for w in priority_words if w in s.lower())
            if len(s) > 20:  # Skip very short fragments
                scored.append((score, s.strip()))
        scored.sort(reverse=True)
        key_points = [s for _, s in scored[:max_points]]

    # Limit and clean up
    key_points = key_points[:max_points]
    key_points = [kp.rstrip('.') + '.' for kp in key_points if kp]

    return {
        "key_points": key_points,
        "point_count": len(key_points),
        "extracted_from": "structured" if len(key_points) > 0 else "sentences",
    }


def analyze_sentiment(
    content: str,
    **kwargs,
) -> Dict[str, Any]:
    """
    Basic sentiment analysis for content.

    Returns sentiment category and confidence.
    This is a heuristic fallback - agents should do deeper analysis.

    Args:
        content: Text to analyze

    Returns:
        Dict with sentiment, confidence, and indicators
    """
    content_lower = content.lower()

    positive_words = [
        'excellent', 'great', 'good', 'wonderful', 'fantastic', 'amazing',
        'positive', 'success', 'successful', 'happy', 'pleased', 'satisfied',
        'improve', 'growth', 'achievement', 'benefit', 'advantage', 'progress'
    ]
    negative_words = [
        'bad', 'poor', 'terrible', 'awful', 'negative', 'fail', 'failure',
        'problem', 'issue', 'concern', 'worried', 'disappointed', 'frustrated',
        'decline', 'loss', 'risk', 'threat', 'challenge', 'difficult'
    ]
    neutral_words = [
        'however', 'although', 'while', 'but', 'nevertheless', 'nonetheless',
        'mixed', 'varied', 'some', 'certain', 'moderate', 'average'
    ]

    pos_count = sum(1 for w in positive_words if w in content_lower)
    neg_count = sum(1 for w in negative_words if w in content_lower)
    neu_count = sum(1 for w in neutral_words if w in content_lower)

    total = pos_count + neg_count + neu_count + 1  # +1 to avoid division by zero

    if pos_count > neg_count * 1.5:
        sentiment = "positive"
        confidence = min(0.9, pos_count / total + 0.3)
    elif neg_count > pos_count * 1.5:
        sentiment = "negative"
        confidence = min(0.9, neg_count / total + 0.3)
    else:
        sentiment = "neutral"
        confidence = min(0.9, neu_count / total + 0.4)

    return {
        "sentiment": sentiment,
        "confidence": round(confidence, 2),
        "indicators": {
            "positive": pos_count,
            "negative": neg_count,
            "neutral": neu_count,
        },
    }


# ============================================================================
# Workflow-callable functions
# ============================================================================

def workflow_assess_summarization(
    content: str,
    content_type: Optional[str] = None,
    target_length: Optional[str] = None,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for summarization strategy assessment."""
    return assess_summarization_strategy(
        content=content,
        content_type=content_type,
        target_length=target_length,
    )


def workflow_chunk_content(
    content: str,
    chunk_count: int = 4,
    preserve_structure: bool = True,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for content chunking."""
    return chunk_content_for_summarization(
        content=content,
        chunk_count=chunk_count,
        preserve_structure=preserve_structure,
    )


def workflow_merge_summaries(
    chunk_summaries: List[Dict[str, Any]],
    merge_strategy: str = "concatenate",
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for merging chunk summaries."""
    return merge_chunk_summaries(
        chunk_summaries=chunk_summaries,
        merge_strategy=merge_strategy,
    )


def workflow_extract_key_points(
    summary: str,
    max_points: int = 7,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for key point extraction."""
    return extract_key_points(summary=summary, max_points=max_points)


def workflow_analyze_sentiment(
    content: str,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for sentiment analysis."""
    return analyze_sentiment(content=content)


def detect_reasoning_only_response(
    agent_response: str,
    tool_calls: List[Dict[str, Any]],
    required_tool: str
) -> Tuple[bool, Optional[str]]:
    """
    Detect if a model returned reasoning/explanation without calling required tools.
    """
    if tool_calls is None or tool_calls == "None":
        tool_calls = []

    tool_was_called = False
    for tc in tool_calls:
        if isinstance(tc, dict):
            tool_name = tc.get("tool") or tc.get("name")
            if tool_name == required_tool or (tool_name and tool_name.endswith(f"_{required_tool}")):
                tool_was_called = True
                break
        elif hasattr(tc, "tool") or hasattr(tc, "name"):
            tool_name = getattr(tc, "tool", None) or getattr(tc, "name", None)
            if tool_name == required_tool or (tool_name and tool_name.endswith(f"_{required_tool}")):
                tool_was_called = True
                break

    if tool_was_called:
        return False, None

    if not agent_response:
        return False, None

    response_lower = agent_response.lower()

    reasoning_patterns = [
        (r"i would (call|use|invoke)", "stated intention without action"),
        (r"i will (call|use|invoke)", "stated intention without action"),
        (r"let me (analyze|summarize|review)", "analysis statement without tool call"),
        (r"based on (my|the) analysis", "analysis conclusion without tool call"),
        (r"the summary (would be|is|should be)", "summary description without tool call"),
        (r"key (points|findings|takeaways)", "key points without tool call"),
        (r"in (summary|conclusion)", "summary statement without tool call"),
    ]

    for pattern, description in reasoning_patterns:
        if re.search(pattern, response_lower):
            if len(agent_response) > 200:
                return True, f"{description} (response length: {len(agent_response)} chars)"

    if len(agent_response) > 500 and not tool_calls:
        return True, f"long response without tool calls ({len(agent_response)} chars)"

    return False, None


async def create_skip_result(
    conversation_id: Optional[int] = None,
    content_id: Optional[int] = None,
    skip_reason: str = "",
    **kwargs
) -> Dict[str, Any]:
    """Create a standardized skip result for workflows."""
    logger.info(f"Creating skip result: {skip_reason}")

    result = {
        "skipped": True,
        "reason": skip_reason,
    }

    if conversation_id is not None:
        result["conversation_id"] = conversation_id

    if content_id is not None:
        result["content_id"] = content_id

    result.update(kwargs)
    return result


def _extract_escalation_reason(
    agent_response: str,
    quality_score: Optional[int],
    sentiment: str
) -> str:
    """Extract escalation reason from agent response."""
    reasons = []

    if quality_score is not None and quality_score < 40:
        reasons.append(f"Low quality score ({quality_score}/100)")

    if sentiment == "escalation_needed":
        reasons.append("Sentiment indicates escalation needed")

    frustration_keywords = [
        "frustrated", "angry", "upset", "disappointed",
        "unresolved", "failed", "broken", "bug"
    ]

    response_lower = agent_response.lower()
    found_keywords = [kw for kw in frustration_keywords if kw in response_lower]

    if found_keywords:
        reasons.append(f"Issues detected: {', '.join(found_keywords)}")

    if not reasons:
        reasons.append("Analysis flagged for review")

    return "; ".join(reasons)


async def extract_summary_data(
    agent_response: str,
    tool_calls: List[Dict[str, Any]],
    conversation_id: Optional[int] = None,
    content_id: Optional[int] = None
) -> Dict[str, Any]:
    """
    Parse Summarizer agent's response and extract summary data.
    """
    import json

    try:
        logger.debug(f"Extracting summary data from agent response ({len(tool_calls) if tool_calls else 0} tool calls)")

        if tool_calls is None or tool_calls == "None":
            tool_calls = []

        summary_tool_call = None
        for tool_call in tool_calls:
            if isinstance(tool_call, str):
                continue
            elif isinstance(tool_call, dict):
                tool_name = tool_call.get("tool") or tool_call.get("name")
                if tool_name == "create_summary" or (tool_name and tool_name.endswith("_create_summary")):
                    summary_tool_call = tool_call
                    break
            else:
                tool_name = getattr(tool_call, "tool", None) or getattr(tool_call, "name", None)
                if tool_name == "create_summary" or (tool_name and tool_name.endswith("_create_summary")):
                    summary_tool_call = tool_call
                    break

        if not summary_tool_call:
            # Fallback: check database for persisted summary
            try:
                from modules.database import SessionLocal
                from modules.models import Summary

                inferred_subject_type = "document" if content_id is not None else "conversation" if conversation_id is not None else None
                inferred_subject_id = int(content_id) if content_id is not None else int(conversation_id) if conversation_id is not None else None

                if inferred_subject_type and inferred_subject_id is not None:
                    db = SessionLocal()
                    try:
                        q = (
                            db.query(Summary)
                            .filter(
                                Summary.subject_id == inferred_subject_id,
                                Summary.status.notin_(["draft", "archived"]),
                            )
                        )
                        # Content rows may be summarized as subject_type document OR content
                        if inferred_subject_type == "document":
                            q = q.filter(Summary.subject_type.in_(["document", "content"]))
                        else:
                            q = q.filter(Summary.subject_type == inferred_subject_type)
                        row = q.order_by(Summary.id.desc()).first()
                        if row:
                            logger.info(f"Summary fallback: found persisted Summary row (type={inferred_subject_type} id={inferred_subject_id} summary_id={row.id})")
                            if inferred_subject_type == "document":
                                return {
                                    "success": True,
                                    "summary_id": int(row.id),
                                    "document_type": (row.category or "unknown"),
                                    "key_topics": list(row.tags or []),
                                }
                            return {
                                "success": True,
                                "summary_id": int(row.id),
                                "sentiment": getattr(row, "sentiment", "neutral"),
                                "quality_score": None,
                                "escalation_reason": None,
                            }
                    finally:
                        db.close()
            except Exception:
                pass

            is_reasoning_only, reasoning_pattern = detect_reasoning_only_response(
                agent_response, tool_calls, "create_summary"
            )

            # When the Summarizer doesn't produce a create_summary tool call
            # (credits out, rate limit, reasoning-only model response, empty
            # response, …), return a skipped result instead of raising.
            # Raising here was causing every provider blip to hard-fail the
            # whole workflow — exactly what tripped the 92-retry cascade on
            # conversation-analysis. Returning skipped lets the workflow's
            # own logic decide whether to branch/retry/proceed, and lets the
            # workflow-level circuit breaker count the failure only if the
            # overall execution ends in failed status. Downstream nodes that
            # need a summary_id check for success=True; this result steers
            # them into the no-summary branch rather than aborting.
            skip_reason = (
                f"reasoning_only_response: {reasoning_pattern}"
                if is_reasoning_only
                else "no_summary_tool_call_and_no_persisted_row"
            )
            logger.warning(
                "[SUMMARIZER] Skipping summary extraction (%s) conversation_id=%s content_id=%s",
                skip_reason, conversation_id, content_id,
            )
            return {
                "success": False,
                "skipped": True,
                "skip_reason": skip_reason,
                "summary_id": None,
                "sentiment": "neutral",
                "quality_score": None,
                "escalation_reason": None,
            }

        tool_result = summary_tool_call.get("result") or summary_tool_call.get("output") or summary_tool_call.get("content")
        summary_id = parse_summary_id_from_tool_result(tool_result)

        tool_args = summary_tool_call.get("arguments") or summary_tool_call.get("args") or {}

        if isinstance(tool_args, str):
            tool_args = json.loads(tool_args)

        if not tool_args.get("subject_id") or not tool_args.get("title"):
            return {
                "success": False,
                "error": "create_summary arguments missing subject_id or title",
                "summary_id": summary_id,
                "document_type": "unknown",
                "key_topics": [],
                "quality_score": None,
                "sentiment": None,
                "escalation_reason": None,
            }

        extracted = {
            "success": True,
            "summary_id": summary_id,
            "subject_type": tool_args.get("subject_type"),
            "subject_id": tool_args.get("subject_id"),
            "title": tool_args.get("title"),
            "summary": tool_args.get("summary"),
            "key_points": tool_args.get("key_points"),
            "sentiment": tool_args.get("sentiment"),
            "status": tool_args.get("status", "completed"),
            "category": tool_args.get("category"),
            "tags": tool_args.get("tags"),
            "confidence": tool_args.get("confidence", 0.8),
            "document_type": None,
            "key_topics": []
        }

        extended_data = tool_args.get("extended_data", {})
        if isinstance(extended_data, str):
            try:
                extended_data = json.loads(extended_data)
            except json.JSONDecodeError:
                extended_data = {}

        extracted["extended_data"] = extended_data

        if conversation_id is not None:
            quality_score = extended_data.get("quality_score") if isinstance(extended_data, dict) else None
            if quality_score is None:
                quality_match = re.search(r'quality[_\s]*score[:\s]+(\d+)', agent_response, re.IGNORECASE)
                if quality_match:
                    quality_score = int(quality_match.group(1))
            extracted["quality_score"] = quality_score
            sentiment = extracted.get("sentiment", "")
            is_escalation = sentiment == "escalation_needed" or (quality_score is not None and quality_score < 40)
            extracted["needs_escalation"] = is_escalation
            if is_escalation:
                extracted["escalation_reason"] = _extract_escalation_reason(agent_response, quality_score, sentiment)
        else:
            extracted["quality_score"] = None
            extracted["escalation_reason"] = None
            extracted["needs_escalation"] = False

        if content_id is not None:
            document_type = tool_args.get("category")
            if isinstance(extended_data, dict):
                document_type = extended_data.get("document_type") or document_type
                extracted["key_topics"] = extended_data.get("key_topics", [])
            extracted["document_type"] = document_type or "document"

        if not summary_id and extracted.get("subject_type") and extracted.get("subject_id"):
            try:
                from modules.database import SessionLocal
                from modules.models import Summary
                db = SessionLocal()
                try:
                    st = extracted.get("subject_type")
                    sid = extracted.get("subject_id")
                    q = db.query(Summary).filter(Summary.subject_id == sid)
                    if st == "document":
                        q = q.filter(Summary.subject_type.in_(["document", "content"]))
                    else:
                        q = q.filter(Summary.subject_type == st)
                    existing = q.order_by(Summary.created_at.desc()).first()
                    if existing:
                        extracted["summary_id"] = existing.id
                finally:
                    db.close()
            except Exception:
                pass

        # Last resort: content-scoped workflows pass content_id; resolve any recent summary row
        if not extracted.get("summary_id") and content_id is not None:
            try:
                from modules.database import SessionLocal
                from modules.models import Summary

                db = SessionLocal()
                try:
                    existing = (
                        db.query(Summary)
                        .filter(
                            Summary.subject_id == int(content_id),
                            Summary.subject_type.in_(["document", "content"]),
                            Summary.status.notin_(["draft", "archived"]),
                        )
                        .order_by(Summary.id.desc())
                        .first()
                    )
                    if existing:
                        extracted["summary_id"] = int(existing.id)
                        if not extracted.get("document_type"):
                            extracted["document_type"] = existing.category or "document"
                        if not extracted.get("key_topics") and existing.tags:
                            extracted["key_topics"] = list(existing.tags)
                finally:
                    db.close()
            except Exception:
                pass

        return extracted

    except Exception as e:
        logger.error("Unexpected error extracting summary data: %s", e, exc_info=True)
        raise RuntimeError(f"Failed to extract summary data: {str(e)}") from e


async def workflow_save_summary(
    subject_type: str,
    subject_id: int,
    title: str,
    summary: str,
    key_points: List[str],
    sentiment: Optional[str] = None,
    ecosystem_id: Optional[int] = None,
    agent_id: Optional[int] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Save a summary to the database via the Summary model.

    This persists the summarization result for future reference.
    """
    from modules.database import SessionLocal
    from modules.models import Summary
    from datetime import datetime

    db = SessionLocal()
    try:
        # Check for existing summary (upsert)
        existing = (
            db.query(Summary)
            .filter(
                Summary.subject_type == subject_type,
                Summary.subject_id == subject_id,
            )
            .first()
        )

        if existing:
            # Update existing
            existing.title = title
            existing.summary = summary
            existing.key_points = key_points
            existing.sentiment = sentiment or "neutral"
            existing.status = "completed"
            existing.updated_at = datetime.now(timezone.utc)
            existing.generated_by_agent_id = agent_id
            existing.version = (existing.version or 0) + 1
            from modules.services.summary_dedupe_service import mark_summary_generation_completed
            mark_summary_generation_completed(existing)
            db.commit()
            db.refresh(existing)

            return {
                "status": "success",
                "action": "updated",
                "summary_id": existing.id,
                "version": existing.version,
            }
        else:
            # Create new
            new_summary = Summary(
                ecosystem_id=ecosystem_id,
                subject_type=subject_type,
                subject_id=subject_id,
                title=title,
                summary=summary,
                key_points=key_points,
                sentiment=sentiment or "neutral",
                status="completed",
                generation_method="workflow",
                generated_by_agent_id=agent_id,
                confidence=0.85,
                version=1,
            )
            db.add(new_summary)
            db.commit()
            db.refresh(new_summary)

            return {
                "status": "success",
                "action": "created",
                "summary_id": new_summary.id,
                "version": 1,
            }
    except Exception as e:
        logger.error(f"Failed to save summary: {e}", exc_info=True)
        return {
            "status": "error",
            "error": str(e),
        }
    finally:
        db.close()
