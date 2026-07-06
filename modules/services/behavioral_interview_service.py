"""
Helpers for initial behavioral interview tasks — isolation, deferral, recovery.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

INTERVIEW_TASK_TYPE = "initial_behavioral_interview"
DEFAULT_INTERVIEW_MAX_ATTEMPTS = 3
DEFAULT_INTERVIEW_RETRY_DELAY_SECONDS = 300
NO_DURABLE_REPLY_MARKER = "created without a durable reply"


def interview_journal_type(target_agent_id: int) -> str:
    return f"interview_{int(target_agent_id)}"


def interview_subject_agent_id(
    input_data: Optional[Dict[str, Any]],
    task: Any = None,
) -> Optional[int]:
    data = input_data if isinstance(input_data, dict) else {}
    raw = data.get("target_agent_id")
    if raw is None and task is not None:
        raw = getattr(task, "target_agent_id", None)
    try:
        return int(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None


def resolve_interview_journal_type(
    task_type: Optional[str],
    input_data: Optional[Dict[str, Any]],
) -> Optional[str]:
    """Return per-subject journal type for behavioral interviews, else None."""
    if task_type != INTERVIEW_TASK_TYPE:
        return None
    subject_id = interview_subject_agent_id(input_data)
    if subject_id is None:
        return None
    return interview_journal_type(subject_id)


def get_interview_max_attempts(task: Any = None) -> int:
    if task is not None:
        try:
            seeded = int(getattr(task, "max_retries", 0) or 0)
            if seeded > 0:
                return seeded
        except (TypeError, ValueError):
            pass
    try:
        return max(1, int(os.getenv("BEHAVIORAL_INTERVIEW_MAX_ATTEMPTS", str(DEFAULT_INTERVIEW_MAX_ATTEMPTS))))
    except (TypeError, ValueError):
        return DEFAULT_INTERVIEW_MAX_ATTEMPTS


def has_completed_assessment(db: Session, target_agent_id: int) -> bool:
    from modules.models import AgentAssessmentScore

    return (
        db.query(AgentAssessmentScore.id)
        .filter(
            AgentAssessmentScore.agent_id == target_agent_id,
            AgentAssessmentScore.status == "completed",
        )
        .first()
        is not None
    )


def build_partial_tool_results(
    *,
    conversation_id: Optional[int],
    target_agent_id: Optional[int],
    failure_class: str,
    last_stream_error: Optional[str] = None,
    skip_reason_code: Optional[str] = None,
    system_message_id: Optional[int] = None,
) -> Dict[str, Any]:
    return {
        "conversation_id": conversation_id,
        "target_agent_id": target_agent_id,
        "partial": True,
        "failure_class": failure_class,
        "last_stream_error": last_stream_error,
        "skip_reason_code": skip_reason_code,
        "system_message_id": system_message_id,
    }


def record_interview_attempt_metadata(
    task: Any,
    *,
    failure_class: str,
    error_message: Optional[str] = None,
    tool_results: Optional[Dict[str, Any]] = None,
    increment_attempt: bool = True,
) -> None:
    meta = dict(getattr(task, "task_metadata", None) or {})
    if increment_attempt:
        attempts = int(meta.get("interview_attempts", 0) or 0) + 1
        meta["interview_attempts"] = attempts
    history = list(meta.get("failure_history") or [])
    history.append(
        {
            "at": datetime.now(timezone.utc).isoformat(),
            "failure_class": failure_class,
            "error": (error_message or "")[:500],
        }
    )
    meta["failure_history"] = history[-10:]
    task.task_metadata = meta
    if tool_results is not None:
        task.tool_results = tool_results


def interview_attempts_exhausted(task: Any) -> bool:
    meta = dict(getattr(task, "task_metadata", None) or {})
    attempts = int(meta.get("interview_attempts", 0) or 0)
    retry_count = int(getattr(task, "retry_count", 0) or 0)
    used = max(attempts, retry_count)
    return used >= get_interview_max_attempts(task)


def should_retry_interview(task: Any, *, circuit_opened: bool = False) -> bool:
    if circuit_opened:
        return False
    return not interview_attempts_exhausted(task)


def build_interview_deferral_result(
    *,
    conversation_id: int,
    target_agent_id: Optional[int],
    failure_class: str,
    streamed_error: Optional[str] = None,
    skip_reason_code: Optional[str] = None,
    system_message_id: Optional[int] = None,
    retry_after: int = DEFAULT_INTERVIEW_RETRY_DELAY_SECONDS,
) -> Dict[str, Any]:
    partial = build_partial_tool_results(
        conversation_id=conversation_id,
        target_agent_id=target_agent_id,
        failure_class=failure_class,
        last_stream_error=streamed_error,
        skip_reason_code=skip_reason_code,
        system_message_id=system_message_id,
    )
    return {
        "success": False,
        "deferred": True,
        "deferred_reason": failure_class,
        "retry_after": retry_after,
        "partial": True,
        "conversation_id": conversation_id,
        "target_agent_id": target_agent_id,
        "tool_results": partial,
    }


def is_interview_no_durable_reply_error(error_message: str) -> bool:
    return NO_DURABLE_REPLY_MARKER in (error_message or "")


def skip_failed_interview_recovery(db: Session, task: Any) -> Optional[str]:
    """Return a skip reason when a failed interview should not be requeued."""
    if getattr(task, "task_type", None) != INTERVIEW_TASK_TYPE:
        return None
    if interview_attempts_exhausted(task):
        return "interview_attempts_exhausted"
    subject_id = interview_subject_agent_id(getattr(task, "input_data", None), task)
    if subject_id is not None and has_completed_assessment(db, subject_id):
        return "assessment_already_recorded"
    return None


def prepare_failed_interview_recovery_retry(task: Any) -> None:
    """Record recovery metadata for a failed interview before requeue."""
    if getattr(task, "task_type", None) != INTERVIEW_TASK_TYPE:
        return
    record_interview_attempt_metadata(
        task,
        failure_class="recovery_requeue",
        error_message=getattr(task, "last_error", None),
        tool_results=dict(getattr(task, "tool_results", None) or {}) or None,
        increment_attempt=False,
    )


def apply_interview_retry_schedule(
    task: Any,
    *,
    error_message: str,
    circuit_opened: bool,
    backoff_delay: int,
) -> Optional[int]:
    """Schedule a failed interview for retry when attempts remain; return delay seconds."""
    if getattr(task, "task_type", None) != INTERVIEW_TASK_TYPE:
        return None
    if not should_retry_interview(task, circuit_opened=circuit_opened):
        return None
    existing = dict(getattr(task, "tool_results", None) or {})
    record_interview_attempt_metadata(
        task,
        failure_class="execution_error",
        error_message=error_message,
        tool_results=existing or None,
    )
    try:
        base_delay = int(backoff_delay or 0)
    except (TypeError, ValueError):
        base_delay = 0
    try:
        task_delay = int(getattr(task, "retry_delay", 0) or 0)
    except (TypeError, ValueError):
        task_delay = 0
    return max(30, base_delay or task_delay or DEFAULT_INTERVIEW_RETRY_DELAY_SECONDS)
