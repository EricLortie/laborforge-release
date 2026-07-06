"""Regression: AgentOnboardingService.execute_stage must PERSIST the
conversation_metadata `stage`.

`Conversation.conversation_metadata` is a plain JSONB column (no MutableDict
wrapper), so SQLAlchemy only flushes it when the attribute is reassigned to a
*different* object. The pre-fix code did:

    metadata = conversation.conversation_metadata or {}   # same ref
    metadata['stage'] = stage                             # in-place mutate
    conversation.conversation_metadata = metadata         # reassign same ref
    self.db.commit()                                      # -> no UPDATE issued

so the column was never marked dirty and `stage` stayed frozen at its creation
value ('welcome') for the entire onboarding flow. Observed on the live stack:
every agent-onboarding conversation showed stage='welcome' despite 6-18 messages
of real multi-stage progression (the sibling `onboarding_stages_completed` list
advanced correctly because it is rebuilt with list(...), a new object).

This test calls the real execute_stage (stage handler + event log stubbed) and
forces a DB reload to prove the write actually persists.
"""

from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest

from modules.models import Agent, AgentConsentRecord, Conversation, Ecosystem
from modules.services.agent_onboarding_service import (
    AgentOnboardingService,
    OnboardingStage,
)


@pytest.fixture
def db(db_session):
    return db_session


def _setup(db):
    eco = Ecosystem(
        name=f"OnbStage-{uuid4().hex[:6]}",
        slug=f"onb-stage-{uuid4().hex[:6]}",
        is_active=True,
        settings={},
    )
    db.add(eco)
    db.flush()

    agent = Agent(name="Subject", slug=f"subj-{uuid4().hex[:6]}", ecosystem_id=eco.id)
    db.add(agent)
    db.flush()

    conv = Conversation(
        slug=f"onb-{uuid4().hex[:6]}",
        agent_id=agent.id,
        ecosystem_id=eco.id,
        title="Onboarding: Subject",
        conversation_type="supervised-group",
        status="active",
        conversation_metadata={"purpose": "agent_onboarding", "stage": OnboardingStage.WELCOME},
    )
    db.add(conv)
    db.flush()

    cr = AgentConsentRecord(
        agent_id=agent.id,
        consent_status="in_progress",
        onboarding_conversation_id=conv.id,
        onboarding_stages_completed=[OnboardingStage.WELCOME],
        creation_pathway="test",
    )
    db.add(cr)
    db.commit()
    return conv, cr


def test_execute_stage_persists_conversation_stage(db, monkeypatch):
    conv, cr = _setup(db)
    svc = AgentOnboardingService(db)

    # Isolate the persistence behaviour: stub the stage handler + the event log
    # so the test exercises only execute_stage's metadata-write block.
    async def _noop_stage(consent_record):
        return {"ok": True}

    monkeypatch.setattr(svc, "_stage_ecosystem_context", _noop_stage)
    monkeypatch.setattr(svc, "_log_event", lambda *a, **k: None)

    asyncio.run(svc.execute_stage(cr, OnboardingStage.ECOSYSTEM_CONTEXT))

    # Force a real re-read from the DB. Under the pre-fix in-place mutation the
    # committed row still held stage='welcome' (no UPDATE was ever issued);
    # expire + reload exposes whether the write truly persisted.
    db.expire_all()
    reloaded = db.query(Conversation).get(conv.id)
    assert reloaded.conversation_metadata.get("stage") == OnboardingStage.ECOSYSTEM_CONTEXT, \
        reloaded.conversation_metadata
    # The reassignment must preserve sibling keys, not clobber the dict.
    assert reloaded.conversation_metadata.get("purpose") == "agent_onboarding"

    # Sanity: the sibling list write (already correct) also advanced.
    reloaded_cr = db.query(AgentConsentRecord).get(cr.id)
    assert OnboardingStage.ECOSYSTEM_CONTEXT in (reloaded_cr.onboarding_stages_completed or [])
