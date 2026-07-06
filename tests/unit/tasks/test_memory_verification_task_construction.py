"""Pin the regression: memory verification tasks must construct
``Task(...)`` against the actual columns on ``tasks``.

Why this exists
---------------
``modules/tasks/memory_tasks.py::create_verification_tasks`` runs every
4 hours via Celery Beat. Pre-fix, its ``Task(...)`` call used three
field names that don't exist on the model and omitted four required
ones::

    Task(
        ecosystem_id=...,
        agent_id=agent.id,       # ← no such column (target_agent_id)
        task_type=...,
        status=...,
        priority=...,
        prompt="...",            # ← no such column (description)
        context={...},           # ← no such column (input_data)
        created_at=now,
    )

Every memory needing re-verification raised
``TypeError: 'agent_id' is an invalid keyword argument for Task`` at
``self.db.add(task)`` time. Live errors confirmed on the 2026-05-23
reset, ~16:17 UTC and forward — every 4-hour cycle since.

The memory feedback loop (re-verify stale memories, escalate after
N occurrences, dedupe via supersedes) silently does NOTHING. Agents
trust old error-memories forever — the load-bearing self-healing
path the whole feature exists to provide.

What the fix has to pin
-----------------------
1. ``agent_id`` is NOT a Task column; the right one is
   ``target_agent_id``.
2. ``prompt`` is NOT a Task column; the verification text goes in
   ``description``.
3. ``context`` is NOT a Task column; the structured metadata goes in
   ``input_data``.
4. Required ``task_id``, ``created_by``, ``provider``,
   ``action_type`` are all supplied so the INSERT doesn't fail on
   NOT NULL constraints.
5. The lookup of the target Agent must filter on
   ``entity_type == 'agent'`` so a user-typed or ecosystem-typed
   AgentMemory doesn't accidentally bind to an Agent with a
   coincidentally-matching id.
"""
from __future__ import annotations

import inspect

import pytest


# ---------------------------------------------------------------------
# Source-contract checks — the failing fields must be gone
# ---------------------------------------------------------------------


def test_memory_task_construction_does_not_use_agent_id_kwarg():
    """The original bug. ``Task(agent_id=...)`` was the exact error
    string from live logs; the model column is ``target_agent_id``.

    Uses a word-boundary regex so ``target_agent_id=`` (the correct
    field) doesn't false-match the substring.
    """
    import re
    from modules.tasks import memory_tasks

    src = inspect.getsource(memory_tasks.create_verification_tasks)
    # Match ``agent_id=`` only when NOT preceded by an identifier
    # character — i.e. the bare kwarg, not the ``target_agent_id``
    # suffix.
    matches = re.findall(r"(?<![A-Za-z0-9_])agent_id\s*=", src)
    assert not matches, (
        "memory_tasks.create_verification_tasks must NOT pass the bare "
        "``agent_id=...`` kwarg to Task(...) — that field doesn't exist "
        "on the Task model and every insert raises TypeError. Use "
        "``target_agent_id=...`` instead."
    )


def test_memory_task_construction_uses_target_agent_id():
    """Positive: target_agent_id is the right FK column."""
    from modules.tasks import memory_tasks

    src = inspect.getsource(memory_tasks.create_verification_tasks)
    assert "target_agent_id=" in src, (
        "memory_tasks.create_verification_tasks must bind the agent via "
        "``target_agent_id=...`` — this is the actual FK column on "
        "tasks pointing at agents."
    )


