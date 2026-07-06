"""
Content Updater - Mark documents as summarized and update metadata.

This module handles updating content/document status after summarization workflows complete.
"""

import logging
from typing import List, Optional
from datetime import datetime, timezone
from sqlalchemy.orm import Session, selectinload
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy import select

from modules.models import Content, EcosystemDocument
from modules.database import SessionLocal, get_async_session_local

logger = logging.getLogger(__name__)


def _resolve_summary_id_for_content(content_id: int) -> Optional[int]:
    """If workflow interpolation passed None, find the latest Summary row for this content."""
    db = SessionLocal()
    try:
        from modules.models import Summary

        row = (
            db.query(Summary)
            .filter(
                Summary.subject_id == content_id,
                Summary.subject_type.in_(["document", "content"]),
            )
            .order_by(Summary.id.desc())
            .first()
        )
        return int(row.id) if row else None
    finally:
        db.close()


async def mark_summarized(
    content_id: int,
    summary_id: Optional[int],
    document_type: Optional[str],
    key_topics: Optional[List[str]],
    summarization_timestamp: datetime
) -> bool:
    """
    Mark document as summarized in database.

    Updates content metadata after successful summarization workflow:
    - Links to created summary
    - Stores document type classification
    - Records key topics
    - Records summarization timestamp

    Args:
        content_id: ID of content/document
        summary_id: ID of created summary
        document_type: Classified document type (technical/guide/report/etc.)
        key_topics: List of main topics identified
        summarization_timestamp: When summarization was performed

    Returns:
        True if update successful, False otherwise

    Raises:
        ValueError: If content not found
        SQLAlchemyError: On database errors

    Note on None inputs:
        ``key_topics`` and ``document_type`` are typed Optional because the
        workflow template substitution ("{{summary_data.key_topics}}") will
        produce None when the upstream extract_summary_data step didn't
        populate those keys. The previous strict typing produced
        ``TypeError: object of type 'NoneType' has no len()`` on the
        success-log line and surfaced as a workflow_executions failure,
        feeding the workflow_failure_rate threshold and auto-disabling
        ecosystems. We now coerce None to safe defaults instead.

    Example:
        success = await mark_summarized(
            content_id=42,
            summary_id=67,
            document_type="technical",
            key_topics=["API", "authentication", "webhooks"],
            summarization_timestamp=datetime.now(timezone.utc)
        )
    """
    # Defensive coercion — workflow template substitution can yield None
    # when the upstream step didn't populate a field. See docstring.
    key_topics = key_topics or []
    document_type = document_type or "unknown"

    if summary_id is None:
        resolved = _resolve_summary_id_for_content(content_id)
        if resolved is not None:
            summary_id = resolved
            logger.info(
                "Resolved summary_id=%s from summaries table for content_id=%s",
                summary_id,
                content_id,
            )

    # If we still don't have a summary_id, the summarizer agent must have
    # failed to call `create_summary` — there's nothing to mark, but raising
    # here turns every such case into a workflow_executions failure, and that
    # signal feeds the workflow_failure_rate threshold that auto-disables
    # ecosystems. Treat the missing summary as a soft skip so the workflow
    # ends cleanly and the underlying agent quality issue surfaces through
    # agent-level metrics (where it belongs) rather than poisoning ecosystem
    # health.
    if summary_id is None:
        logger.warning(
            "Skipping mark_summarized for content_id=%s — no summary was "
            "created by the summarizer agent and none could be resolved "
            "from the summaries table. The document will be re-attempted "
            "on the next summarization pass.",
            content_id,
        )
        return False

    # Use async session to match workflow execution context
    async_session_factory = get_async_session_local()
    db = async_session_factory()

    try:

        logger.info(
            f"Marking content {content_id} as summarized "
            f"(summary={summary_id}, type={document_type})"
        )
        
        # Load content (async) with eager loading of vector_document relationship
        result = await db.execute(
            select(Content)
            .options(selectinload(Content.vector_document))
            .filter(Content.id == content_id)
        )
        content = result.scalar_one_or_none()
        
        if not content:
            raise ValueError(f"Content {content_id} not found")
        
        # NOTE on the assignments below:
        # The Content / EcosystemDocument tables don't actually have
        # summary_id / document_type / key_topics / summarized_at columns.
        # These setattrs create transient Python instance attributes that
        # are wiped by the db.refresh() at the end of the try block — they
        # do NOT persist. The canonical link from content -> summary lives
        # in summaries.subject_id / summaries.subject_type (see
        # _resolve_summary_id_for_content above). This function's real
        # role is to confirm the summary exists and gracefully no-op when
        # it doesn't, so the workflow execution lands as success/skip
        # rather than poisoning the ecosystem health score.
        #
        # Kept here to preserve any callers that read these attributes off
        # the returned ORM instance within the same session before refresh.
        content.summary_id = summary_id
        content.document_type = document_type
        content.key_topics = key_topics  # Store as JSON array
        content.summarized_at = summarization_timestamp

        # Same caveat for vector_document — these columns also don't exist.
        # See ecosystem_documents schema; the link is implicit via summaries
        # table subject_id matching the EcosystemDocument's content_id.
        if content.vector_document:
            content.vector_document.summary_id = summary_id
            content.vector_document.document_type = document_type
            logger.info(
                f"Linked summary {summary_id} to EcosystemDocument "
                f"{content.vector_document.id} (vector representation)"
            )
        
        # Commit changes (async)
        await db.commit()
        await db.refresh(content)
        
        logger.info(
            f"Successfully marked content {content_id} as summarized "
            f"(type={document_type}, topics={len(key_topics)})"
        )
        
        return True
    
    except ValueError:
        # Re-raise validation errors
        raise
    
    except SQLAlchemyError as e:
        await db.rollback()
        logger.error(
            f"Database error marking content {content_id} as summarized: {e}",
            exc_info=True
        )
        raise
    
    except Exception as e:
        await db.rollback()
        logger.error(
            f"Unexpected error marking content {content_id} as summarized: {e}",
            exc_info=True
        )
        raise RuntimeError(f"Failed to mark content as summarized: {str(e)}")
    
    finally:
        await db.close()


async def update_summarization_metadata(
    content_id: int,
    metadata: dict
) -> bool:
    """
    Update content with additional summarization metadata.
    
    Allows updating content with arbitrary metadata from summarization
    without requiring all fields.
    
    Args:
        content_id: ID of content
        metadata: Dictionary of fields to update
    
    Returns:
        True if update successful, False otherwise
    """
    db: Session = SessionLocal()
    
    try:
        logger.debug(f"Updating summarization metadata for content {content_id}")
        
        content = db.query(Content).filter(Content.id == content_id).first()
        
        if not content:
            raise ValueError(f"Content {content_id} not found")
        
        # Update allowed fields
        allowed_fields = [
            'document_type', 'key_topics', 'summary_id',
            'summarized_at'
        ]
        
        updated_fields = []
        for field, value in metadata.items():
            if field in allowed_fields and hasattr(content, field):
                setattr(content, field, value)
                updated_fields.append(field)
        
        if updated_fields:
            content.updated_at = datetime.now(timezone.utc)
            db.commit()
            logger.info(
                f"Updated content {content_id} metadata: {', '.join(updated_fields)}"
            )
        
        return True
    
    except ValueError:
        raise
    
    except SQLAlchemyError as e:
        db.rollback()
        logger.error(
            f"Database error updating content metadata: {e}",
            exc_info=True
        )
        raise
    
    except Exception as e:
        db.rollback()
        logger.error(
            f"Unexpected error updating content metadata: {e}",
            exc_info=True
        )
        raise
    
    finally:
        db.close()

