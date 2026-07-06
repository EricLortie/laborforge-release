"""
Summary Trigger Service

Centralized service for triggering entity summarization from anywhere in the codebase.
Provides a simple API for auto-triggering summaries on entity create/update.

MCP Integration:
- Creates MCPTask records for frontend progress visibility
- Summarizer is an ecosystem role agent (like Curator)
- Frontend can poll /conversations/{id}/mcp-tasks for progress
"""

import asyncio
import logging
from typing import Optional
from datetime import datetime, timezone
import uuid

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


def _create_mcp_task_for_summarizer(
    subject_type: str,
    subject_id: int,
    task_id: str,
    conversation_id: Optional[int] = None,
) -> Optional[str]:
    """
    Create an MCPTask to track Summarizer execution for the frontend.

    Uses the ecosystem_roles module for consistent MCPTask bridge logic.

    Returns:
        MCP task ID if created, None otherwise
    """
    try:
        from modules.mcp.ecosystem_roles import create_role_agent_task

        mcp_task_id = create_role_agent_task(
            role="summarizer",
            arguments={
                "subject_type": subject_type,
                "subject_id": subject_id,
                "conversation_id": conversation_id,
            },
        )

        if mcp_task_id:
            logger.debug(
                f"Created MCPTask {mcp_task_id[:12]}... for Summarizer task {task_id[:12]}..."
            )

        return mcp_task_id

    except Exception as e:
        logger.warning(f"Failed to create MCPTask for Summarizer: {e}")
        return None


