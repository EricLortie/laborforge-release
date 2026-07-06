"""The engagement branch of ConversationApprovalDecisionService.

When an approval-pill decision carries an `engagement_id`, the decision must NOT
try to resume a paused graph — a fire-and-forget engagement has none. It resolves
the engagement (stopping the nudge sweep) and enqueues a fresh agent turn so the
agent acts on the human's answer. Mocked DB + EngagementService.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from modules.services.runtime_approval_service import ConversationApprovalDecisionService


def _service():
    return ConversationApprovalDecisionService(db=MagicMock())


def _notification():
    return SimpleNamespace(
        id=99, user_id=1, agent_id=None, data={"engagement_id": 5, "conversation_id": 10}
    )


def _campaign(owner=7):
    engagement = {"ask": {"title": "Approve the About-Eric piece"}}
    if owner is not None:
        engagement["opened_by_agent_id"] = owner
    return SimpleNamespace(id=5, ecosystem_id=1, settings={"engagement": engagement})


@pytest.mark.asyncio
async def test_decide_engagement_approve_resolves_and_enqueues():
    from modules.models import Task

    service = _service()
    service.db.query.return_value.filter.return_value.first.return_value = _campaign()
    service._mark_notification_review = MagicMock()
    service._finalize_group_status = MagicMock()

    with patch("modules.services.engagement_service.EngagementService") as ES:
        ES.return_value.resolve = AsyncMock(return_value={"status": "success"})
        result = await service._decide_engagement(
            notification=_notification(),
            group_notifications=[_notification()],
            conversation=SimpleNamespace(id=10),
            ecosystem_id=1,
            action="approve",
            reason="looks great",
            reviewer_user_id=1,
            reviewer_agent_id=None,
            engagement_id=5,
        )

    assert result["status"] == "resolved"
    assert result["decision"] == "approved"
    assert result["followup_enqueued"] is True
    assert result["resumed_via"] == "fresh_turn"

    # engagement resolved (nudging stops)
    ES.return_value.resolve.assert_awaited_once()
    assert ES.return_value.resolve.await_args.kwargs["decision"] == "approved"

    # a fresh agent turn enqueued, bound to the conversation, carrying the decision
    service.db.add.assert_called_once()
    task = service.db.add.call_args.args[0]
    assert isinstance(task, Task)
    assert task.function_name == "execute_agent_task"
    assert task.target_agent_id == 7
    assert task.input_data["target_conversation_id"] == 10
    assert task.input_data["engagement_decision"] == "approved"

    # the pill is closed
    service._mark_notification_review.assert_called_once()
    service._finalize_group_status.assert_called_once()


@pytest.mark.asyncio
async def test_decide_engagement_deny_marks_declined():
    service = _service()
    service.db.query.return_value.filter.return_value.first.return_value = _campaign()
    service._mark_notification_review = MagicMock()
    service._finalize_group_status = MagicMock()

    with patch("modules.services.engagement_service.EngagementService") as ES:
        ES.return_value.resolve = AsyncMock(return_value={"status": "success"})
        result = await service._decide_engagement(
            notification=_notification(),
            group_notifications=[_notification()],
            conversation=SimpleNamespace(id=10),
            ecosystem_id=1,
            action="deny",
            reason=None,
            reviewer_user_id=1,
            reviewer_agent_id=None,
            engagement_id=5,
        )

    assert result["decision"] == "declined"
    assert ES.return_value.resolve.await_args.kwargs["decision"] == "declined"


@pytest.mark.asyncio
async def test_decide_engagement_without_owner_skips_followup():
    service = _service()
    service.db.query.return_value.filter.return_value.first.return_value = _campaign(owner=None)
    service._mark_notification_review = MagicMock()
    service._finalize_group_status = MagicMock()

    with patch("modules.services.engagement_service.EngagementService") as ES:
        ES.return_value.resolve = AsyncMock(return_value={"status": "success"})
        result = await service._decide_engagement(
            notification=_notification(),
            group_notifications=[_notification()],
            conversation=SimpleNamespace(id=10),
            ecosystem_id=1,
            action="approve",
            reason=None,
            reviewer_user_id=1,
            reviewer_agent_id=None,
            engagement_id=5,
        )

    assert result["followup_enqueued"] is False
    service.db.add.assert_not_called()
    # still resolved + pill closed even with no agent to resume
    service._finalize_group_status.assert_called_once()


@pytest.mark.asyncio
async def test_decide_routes_engagement_and_skips_graph_resume():
    """decide() with an engagement_id in the notification payload delegates to the
    engagement path and never reaches the Command(resume) graph code."""
    service = _service()
    notif = _notification()
    service._resolve_notification = MagicMock(return_value=notif)
    service.db.query.return_value.filter.return_value.first.return_value = SimpleNamespace(id=10)
    service._load_group_notifications = MagicMock(return_value=[notif])
    service._current_group_status = MagicMock(return_value="pending")
    service._decide_engagement = AsyncMock(return_value={"status": "resolved", "engagement_id": 5})

    result = await service.decide(
        action="approve", ecosystem_id=1, notification_id=1, reviewer_user_id=1,
    )

    assert result == {"status": "resolved", "engagement_id": 5}
    service._decide_engagement.assert_awaited_once()
    # the engagement branch returns before the thread_id requirement / graph resume
    assert service._decide_engagement.await_args.kwargs["engagement_id"] == 5
