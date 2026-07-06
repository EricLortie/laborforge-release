import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient


def _make_internal_jwt(ecosystem_id: int) -> str:
    from modules.api.internal_auth import generate_internal_jwt

    return generate_internal_jwt(
        issuer="laborforge-test",
        subject="test-suite",
        ecosystem_id=ecosystem_id,
        scopes=["admin:read", "scheduler:trigger"],
        expiry_minutes=5,
    )


@pytest.mark.integration
def test_summarization_cadence_does_not_enqueue_when_up_to_date_and_no_new_messages():
    """
    Guardrail: when a conversation is up-to-date and message milestones have been recorded,
    the cadence runner should not keep enqueuing conversation_analysis tasks.
    """
    from modules.database import SessionLocal
    from modules.models import Ecosystem, Agent, Conversation, Summary, Task
    from modules.scheduler import UnifiedTaskScheduler

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)

        eco = Ecosystem(
            name="Cadence Test Eco",
            slug=f"cadence-test-{int(now.timestamp())}",
            description="test",
            is_active=True,
            settings={
                "summarization": {
                    "enabled": True,
                    "eligible_types": ["user-agent"],
                    "activity_window_days_by_type": {"user-agent": 30},
                    "activity_basis_by_type": {"user-agent": "last_user_message_at"},
                    "cadence": {
                        "mode": "hybrid",
                        "time_ramp_minutes": [15, 60],
                        "message_milestones": [2, 5, 10],
                        "min_messages_to_consider": 2,
                        "reset_on_new_user_message": True,
                    },
                    "max_conversations_per_run": 50,
                }
            },
        )
        db.add(eco)
        db.commit()
        db.refresh(eco)

        summarizer = Agent(
            slug="summarizer",
            name="Summarizer",
            ecosystem_id=eco.id,
            enabled=True,
        )
        db.add(summarizer)
        db.commit()

        conv = Conversation(
            ecosystem_id=eco.id,
            agent_id=summarizer.id,
            status="active",
            conversation_type="user-agent",
            title="Cadence conversation",
            message_count=5,
            last_activity_at=now,
            last_message_at=now,
            last_user_message_at=now,
            conversation_metadata={
                "summarization": {
                    "status": "up_to_date",
                    "message_count_at_summary": 5,
                    "ramp_index": 0,
                }
            },
        )
        db.add(conv)
        db.commit()
        db.refresh(conv)

        # Summary exists and is fresh.
        summary = Summary(
            ecosystem_id=eco.id,
            subject_type="conversation",
            subject_id=conv.id,
            title="Test summary",
            summary="This is a sufficiently long summary for integration tests. " * 5,
            key_points=["a", "b", "c"],
            tags=["test", "cadence"],
            sentiment="neutral",
            status="completed",
            category="conversation",
            generation_method="scheduled",
            confidence=0.9,
            version=1,
        )
        db.add(summary)
        db.commit()

        scheduler = UnifiedTaskScheduler()
        result = asyncio.run(scheduler._execute_conversation_summarization_cadence(task=None, db=db))
        assert result.get("success") is True
        assert int(result.get("tasks_enqueued") or 0) == 0

        enqueued = (
            db.query(Task)
            .filter(Task.action_type == "conversation_analysis", Task.source_conversation_id == conv.id)
            .all()
        )
        assert enqueued == []
    finally:
        db.close()


@pytest.mark.integration
def test_summarization_cadence_enqueues_when_due_by_messages():
    from modules.database import SessionLocal
    from modules.models import Ecosystem, Agent, Conversation, Task
    from modules.scheduler import UnifiedTaskScheduler

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        ts = int(now.timestamp())

        eco = Ecosystem(
            name="Cadence Due By Messages",
            slug=f"cadence-msg-{ts}",
            description="test",
            is_active=True,
            settings={
                "summarization": {
                    "enabled": True,
                    "eligible_types": ["user-agent"],
                    "activity_window_days_by_type": {"user-agent": 30},
                    "activity_basis_by_type": {"user-agent": "last_user_message_at"},
                    "cadence": {"mode": "message_only", "message_milestones": [2, 5, 10], "min_messages_to_consider": 2},
                    "max_conversations_per_run": 50,
                }
            },
        )
        db.add(eco)
        db.commit()
        db.refresh(eco)

        summarizer = Agent(slug=f"summarizer-{ts}", name="Summarizer", ecosystem_id=eco.id, enabled=True)
        db.add(summarizer)
        db.commit()
        db.refresh(summarizer)

        conv = Conversation(
            ecosystem_id=eco.id,
            agent_id=summarizer.id,
            status="active",
            conversation_type="user-agent",
            title="Milestone conversation",
            message_count=5,
            last_activity_at=now,
            last_message_at=now,
            last_user_message_at=now,
            conversation_metadata={"summarization": {"status": "missing", "message_count_at_summary": 0}},
        )
        db.add(conv)
        db.commit()
        db.refresh(conv)

        scheduler = UnifiedTaskScheduler()
        result = asyncio.run(scheduler._execute_conversation_summarization_cadence(task=None, db=db))
        assert result.get("success") is True
        assert int(result.get("tasks_enqueued") or 0) == 1

        enqueued = (
            db.query(Task)
            .filter(Task.action_type == "conversation_analysis", Task.source_conversation_id == conv.id)
            .order_by(Task.created_at.desc())
            .first()
        )
        assert enqueued is not None
        assert enqueued.status in ("pending", "queued")
    finally:
        db.close()