class SummaryTriggerService:
    """
    Centralized service for triggering entity summarization.

    Usage:
        # In an API endpoint or background task:
        service = SummaryTriggerService(db)
        service.trigger_summarization(
            subject_type="job_template",
            subject_id=123,
            ecosystem_id=1,
            user_id=1  # Optional: who triggered it
        )

        # Async version for background tasks:
        SummaryTriggerService.trigger_async(
            subject_type="job_template",
            subject_id=123,
            ecosystem_id=1
        )
    """

    # Subject types that should auto-summarize on create
    AUTO_SUMMARIZE_ON_CREATE = {
        "job_template",
        "mcp_server_definition",
        "workflow",
        "social_room",
        "test_suite",
        "ecosystem",
    }

    # Subject types that should auto-summarize on significant update
    AUTO_SUMMARIZE_ON_UPDATE = {
        "job_template",
        "workflow",
        "social_room",
        "ecosystem",
    }

    def __init__(self, db: Session):
        self.db = db

    def trigger_summarization(
        self,
        subject_type: str,
        subject_id: int,
        ecosystem_id: int,
        user_id: Optional[int] = None,
        force_refresh: bool = False,
        check_existing: bool = True,
    ) -> dict:
        """
        Trigger summarization for an entity.

        Args:
            subject_type: Type of entity (e.g., "job_template", "workflow")
            subject_id: ID of the entity
            ecosystem_id: Ecosystem context
            user_id: Optional user who triggered the summarization
            force_refresh: If True, regenerate even if summary exists
            check_existing: If True, check for existing summary first

        Returns:
            dict with status: "queued", "skipped", "error" and optional task_id/message
        """
        from modules.api.summaries_trigger import SUMMARIZABLE_MODELS, TYPE_SPECIFIC_PROMPTS, GENERIC_SUMMARY_PROMPT, _get_model_class
        from modules.models import Summary, Agent, Task
        from modules.tasks.scheduled_tasks import execute_scheduled_task

        try:
            # Validate subject_type
            if subject_type not in SUMMARIZABLE_MODELS:
                return {
                    "status": "error",
                    "message": f"Unknown subject type: {subject_type}"
                }

            # Check for existing summary
            # NOTE: Do NOT filter by ecosystem_id. The Summary table's unique
            # constraint is on (subject_type, subject_id) alone. Summaries may be
            # created with a different ecosystem_id than the entity being summarized.
            if check_existing and not force_refresh:
                # Align with public discovery: draft/archived rows are not "published"
                # summaries and must not block regeneration (or bootstrap backfill).
                existing = self.db.query(Summary).filter(
                    Summary.subject_type == subject_type,
                    Summary.subject_id == subject_id,
                    Summary.status.notin_(["draft", "archived"]),
                ).first()

                if existing:
                    return {
                        "status": "skipped",
                        "message": f"Summary already exists (ID: {existing.id})",
                        "summary_id": existing.id
                    }

                # Task.input_data is `Column(JSON)` (not JSONB), so the
                # `.astext` accessor is not available — using it raised
                # ``Neither 'BinaryExpression' object nor 'Comparator' object
                # has an attribute 'astext'``. The `->>` operator works on
                # both JSON and JSONB and returns text directly, so use it
                # via SQLAlchemy's generic op() to avoid coupling the query
                # to the column type.
                existing_task = self.db.query(Task).filter(
                    Task.task_type == "auto_summarization",
                    Task.function_name == "conversation_analysis",
                    Task.status.in_(["pending", "queued", "scheduled", "running", "processing"]),
                    Task.input_data.op("->>")("subject_type") == subject_type,
                    Task.input_data.op("->>")("subject_id") == str(subject_id),
                ).order_by(Task.created_at.desc()).first()
                if existing_task:
                    return {
                        "status": "queued",
                        "task_id": existing_task.task_id,
                        "message": f"Summarization already queued for {subject_type} #{subject_id}",
                    }

            # Get the entity
            model_class = _get_model_class(subject_type)
            if not model_class:
                return {
                    "status": "error",
                    "message": f"Model class not found for {subject_type}"
                }

            entity = self.db.query(model_class).filter(
                model_class.id == subject_id
            ).first()

            if not entity:
                return {
                    "status": "error",
                    "message": f"{subject_type} #{subject_id} not found"
                }

            # Check if entity supports summarization
            if not hasattr(entity, 'to_summary_text'):
                return {
                    "status": "error",
                    "message": f"{subject_type} does not support summarization"
                }

            # Get the configured summarizer role agent.
            from modules.services.system_agent_resolver import resolve_system_agent

            summarizer = resolve_system_agent(
                self.db,
                role="summarizer",
                ecosystem_id=ecosystem_id,
                prefer_local=True,
            )

            if not summarizer:
                return {
                    "status": "error",
                    "message": "Summarizer agent not available"
                }

            from modules.services.summary_dedupe_service import reserve_summarization_work

            reservation = reserve_summarization_work(
                self.db,
                subject_type=subject_type,
                subject_id=subject_id,
                ecosystem_id=ecosystem_id,
                trigger_source="summary_trigger_service",
                force_refresh=force_refresh,
                generation_method="automatic",
                extra={"user_id": user_id},
            )
            if not reservation.should_queue:
                self.db.commit()
                return {
                    "status": "queued" if reservation.status == "already_queued" else "skipped",
                    "summary_id": reservation.summary_id,
                    "message": reservation.message,
                }

            # Serialize content
            content_blob = entity.to_summary_text()

            # Build task message
            custom_prompt = TYPE_SPECIFIC_PROMPTS.get(subject_type)
            if custom_prompt:
                task_message = custom_prompt.format(
                    subject_id=subject_id,
                    content=content_blob
                )
            else:
                task_message = GENERIC_SUMMARY_PROMPT.format(
                    subject_type=subject_type,
                    subject_id=subject_id,
                    content=content_blob
                )

            # Create task
            task_id = f"auto_summarize_{subject_type}_{subject_id}_{uuid.uuid4().hex[:8]}"

            # Create MCPTask for frontend tracking (MCP-first protocol layer)
            mcp_task_id = _create_mcp_task_for_summarizer(
                subject_type=subject_type,
                subject_id=subject_id,
                task_id=task_id,
                conversation_id=subject_id if subject_type == "conversation" else None,
            )

            task = Task(
                task_id=task_id,
                description=f"Auto-summarize {subject_type} #{subject_id}",
                ecosystem_id=ecosystem_id,
                created_by=f"user:{user_id}" if user_id else "system:auto_summarize",
                created_by_user_id=user_id,
                provider="internal",
                action_type="content_summarization",
                task_type="auto_summarization",
                task_category="workflow",
                function_name="conversation_analysis",
                target_agent_id=summarizer.id,
                status="pending",
                scheduled_for=datetime.now(timezone.utc),
                next_run=datetime.now(timezone.utc),
                input_data={
                    "agent_id": summarizer.id,
                    "message": task_message,
                    "subject_type": subject_type,
                    "subject_id": subject_id,
                    "force_refresh": force_refresh,
                    "auto_triggered": True,
                },
                # Link to MCPTask for frontend progress tracking
                task_metadata={
                    "mcp_task_id": mcp_task_id,
                } if mcp_task_id else {},
            )
            self.db.add(task)
            self.db.commit()

            # Queue the task
            execute_scheduled_task.apply_async(
                args=[task_id, ecosystem_id],
                queue='default'
            )

            logger.info(f"Auto-triggered summarization {task_id} for {subject_type} #{subject_id}")

            return {
                "status": "queued",
                "task_id": task_id,
                "mcp_task_id": mcp_task_id,
                "message": f"Summarization queued for {subject_type} #{subject_id}"
            }

        except Exception as e:
            logger.error(f"Failed to trigger summarization for {subject_type} #{subject_id}: {e}", exc_info=True)
            return {
                "status": "error",
                "message": str(e)
            }

    def should_auto_summarize_on_create(self, subject_type: str) -> bool:
        """Check if this subject type should auto-summarize on create."""
        return subject_type in self.AUTO_SUMMARIZE_ON_CREATE

    def should_auto_summarize_on_update(self, subject_type: str) -> bool:
        """Check if this subject type should auto-summarize on update."""
        return subject_type in self.AUTO_SUMMARIZE_ON_UPDATE

    @staticmethod
    def trigger_async(
        subject_type: str,
        subject_id: int,
        ecosystem_id: int,
        user_id: Optional[int] = None,
        force_refresh: bool = False,
    ):
        """
        Trigger summarization asynchronously via Celery task.

        Use this when you don't have a DB session or want fire-and-forget behavior.
        """
        from modules.tasks.summary_tasks import trigger_entity_summarization

        trigger_entity_summarization.apply_async(
            kwargs={
                "subject_type": subject_type,
                "subject_id": subject_id,
                "ecosystem_id": ecosystem_id,
                "user_id": user_id,
                "force_refresh": force_refresh,
            },
            queue='default'
        )

        logger.info(f"Async summarization trigger queued for {subject_type} #{subject_id}")


def trigger_summary_if_needed(
    db: Session,
    subject_type: str,
    subject_id: int,
    ecosystem_id: int,
    user_id: Optional[int] = None,
    event: str = "create",  # "create" or "update"
) -> Optional[dict]:
    """
    Convenience function to trigger summarization if appropriate.

    Checks if the subject type should auto-summarize for the given event
    and triggers it if so.

    Args:
        db: Database session
        subject_type: Entity type
        subject_id: Entity ID
        ecosystem_id: Ecosystem context
        user_id: Optional triggering user
        event: "create" or "update"

    Returns:
        Result dict if summarization was triggered, None otherwise
    """
    service = SummaryTriggerService(db)

    should_trigger = False
    if event == "create":
        should_trigger = service.should_auto_summarize_on_create(subject_type)
    elif event == "update":
        should_trigger = service.should_auto_summarize_on_update(subject_type)

    if should_trigger:
        return service.trigger_summarization(
            subject_type=subject_type,
            subject_id=subject_id,
            ecosystem_id=ecosystem_id,
            user_id=user_id,
            force_refresh=(event == "update"),  # Force refresh on update
        )

    return None
