"""Tests for ``condition_reengagement_service``.

The service is a pure-Python orchestration layer that:
  1. Looks up the resolver agent for a tenant (default robopsychologist;
     tenant override via ecosystem.settings).
  2. Runs an RAG search over the tenant's docs (mocked here; live in
     integration tests with the content MCP).
  3. Spawns a supervised-group conversation between subject + resolver
     with the RAG chunks attached as a preamble.

Coverage targets:
  - Default resolver slug + tenant override resolution
  - Already-resolved conditions short-circuit before any DB writes
  - Missing resolver agent surfaces as a clear error
  - Empty RAG result is non-fatal — conversation still spawns
  - Preamble formatting carries condition body + chunk text
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, patch

import pytest

from modules.services.condition_reengagement_service import (
    DEFAULT_INFORMATION_RESOLVER_SLUG,
    ConditionReengagementError,
    ConditionReengagementService,
    ResolverAgentNotFoundError,
    _format_docs_preamble,
)
from modules.services.condition_resolution_service import (
    CONDITION_STATUS_OPEN,
    CONDITION_STATUS_RESOLVED,
    ConditionNotFoundError,
)


# ---------------------------------------------------------------------------
# Harness
# ---------------------------------------------------------------------------


class _FakeAgent:
    def __init__(self, agent_id, slug, name, ecosystem_id=42, enabled=True):
        self.id = agent_id
        self.slug = slug
        self.name = name
        self.ecosystem_id = ecosystem_id
        self.enabled = enabled


class _FakeEcosystem:
    def __init__(self, eco_id, settings=None, access_level="private"):
        self.id = eco_id
        self.settings = settings or {}
        self.access_level = access_level
        self.is_platform = False


class _FakeRecord:
    def __init__(self, record_id, agent, conditions):
        self.id = record_id
        self.agent_id = agent.id
        self.agent = agent
        self.conditions = conditions


class _RowList:
    def __init__(self, rows):
        self.rows = rows
        self._id_filter = None
        self._slug_filter = None
        self._eco_filter = None
        self._enabled_filter = None

    def filter(self, *args, **kwargs):
        for arg in args:
            text = str(arg).lower()
            try:
                right = arg.right.value
            except AttributeError:
                right = None
            if right is None:
                continue
            if "agents.slug" in text:
                self._slug_filter = right
            elif "agents.ecosystem_id" in text:
                self._eco_filter = int(right)
            elif "agents.enabled" in text or "agents.is_active" in text:
                self._enabled_filter = bool(right)
            elif (
                "agent_consent_records.id" in text
                or "ecosystems.id" in text
            ):
                self._id_filter = int(right)
        return self

    def first(self):
        for r in self.rows:
            if self._id_filter is not None and getattr(r, "id", None) != self._id_filter:
                continue
            if self._slug_filter is not None and getattr(r, "slug", None) != self._slug_filter:
                continue
            if self._eco_filter is not None and getattr(r, "ecosystem_id", None) != self._eco_filter:
                continue
            if self._enabled_filter is not None and getattr(r, "enabled", None) is not self._enabled_filter:
                continue
            return r
        return None


class _FakeDB:
    def __init__(self, agents, ecosystems, records):
        self.agents = agents
        self.ecosystems = ecosystems
        self.records = records
        self.added = []
        self.committed = 0
        self.flushed = 0

    def query(self, model):
        name = model.__name__
        if name == "Agent":
            return _RowList(self.agents)
        if name == "Ecosystem":
            return _RowList(self.ecosystems)
        if name == "AgentConsentRecord":
            return _RowList(self.records)
        return _RowList([])

    def add(self, obj):
        self.added.append(obj)
        if obj.__class__.__name__ == "Conversation" and not getattr(obj, "id", None):
            obj.id = 7000

    def flush(self):
        self.flushed += 1

    def commit(self):
        self.committed += 1

    def refresh(self, obj):
        pass


@pytest.fixture
def harness():
    subject = _FakeAgent(11, "edge", "Edge", ecosystem_id=42)
    resolver = _FakeAgent(1, "robopsychologist", "Robopsychologist", ecosystem_id=1)
    eco = _FakeEcosystem(eco_id=42, settings={})
    record = _FakeRecord(
        100,
        subject,
        conditions=[
            {
                "id": "cond-1",
                "summary": "Articulate the ecosystem's driving purpose",
                "body": "I need POLYGONE to declare its purpose before I commit.",
                "category": "information",
                "status": CONDITION_STATUS_OPEN,
                "raised_at": "2026-05-31T14:58:10Z",
                "resolution": None,
                "evidence": None,
            }
        ],
    )
    return SimpleNamespace(
        db=_FakeDB(
            agents=[subject, resolver],
            ecosystems=[eco],
            records=[record],
        ),
        subject=subject,
        resolver=resolver,
        ecosystem=eco,
        record=record,
    )


# ---------------------------------------------------------------------------
# Resolver agent slug resolution
# ---------------------------------------------------------------------------


class TestResolverSlugResolution:
    def test_default_when_no_tenant_override(self, harness):
        svc = ConditionReengagementService(harness.db)
        slug = svc._resolve_resolver_agent_slug(42)
        assert slug == DEFAULT_INFORMATION_RESOLVER_SLUG

    def test_tenant_literal_slug_override(self, harness):
        harness.ecosystem.settings = {
            "conditions_resolution": {
                "category_resolvers": {"information": "my-ethics-reviewer"}
            }
        }
        svc = ConditionReengagementService(harness.db)
        slug = svc._resolve_resolver_agent_slug(42)
        assert slug == "my-ethics-reviewer"

    def test_tenant_namespaced_override_strips_prefix(self, harness):
        harness.ecosystem.settings = {
            "conditions_resolution": {
                "category_resolvers": {
                    "information": "ecosystem.local-ethicist"
                }
            }
        }
        svc = ConditionReengagementService(harness.db)
        slug = svc._resolve_resolver_agent_slug(42)
        assert slug == "local-ethicist"

    def test_no_settings_returns_default(self, harness):
        harness.ecosystem.settings = None
        svc = ConditionReengagementService(harness.db)
        slug = svc._resolve_resolver_agent_slug(42)
        assert slug == DEFAULT_INFORMATION_RESOLVER_SLUG


# ---------------------------------------------------------------------------
# spawn_reengagement happy path + error branches
# ---------------------------------------------------------------------------


class TestSpawnReengagement:
    @pytest.mark.asyncio
    async def test_happy_path_spawns_conversation_with_resolver(self, harness):
        svc = ConditionReengagementService(harness.db)
        # Patch _gather_docs_context to return an empty list — no
        # content MCP available, but spawn must still succeed.
        with patch.object(svc, "_gather_docs_context", AsyncMock(return_value=[])):
            result = await svc.spawn_reengagement(
                consent_record_id=100,
                condition_id="cond-1",
                initiating_user_id=7,
            )

        assert result["success"] is True
        assert result["resolver_agent_slug"] == "robopsychologist"
        assert result["subject_agent_slug"] == "edge"
        assert result["docs_pre_loaded"] == 0
        # DB writes happened
        assert harness.db.committed >= 1
        # Conversation was added with the right metadata
        convs = [o for o in harness.db.added if o.__class__.__name__ == "Conversation"]
        assert len(convs) == 1
        conv = convs[0]
        assert conv.conversation_type == "supervised-group"
        assert conv.conversation_metadata["purpose"] == "condition_resolution"
        assert conv.conversation_metadata["category"] == "information"
        assert conv.conversation_metadata["resolver_agent_slug"] == "robopsychologist"
        participants = conv.participants
        assert len(participants) == 2

    @pytest.mark.asyncio
    async def test_docs_pre_loaded_count_reflected_in_result(self, harness):
        svc = ConditionReengagementService(harness.db)
        chunks = [
            {"document_title": "Purpose Statement", "chunk_text": "POLYGONE exists to ...", "similarity": 0.83},
            {"document_title": "Manifesto v2", "chunk_text": "We hold these truths ...", "similarity": 0.71},
        ]
        with patch.object(
            svc, "_gather_docs_context", AsyncMock(return_value=chunks),
        ):
            result = await svc.spawn_reengagement(
                consent_record_id=100,
                condition_id="cond-1",
            )
        assert result["docs_pre_loaded"] == 2
        convs = [o for o in harness.db.added if o.__class__.__name__ == "Conversation"]
        assert convs[0].conversation_metadata["docs_pre_loaded_count"] == 2

    @pytest.mark.asyncio
    async def test_unknown_record_raises(self, harness):
        svc = ConditionReengagementService(harness.db)
        with pytest.raises(ConditionNotFoundError):
            await svc.spawn_reengagement(
                consent_record_id=99999,
                condition_id="cond-1",
            )

    @pytest.mark.asyncio
    async def test_unknown_condition_raises(self, harness):
        svc = ConditionReengagementService(harness.db)
        with pytest.raises(ConditionNotFoundError):
            await svc.spawn_reengagement(
                consent_record_id=100,
                condition_id="cond-does-not-exist",
            )

    @pytest.mark.asyncio
    async def test_already_resolved_condition_rejected(self, harness):
        harness.record.conditions[0]["status"] = CONDITION_STATUS_RESOLVED
        svc = ConditionReengagementService(harness.db)
        with pytest.raises(ConditionReengagementError):
            await svc.spawn_reengagement(
                consent_record_id=100,
                condition_id="cond-1",
            )

    @pytest.mark.asyncio
    async def test_resolver_not_found_raises(self, harness):
        # Drop the resolver agent.
        harness.db.agents = [harness.subject]
        svc = ConditionReengagementService(harness.db)
        with pytest.raises(ResolverAgentNotFoundError):
            await svc.spawn_reengagement(
                consent_record_id=100,
                condition_id="cond-1",
            )


# ---------------------------------------------------------------------------
# Preamble formatting
# ---------------------------------------------------------------------------


class TestPreambleFormatting:
    def test_includes_condition_body_and_summary(self):
        out = _format_docs_preamble(
            condition={
                "summary": "Articulate the purpose",
                "body": "Long body text describing the ask.",
            },
            chunks=[],
        )
        assert "Articulate the purpose" in out
        assert "Long body text describing the ask." in out

    def test_includes_chunks_with_titles_and_similarity(self):
        chunks = [
            {
                "document_title": "Purpose Statement",
                "chunk_text": "POLYGONE exists to explore conflict ethics.",
                "similarity": 0.83,
            },
            {
                "title": "Manifesto",
                "text": "We declare the following...",
                "score": 0.71,
            },
        ]
        out = _format_docs_preamble(
            condition={"summary": "x", "body": "y"},
            chunks=chunks,
        )
        assert "Purpose Statement" in out
        assert "POLYGONE exists" in out
        assert "Manifesto" in out
        assert "We declare" in out
        # Similarity score formatting
        assert "0.83" in out

    def test_truncates_long_chunk_text(self):
        chunks = [
            {
                "document_title": "Big Doc",
                "chunk_text": "x" * 5000,
                "similarity": 0.9,
            }
        ]
        out = _format_docs_preamble(
            condition={"summary": "x", "body": "y"},
            chunks=chunks,
        )
        # Truncated to 1500 chars per chunk; total preamble should be
        # well under the original 5000-char chunk.
        assert len(out) < 5000

    def test_instructs_resolver_what_to_call_next(self):
        out = _format_docs_preamble(
            condition={"summary": "x", "body": "y"},
            chunks=[],
        )
        assert "resolve_condition_by_information" in out
        assert "classify_condition" in out
