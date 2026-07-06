"""Push notification when an agent is assigned an internal issue.

Assignment was silent beyond the timeline activity + the open-work pull surface;
this notifies the assignee agent (deduped per issue+agent), best-effort so a
notify failure never fails the assignment. Hermetic: no DB, no LLM.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

import modules.services.notification_service as ns
from modules.project_providers.internal import InternalProjectProvider


def _provider():
    p = InternalProjectProvider.__new__(InternalProjectProvider)
    p.db = MagicMock()
    p.ecosystem_id = 1
    p.agent_id = 62
    p.user_id = None
    return p


def _issue():
    return SimpleNamespace(id=11, identifier="OPS-9", title="escalation policy", project_id=2)


def test_notifies_each_assigned_agent(monkeypatch):
    calls = []

    class FakeSvc:
        def __init__(self, db, eco):
            assert eco == 1

        async def create_notification(self, **kw):
            calls.append(kw)

    monkeypatch.setattr(ns, "NotificationService", FakeSvc)

    asyncio.run(_provider()._notify_assigned_agents(_issue(), [21, 15]))

    assert {c["agent_id"] for c in calls} == {21, 15}
    assert all(c["notification_type"] == "issue_assigned" for c in calls)
    assert all(c["dedupe_key"] == f"issue_assigned:11:agent:{c['agent_id']}" for c in calls)
    assert all("OPS-9" in c["title"] for c in calls)


def test_no_agents_is_noop(monkeypatch):
    calls = []

    class FakeSvc:
        def __init__(self, *a):
            pass

        async def create_notification(self, **kw):
            calls.append(kw)

    monkeypatch.setattr(ns, "NotificationService", FakeSvc)
    asyncio.run(_provider()._notify_assigned_agents(_issue(), []))
    assert calls == []


def test_notify_failure_does_not_raise(monkeypatch):
    class BoomSvc:
        def __init__(self, *a):
            pass

        async def create_notification(self, **kw):
            raise RuntimeError("delivery down")

    monkeypatch.setattr(ns, "NotificationService", BoomSvc)
    # Must not raise — a notify failure must not fail the assignment.
    asyncio.run(_provider()._notify_assigned_agents(_issue(), [21]))
