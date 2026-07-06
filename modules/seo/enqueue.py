from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from modules.models import Agent, Task
from modules.seo.generation import build_seo_generation_message
from modules.tasks.scheduled_tasks import execute_scheduled_task
from modules.utils import utcnow

logger = logging.getLogger(__name__)


def _find_summarizer_agent(db: Session, *, ecosystem_id: int) -> Optional[Agent]:
    # ecosystem-local -> admin system cascade -> primary-agent fallback (solo
    # installs where no summarizer is seeded run SEO generation on the one
    # agent that exists rather than skipping it).
    from modules.services.entity_management.agent_service import AgentService

    return AgentService(db, ecosystem_id=int(ecosystem_id)).resolve_role_agent(
        "summarizer", require_enabled=True
    )


def enqueue_seo_generation(
    db: Session,
    *,
    ecosystem_id: int,
    subject_type: str,
    subject_id: int,
    canonical_path: str,
    requested_by_user_id: Optional[int] = None,
    requesting_agent_id: Optional[int] = None,
) -> Optional[str]:
    """
    Enqueue a background Summarizer task to generate SEO metadata for a subject.

    This is designed to be safe to call from request handlers:
    - DB insert + Celery dispatch only
    - no LLM calls in-band
    """
    try:
        summarizer = _find_summarizer_agent(db, ecosystem_id=int(ecosystem_id))
        if not summarizer:
            logger.warning("SEO generation enqueue skipped: Summarizer not found (ecosystem_id=%s)", ecosystem_id)
            return None

        message, source_summary_id = build_seo_generation_message(
            db,
            ecosystem_id=int(ecosystem_id),
            subject_type=subject_type,
            subject_id=int(subject_id),
            canonical_path=canonical_path,
        )

        task_id = f"seo_generate_{subject_type}_{subject_id}_{uuid.uuid4().hex[:10]}"
        now = utcnow()

        task = Task(
            task_id=task_id,
            description=f"Generate SEO metadata: {subject_type}/{subject_id}",
            ecosystem_id=int(ecosystem_id),
            created_by=f"system:{requesting_agent_id}" if requesting_agent_id else "system",
            created_by_user_id=int(requested_by_user_id) if requested_by_user_id is not None else None,
            created_by_agent_id=int(requesting_agent_id) if requesting_agent_id is not None else None,
            provider="internal",
            action_type="seo_generation",
            task_type="seo_generation",
            task_category="workflow",
            function_name="execute_agent_task",
            target_agent_id=int(summarizer.id),
            status="scheduled",
            scheduled_for=now,
            next_run=now,
            input_data={
                "agent_id": int(summarizer.id),
                "target_agent_id": int(summarizer.id),
                "conversation_type": "agent-task",
                "message": message,
                "seo_subject_type": subject_type,
                "seo_subject_id": int(subject_id),
                "canonical_path": canonical_path,
                "source_summary_id": source_summary_id,
            },
        )

        db.add(task)
        db.commit()
        db.refresh(task)

        execute_scheduled_task.apply_async(args=[task.task_id, int(ecosystem_id)], queue="default")
        return task.task_id
    except Exception as e:
        logger.warning(
            "Failed to enqueue SEO generation (ecosystem_id=%s subject=%s/%s): %s",
            ecosystem_id,
            subject_type,
            subject_id,
            e,
        )
        try:
            db.rollback()
        except Exception:
            pass
        return None