@pytest.mark.integration
def test_internal_summarization_status_sets_message_count_at_summary_when_missing():
    from modules.database import SessionLocal
    from modules.models import Ecosystem, Agent, Conversation
    from runtime.api import app as main_app

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        ts = int(now.timestamp())
        eco = Ecosystem(
            name="Cadence Status Default",
            slug=f"cadence-status-{ts}",
            description="test",
            is_active=True,
        )
        db.add(eco)
        db.commit()
        db.refresh(eco)

        a = Agent(slug=f"summarizer-status-{ts}", name="Summarizer", ecosystem_id=eco.id, enabled=True)
        db.add(a)
        db.commit()
        db.refresh(a)

        conv = Conversation(
            ecosystem_id=eco.id,
            agent_id=a.id,
            status="active",
            conversation_type="user-agent",
            title="Status default conversation",
            message_count=7,
            last_user_message_at=now,
        )
        db.add(conv)
        db.commit()
        db.refresh(conv)

        token = _make_internal_jwt(eco.id)
        client = TestClient(main_app)

        r = client.put(
            f"/api/internal/summaries/conversation-status/{conv.id}",
            headers={"Authorization": f"Bearer {token}", "X-Ecosystem-ID": str(eco.id)},
            json={"status": "up_to_date", "reason": "test"},
        )
        assert r.status_code == 200, r.text

        db.refresh(conv)
        smeta = (conv.conversation_metadata or {}).get("summarization") or {}
        assert int(smeta.get("message_count_at_summary") or -1) == 7
    finally:
        db.close()


@pytest.mark.integration
def test_summary_update_artifact_idempotent_single_hidden_message():
    from modules.database import SessionLocal
    from modules.models import Ecosystem, Agent, Conversation, Summary, Message
    from runtime.api import app as main_app

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        ts = int(now.timestamp())
        eco = Ecosystem(
            name="Cadence Artifact Idempotency",
            slug=f"cadence-artifact-{ts}",
            description="test",
            is_active=True,
        )
        db.add(eco)
        db.commit()
        db.refresh(eco)

        a = Agent(slug=f"summarizer-artifact-{ts}", name="Summarizer", ecosystem_id=eco.id, enabled=True)
        db.add(a)
        db.commit()
        db.refresh(a)

        conv = Conversation(
            ecosystem_id=eco.id,
            agent_id=a.id,
            status="active",
            conversation_type="user-agent",
            title="Artifact conversation",
            message_count=3,
            last_user_message_at=now,
        )
        db.add(conv)
        db.commit()
        db.refresh(conv)

        summary = Summary(
            ecosystem_id=eco.id,
            subject_type="conversation",
            subject_id=conv.id,
            title="Test summary",
            summary="This is a sufficiently long summary for integration tests. " * 5,
            key_points=["a", "b", "c"],
            tags=["test", "artifact"],
            sentiment="neutral",
            status="completed",
            category="conversation",
            generation_method="scheduled",
            confidence=0.9,
            version=1,
        )
        db.add(summary)
        db.commit()
        db.refresh(summary)

        token = _make_internal_jwt(eco.id)
        client = TestClient(main_app)

        r1 = client.post(
            f"/api/internal/summaries/conversation-summary-update-artifact/{conv.id}",
            headers={"Authorization": f"Bearer {token}", "X-Ecosystem-ID": str(eco.id)},
            json={"summary_id": summary.id, "revision_suggested": False},
        )
        assert r1.status_code == 200, r1.text
        assert r1.json().get("updated") is True

        r2 = client.post(
            f"/api/internal/summaries/conversation-summary-update-artifact/{conv.id}",
            headers={"Authorization": f"Bearer {token}", "X-Ecosystem-ID": str(eco.id)},
            json={"summary_id": summary.id, "revision_suggested": False},
        )
        assert r2.status_code == 200, r2.text
        assert r2.json().get("updated") is False

        msgs = (
            db.query(Message)
            .filter(Message.conversation_id == conv.id, Message.response_type == "SummaryUpdate:1.0")
            .all()
        )
        assert len(msgs) == 1
        assert (msgs[0].display_hints or {}).get("hide_in_transcript") is True
        assert isinstance(msgs[0].artifacts, list)
        assert len(msgs[0].artifacts) == 1
    finally:
        db.close()


