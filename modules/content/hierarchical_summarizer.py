"""
Hierarchical Document Summarization Helpers

Functions to support the hierarchical-document-summarization workflow,
enabling map-reduce summarization of documents of arbitrary length.
"""

import logging
from typing import Dict, Any, List, Optional
from datetime import datetime

logger = logging.getLogger(__name__)


async def analyze_document_for_hierarchical(
    content_id: int,
    ecosystem_id: int,
    segment_size: int = 10,
    force_hierarchical: bool = False,
) -> Dict[str, Any]:
    """
    Analyze a document to determine summarization approach and plan segmentation.

    Returns:
        - needs_hierarchical: Whether to use hierarchical approach
        - total_chunks: Total chunks in document
        - segment_plan: List of segment definitions for map phase
        - title: Document title
    """
    from modules.database import SessionLocal
    from modules.models import Content, EcosystemDocumentChunk, Summary
    from sqlalchemy import func

    db = SessionLocal()
    try:
        # Get content and vector document ID
        content = db.query(Content).filter(
            Content.id == content_id,
            Content.ecosystem_id == ecosystem_id,
        ).first()

        if not content:
            return {
                "success": False,
                "needs_hierarchical": False,
                "error": f"Content {content_id} not found",
                "total_chunks": 0,
                "segment_plan": [],
            }

        vector_doc_id = getattr(content, "vector_document_id", None)
        if vector_doc_id and isinstance(vector_doc_id, str):
            try:
                vector_doc_id = int(vector_doc_id)
            except (ValueError, TypeError):
                vector_doc_id = None

        if not vector_doc_id:
            return {
                "success": False,
                "needs_hierarchical": False,
                "error": "Document not yet processed for vector search",
                "total_chunks": 0,
                "segment_plan": [],
            }

        # Get chunk statistics
        stats = db.query(
            func.count(EcosystemDocumentChunk.id).label("count"),
            func.sum(EcosystemDocumentChunk.tokens_used).label("tokens")
        ).filter(
            EcosystemDocumentChunk.document_id == vector_doc_id
        ).first()

        total_chunks = stats.count or 0
        total_tokens = int(stats.tokens or 0)

        # Determine approach threshold
        # Small: ≤20 chunks (~20K tokens) - direct
        # Medium: 21-100 chunks - optional hierarchical
        # Large: >100 chunks - always hierarchical
        HIERARCHICAL_THRESHOLD = 50  # Chunks

        needs_hierarchical = (
            force_hierarchical
            or total_chunks > HIERARCHICAL_THRESHOLD
        )

        # Build segment plan for hierarchical processing
        segment_plan = []
        if needs_hierarchical and total_chunks > 0:
            segment_count = (total_chunks + segment_size - 1) // segment_size
            for i in range(segment_count):
                start = i * segment_size
                end = min(start + segment_size, total_chunks)
                segment_plan.append({
                    "segment_index": i,
                    "start_chunk": start,
                    "end_chunk": end - 1,
                    "chunk_count": end - start,
                })

        # Check for existing summary
        existing = db.query(Summary).filter(
            Summary.subject_type == "document",
            Summary.subject_id == content_id,
        ).first()

        title = content.title if hasattr(content, 'title') and content.title else content.filename

        return {
            "success": True,
            "needs_hierarchical": needs_hierarchical,
            "total_chunks": total_chunks,
            "total_tokens": total_tokens,
            "estimated_pages": max(1, total_tokens // 500),
            "segment_plan": segment_plan,
            "segment_count": len(segment_plan),
            "segment_size": segment_size,
            "title": title,
            "filename": content.filename,
            "content_id": content_id,
            "has_existing_summary": existing is not None,
            "approach": "hierarchical" if needs_hierarchical else "direct",
        }

    except Exception as e:
        logger.error(f"Failed to analyze document {content_id}: {e}", exc_info=True)
        return {
            "success": False,
            "needs_hierarchical": False,
            "error": str(e),
            "total_chunks": 0,
            "segment_plan": [],
        }
    finally:
        db.close()


async def map_segment_summaries(
    content_id: int,
    ecosystem_id: int,
    segment_plan: List[Dict[str, Any]],
    max_tokens_per_segment: int = 8000,
) -> Dict[str, Any]:
    """
    Generate summaries for each document segment (Map phase).

    This function reads each segment using read_document_chunks and
    generates a summary using the Summarizer agent.

    Returns:
        - segment_summaries: List of segment summary dictionaries
        - summaries_formatted: Formatted text for reduce phase
        - coverage_percent: Percentage of document processed
    """
    from modules.database import SessionLocal
    from modules.models import Content, EcosystemDocumentChunk, Agent
    from modules.conversations.graph_executor import ConversationGraphExecutor
    from modules.providers.llm_priority import LLMPriority
    from sqlalchemy import func

    db = SessionLocal()
    segment_summaries = []
    total_chunks_read = 0

    try:
        # Get total chunks for coverage calculation
        content = db.query(Content).filter(
            Content.id == content_id,
            Content.ecosystem_id == ecosystem_id,
        ).first()

        vector_doc_id = getattr(content, "vector_document_id", None)
        if vector_doc_id and isinstance(vector_doc_id, str):
            try:
                vector_doc_id = int(vector_doc_id)
            except (ValueError, TypeError):
                vector_doc_id = None

        total_chunks = 0
        if vector_doc_id:
            total_chunks = db.query(func.count(EcosystemDocumentChunk.id)).filter(
                EcosystemDocumentChunk.document_id == vector_doc_id
            ).scalar() or 0

        # Resolve Summarizer (ecosystem-local -> admin system cascade ->
        # primary-agent fallback on solo installs).
        from modules.services.entity_management.agent_service import AgentService

        summarizer = AgentService(db, ecosystem_id=ecosystem_id).resolve_role_agent(
            "summarizer", require_enabled=True
        )

        if not summarizer:
            return {
                "success": False,
                "error": "Summarizer agent not found",
                "segment_summaries": [],
                "summaries_formatted": "",
                "coverage_percent": 0,
            }

        # Process each segment
        for segment in segment_plan:
            segment_idx = segment["segment_index"]
            start_chunk = segment["start_chunk"]
            end_chunk = segment["end_chunk"]

            try:
                # Read segment chunks directly from database
                chunks = db.query(EcosystemDocumentChunk).filter(
                    EcosystemDocumentChunk.document_id == vector_doc_id,
                    EcosystemDocumentChunk.chunk_index >= start_chunk,
                    EcosystemDocumentChunk.chunk_index <= end_chunk,
                ).order_by(
                    EcosystemDocumentChunk.chunk_index
                ).all()

                # Respect token budget
                segment_content = []
                tokens_used = 0
                for chunk in chunks:
                    chunk_tokens = chunk.tokens_used or len(chunk.content or "") // 4
                    if tokens_used + chunk_tokens > max_tokens_per_segment and segment_content:
                        break
                    segment_content.append(chunk.content or "")
                    tokens_used += chunk_tokens
                    total_chunks_read += 1

                content_text = "\n\n---\n\n".join(segment_content)

                # Generate segment summary using LLM directly (simpler than full agent call)
                from modules.providers.factory import LLMProviderFactory
                from modules.cascading_config import CascadingConfigManager

                cfg = CascadingConfigManager(db)
                # get_default_model_config (NOT get_model_config, which does not
                # exist on CascadingConfigManager) returns a normalized flat
                # {provider,model} dict, unwrapping the cascade {primary,fallbacks}
                # shape. The non-existent name AttributeError'd on every segment,
                # so each one fell through to a placeholder summary below.
                model_config = cfg.get_default_model_config(ecosystem_id, "text_generation")

                if model_config:
                    provider = LLMProviderFactory.get_provider(
                        provider_name=model_config.get("provider", "openrouter"),
                        model_name=model_config.get("model"),
                        db=db,
                        ecosystem_id=ecosystem_id,
                    )

                    prompt = f"""Summarize this segment of a document in 2-4 sentences.
Focus on the key information and main points.

DOCUMENT SEGMENT (chunks {start_chunk}-{end_chunk}):
{content_text[:max_tokens_per_segment * 4]}

SUMMARY:"""

                    response = await provider.generate(
                        messages=[{"role": "user", "content": prompt}],
                        # Raised 500 → 2048 (2026-06-04, LEGACY_LIMITS_AUDIT.md §3.3).
                        # The 500 cap silently truncated mid-sentence on
                        # substantive sources; modern models generate exactly
                        # what the prompt asks for, so the higher cap just
                        # prevents truncation without bloating typical
                        # summaries.
                        max_tokens=2048,
                    )

                    segment_summary = response.get("content", "").strip()
                else:
                    segment_summary = f"[Segment {segment_idx}: chunks {start_chunk}-{end_chunk}]"

                segment_summaries.append({
                    "segment_index": segment_idx,
                    "start_chunk": start_chunk,
                    "end_chunk": end_chunk,
                    "chunks_read": len(segment_content),
                    "tokens_used": tokens_used,
                    "summary": segment_summary,
                })

                logger.info(
                    f"Mapped segment {segment_idx}/{len(segment_plan)} "
                    f"(chunks {start_chunk}-{end_chunk})"
                )

            except Exception as e:
                logger.warning(f"Failed to summarize segment {segment_idx}: {e}")
                segment_summaries.append({
                    "segment_index": segment_idx,
                    "start_chunk": start_chunk,
                    "end_chunk": end_chunk,
                    "chunks_read": 0,
                    "tokens_used": 0,
                    "summary": f"[Segment {segment_idx} failed: {str(e)[:100]}]",
                    "error": str(e),
                })

        # Format summaries for reduce phase
        formatted_parts = []
        for seg in segment_summaries:
            formatted_parts.append(
                f"### Segment {seg['segment_index'] + 1} (chunks {seg['start_chunk']}-{seg['end_chunk']})\n"
                f"{seg['summary']}"
            )

        summaries_formatted = "\n\n".join(formatted_parts)

        coverage_percent = (total_chunks_read / total_chunks * 100) if total_chunks > 0 else 0

        return {
            "success": True,
            "segment_summaries": segment_summaries,
            "segment_count": len(segment_summaries),
            "summaries_formatted": summaries_formatted,
            "total_chunks_read": total_chunks_read,
            "total_chunks": total_chunks,
            "coverage_percent": round(coverage_percent, 1),
        }

    except Exception as e:
        logger.error(f"Failed to map segment summaries: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "segment_summaries": segment_summaries,
            "summaries_formatted": "",
            "coverage_percent": 0,
        }
    finally:
        db.close()


async def merge_summarization_results(
    direct_result: Dict[str, Any],
    reduced_result: Dict[str, Any],
    document_analysis: Dict[str, Any],
    segment_summaries: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Merge results from either direct or hierarchical summarization path.

    Returns unified result structure regardless of which path was taken.
    """
    from modules.database import SessionLocal
    from modules.models import Summary

    db = SessionLocal()
    try:
        content_id = document_analysis.get("content_id")

        # Find the summary that was created
        summary = db.query(Summary).filter(
            Summary.subject_type == "document",
            Summary.subject_id == content_id,
        ).order_by(Summary.updated_at.desc()).first()

        approach_used = document_analysis.get("approach", "unknown")
        segments_processed = segment_summaries.get("segment_count", 0) if segment_summaries else 0
        coverage_percent = segment_summaries.get("coverage_percent", 100) if segment_summaries else 100

        return {
            "success": summary is not None,
            "summary_id": summary.id if summary else None,
            "content_id": content_id,
            "approach_used": approach_used,
            "segments_processed": segments_processed,
            "total_chunks": document_analysis.get("total_chunks", 0),
            "coverage_percent": coverage_percent,
            "title": document_analysis.get("title"),
        }

    except Exception as e:
        logger.error(f"Failed to merge summarization results: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "summary_id": None,
            "content_id": document_analysis.get("content_id"),
            "approach_used": "error",
        }
    finally:
        db.close()


async def finalize_hierarchical_summary(
    content_id: int,
    merged_result: Dict[str, Any],
    document_analysis: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Finalize the hierarchical summarization process.

    Updates document status and returns final workflow output.
    """
    from modules.database import SessionLocal
    from modules.models import Content
    from datetime import datetime, timezone

    db = SessionLocal()
    try:
        content = db.query(Content).filter(Content.id == content_id).first()
        if content:
            # Mark as summarized (if field exists)
            if hasattr(content, 'summarized_at'):
                content.summarized_at = datetime.now(timezone.utc)
            db.commit()

        return {
            "success": merged_result.get("success", False),
            "summary_id": merged_result.get("summary_id"),
            "content_id": content_id,
            "approach_used": merged_result.get("approach_used", "unknown"),
            "segments_processed": merged_result.get("segments_processed", 0),
            "total_chunks": document_analysis.get("total_chunks", 0),
            "coverage_percent": merged_result.get("coverage_percent", 0),
            "title": document_analysis.get("title"),
            "processing_complete": True,
        }

    except Exception as e:
        logger.error(f"Failed to finalize hierarchical summary: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "content_id": content_id,
            "processing_complete": False,
        }
    finally:
        db.close()
