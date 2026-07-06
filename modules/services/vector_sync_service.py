"""
Vector Database Synchronization Service

Ensures PostgreSQL vector records and Chroma collections are properly aligned.
This is critical after database resets to prevent orphaned references.
"""

import logging
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session
from sqlalchemy import func

logger = logging.getLogger(__name__)


def sync_vector_databases(db: Session, ecosystem_id: Optional[int] = None, dry_run: bool = False) -> Dict[str, Any]:
    """
    Synchronize PostgreSQL vector records with Chroma collections.

    This function:
    1. Identifies PostgreSQL collection records that don't exist in Chroma
    2. Clears orphaned document references
    3. Resets content vector_document_id for documents that need re-vectorization
    4. Optionally cleans up stale Chroma collections

    Args:
        db: Database session
        ecosystem_id: Optional ecosystem to sync (None = all ecosystems)
        dry_run: If True, only report what would be done without making changes

    Returns:
        Dict with sync results and statistics
    """
    from modules.models import (
        EcosystemVectorCollection, EcosystemVectorProvider,
        EcosystemDocument, EcosystemDocumentChunk, Content,
        Ecosystem
    )

    results = {
        "success": True,
        "dry_run": dry_run,
        "collections_checked": 0,
        "collections_missing_in_chroma": 0,
        "collections_cleaned": 0,
        "documents_reset": 0,
        "chunks_deleted": 0,
        "content_reset": 0,
        "errors": [],
        "details": []
    }

    try:
        # Get Chroma provider
        try:
            from modules.providers.vector.chroma import ChromaProvider
            chroma = ChromaProvider()
            chroma_available = True
        except Exception as e:
            logger.warning(f"Chroma provider not available: {e}")
            chroma_available = False
            results["errors"].append(f"Chroma not available: {e}")

        # Get list of Chroma collections if available
        chroma_collections = set()
        if chroma_available:
            try:
                # List all collections in Chroma
                collections_list = chroma.client.list_collections()
                chroma_collections = {c.name for c in collections_list}
                logger.info(f"Found {len(chroma_collections)} collections in Chroma")
                results["details"].append(f"Chroma has {len(chroma_collections)} collections")
            except Exception as e:
                logger.error(f"Failed to list Chroma collections: {e}")
                results["errors"].append(f"Failed to list Chroma collections: {e}")

        # Query PostgreSQL for vector collections
        collection_query = db.query(EcosystemVectorCollection)
        if ecosystem_id:
            collection_query = collection_query.filter(
                EcosystemVectorCollection.ecosystem_id == ecosystem_id
            )

        pg_collections = collection_query.all()
        results["collections_checked"] = len(pg_collections)
        logger.info(f"Checking {len(pg_collections)} PostgreSQL collection records")

        # Find mismatches
        collections_to_clean = []
        for pg_col in pg_collections:
            if pg_col.collection_name not in chroma_collections:
                collections_to_clean.append(pg_col)
                results["collections_missing_in_chroma"] += 1
                logger.warning(
                    f"Collection '{pg_col.collection_name}' exists in PostgreSQL "
                    f"but not in Chroma (ecosystem_id={pg_col.ecosystem_id})"
                )

        if not collections_to_clean:
            results["details"].append("All PostgreSQL collections exist in Chroma - no cleanup needed")
            logger.info("Vector databases are in sync - no cleanup needed")
            return results

        logger.info(f"Found {len(collections_to_clean)} orphaned collection records to clean")
        results["details"].append(f"Found {len(collections_to_clean)} orphaned collections")

        if dry_run:
            results["details"].append("DRY RUN - no changes made")
            return results

        # Clean up orphaned collections
        for pg_col in collections_to_clean:
            try:
                collection_id = pg_col.id
                collection_name = pg_col.collection_name
                eco_id = pg_col.ecosystem_id

                # Find documents in this collection
                documents = db.query(EcosystemDocument).filter(
                    EcosystemDocument.collection_id == collection_id
                ).all()

                for doc in documents:
                    # Delete chunks for this document
                    chunk_count = db.query(EcosystemDocumentChunk).filter(
                        EcosystemDocumentChunk.document_id == doc.id
                    ).delete()
                    results["chunks_deleted"] += chunk_count

                    # Reset any Content records pointing to this document
                    content_updated = db.query(Content).filter(
                        Content.vector_document_id == doc.id
                    ).update({
                        "vector_document_id": None,
                        "vector_processing_status": "pending",
                        "vector_processing_error": None
                    })
                    results["content_reset"] += content_updated

                    # Delete the document record
                    db.delete(doc)
                    results["documents_reset"] += 1

                # Delete the collection record
                db.delete(pg_col)
                results["collections_cleaned"] += 1

                logger.info(
                    f"Cleaned collection '{collection_name}' (ecosystem={eco_id}): "
                    f"deleted {len(documents)} documents"
                )

            except Exception as e:
                error_msg = f"Failed to clean collection {pg_col.collection_name}: {e}"
                logger.error(error_msg)
                results["errors"].append(error_msg)

        db.commit()

        results["details"].append(
            f"Cleaned {results['collections_cleaned']} collections, "
            f"{results['documents_reset']} documents, "
            f"{results['chunks_deleted']} chunks, "
            f"reset {results['content_reset']} content records"
        )

        logger.info(f"Vector sync completed: {results}")

    except Exception as e:
        logger.error(f"Vector sync failed: {e}", exc_info=True)
        results["success"] = False
        results["errors"].append(str(e))
        db.rollback()

    return results


