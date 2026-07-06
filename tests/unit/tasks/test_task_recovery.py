from uuid import uuid4

import pytest

from modules.database import SessionLocal
from modules.models import Agent, Ecosystem
from modules.tasks.task_recovery import create_guard_analysis_task


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


def _ensure_admin_and_guard(db):
    """Make sure the test DB has the ``admin`` ecosystem and a Guard
    agent that ``create_guard_analysis_task`` looks up by slug.

    Tolerant of pre-existing rows so this test works against both an
    empty DB and a seeded one. ``create_guard_analysis_task`` always
    queries by slug so the IDs don't need to be fixed.
    """
    ecosystem = (
        db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
    )
    if ecosystem is None:
        suffix = uuid4().hex[:8]
        ecosystem = Ecosystem(
            name="Admin",
            slug="admin",
            description=f"Admin test ecosystem {suffix}",
            is_active=True,
            settings={},
        )
        db.add(ecosystem)
        db.commit()
        db.refresh(ecosystem)

    guard = db.query(Agent).filter(Agent.slug == "guard").first()
    if guard is None:
        guard = Agent(
            slug="guard",
            name="Guard",
            ecosystem_id=ecosystem.id,
            enabled=True,
        )
        db.add(guard)
        db.commit()
        db.refresh(guard)

    return ecosystem, guard


def test_create_guard_analysis_task_schedules_immediately(db):
    _ensure_admin_and_guard(db)

    task = create_guard_analysis_task(
        db,
        {
            "total_stuck": 2,
            "patterns": {"execute_agent_task": 2},
            "affected_agents": {},
            "affected_providers": {},
        },
    )

    assert task is not None
    assert task.status == "scheduled"
    assert task.scheduled_for is not None


def test_create_guard_analysis_task_sets_function_name(db):
    """Regression guard for the 2026-06-01 seed bug: Guard analysis
    tasks were created without ``function_name`` and the scheduler
    failed them with "Unrecognized function_name: 'None'" before any
    diagnostic LLM call. Audit observed two failures (task IDs 895,
    897) following this pattern.

    The dispatcher
    (``modules/scheduler/__init__.py::_execute_task``) requires a
    routable ``function_name``; ``execute_agent_task`` is the right
    choice because Guard's diagnostic prompt is already stored under
    ``input_data['prompt']``, which ``_execute_agent_task`` reads.

    This bug-class has hit at least three times historically
    (bootstrap task, check-in task, this analysis task). Treat any
    Task() call site with ``status='scheduled'`` as requiring an
    explicit ``function_name``.
    """
    _, guard = _ensure_admin_and_guard(db)

    task = create_guard_analysis_task(
        db,
        {
            "total_stuck": 1,
            "patterns": {"execute_agent_task": 1},
            "affected_agents": {},
            "affected_providers": {},
        },
    )

    assert task is not None, "Guard analysis task creation returned None"
    assert task.function_name == "execute_agent_task", (
        "system_diagnostic tasks must set function_name='execute_agent_task' "
        "so the scheduler can route them. Without it the task fails with "
        "'Unrecognized function_name: None' before any diagnostic runs."
    )
    assert isinstance(task.function_params, dict), (
        "function_params must be a dict so _execute_agent_task can read "
        "target_agent_id / target_agent_name."
    )
    assert task.function_params.get("target_agent_id") == guard.id, (
        "function_params.target_agent_id must point at Guard so the "
        "executor routes the LLM call to Guard's agent record."
    )
    # The prompt is the actual diagnostic payload — make sure we didn't
    # lose it while wiring function_name.
    assert "prompt" in (task.input_data or {}), (
        "input_data.prompt must remain populated; _execute_agent_task "
        "falls through to it when input_data.message is absent."
    )
