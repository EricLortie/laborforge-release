"""
Ontology Extraction Tasks

Celery tasks for extracting entities and relationships from conversations
and documents into the knowledge graph.
"""

import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List

from modules.celery_app import celery_app, celery_llm_priority_context
from modules.database import SessionLocal
from modules.tasks.base import DatabaseTask

logger = logging.getLogger(__name__)


@celery_app.task(
    bind=True,
    base=DatabaseTask,
    name="modules.tasks.ontology_tasks.process_pending_ontology_extractions",
    soft_time_limit=600,  # 10 minutes
    time_limit=660,  # 11 minutes hard limit
    max_retries=2,
)
def process_pending_ontology_extractions(self, batch_size: int = 20) -> Dict[str, Any]:
    """
    Process pending ontology extractions across all ecosystems with auto_extract enabled.

    This task identifies conversations and documents that haven't had ontology
    extraction performed recently and extracts entities from them.

    Args:
        batch_size: Maximum items to process per ecosystem

    Returns:
        Statistics about the extraction run
    """
    from modules.models import (
        Ecosystem,
        Conversation,
        EcosystemDocument,
        OntologyExtractionLog,
    )
    from modules.services.ontology_extraction_service import OntologyExtractionService
    from modules.cascading_config import CascadingConfigManager
    from modules.launch.convergence_policy import evaluate_launch_convergence

    db = SessionLocal()
    conv = evaluate_launch_convergence(db, "autonomous")
    if not conv.allowed:
        db.close()
        return {
            "skipped": True,
            "deferred": True,
            "reason": conv.reason,
            "message": conv.message,
            "resume_after_seconds": conv.resume_after_seconds,
        }

    stats = {
        "ecosystems_processed": 0,
        "ecosystems_skipped_unhealthy": 0,
        "conversations_extracted": 0,
        "documents_extracted": 0,
        "entities_created": 0,
        "entities_updated": 0,
        "relationships_created": 0,
        "items_skipped_provider_unavailable": 0,
        "errors": [],
    }

    try:
        # Use background LLM priority
        with celery_llm_priority_context("background"):
            # Get active ecosystems
            ecosystems = db.query(Ecosystem).filter(
                Ecosystem.is_active == True
            ).all()

            config_manager = CascadingConfigManager(db)

            # Provider-health gate: every ecosystem shares the platform LLM
            # provider, so once it's unhealthy there is no point firing the rest
            # of the batch — it would only feed the open circuit breaker and
            # record no-op extractions. Stop the whole run on the first
            # unavailable signal and let the next hourly run retry.
            from modules.services.provider_health_service import is_provider_healthy
            from modules.providers.unified_model_resolver import get_unified_resolver
            resolver = get_unified_resolver()
            provider_down = False

            for ecosystem in ecosystems:
                if provider_down:
                    break
                try:
                    # Check if ontology is enabled and auto_extract is on
                    ontology_config = config_manager.get_setting(
                        ecosystem.id, "ontology", default={}
                    )
                    if not ontology_config.get("enabled", False):
                        continue
                    if not ontology_config.get("auto_extract", False):
                        continue

                    # Don't start a batch into an open circuit breaker.
                    provider = resolver.get_provider_for_capability(
                        ecosystem.id, capability="text_generation"
                    )
                    model = resolver.get_model_for_capability(
                        ecosystem.id, capability="text_generation"
                    )
                    if not provider or not model:
                        continue
                    if not is_provider_healthy(provider, model, ecosystem.id):
                        logger.info(
                            f"Ontology extraction: provider {provider}/{model} "
                            f"unhealthy; skipping run (retry next hour)"
                        )
                        stats["ecosystems_skipped_unhealthy"] += 1
                        provider_down = True
                        break

                    stats["ecosystems_processed"] += 1
                    service = OntologyExtractionService(db, ecosystem.id)

                    # Get conversations that haven't been extracted recently (last 24h)
                    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)

                    # Find conversations without recent extraction
                    extracted_conv_ids = db.query(OntologyExtractionLog.source_id).filter(
                        OntologyExtractionLog.ecosystem_id == ecosystem.id,
                        OntologyExtractionLog.source_type == "conversation",
                        OntologyExtractionLog.started_at > cutoff,
                        OntologyExtractionLog.status == "completed",
                    ).subquery()

                    pending_conversations = db.query(Conversation).filter(
                        Conversation.ecosystem_id == ecosystem.id,
                        ~Conversation.id.in_(
                            db.query(extracted_conv_ids.c.source_id.cast(db.bind.dialect.type_descriptor(Conversation.id.type)))
                        )
                    ).order_by(Conversation.updated_at.desc()).limit(batch_size).all()

                    for conv in pending_conversations:
                        try:
                            result = service.extract_from_conversation(
                                conversation_id=conv.id,
                                trigger_type="scheduled_job"
                            )
                            if result.get("success"):
                                stats["conversations_extracted"] += 1
                                stats["entities_created"] += result.get("entities_created", 0)
                                stats["entities_updated"] += result.get("entities_updated", 0)
                                stats["relationships_created"] += result.get("relationships_created", 0)
                            elif result.get("reason") == "provider_unavailable":
                                # Breaker tripped mid-batch — stop the run.
                                stats["items_skipped_provider_unavailable"] += 1
                                provider_down = True
                                break
                        except Exception as e:
                            logger.warning(f"Ontology extraction failed for conversation {conv.id}: {e}")
                            stats["errors"].append(f"conv:{conv.id}:{str(e)[:100]}")

                    if provider_down:
                        break

                    # Find documents without recent extraction
                    extracted_doc_ids = db.query(OntologyExtractionLog.source_id).filter(
                        OntologyExtractionLog.ecosystem_id == ecosystem.id,
                        OntologyExtractionLog.source_type == "document",
                        OntologyExtractionLog.started_at > cutoff,
                        OntologyExtractionLog.status == "completed",
                    ).subquery()

                    pending_documents = db.query(EcosystemDocument).filter(
                        EcosystemDocument.ecosystem_id == ecosystem.id,
                        ~EcosystemDocument.id.in_(
                            db.query(extracted_doc_ids.c.source_id.cast(db.bind.dialect.type_descriptor(EcosystemDocument.id.type)))
                        )
                    ).limit(batch_size).all()

                    for doc in pending_documents:
                        try:
                            result = service.extract_from_document(
                                document_id=doc.id,
                                trigger_type="scheduled_job"
                            )
                            if result.get("success"):
                                stats["documents_extracted"] += 1
                                stats["entities_created"] += result.get("entities_created", 0)
                                stats["entities_updated"] += result.get("entities_updated", 0)
                                stats["relationships_created"] += result.get("relationships_created", 0)
                            elif result.get("reason") == "provider_unavailable":
                                stats["items_skipped_provider_unavailable"] += 1
                                provider_down = True
                                break
                        except Exception as e:
                            logger.warning(f"Ontology extraction failed for document {doc.id}: {e}")
                            stats["errors"].append(f"doc:{doc.id}:{str(e)[:100]}")

                    if provider_down:
                        break

                except Exception as e:
                    logger.error(f"Ontology extraction failed for ecosystem {ecosystem.id}: {e}")
                    stats["errors"].append(f"eco:{ecosystem.id}:{str(e)[:100]}")

            skipped_note = ""
            if stats["ecosystems_skipped_unhealthy"] or stats["items_skipped_provider_unavailable"]:
                skipped_note = (
                    f" | SKIPPED (provider unhealthy): "
                    f"{stats['ecosystems_skipped_unhealthy']} ecosystems, "
                    f"{stats['items_skipped_provider_unavailable']} items — will retry next run"
                )
            logger.info(
                f"Ontology extraction run: {stats['ecosystems_processed']} ecosystems, "
                f"{stats['conversations_extracted']} conversations, "
                f"{stats['documents_extracted']} documents, "
                f"{stats['entities_created']} entities created"
                + skipped_note
            )

    except Exception as e:
        logger.error(f"Ontology extraction task failed: {e}", exc_info=True)
        stats["errors"].append(f"task:{str(e)[:100]}")
        raise
    finally:
        db.close()

    return stats
