"""
Vector Cleanup Tasks
Celery tasks for cleaning up orphaned vector data and managing vector collections.

Part of the 2-tier collection system refactoring - handles cleanup of documents
that belonged to deleted conversations.
"""

import logging
from datetime import datetime, timezone
from typing import List, Tuple

from modules.celery_app import celery_app
from modules.database import SessionLocal
from modules.models import (
    EcosystemDocument,
    EcosystemDocumentChunk,
    EcosystemVectorCollection,
    Conversation,
    Ecosystem
)
from modules.providers.vector_factory import VectorProviderFactory

logger = logging.getLogger(__name__)


@celery_app.task(
    name="cleanup_orphaned_vector_data",
    bind=True,
    max_retries=3,
    default_retry_delay=300,  # 5 minutes
    autoretry_for=(Exception,),
    retry_backoff=True,
    soft_time_limit=1800,  # 30 minutes
    time_limit=2100,  # 35 minutes hard limit
)
def cleanup_orphaned_vector_data(self):
    """
    Clean up vector data for deleted conversations.

    In the 2-tier collection system, chat uploads are stored in agent collections
    with conversation_id in document metadata. When a conversation is deleted,
    we need to clean up:
    1. EcosystemDocumentChunk records
    2. Vector DB entries
    3. EcosystemDocument records

    Runs daily at 3 AM (configured in celery_app.py beat_schedule).
    """
    db = SessionLocal()
    total_cleaned = 0
    errors = []

    try:
        logger.info("Starting orphaned vector data cleanup task")

        # Find all active ecosystems
        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()
        logger.info(f"Processing {len(ecosystems)} active ecosystems")

        for ecosystem in ecosystems:
            try:
                ecosystem_cleaned, ecosystem_errors = _cleanup_ecosystem_orphans(
                    db, ecosystem.id
                )
                total_cleaned += ecosystem_cleaned
                errors.extend(ecosystem_errors)
            except Exception as e:
                error_msg = f"Failed to cleanup ecosystem {ecosystem.id}: {e}"
                logger.error(error_msg, exc_info=True)
                errors.append(error_msg)

        # Commit any remaining changes
        db.commit()

        logger.info(
            "Orphaned vector data cleanup completed: cleaned=%d documents, errors=%d",
            total_cleaned,
            len(errors)
        )

        return {
            "success": True,
            "documents_cleaned": total_cleaned,
            "errors": errors[:10] if errors else [],  # Limit errors in response
            "total_errors": len(errors)
        }

    except Exception as e:
        logger.error("Orphaned vector data cleanup failed: %s", e, exc_info=True)
        db.rollback()
        raise
    finally:
        db.close()


def _cleanup_ecosystem_orphans(db, ecosystem_id: int) -> Tuple[int, List[str]]:
    """
    Clean up orphaned documents for a specific ecosystem.

    Returns tuple of (documents_cleaned, errors).
    """
    cleaned = 0
    errors = []

    try:
        # Find documents with conversation_id pointing to non-existent conversations
        # This uses a subquery to find conversations that no longer exist
        existing_conv_ids = db.query(Conversation.id).filter(
            Conversation.ecosystem_id == ecosystem_id
        ).subquery()

        orphaned_docs = db.query(EcosystemDocument).filter(
            EcosystemDocument.ecosystem_id == ecosystem_id,
            EcosystemDocument.conversation_id.isnot(None),
            ~EcosystemDocument.conversation_id.in_(existing_conv_ids)
        ).all()

        if not orphaned_docs:
            logger.debug(f"No orphaned documents in ecosystem {ecosystem_id}")
            return 0, []

        logger.info(
            f"Found {len(orphaned_docs)} orphaned documents in ecosystem {ecosystem_id}"
        )

        # Get vector provider for this ecosystem
        vector_provider = _get_vector_provider(db, ecosystem_id)

        for doc in orphaned_docs:
            try:
                _cleanup_document(db, doc, vector_provider)
                cleaned += 1
            except Exception as e:
                error_msg = f"Failed to cleanup document {doc.id}: {e}"
                logger.error(error_msg)
                errors.append(error_msg)

        # Commit after processing all documents in ecosystem
        db.commit()

    except Exception as e:
        error_msg = f"Error processing ecosystem {ecosystem_id}: {e}"
        logger.error(error_msg, exc_info=True)
        errors.append(error_msg)
        db.rollback()

    return cleaned, errors


def _cleanup_document(db, doc: EcosystemDocument, vector_provider) -> None:
    """
    Clean up a single orphaned document.

    1. Delete vectors from vector DB
    2. Delete chunk records from DB
    3. Delete document record from DB
    """
    logger.debug(f"Cleaning up document {doc.id} (conversation_id={doc.conversation_id})")

    # Get all chunks for this document
    chunks = db.query(EcosystemDocumentChunk).filter(
        EcosystemDocumentChunk.document_id == doc.id
    ).all()

    # Delete from vector DB if provider available
    if vector_provider and chunks:
        collection = doc.collection
        if collection:
            vector_ids = [c.vector_id for c in chunks if c.vector_id]
            if vector_ids:
                try:
                    vector_provider.delete_documents(
                        collection.collection_name,
                        vector_ids
                    )
                    logger.debug(
                        f"Deleted {len(vector_ids)} vectors from {collection.collection_name}"
                    )
                except Exception as e:
                    # Log but continue - vector DB cleanup is best-effort
                    logger.warning(
                        f"Failed to delete vectors from {collection.collection_name}: {e}"
                    )

    # Delete chunks from database
    db.query(EcosystemDocumentChunk).filter(
        EcosystemDocumentChunk.document_id == doc.id
    ).delete(synchronize_session='fetch')

    # Delete document record
    db.delete(doc)

    logger.info(f"Cleaned up document {doc.id} ({len(chunks)} chunks)")