def test_memory_task_construction_does_not_use_prompt_or_context_kwargs():
    """Both ``prompt=...`` and ``context=...`` were used pre-fix and
    don't exist on Task. ``description`` and ``input_data`` are the
    closest real columns."""
    from modules.tasks import memory_tasks

    src = inspect.getsource(memory_tasks.create_verification_tasks)
    # Be specific to avoid matching f-string literals or comments — the
    # bug was the kwarg form.
    assert "prompt=f" not in src and "\n                    prompt=" not in src, (
        "memory_tasks must NOT pass ``prompt=...`` to Task(...). "
        "There's no ``prompt`` column. Put the text in ``description``."
    )
    assert "context={" not in src and "context=dict(" not in src, (
        "memory_tasks must NOT pass ``context=...`` to Task(...). "
        "There's no ``context`` column. Put the dict in ``input_data``."
    )
    assert "description=" in src, "Should pass description= now"
    assert "input_data=" in src, "Should pass input_data= now"


def test_memory_task_construction_supplies_required_columns():
    """Task has several NOT NULL columns the pre-fix call omitted:
    ``task_id``, ``created_by``, ``provider``, ``action_type``. The
    INSERT would have failed on the second one even if the kwargs
    had been right. Pin each."""
    from modules.tasks import memory_tasks

    src = inspect.getsource(memory_tasks.create_verification_tasks)
    for required in ("task_id=", "created_by=", "provider=", "action_type="):
        assert required in src, (
            f"memory_tasks.create_verification_tasks must supply "
            f"``{required.rstrip('=')}=...`` to Task(...). The column "
            "is NOT NULL — an insert without it raises IntegrityError "
            "in production even when the kwarg names are right."
        )


def test_memory_task_uses_entity_type_filter():
    """AgentMemory.entity_type ∈ {agent, user, ecosystem}. A bare
    ``Agent.id == memory.entity_id`` lookup on a user-typed memory
    can grab an unrelated Agent with the same integer id, or silently
    miss. The fix gates the Agent lookup on ``entity_type == 'agent'``
    explicitly."""
    from modules.tasks import memory_tasks

    src = inspect.getsource(memory_tasks.create_verification_tasks)
    assert 'entity_type' in src and '"agent"' in src, (
        "create_verification_tasks must check memory.entity_type == "
        "'agent' before looking up the Agent by entity_id — otherwise "
        "a user-typed or ecosystem-typed memory binds to the wrong row."
    )


# ---------------------------------------------------------------------
# Behavioral check — the kwarg set actually instantiates a Task
# ---------------------------------------------------------------------


def test_task_model_accepts_the_kwargs_memory_tasks_passes():
    """Construct a Task with the exact kwargs the fixed
    ``create_verification_tasks`` call uses. Catches future column
    renames at the model level — if a column is renamed but the
    memory task isn't updated, this fails."""
    from datetime import datetime, timezone
    from modules.models import Task

    now = datetime.now(timezone.utc)
    task = Task(
        task_id=f"memory_verification_42_{now.strftime('%Y%m%dT%H%M%S')}",
        task_type="memory_verification",
        task_category="maintenance",
        ecosystem_id=1,
        target_agent_id=99,
        description="Verify the memory ...",
        status="scheduled",
        priority="normal",
        input_data={
            "memory_id": "abc-123",
            "category": "general",
            "occurrence_count": 2,
            "requires_escalation": False,
        },
        created_by="system_memory_verification",
        provider="system",
        action_type="agent_task",
        scheduled_for=now,
    )

    # If the model rejected any kwarg, construction would have raised.
    assert task.task_type == "memory_verification"
    assert task.target_agent_id == 99
    assert task.input_data["memory_id"] == "abc-123"
    assert task.description.startswith("Verify the memory")


def test_pre_fix_kwargs_still_raise_on_task_construction():
    """Pin the inverse: the OLD kwarg set must still fail. If a future
    refactor adds an ``agent_id`` alias on Task, this test catches
    that — at which point memory_tasks could go either way but the
    intent of THIS fix (use the canonical ``target_agent_id``) gets
    re-evaluated explicitly."""
    from modules.models import Task

    with pytest.raises(TypeError, match="agent_id"):
        Task(
            ecosystem_id=1,
            agent_id=99,  # the original bug
            task_type="memory_verification",
            status="pending",
        )
