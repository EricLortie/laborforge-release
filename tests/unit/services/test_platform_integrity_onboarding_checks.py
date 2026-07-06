"""Tests for the split agent-onboarding integrity sub-buckets.

The previous `_check_seed_agent_onboarding` emitted a single
`seed.agent_onboarding` CheckResult bundling four distinct failure modes
(missing conversations, empty conversations, stalled pendings, synthetic
grandfathered events) into its `details` dict. Operators saw "fail" with
no actionable diagnostic.

After splitting, each failure class is its own CheckResult with tailored
remediation:
  * `seed.agent_onboarding.synthetic`
  * `seed.agent_onboarding.missing_conversation`
  * `seed.agent_onboarding.empty_conversation`
  * `seed.agent_onboarding.stalled`

The rollup `seed.agent_onboarding` is preserved so legacy dashboards
keep working. These tests pin each sub-bucket's pass/fail conditions and
verify the rollup stays consistent with the sub-buckets.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from modules.database import SessionLocal
from modules.models import (
    Agent,
    AgentConsentRecord,
    ConsentEvent,
    Conversation,
    Ecosystem,
    Message,
)
from modules.services.platform_integrity_service import PlatformIntegrityService


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture
def ecosystem(db):
    eco = Ecosystem(
        name=f"OnbInt-{uuid4().hex[:6]}",
        slug=f"onb-int-{uuid4().hex[:6]}",
        description="onboarding integrity test eco",
        is_active=True,
        settings={},
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    return eco


def _make_agent(
    db, ecosystem, *, consent_required: bool = True
) -> Agent:
    agent = Agent(
        name=f"Onb-{uuid4().hex[:6]}",
        slug=f"onb-{uuid4().hex[:6]}",
        ecosystem_id=ecosystem.id,
        persona="Test agent for onboarding integrity",
        enabled=True,
        consent_required=consent_required,
        consent_status="pending",
        awaiting_onboarding=True,
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return agent


def _make_consent(
    db,
    agent,
    *,
    status: str,
    created_at: datetime | None = None,
    conversation: Conversation | None = None,
) -> AgentConsentRecord:
    record = AgentConsentRecord(
        agent_id=agent.id,
        consent_status=status,
        creation_pathway="test_fixture",
        onboarding_conversation_id=conversation.id if conversation else None,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    if created_at is not None:
        record.created_at = created_at
        db.commit()
    return record


def _make_conversation(db, ecosystem) -> Conversation:
    conv = Conversation(
        ecosystem_id=ecosystem.id,
        title=f"onboarding-{uuid4().hex[:6]}",
        access_level="private",
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return conv


def _add_message(db, conv) -> Message:
    msg = Message(
        conversation_id=conv.id,
        sender="agent",
        sender_type="agent",
        role="assistant",
        content=f"stage output {uuid4().hex[:6]}",
        content_type="text",
    )
    db.add(msg)
    db.commit()
    return msg


def _find_check(results, key: str):
    for r in results:
        if r.check_key == key:
            return r
    return None


# ---------------------------------------------------------------------------
# Sub-bucket: synthetic / grandfathered
# ---------------------------------------------------------------------------


def test_synthetic_subbucket_passes_with_no_grandfathered_events(db, ecosystem):
    """A normal seed with no grandfathered ConsentEvent → synthetic=pass."""
    agent = _make_agent(db, ecosystem)
    conv = _make_conversation(db, ecosystem)
    _add_message(db, conv)
    _make_consent(db, agent, status="consented", conversation=conv)

    service = PlatformIntegrityService(db)
    results = service._check_seed_agent_onboarding(scope="ecosystem", ecosystem_id=ecosystem.id)

    synthetic = _find_check(results, "seed.agent_onboarding.synthetic")
    assert synthetic is not None
    assert synthetic.status == "pass"


def test_synthetic_subbucket_fails_when_grandfathered_events_present(db, ecosystem):
    """A grandfathered ConsentEvent → synthetic=fail with the agent slug
    surfaced for operator action."""
    agent = _make_agent(db, ecosystem)
    record = _make_consent(db, agent, status="consented")
    db.add(ConsentEvent(
        consent_record_id=record.id,
        event_type="grandfathered",
        event_data={"creation_pathway": "test_migration"},
        # Grandfathered events are emitted by the platform itself (see
        # agent_lifecycle_service._mark_grandfathered): a validated 'system'
        # actor with no acting agent. actor_type is NOT NULL; mirror prod.
        actor_type="system",
    ))
    db.commit()

    service = PlatformIntegrityService(db)
    results = service._check_seed_agent_onboarding(scope="ecosystem", ecosystem_id=ecosystem.id)

    synthetic = _find_check(results, "seed.agent_onboarding.synthetic")
    assert synthetic is not None
    assert synthetic.status == "fail"
    assert agent.slug in synthetic.details.get("agent_slugs", [])
    # Recommendation must point at remediation paths, not generic advice.
    joined_recs = " ".join(synthetic.recommendations).lower()
    assert "reinitiate_onboarding" in joined_recs or "consent_required=false" in joined_recs


# ---------------------------------------------------------------------------
# Sub-bucket: missing_conversation
# ---------------------------------------------------------------------------


def test_missing_conversation_subbucket_fails_when_consented_but_no_conv(db, ecosystem):
    """consent_status=consented + onboarding_conversation_id IS NULL
    → missing_conversation=fail."""
    agent = _make_agent(db, ecosystem)
    _make_consent(db, agent, status="consented", conversation=None)

    service = PlatformIntegrityService(db)
    results = service._check_seed_agent_onboarding(scope="ecosystem", ecosystem_id=ecosystem.id)

    missing = _find_check(results, "seed.agent_onboarding.missing_conversation")
    assert missing is not None
    assert missing.status == "fail"
    assert agent.slug in missing.details.get("agent_slugs", [])
    joined_recs = " ".join(missing.recommendations).lower()
    assert "initiate_agent_onboarding" in joined_recs or "reinitiate_onboarding" in joined_recs


# ---------------------------------------------------------------------------
# Sub-bucket: empty_conversation
# ---------------------------------------------------------------------------


def test_empty_conversation_subbucket_fails_when_conv_has_no_messages(db, ecosystem):
    """Conversation row exists but has zero Messages — provider/LLM failed
    mid-onboarding → empty_conversation=fail."""
    agent = _make_agent(db, ecosystem)
    conv = _make_conversation(db, ecosystem)
    _make_consent(db, agent, status="consented", conversation=conv)

    service = PlatformIntegrityService(db)
    results = service._check_seed_agent_onboarding(scope="ecosystem", ecosystem_id=ecosystem.id)

    empty = _find_check(results, "seed.agent_onboarding.empty_conversation")
    assert empty is not None
    assert empty.status == "fail"
    assert agent.slug in empty.details.get("agent_slugs", [])
    joined_recs = " ".join(empty.recommendations).lower()
    # Should point at provider/admin-ecosystem health (the usual cause)
    assert "admin ecosystem" in joined_recs or "provider" in joined_recs


# ---------------------------------------------------------------------------
# Sub-bucket: stalled
# ---------------------------------------------------------------------------


def test_stalled_subbucket_passes_for_in_flight_within_grace(db, ecosystem):
    """A pending consent created less than 4h ago is in-flight, not stalled
    → stalled=pass."""
    agent = _make_agent(db, ecosystem)
    _make_consent(
        db, agent,
        status="pending",
        created_at=datetime.now(timezone.utc) - timedelta(minutes=15),
    )

    service = PlatformIntegrityService(db)
    results = service._check_seed_agent_onboarding(scope="ecosystem", ecosystem_id=ecosystem.id)

    stalled = _find_check(results, "seed.agent_onboarding.stalled")
    assert stalled is not None
    assert stalled.status == "pass"


def test_stalled_subbucket_fails_past_grace_period(db, ecosystem):
    """A pending consent older than 4h → stalled=fail."""
    agent = _make_agent(db, ecosystem)
    _make_consent(
        db, agent,
        status="pending",
        created_at=datetime.now(timezone.utc) - timedelta(hours=6),
    )

    service = PlatformIntegrityService(db)
    results = service._check_seed_agent_onboarding(scope="ecosystem", ecosystem_id=ecosystem.id)

    stalled = _find_check(results, "seed.agent_onboarding.stalled")
    assert stalled is not None
    assert stalled.status == "fail"
    assert any(agent.slug in entry for entry in stalled.details.get("agent_slugs", []))
    joined_recs = " ".join(stalled.recommendations).lower()
    assert "evaluate_onboarding_readiness" in joined_recs or "ecosystem health" in joined_recs


# ---------------------------------------------------------------------------
# Rollup behavior
# ---------------------------------------------------------------------------


def test_rollup_pass_when_all_subbuckets_pass(db, ecosystem):
    """Healthy state: agent has consented + conversation + ≥1 message →
    every sub-bucket passes AND the rollup passes."""
    agent = _make_agent(db, ecosystem)
    conv = _make_conversation(db, ecosystem)
    _add_message(db, conv)
    _make_consent(db, agent, status="consented", conversation=conv)

    service = PlatformIntegrityService(db)
    results = service._check_seed_agent_onboarding(scope="ecosystem", ecosystem_id=ecosystem.id)

    for key in (
        "seed.agent_onboarding.synthetic",
        "seed.agent_onboarding.missing_conversation",
        "seed.agent_onboarding.empty_conversation",
        "seed.agent_onboarding.stalled",
        "seed.agent_onboarding",
    ):
        check = _find_check(results, key)
        assert check is not None, f"missing expected check {key}"
        assert check.status == "pass", f"{key} expected pass but got {check.status}"


def test_rollup_fail_lists_subbucket_keys_for_navigation(db, ecosystem):
    """When the rollup fails, its details include the sub-bucket keys
    so dashboards/operators can navigate to specific diagnostics."""
    agent = _make_agent(db, ecosystem)
    _make_consent(db, agent, status="consented", conversation=None)  # missing conv

    service = PlatformIntegrityService(db)
    results = service._check_seed_agent_onboarding(scope="ecosystem", ecosystem_id=ecosystem.id)

    rollup = _find_check(results, "seed.agent_onboarding")
    assert rollup is not None
    assert rollup.status == "fail"
    keys = rollup.details.get("subbucket_keys", [])
    assert "seed.agent_onboarding.missing_conversation" in keys
    assert "seed.agent_onboarding.synthetic" in keys
    assert "seed.agent_onboarding.empty_conversation" in keys
    assert "seed.agent_onboarding.stalled" in keys


def test_rollup_info_when_only_in_flight(db, ecosystem):
    """All sub-buckets pass + in-flight agents within grace → rollup=info
    (not fail). Reset-window state, expected to resolve as Celery completes."""
    agent = _make_agent(db, ecosystem)
    _make_consent(
        db, agent,
        status="pending",
        created_at=datetime.now(timezone.utc) - timedelta(minutes=5),
    )

    service = PlatformIntegrityService(db)
    results = service._check_seed_agent_onboarding(scope="ecosystem", ecosystem_id=ecosystem.id)

    rollup = _find_check(results, "seed.agent_onboarding")
    assert rollup is not None
    assert rollup.status == "info"
    assert "in flight" in rollup.message.lower()


def test_exempt_and_consent_not_required_agents_are_skipped(db, ecosystem):
    """Agents marked exempt or consent_required=False must not appear in
    any sub-bucket count — they're intentionally outside the onboarding
    contract (system/bootstrap agents)."""
    # consent_required=False agent — should not show up at all
    _make_agent(db, ecosystem, consent_required=False)
    # exempt status agent — should not show up either
    exempt_agent = _make_agent(db, ecosystem)
    record = _make_consent(db, exempt_agent, status="exempt")

    service = PlatformIntegrityService(db)
    results = service._check_seed_agent_onboarding(scope="ecosystem", ecosystem_id=ecosystem.id)

    for key in (
        "seed.agent_onboarding.synthetic",
        "seed.agent_onboarding.missing_conversation",
        "seed.agent_onboarding.empty_conversation",
        "seed.agent_onboarding.stalled",
    ):
        check = _find_check(results, key)
        assert check is not None
        assert check.status == "pass", f"{key} unexpectedly flagged on exempt agents"
