"""
Retroactively trigger summaries for all processed documents and conversations.

This script queues Celery tasks to generate summaries for all documents that
have been vectorized but don't have summaries yet.
"""

import sys
import logging
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from modules.database import SessionLocal
from modules.models import Content, EcosystemDocument, Conversation, Summary
from modules.tasks.summary_tasks import summarize_document, summarize_conversation

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def trigger_document_summaries():
    """Trigger summarization for all vectorized documents without summaries."""
    db = SessionLocal()
    try:
        # Find all documents that are vectorized
        docs = db.query(Content).filter(
            Content.vector_document_id != None
        ).all()
        
        logger.info(f"Found {len(docs)} vectorized documents")
        
        queued = 0
        skipped = 0
        
        for doc in docs:
            # Check if summary already exists
            existing_summary = db.query(Summary).filter(
                Summary.subject_type == "document",
                Summary.subject_id == doc.id
            ).first()
            
            if existing_summary:
                skipped += 1
                logger.info(f"  [{doc.id}] {doc.filename} - already has summary (ID: {existing_summary.id})")
                continue
            
            # Get vector document info
            vec_doc = db.query(EcosystemDocument).filter(
                EcosystemDocument.id == doc.vector_document_id
            ).first()
            
            if not vec_doc:
                logger.warning(f"  [{doc.id}] {doc.filename} - vector_document not found, skipping")
                continue
            
            # Queue summarization task
            logger.info(f"  [{doc.id}] {doc.filename} - queuing summary task (ecosystem {doc.ecosystem_id}, {vec_doc.chunk_count} chunks)")
            
            try:
                result = summarize_document.delay(
                    content_id=doc.id,
                    ecosystem_id=doc.ecosystem_id,
                    content_title=doc.filename,
                    content_type=getattr(doc, 'content_type', 'application/octet-stream'),
                    chunk_count=vec_doc.chunk_count,
                    collection_name=f"ecosystem_{doc.ecosystem_id}_docs"
                )
                queued += 1
                logger.info(f"      Task queued: {result.id}")
            except Exception as e:
                logger.error(f"      Failed to queue task: {e}")
        
        logger.info(f"\n=== Document Summary Queueing Complete ===")
        logger.info(f"  Queued: {queued}")
        logger.info(f"  Skipped (already have summary): {skipped}")
        logger.info(f"  Total: {len(docs)}")
        
    finally:
        db.close()


def trigger_conversation_summaries():
    """Trigger summarization for all conversations without summaries."""
    db = SessionLocal()
    try:
        # Find all conversations with at least 2 messages
        from sqlalchemy import func
        from modules.models import Message
        
        conversations = db.query(Conversation).join(Message).group_by(Conversation.id).having(
            func.count(Message.id) >= 2
        ).all()
        
        logger.info(f"\nFound {len(conversations)} conversations with 2+ messages")
        
        queued = 0
        skipped = 0
        
        for conv in conversations:
            # Check if summary already exists
            existing_summary = db.query(Summary).filter(
                Summary.subject_type == "conversation",
                Summary.subject_id == conv.id
            ).first()
            
            if existing_summary:
                skipped += 1
                logger.info(f"  [{conv.id}] Conversation {conv.id} - already has summary")
                continue
            
            # Queue summarization task
            logger.info(f"  [{conv.id}] Conversation {conv.id} - queuing summary task (ecosystem {conv.ecosystem_id})")
            
            try:
                result = summarize_conversation.delay(
                    conversation_id=conv.id,
                    ecosystem_id=conv.ecosystem_id
                )
                queued += 1
                logger.info(f"      Task queued: {result.id}")
            except Exception as e:
                logger.error(f"      Failed to queue task: {e}")
        
        logger.info(f"\n=== Conversation Summary Queueing Complete ===")
        logger.info(f"  Queued: {queued}")
        logger.info(f"  Skipped (already have summary): {skipped}")
        logger.info(f"  Total: {len(conversations)}")
        
    finally:
        db.close()


if __name__ == "__main__":
    logger.info("=== Retroactive Summary Trigger Script ===\n")
    
    logger.info("PHASE 1: Document Summaries")
    logger.info("=" * 50)
    trigger_document_summaries()
    
    logger.info("\n" * 2)
    logger.info("PHASE 2: Conversation Summaries")
    logger.info("=" * 50)
    trigger_conversation_summaries()
    
    logger.info("\n" * 2)
    logger.info("=== Script Complete ===")
    logger.info("Check Celery worker logs to see task execution")
    logger.info("Check /summaries page after tasks complete")
