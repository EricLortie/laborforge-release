"""Unit tests for the assistant-orientation bootstrap seeder.

Pins the gates and the Task hand-off: orientation is opt-in
(`settings.assistant_orientation`), requires the public assistant to be able
to read content AND write memory, and — when both hold — creates a one-shot
`execute_agent_task` Task for that assistant (deterministic task_id, idempotent
via dedupe).
"""

from unittest.mock import MagicMock, patch

from modules.models import Agent, Ecosystem
from modules.conversations import ecosystem_assistant_orientation_task_seeder as seeder


def _make_db(ecosystems, admin_agent):
    db = MagicMock()
    eco_q = MagicMock()
    eco_q.filter.return_value.order_by.return_value.all.return_value = ecosystems
    agent_q = MagicMock()
    agent_q.filter.return_value.first.return_value = admin_agent
    db.query.side_effect = lambda model: eco_q if model is Ecosystem else agent_q
    return db


def _eco(eco_id, slug, opted_in):
    settings = {"assistant_orientation": True} if opted_in else {}
    return MagicMock(id=eco_id, slug=slug, name=slug.title(), settings=settings)


def _agent(agent_id, slug, caps):
    return MagicMock(id=agent_id, slug=slug, name=slug.title(), capabilities=list(caps))


def _create_ok(task_id):
    res = MagicMock(skipped=False, created=True)
    res.task = MagicMock(task_id=task_id)
    return res


def test_skips_ecosystem_not_opted_in():
    db = _make_db([_eco(2, "tenant", opted_in=False)], admin_agent=_agent(1, "admin", ["*"]))
    with patch.object(seeder, "_pick_primary_agent") as pick, patch.object(seeder, "TaskService") as svc_cls:
        result = seeder.seed_ecosystem_assistant_orientation_tasks(db)
    assert result["skipped_not_opted_in"] == 1
    assert result["created"] == 0
    pick.assert_not_called()                      # bails before picking an agent
    svc_cls.return_value.create_task.assert_not_called()


def test_skips_when_assistant_cannot_orient():
    db = _make_db([_eco(5, "eric", opted_in=True)], admin_agent=_agent(1, "admin", ["*"]))
    with patch.object(seeder, "_pick_primary_agent", return_value=_agent(42, "buddy", ["social.post"])), \
         patch.object(seeder, "TaskService") as svc_cls:
        result = seeder.seed_ecosystem_assistant_orientation_tasks(db)
    assert result["skipped_no_capability"] == 1
    assert result["created"] == 0
    svc_cls.return_value.create_task.assert_not_called()


def test_creates_one_shot_task_for_opted_in_capable_assistant():
    db = _make_db([_eco(5, "eric", opted_in=True)], admin_agent=_agent(1, "admin", ["*"]))
    buddy = _agent(42, "buddy", ["content.*", "memory.*"])
    with patch.object(seeder, "_pick_primary_agent", return_value=buddy), \
         patch.object(seeder, "TaskService") as svc_cls:
        svc_cls.return_value.create_task.return_value = _create_ok("assistant_orientation_42")
        result = seeder.seed_ecosystem_assistant_orientation_tasks(db)

    assert result["created"] == 1
    kwargs = svc_cls.return_value.create_task.call_args.kwargs
    assert kwargs["task_id"] == "assistant_orientation_42"
    assert kwargs["function_name"] == "execute_agent_task"
    assert kwargs["action_type"] == "agent_conversation"
    assert kwargs["target_agent_id"] == 42
    assert kwargs["dedupe_strategy"] == seeder.DedupeStrategy.TASK_ID
    assert kwargs["input_data"]["bootstrap_kind"] == "assistant_orientation"
    # The prompt (description) is the orientation ritual fed to the agent.
    assert "orientation_complete" in kwargs["description"]
    assert "principal_dossier" in kwargs["description"]


def test_idempotent_when_task_already_exists():
    db = _make_db([_eco(5, "eric", opted_in=True)], admin_agent=_agent(1, "admin", ["*"]))
    buddy = _agent(42, "buddy", ["content.search", "memory.persist"])
    skipped = MagicMock(skipped=True)
    skipped.task = MagicMock(task_id="assistant_orientation_42")
    with patch.object(seeder, "_pick_primary_agent", return_value=buddy), \
         patch.object(seeder, "TaskService") as svc_cls:
        svc_cls.return_value.create_task.return_value = skipped
        result = seeder.seed_ecosystem_assistant_orientation_tasks(db)
    assert result["created"] == 0
    assert result["skipped_already_exists"] == 1
