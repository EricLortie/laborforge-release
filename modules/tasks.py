# modules/tasks.py

from datetime import datetime, timezone
from modules.database import SessionLocal
from modules.models import Task as TaskModel


def get_scheduled_tasks():
    db = SessionLocal()
    try:
        return (
            db.query(TaskModel)
            .filter(
                TaskModel.status == "scheduled",
                TaskModel.scheduled_for <= datetime.now(timezone.utc),
            )
            .order_by(TaskModel.id)
            .all()
        )
    finally:
        db.close()


def get_pending_approval_tasks():
    db = SessionLocal()
    try:
        return (
            db.query(TaskModel)
            .filter(
                TaskModel.requires_approval == True,
                TaskModel.status == "scheduled",
            )
            .order_by(TaskModel.id)
            .all()
        )
    finally:
        db.close()


def mark_in_progress(task_id: str):
    db = SessionLocal()
    try:
        task = (
            db.query(TaskModel)
            .filter(TaskModel.task_id == task_id)
            .one_or_none()
        )
        if task:
            task.status = "in_progress"
            db.commit()
        return task
    finally:
        db.close()


def mark_completed(task_id: str, result: str | None = None):
    """
    Mark a task as completed. Optionally record its result/output.
    """
    db = SessionLocal()
    try:
        task = (
            db.query(TaskModel)
            .filter(TaskModel.task_id == task_id)
            .one_or_none()
        )
        if task:
            task.status = "completed"
            if result is not None:
                task.result = result
            db.commit()
        return task
    finally:
        db.close()
