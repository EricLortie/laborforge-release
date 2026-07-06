"""
Conversation Updater - Mark conversations as analyzed and update metadata.

This module handles updating conversation status after analysis workflows complete.
"""

import logging
from typing import Optional
from datetime import datetime, timezone
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError

from modules.models import Conversation
from modules.database import SessionLocal

logger = logging.getLogger(__name__)


async def mark_analyzed(
    conversation_id: int,
    summary_id: int,
    quality_score: int,
    sentiment: str,
    analysis_timestamp: datetime
) -> bool:
    """
    Mark conversation as analyzed in database.
    
    Updates conversation metadata after successful analysis workflow:
    - Sets analysis_status to 'analyzed'
    - Links to created summary
    - Stores quality score and sentiment
    - Records analysis timestamp
    
    Args:
        conversation_id: ID of conversation
        summary_id: ID of created summary
        quality_score: Quality score from analysis (0-100)
        sentiment: Sentiment from analysis (positive/negative/neutral/etc.)
        analysis_timestamp: When analysis was performed
    
    Returns:
        True if update successful, False otherwise
    
    Raises:
        ValueError: If conversation not found
        SQLAlchemyError: On database errors
    
    Example:
        success = await mark_analyzed(
            conversation_id=123,
            summary_id=45,
            quality_score=85,
            sentiment="positive",
            analysis_timestamp=datetime.now(timezone.utc)
        )
    """
    db: Session = SessionLocal()
    
    try:
        if summary_id is None:
            raise ValueError(f"Cannot mark conversation {conversation_id} as analyzed without a summary_id")

        logger.info(
            f"Marking conversation {conversation_id} as analyzed "
            f"(summary={summary_id}, quality={quality_score}, sentiment={sentiment})"
        )
        
        # Load conversation
        conversation = db.query(Conversation).filter(
            Conversation.id == conversation_id
        ).first()
        
        if not conversation:
            raise ValueError(f"Conversation {conversation_id} not found")
        
        # Update fields
        conversation.analysis_status = "analyzed"
        conversation.summary_id = summary_id
        conversation.quality_score = quality_score
        conversation.sentiment = sentiment
        conversation.analyzed_at = analysis_timestamp
        conversation.updated_at = datetime.now(timezone.utc)
        
        # Commit changes
        db.commit()
        db.refresh(conversation)

        logger.info(
            f"Successfully marked conversation {conversation_id} as analyzed "
            f"(quality={quality_score}, sentiment={sentiment})"
        )

        # Also populate ConversationAnalytics for trend analysis
        try:
            from modules.conversation_analytics import ConversationAnalyzer
            analyzer = ConversationAnalyzer()
            analyzer.analyze_conversation(
                conversation_id=conversation_id,
                ecosystem_id=conversation.ecosystem_id
            )
            logger.info(f"Populated conversation analytics for conversation {conversation_id}")
        except Exception as e:
            # Non-fatal: analytics population failure shouldn't break the workflow
            logger.warning(f"Failed to populate conversation analytics: {e}")

        return True
    
    except ValueError:
        # Re-raise validation errors
        raise
    
    except SQLAlchemyError as e:
        db.rollback()
        logger.error(
            f"Database error marking conversation {conversation_id} as analyzed: {e}",
            exc_info=True
        )
        raise
    
    except Exception as e:
        db.rollback()
        logger.error(
            f"Unexpected error marking conversation {conversation_id} as analyzed: {e}",
            exc_info=True
        )
        raise RuntimeError(f"Failed to mark conversation as analyzed: {str(e)}")
    
    finally:
        db.close()


async def update_analysis_metadata(
    conversation_id: int,
    metadata: dict
) -> bool:
    """
    Update conversation with additional analysis metadata.
    
    Allows updating conversation with arbitrary metadata from analysis
    without requiring all fields.
    
    Args:
        conversation_id: ID of conversation
        metadata: Dictionary of fields to update
    
    Returns:
        True if update successful, False otherwise
    """
    db: Session = SessionLocal()
    
    try:
        logger.debug(f"Updating analysis metadata for conversation {conversation_id}")
        
        conversation = db.query(Conversation).filter(
            Conversation.id == conversation_id
        ).first()
        
        if not conversation:
            raise ValueError(f"Conversation {conversation_id} not found")
        
        # Update allowed fields
        allowed_fields = [
            'quality_score', 'sentiment', 'analysis_status',
            'analyzed_at', 'summary_id'
        ]
        
        updated_fields = []
        for field, value in metadata.items():
            if field in allowed_fields and hasattr(conversation, field):
                setattr(conversation, field, value)
                updated_fields.append(field)
        
        if updated_fields:
            conversation.updated_at = datetime.now(timezone.utc)
            db.commit()
            logger.info(
                f"Updated conversation {conversation_id} metadata: {', '.join(updated_fields)}"
            )
        
        return True
    
    except ValueError:
        raise
    
    except SQLAlchemyError as e:
        db.rollback()
        logger.error(
            f"Database error updating conversation metadata: {e}",
            exc_info=True
        )
        raise
    
    except Exception as e:
        db.rollback()
        logger.error(
            f"Unexpected error updating conversation metadata: {e}",
            exc_info=True
        )
        raise
    
    finally:
        db.close()