def verify_vector_health(db: Session, ecosystem_id: Optional[int] = None) -> Dict[str, Any]:
    """
    Verify vector database health without making changes.

    Returns diagnostic information about the vector database state.
    """
    from modules.models import (
        EcosystemVectorCollection, EcosystemVectorProvider,
        EcosystemDocument, EcosystemDocumentChunk, Content
    )

    results = {
        "healthy": True,
        "chroma_available": False,
        "chroma_collections": 0,
        "pg_collections": 0,
        "pg_documents": 0,
        "pg_chunks": 0,
        "content_with_vectors": 0,
        "content_pending_vectors": 0,
        "orphaned_collections": 0,
        "issues": []
    }

    try:
        # Check Chroma
        try:
            from modules.providers.vector.chroma import ChromaProvider
            chroma = ChromaProvider()
            collections = chroma.client.list_collections()
            results["chroma_available"] = True
            results["chroma_collections"] = len(collections)
            chroma_names = {c.name for c in collections}
        except Exception as e:
            results["chroma_available"] = False
            results["issues"].append(f"Chroma not available: {e}")
            chroma_names = set()

        # Count PostgreSQL records
        collection_query = db.query(EcosystemVectorCollection)
        if ecosystem_id:
            collection_query = collection_query.filter(
                EcosystemVectorCollection.ecosystem_id == ecosystem_id
            )

        pg_collections = collection_query.all()
        results["pg_collections"] = len(pg_collections)

        # Check for orphaned collections
        for pg_col in pg_collections:
            if results["chroma_available"] and pg_col.collection_name not in chroma_names:
                results["orphaned_collections"] += 1
                results["issues"].append(
                    f"Orphaned collection: {pg_col.collection_name} (ecosystem={pg_col.ecosystem_id})"
                )

        # Count documents and chunks
        doc_query = db.query(func.count(EcosystemDocument.id))
        chunk_query = db.query(func.count(EcosystemDocumentChunk.id))

        results["pg_documents"] = doc_query.scalar() or 0
        results["pg_chunks"] = chunk_query.scalar() or 0

        # Count content records
        content_query = db.query(Content)
        if ecosystem_id:
            content_query = content_query.filter(Content.ecosystem_id == ecosystem_id)

        results["content_with_vectors"] = content_query.filter(
            Content.vector_document_id.isnot(None)
        ).count()

        results["content_pending_vectors"] = content_query.filter(
            Content.vector_processing_status.in_(["pending", "queued", "not_started"])
        ).count()

        # Determine overall health
        if results["orphaned_collections"] > 0:
            results["healthy"] = False

        if not results["chroma_available"]:
            results["healthy"] = False

    except Exception as e:
        logger.error(f"Health check failed: {e}", exc_info=True)
        results["healthy"] = False
        results["issues"].append(f"Health check error: {e}")

    return results