def _get_vector_provider(db, ecosystem_id: int):
    """Get the vector provider instance for an ecosystem."""
    try:
        from modules.services.vector_provider_service import VectorProviderService
        service = VectorProviderService(db, ecosystem_id)
        provider_record = service.get_active_provider()

        if not provider_record:
            logger.debug(f"No active vector provider for ecosystem {ecosystem_id}")
            return None

        # Get connection config
        connection_config = provider_record.connection_config or {}
        if provider_record.connection_config_encrypted:
            # Handle encrypted config if needed
            pass

        # Create provider instance
        provider = VectorProviderFactory.create_provider(
            provider_record.provider_name,
            ecosystem_id,
            connection_config
        )
        return provider

    except Exception as e:
        logger.warning(f"Failed to get vector provider for ecosystem {ecosystem_id}: {e}")
        return None


@celery_app.task(
    name="migrate_conversation_collections",
    bind=True,
    max_retries=1,
    soft_time_limit=3600,  # 1 hour
    time_limit=4200,  # 70 minutes hard limit
)
def migrate_conversation_collections(self):
    """
    One-time migration task: Move documents from conversation-specific
    collections to agent collections.

    This task handles the data migration from the old 3-tier architecture
    (with conversation-specific collections) to the new 2-tier architecture
    (with metadata-based filtering).

    Should be run once after deploying the collection refactoring migration.
    """
    db = SessionLocal()
    total_migrated = 0
    collections_removed = 0
    errors = []

    try:
        logger.info("Starting conversation collection migration task")

        # Find all conversation-specific collections (legacy)
        # Note: After migration runs, this column won't exist
        # This task is for one-time migration only
        try:
            conv_collections = db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.is_conversation_specific == True
            ).all()
        except Exception:
            # Column doesn't exist - migration already complete
            logger.info("Migration already complete (is_conversation_specific column removed)")
            return {
                "success": True,
                "message": "Migration already complete",
                "documents_migrated": 0,
                "collections_removed": 0
            }

        logger.info(f"Found {len(conv_collections)} conversation-specific collections to migrate")

        for conv_col in conv_collections:
            try:
                docs_migrated = _migrate_collection_documents(db, conv_col)
                total_migrated += docs_migrated

                # Delete the old collection from vector DB
                vector_provider = _get_vector_provider(db, conv_col.ecosystem_id)
                if vector_provider:
                    try:
                        vector_provider.delete_collection(conv_col.collection_name)
                        logger.info(f"Deleted vector collection: {conv_col.collection_name}")
                    except Exception as e:
                        logger.warning(f"Failed to delete vector collection {conv_col.collection_name}: {e}")

                # Delete collection record
                db.delete(conv_col)
                collections_removed += 1

            except Exception as e:
                error_msg = f"Failed to migrate collection {conv_col.id}: {e}"
                logger.error(error_msg, exc_info=True)
                errors.append(error_msg)

        db.commit()

        logger.info(
            "Migration completed: documents=%d, collections_removed=%d, errors=%d",
            total_migrated,
            collections_removed,
            len(errors)
        )

        return {
            "success": True,
            "documents_migrated": total_migrated,
            "collections_removed": collections_removed,
            "errors": errors[:10] if errors else []
        }

    except Exception as e:
        logger.error("Migration failed: %s", e, exc_info=True)
        db.rollback()
        raise
    finally:
        db.close()


def _migrate_collection_documents(db, conv_col: EcosystemVectorCollection) -> int:
    """
    Migrate documents from a conversation-specific collection to its agent collection.

    Returns number of documents migrated.
    """
    from modules.services.vector_provider_service import VectorProviderService

    # Get the agent collection (or create it)
    service = VectorProviderService(db, conv_col.ecosystem_id)

    # Get embedding model from collection metadata or use default
    embedding_model = conv_col.created_for_model
    if not embedding_model:
        from modules.cascading_config import CascadingConfigManager
        config_manager = CascadingConfigManager(db)
        embedding_model = config_manager.get_vector_setting(
            conv_col.ecosystem_id, 'default_embedding_model', None
        )

    agent_col = service.get_or_create_collection(
        embedding_model=embedding_model,
        agent_id=conv_col.agent_id
    )

    if not agent_col:
        raise RuntimeError(f"Failed to get/create agent collection for agent {conv_col.agent_id}")

    # Update documents to point to agent collection and set metadata
    docs = db.query(EcosystemDocument).filter(
        EcosystemDocument.collection_id == conv_col.id
    ).all()

    for doc in docs:
        doc.collection_id = agent_col.id
        doc.conversation_id = conv_col.conversation_id
        doc.visibility = "conversation"
        doc.source_type = "chat_upload"

    logger.info(
        f"Migrated {len(docs)} documents from {conv_col.collection_name} to {agent_col.collection_name}"
    )

    return len(docs)
