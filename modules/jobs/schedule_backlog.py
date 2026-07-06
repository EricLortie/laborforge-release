from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, Iterable, List, Literal, Optional, Sequence, Tuple

from sqlalchemy.orm import Session

from modules.models import Task

BACKLOG_ACTIVE_STATUSES: Tuple[str, ...] = (
    "scheduled",
    "pending",
    "queued",
    "running",
)

SUPERSEDE_ERROR = "Superseded by backlog dedupe: duplicate pending window"

KeepPolicy = Literal["newest", "oldest"]


def backlog_group_key(
    *,
    ecosystem_id: int,
    job_install_id: int,
    schedule_key: str,
    agent_id: int,
) -> Tuple[int, int, str, int]:
    return (
        int(ecosystem_id),
        int(job_install_id),
        str(schedule_key or "").strip(),
        int(agent_id),
    )


def backlog_group_key_from_task(task: Task) -> Optional[Tuple[int, int, str, int]]:
    payload = task.input_data if isinstance(task.input_data, dict) else {}
    install_raw = payload.get("job_install_id")
    schedule_key = str(payload.get("schedule_key") or "").strip()
    agent_id = task.target_agent_id
    ecosystem_id = task.ecosystem_id
    if install_raw is None or not schedule_key or agent_id is None or ecosystem_id is None:
        return None
    try:
        job_install_id = int(install_raw)
    except (TypeError, ValueError):
        return None
    return backlog_group_key(
        ecosystem_id=int(ecosystem_id),
        job_install_id=job_install_id,
        schedule_key=schedule_key,
        agent_id=int(agent_id),
    )


def find_active_backlog_task(
    db: Session,
    *,
    ecosystem_id: int,
    job_install_id: int,
    schedule_key: str,
    agent_id: int,
) -> Optional[Task]:
    """Return a backlog-active job_scheduled_work task for the same slot, if any."""
    install_text = str(int(job_install_id))
    schedule_text = str(schedule_key or "").strip()
    if not schedule_text:
        return None

    return (
        db.query(Task)
        .filter(
            Task.ecosystem_id == int(ecosystem_id),
            Task.task_type == "job_scheduled_work",
            Task.target_agent_id == int(agent_id),
            Task.status.in_(BACKLOG_ACTIVE_STATUSES),
            Task.input_data.op("->>")("job_install_id") == install_text,
            Task.input_data.op("->>")("schedule_key") == schedule_text,
        )
        .order_by(Task.id.asc())
        .first()
    )


def _task_window_sort_value(task: Task) -> str:
    payload = task.input_data if isinstance(task.input_data, dict) else {}
    window = str(payload.get("schedule_window_id") or "").strip()
    if window:
        return window
    created = task.created_at
    if isinstance(created, datetime):
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        return created.isoformat()
    return ""


def partition_scheduled_job_backlog(
    tasks: Sequence[Task],
) -> Dict[Tuple[int, int, str, int], List[Task]]:
    groups: Dict[Tuple[int, int, str, int], List[Task]] = {}
    for task in tasks:
        key = backlog_group_key_from_task(task)
        if key is None:
            continue
        groups.setdefault(key, []).append(task)
    return groups


def select_tasks_to_supersede(
    groups: Dict[Tuple[int, int, str, int], List[Task]],
    *,
    keep: KeepPolicy = "newest",
) -> Tuple[List[Task], List[Task]]:
    """Return (tasks_to_keep, tasks_to_supersede) for duplicate backlog groups."""
    reverse = keep == "newest"
    to_keep: List[Task] = []
    to_supersede: List[Task] = []

    for group_tasks in groups.values():
        if len(group_tasks) <= 1:
            if group_tasks:
                to_keep.append(group_tasks[0])
            continue
        ordered = sorted(group_tasks, key=_task_window_sort_value, reverse=reverse)
        to_keep.append(ordered[0])
        to_supersede.extend(ordered[1:])

    return to_keep, to_supersede


def fetch_scheduled_job_backlog_tasks(
    db: Session,
    *,
    ecosystem_id: Optional[int] = None,
) -> List[Task]:
    query = (
        db.query(Task)
        .filter(
            Task.task_type == "job_scheduled_work",
            Task.status == "scheduled",
        )
        .order_by(Task.id.asc())
    )
    if ecosystem_id is not None:
        query = query.filter(Task.ecosystem_id == int(ecosystem_id))
    return query.all()


def supersede_tasks(
    db: Session,
    tasks: Iterable[Task],
    *,
    now: Optional[datetime] = None,
) -> int:
    if now is None:
        now = datetime.now(timezone.utc)
    count = 0
    for task in tasks:
        task.status = "skipped"
        task.error = SUPERSEDE_ERROR
        task.last_error = None
        task.updated_at = now
        db.add(task)
        count += 1
    return count