def reset_all_vector_data(db: Session, ecosystem_id: Optional[int] = None) -> Dict[str, Any]:
    """
    Complete reset of all vector data for a fresh start.

    This is more aggressive than sync - it wipes all vector-related data
    so documents can be re-vectorized from scratch.

    Args:
        db: Database session
        ecosystem_id: Optional ecosystem to reset (None = all ecosystems)

    Returns:
        Dict with reset statistics
    """
    from modules.models import (
        EcosystemVectorCollection, EcosystemDocument,
        EcosystemDocumentChunk, Content
    )

    results = {
        "success": True,
        "chunks_deleted": 0,
        "documents_deleted": 0,
        "collections_deleted": 0,
        "content_reset": 0,
        "chroma_cleared": False,
        "errors": []
    }

    try:
        # Build filters
        eco_filter = {}
        if ecosystem_id:
            eco_filter = {"ecosystem_id": ecosystem_id}

        # Delete all chunks
        chunk_query = db.query(EcosystemDocumentChunk)
        if ecosystem_id:
            # Join through document to filter by ecosystem
            chunk_query = chunk_query.join(EcosystemDocument).filter(
                EcosystemDocument.ecosystem_id == ecosystem_id
            )
        results["chunks_deleted"] = chunk_query.delete(synchronize_session='fetch')

        # Delete all documents
        doc_query = db.query(EcosystemDocument)
        if ecosystem_id:
            doc_query = doc_query.filter(EcosystemDocument.ecosystem_id == ecosystem_id)
        results["documents_deleted"] = doc_query.delete(synchronize_session='fetch')

        # Delete all collections
        col_query = db.query(EcosystemVectorCollection)
        if ecosystem_id:
            col_query = col_query.filter(EcosystemVectorCollection.ecosystem_id == ecosystem_id)
        results["collections_deleted"] = col_query.delete(synchronize_session='fetch')

        # Reset all content vector references
        content_query = db.query(Content)
        if ecosystem_id:
            content_query = content_query.filter(Content.ecosystem_id == ecosystem_id)
        results["content_reset"] = content_query.filter(
            Content.vector_document_id.isnot(None)
        ).update({
            "vector_document_id": None,
            "vector_processing_status": "pending",
            "vector_processing_error": None
        })

        db.commit()

        # Clear Chroma collections
        try:
            from modules.providers.vector.chroma import ChromaProvider
            chroma = ChromaProvider()

            collections = chroma.client.list_collections()
            for col in collections:
                # Only delete collections for this ecosystem if specified
                if ecosystem_id:
                    # Check if collection name contains ecosystem reference
                    # This is a heuristic - actual filtering depends on naming convention
                    pass  # For now, only clear all if no ecosystem specified
                else:
                    try:
                        chroma.client.delete_collection(col.name)
                        logger.info(f"Deleted Chroma collection: {col.name}")
                    except Exception as e:
                        logger.warning(f"Failed to delete Chroma collection {col.name}: {e}")

            results["chroma_cleared"] = True

        except Exception as e:
            logger.warning(f"Could not clear Chroma collections: {e}")
            results["errors"].append(f"Chroma clear failed: {e}")

        logger.info(f"Vector data reset completed: {results}")

    except Exception as e:
        logger.error(f"Vector reset failed: {e}", exc_info=True)
        results["success"] = False
        results["errors"].append(str(e))
        db.rollback()

    return results


# CLI entry point for running sync from command line
def run_vector_sync(ecosystem_id: Optional[int] = None, dry_run: bool = False, reset: bool = False):
    """
    Run vector sync from command line or script.

    Usage:
        python -c "from modules.services.vector_sync_service import run_vector_sync; run_vector_sync()"
    """
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        print("=" * 60)
        print("Vector Database Synchronization")
        print("=" * 60)

        # First, show health status
        print("\n[1/2] Checking vector database health...")
        health = verify_vector_health(db, ecosystem_id)

        print(f"  Chroma available: {health['chroma_available']}")
        print(f"  Chroma collections: {health['chroma_collections']}")
        print(f"  PostgreSQL collections: {health['pg_collections']}")
        print(f"  PostgreSQL documents: {health['pg_documents']}")
        print(f"  PostgreSQL chunks: {health['pg_chunks']}")
        print(f"  Content with vectors: {health['content_with_vectors']}")
        print(f"  Content pending vectors: {health['content_pending_vectors']}")
        print(f"  Orphaned collections: {health['orphaned_collections']}")

        if health['issues']:
            print("\n  Issues found:")
            for issue in health['issues'][:10]:  # Limit to first 10
                print(f"    - {issue}")

        # Run sync or reset
        if reset:
            print("\n[2/2] Resetting all vector data...")
            results = reset_all_vector_data(db, ecosystem_id)
        else:
            print(f"\n[2/2] {'(DRY RUN) ' if dry_run else ''}Syncing vector databases...")
            results = sync_vector_databases(db, ecosystem_id, dry_run)

        print(f"\n  Success: {results['success']}")
        if results.get('details'):
            for detail in results['details']:
                print(f"    {detail}")

        if results.get('errors'):
            print("\n  Errors:")
            for error in results['errors']:
                print(f"    - {error}")

        print("\n" + "=" * 60)

        return results

    finally:
        db.close()