@pytest.mark.integration
def test_internal_conversation_audit_status_get_returns_metadata():
    from modules.database import SessionLocal
    from modules.models import Ecosystem, Agent, Conversation
    from modules.security.conversation_audit import seed_public_audit_state
    from runtime.api import app as main_app

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        ts = int(now.timestamp())
        eco = Ecosystem(
            name="Audit Status Read",
            slug=f"audit-status-read-{ts}",
            description="test",
            is_active=True,
        )
        db.add(eco)
        db.commit()
        db.refresh(eco)

        a = Agent(slug=f"summarizer-audit-read-{ts}", name="Summarizer", ecosystem_id=eco.id, enabled=True)
        db.add(a)
        db.commit()
        db.refresh(a)

        conv = Conversation(
            ecosystem_id=eco.id,
            agent_id=a.id,
            status="active",
            conversation_type="user-agent",
            title="Audit status read conversation",
            message_count=2,
            last_user_message_at=now,
            conversation_metadata={"audit": seed_public_audit_state()},
        )
        db.add(conv)
        db.commit()
        db.refresh(conv)

        token = _make_internal_jwt(eco.id)
        client = TestClient(main_app)
        r = client.get(
            f"/api/internal/summaries/conversation-audit-status/{conv.id}",
            headers={"Authorization": f"Bearer {token}", "X-Ecosystem-ID": str(eco.id)},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body.get("success") is True
        audit = body.get("audit_status") or {}
        assert audit.get("enabled") is True
        assert audit.get("status") == "active"
        assert "auditor" in (audit.get("resource_refs") or {})
    finally:
        db.close()


@pytest.mark.integration
def test_internal_conversation_audit_status_upsert_merges_and_appends_escalation():
    from modules.database import SessionLocal
    from modules.models import Ecosystem, Agent, Conversation
    from runtime.api import app as main_app

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        ts = int(now.timestamp())
        eco = Ecosystem(
            name="Audit Status Upsert",
            slug=f"audit-status-upsert-{ts}",
            description="test",
            is_active=True,
        )
        db.add(eco)
        db.commit()
        db.refresh(eco)

        a = Agent(slug=f"summarizer-audit-upsert-{ts}", name="Summarizer", ecosystem_id=eco.id, enabled=True)
        db.add(a)
        db.commit()
        db.refresh(a)

        conv = Conversation(
            ecosystem_id=eco.id,
            agent_id=a.id,
            status="active",
            conversation_type="user-agent",
            title="Audit status upsert conversation",
            message_count=3,
            last_user_message_at=now,
            conversation_metadata={},
        )
        db.add(conv)
        db.commit()
        db.refresh(conv)

        token = _make_internal_jwt(eco.id)
        client = TestClient(main_app)

        r = client.put(
            f"/api/internal/summaries/conversation-audit-status/{conv.id}",
            headers={"Authorization": f"Bearer {token}", "X-Ecosystem-ID": str(eco.id)},
            json={
                "enabled": True,
                "status": "monitoring",
                "trigger_source": "summarizer",
                "flag_count_total": 2,
                "escalation": {
                    "agent_slug": "ethicist",
                    "task_id": "task_123",
                    "reason": "Potential ethical concern",
                },
            },
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body.get("success") is True
        audit = body.get("audit_status") or {}
        assert audit.get("enabled") is True
        assert audit.get("status") == "monitoring"
        assert int(audit.get("flag_count_total") or 0) == 2
        escalations = audit.get("escalations") or []
        assert len(escalations) >= 1
        assert escalations[-1].get("agent_slug") == "ethicist"
        assert escalations[-1].get("task_id") == "task_123"

        db.refresh(conv)
        persisted = (conv.conversation_metadata or {}).get("audit") or {}
        assert persisted.get("status") == "monitoring"
        assert int(persisted.get("flag_count_total") or 0) == 2
    finally:
        db.close()


