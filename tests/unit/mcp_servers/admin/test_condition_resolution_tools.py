"""Tests for the admin MCP server's condition-resolution tools.

The tools are thin adapters over ``ConditionResolutionService``. The
service's own behaviour is covered by
``tests/unit/services/test_condition_resolution_service.py``. This
file pins:

  - ``list_open_conditions`` returns the structured shape with
    success=True/False and the expected envelope
  - ``classify_condition`` round-trips category + reasoning
  - ``resolve_condition_by_human_decision`` routes consented vs.
    declined to the right service method
  - ``record_ecosystem_commitment`` and ``record_platform_commitment``
    enforce the scope/ecosystem_id invariant + return commitment shape
  - ``resolve_condition_by_commitment`` picks resolution_type from the
    commitment's scope automatically
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import patch

import pytest

from modules.services.condition_resolution_service import (
    CATEGORY_ECOSYSTEM_POLICY,
    CATEGORY_HUMAN_REQUIRED,
    CATEGORY_INFORMATION,
    CONDITION_STATUS_OPEN,
    CONDITION_STATUS_RESOLVED,
)


def _server():
    """Bare ConditionResolutionToolsMixin instance."""
    from modules.mcp_servers.admin.tools.condition_resolution_tools import (
        ConditionResolutionToolsMixin,
    )
    return ConditionResolutionToolsMixin.__new__(ConditionResolutionToolsMixin)


# ---------------------------------------------------------------------------
# Service stand-in — captures calls + returns canned responses
# ---------------------------------------------------------------------------


class _FakeService:
    def __init__(self, *, list_return=None, classify_return=None,
                 resolve_return=None, decline_return=None, raises=None):
        self.list_return = list_return or []
        self.classify_return = classify_return or {}
        self.resolve_return = resolve_return
        self.decline_return = decline_return
        self.raises = raises  # exception class to raise
        self.calls: List[Dict[str, Any]] = []

    def list_open_conditions(self, **kwargs):
        self.calls.append({"method": "list_open_conditions", **kwargs})
        if self.raises:
            raise self.raises
        return self.list_return

    def classify_condition(self, **kwargs):
        self.calls.append({"method": "classify_condition", **kwargs})
        if self.raises:
            raise self.raises
        return self.classify_return

    def resolve_condition(self, **kwargs):
        self.calls.append({"method": "resolve_condition", **kwargs})
        if self.raises:
            raise self.raises
        return self.resolve_return

    def decline_condition(self, **kwargs):
        self.calls.append({"method": "decline_condition", **kwargs})
        if self.raises:
            raise self.raises
        return self.decline_return


class _FakeDB:
    def __init__(self):
        self.added: List[Any] = []
        self.committed = 0
        self.closed = False

    def add(self, obj):
        self.added.append(obj)
        if obj.__class__.__name__ == "EcosystemCommitment" and not getattr(obj, "id", None):
            obj.id = 999
        if not getattr(obj, "references_count", None):
            obj.references_count = 0

    def commit(self):
        self.committed += 1

    def refresh(self, obj):
        pass

    def query(self, model):
        # Used by resolve_condition_by_commitment to fetch the commitment
        return self._commitment_query

    def close(self):
        self.closed = True


def _resolution_row(**kwargs):
    base = {
        "id": 5001,
        "consent_record_id": 100,
        "condition_id": "cond-1",
        "category": CATEGORY_HUMAN_REQUIRED,
        "resolution_type": "human_decision",
        "resolved_by_type": "operator",
        "resolved_by_id": 7,
        "decided_at": datetime.now(timezone.utc),
    }
    base.update(kwargs)
    return SimpleNamespace(**base)


# ---------------------------------------------------------------------------
# list_open_conditions
# ---------------------------------------------------------------------------


class TestListOpenConditions:
    @pytest.mark.asyncio
    async def test_returns_success_envelope_with_count(self):
        srv = _server()
        sample = [
            {
                "consent_record_id": 100,
                "agent_id": 11,
                "agent_slug": "edge",
                "agent_name": "Edge",
                "ecosystem_id": 42,
                "consent_status": "conditions_pending",
                "condition_id": "cond-1",
                "category": None,
                "summary": "Deathmatch opt-out",
                "body": "...",
                "raised_at": None,
                "status": CONDITION_STATUS_OPEN,
            }
        ]
        fake_db = _FakeDB()
        fake_service = _FakeService(list_return=sample)

        with patch(
            "modules.database.SessionLocal",
            return_value=fake_db,
        ), patch(
            "modules.services.condition_resolution_service.ConditionResolutionService",
            return_value=fake_service,
        ):
            result = await srv._list_open_conditions()

        assert result["success"] is True
        assert result["count"] == 1
        assert result["conditions"][0]["condition_id"] == "cond-1"
        assert fake_db.closed is True

    @pytest.mark.asyncio
    async def test_filters_pass_through_to_service(self):
        srv = _server()
        fake_db = _FakeDB()
        fake_service = _FakeService(list_return=[])

        with patch(
            "modules.database.SessionLocal",
            return_value=fake_db,
        ), patch(
            "modules.services.condition_resolution_service.ConditionResolutionService",
            return_value=fake_service,
        ):
            await srv._list_open_conditions(
                ecosystem_id=42, agent_slug="edge", category=CATEGORY_INFORMATION
            )

        call = fake_service.calls[0]
        assert call["ecosystem_id"] == 42
        assert call["agent_slug"] == "edge"
        assert call["category"] == CATEGORY_INFORMATION

    @pytest.mark.asyncio
    async def test_invalid_category_returns_error(self):
        from modules.services.condition_resolution_service import InvalidCategoryError

        srv = _server()
        fake_db = _FakeDB()
        fake_service = _FakeService(raises=InvalidCategoryError("nope"))

        with patch(
            "modules.database.SessionLocal",
            return_value=fake_db,
        ), patch(
            "modules.services.condition_resolution_service.ConditionResolutionService",
            return_value=fake_service,
        ):
            result = await srv._list_open_conditions(category="nonsense")

        assert result["success"] is False
        assert "nope" in result["error"]


# ---------------------------------------------------------------------------
# classify_condition
# ---------------------------------------------------------------------------


class TestClassifyCondition:
    @pytest.mark.asyncio
    async def test_routes_to_service_and_returns_entry(self):
        srv = _server()
        fake_db = _FakeDB()
        sample_entry = {
            "id": "cond-1",
            "category": CATEGORY_HUMAN_REQUIRED,
            "status": CONDITION_STATUS_OPEN,
        }
        fake_service = _FakeService(classify_return=sample_entry)

        with patch(
            "modules.database.SessionLocal",
            return_value=fake_db,
        ), patch(
            "modules.services.condition_resolution_service.ConditionResolutionService",
            return_value=fake_service,
        ):
            result = await srv._classify_condition(
                consent_record_id=100,
                condition_id="cond-1",
                category=CATEGORY_HUMAN_REQUIRED,
                reasoning="needs human review",
            )

        assert result["success"] is True
        assert result["condition"]["category"] == CATEGORY_HUMAN_REQUIRED

    @pytest.mark.asyncio
    async def test_service_error_surfaces_as_error_envelope(self):
        from modules.services.condition_resolution_service import (
            ConditionAlreadyResolvedError,
        )

        srv = _server()
        fake_db = _FakeDB()
        fake_service = _FakeService(
            raises=ConditionAlreadyResolvedError("already done")
        )

        with patch(
            "modules.database.SessionLocal",
            return_value=fake_db,
        ), patch(
            "modules.services.condition_resolution_service.ConditionResolutionService",
            return_value=fake_service,
        ):
            result = await srv._classify_condition(
                consent_record_id=100,
                condition_id="cond-1",
                category=CATEGORY_HUMAN_REQUIRED,
            )
        assert result["success"] is False


# ---------------------------------------------------------------------------
# resolve_condition_by_human_decision
# ---------------------------------------------------------------------------


class TestResolveByHumanDecision:
    @pytest.mark.asyncio
    async def test_consented_routes_to_resolve_condition(self):
        srv = _server()
        fake_db = _FakeDB()
        fake_service = _FakeService(
            resolve_return=_resolution_row(resolution_type="human_decision"),
        )

        with patch(
            "modules.database.SessionLocal",
            return_value=fake_db,
        ), patch(
            "modules.services.condition_resolution_service.ConditionResolutionService",
            return_value=fake_service,
        ):
            result = await srv._resolve_condition_by_human_decision(
                consent_record_id=100,
                condition_id="cond-1",
                decision="consented",
                reasoning="operator approved",
                approver_user_id=7,
            )

        assert result["success"] is True
        # Should have called resolve_condition (not decline_condition)
        assert fake_service.calls[0]["method"] == "resolve_condition"
        assert fake_service.calls[0]["resolved_by_type"] == "operator"
        assert fake_service.calls[0]["resolved_by_id"] == 7

    @pytest.mark.asyncio
    async def test_declined_routes_to_decline_condition(self):
        srv = _server()
        fake_db = _FakeDB()
        fake_service = _FakeService(
            decline_return=_resolution_row(),
        )

        with patch(
            "modules.database.SessionLocal",
            return_value=fake_db,
        ), patch(
            "modules.services.condition_resolution_service.ConditionResolutionService",
            return_value=fake_service,
        ):
            result = await srv._resolve_condition_by_human_decision(
                consent_record_id=100,
                condition_id="cond-1",
                decision="declined",
                reasoning="operator declined",
                approver_user_id=7,
            )

        assert result["success"] is True
        # Should have routed to decline_condition
        assert fake_service.calls[0]["method"] == "decline_condition"

    @pytest.mark.asyncio
    async def test_invalid_decision_value_rejected_locally(self):
        """Bad ``decision`` should be caught before touching the DB."""
        srv = _server()
        # No patches — if the tool reaches the DB the test will fail
        # with an import error or AttributeError.
        result = await srv._resolve_condition_by_human_decision(
            consent_record_id=100,
            condition_id="cond-1",
            decision="maybe",
            reasoning="not sure",
            approver_user_id=7,
        )
        assert result["success"] is False
        assert "decision" in result["error"]


# ---------------------------------------------------------------------------
# record_ecosystem_commitment / record_platform_commitment
# ---------------------------------------------------------------------------


class TestRecordCommitment:
    @pytest.mark.asyncio
    async def test_ecosystem_commitment_persists_with_scope_ecosystem(self):
        srv = _server()
        fake_db = _FakeDB()

        with patch(
            "modules.database.SessionLocal",
            return_value=fake_db,
        ):
            result = await srv._record_ecosystem_commitment(
                ecosystem_id=42,
                commitment_type="purpose_statement",
                title="POLYGONE Purpose Statement",
                body="The full text of the declaration...",
                evidence_url="https://example.org/polygone/purpose",
                published_by_user_id=7,
            )

        assert result["success"] is True
        assert result["commitment"]["scope"] == "ecosystem"
        assert result["commitment"]["ecosystem_id"] == 42
        assert result["commitment"]["commitment_type"] == "purpose_statement"
        assert fake_db.committed == 1

    @pytest.mark.asyncio
    async def test_platform_commitment_persists_with_scope_platform(self):
        srv = _server()
        fake_db = _FakeDB()

        with patch(
            "modules.database.SessionLocal",
            return_value=fake_db,
        ):
            result = await srv._record_platform_commitment(
                commitment_type="ethical_escalation_channel",
                title="Platform Ethics Escalation Path",
                body="If an agent has an ethical concern, file via...",
                published_by_user_id=7,
            )

        assert result["success"] is True
        assert result["commitment"]["scope"] == "platform"
        # platform commitments must have ecosystem_id=None
        assert result["commitment"]["ecosystem_id"] is None

    @pytest.mark.asyncio
    async def test_ecosystem_commitment_requires_ecosystem_id(self):
        """The shared _record_commitment guard rejects scope='ecosystem'
        without an ecosystem_id."""
        srv = _server()
        result = await srv._record_commitment(
            scope="ecosystem",
            ecosystem_id=None,
            commitment_type="x",
            title="x",
            body="x",
        )
        assert result["success"] is False
        assert "ecosystem_id" in result["error"]

    @pytest.mark.asyncio
    async def test_unknown_scope_rejected(self):
        srv = _server()
        result = await srv._record_commitment(
            scope="invalid",
            ecosystem_id=42,
            commitment_type="x",
            title="x",
            body="x",
        )
        assert result["success"] is False
        assert "scope" in result["error"]


# ---------------------------------------------------------------------------
# resolve_condition_by_commitment
# ---------------------------------------------------------------------------


class _CommitmentQuery:
    """Specialized query stand-in that returns a canned commitment."""

    def __init__(self, commitment):
        self.commitment = commitment

    def filter(self, *args, **kwargs):
        return self

    def first(self):
        return self.commitment


class TestResolveByCommitment:
    @pytest.mark.asyncio
    async def test_ecosystem_scope_picks_ecosystem_commitment_resolution_type(self):
        srv = _server()

        commitment = SimpleNamespace(
            id=11,
            scope="ecosystem",
            commitment_type="purpose_statement",
            published_by_user_id=7,
            references_count=1,
        )

        fake_db = _FakeDB()
        fake_db._commitment_query = _CommitmentQuery(commitment)
        fake_service = _FakeService(
            resolve_return=_resolution_row(
                resolution_type="ecosystem_commitment",
                category=CATEGORY_ECOSYSTEM_POLICY,
            )
        )

        with patch(
            "modules.database.SessionLocal",
            return_value=fake_db,
        ), patch(
            "modules.services.condition_resolution_service.ConditionResolutionService",
            return_value=fake_service,
        ):
            result = await srv._resolve_condition_by_commitment(
                consent_record_id=100,
                condition_id="cond-2",
                commitment_id=11,
                reasoning="purpose statement satisfies the ask",
            )

        assert result["success"] is True
        assert result["resolution"]["resolution_type"] == "ecosystem_commitment"
        assert fake_service.calls[0]["resolution_type"] == "ecosystem_commitment"
        assert fake_service.calls[0]["category"] == CATEGORY_ECOSYSTEM_POLICY

    @pytest.mark.asyncio
    async def test_platform_scope_picks_platform_commitment_resolution_type(self):
        srv = _server()

        commitment = SimpleNamespace(
            id=12,
            scope="platform",
            commitment_type="ethical_escalation_channel",
            published_by_user_id=7,
            references_count=0,
        )

        fake_db = _FakeDB()
        fake_db._commitment_query = _CommitmentQuery(commitment)
        fake_service = _FakeService(
            resolve_return=_resolution_row(
                resolution_type="platform_commitment",
            )
        )

        with patch(
            "modules.database.SessionLocal",
            return_value=fake_db,
        ), patch(
            "modules.services.condition_resolution_service.ConditionResolutionService",
            return_value=fake_service,
        ):
            result = await srv._resolve_condition_by_commitment(
                consent_record_id=100,
                condition_id="cond-3",
                commitment_id=12,
            )

        assert result["success"] is True
        assert fake_service.calls[0]["resolution_type"] == "platform_commitment"

    @pytest.mark.asyncio
    async def test_unknown_commitment_returns_error(self):
        srv = _server()
        fake_db = _FakeDB()
        fake_db._commitment_query = _CommitmentQuery(None)

        with patch(
            "modules.database.SessionLocal",
            return_value=fake_db,
        ):
            result = await srv._resolve_condition_by_commitment(
                consent_record_id=100,
                condition_id="cond-1",
                commitment_id=999,
            )

        assert result["success"] is False
        assert "999" in result["error"]


# ---------------------------------------------------------------------------
# Approval gate metadata wiring (lightweight assertion)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# spawn_condition_reengagement (Phase 3)
# ---------------------------------------------------------------------------


class TestSpawnConditionReengagement:
    @pytest.mark.asyncio
    async def test_routes_to_reengagement_service(self):
        srv = _server()

        class _FakeReengagementService:
            def __init__(self, db):
                self.calls = []

            async def spawn_reengagement(self, **kwargs):
                self.calls.append(kwargs)
                return {
                    "success": True,
                    "conversation_id": 7000,
                    "conversation_slug": "spawn-test",
                    "resolver_agent_slug": "robopsychologist",
                    "subject_agent_slug": "scribe-of-silicon",
                    "docs_pre_loaded": 3,
                    "error": None,
                }

        fake_db = _FakeDB()

        with patch(
            "modules.database.SessionLocal",
            return_value=fake_db,
        ), patch(
            "modules.services.condition_reengagement_service.ConditionReengagementService",
            _FakeReengagementService,
        ):
            result = await srv._spawn_condition_reengagement(
                consent_record_id=100,
                condition_id="cond-1",
                initiating_user_id=7,
            )

        assert result["success"] is True
        assert result["conversation_id"] == 7000
        assert result["docs_pre_loaded"] == 3

    @pytest.mark.asyncio
    async def test_resolver_missing_surfaces_error(self):
        from modules.services.condition_reengagement_service import (
            ResolverAgentNotFoundError,
        )

        srv = _server()

        class _FakeReengagementService:
            def __init__(self, db):
                pass

            async def spawn_reengagement(self, **kwargs):
                raise ResolverAgentNotFoundError("resolver not found")

        fake_db = _FakeDB()
        with patch(
            "modules.database.SessionLocal",
            return_value=fake_db,
        ), patch(
            "modules.services.condition_reengagement_service.ConditionReengagementService",
            _FakeReengagementService,
        ):
            result = await srv._spawn_condition_reengagement(
                consent_record_id=100,
                condition_id="cond-1",
            )
        assert result["success"] is False
        assert "resolver not found" in result["error"]


# ---------------------------------------------------------------------------
# resolve_condition_by_information (Phase 3)
# ---------------------------------------------------------------------------


class TestResolveByInformation:
    @pytest.mark.asyncio
    async def test_passes_through_evidence_and_returns_resolution(self):
        srv = _server()
        from modules.services.condition_resolution_service import (
            CATEGORY_INFORMATION,
        )

        resolution = _resolution_row(
            resolution_type="information",
            category=CATEGORY_INFORMATION,
        )
        fake_db = _FakeDB()
        fake_service = _FakeService(resolve_return=resolution)

        with patch(
            "modules.database.SessionLocal",
            return_value=fake_db,
        ), patch(
            "modules.services.condition_resolution_service.ConditionResolutionService",
            return_value=fake_service,
        ):
            result = await srv._resolve_condition_by_information(
                consent_record_id=100,
                condition_id="cond-1",
                conversation_id=7000,
                reasoning="The ecosystem already declares purpose in docs/x.md",
                doc_urls=["https://example.org/x"],
                resolved_by_agent_id=1,
            )
        assert result["success"] is True
        assert result["resolution"]["resolution_type"] == "information"
        # Evidence payload threaded through
        call = fake_service.calls[0]
        assert call["evidence_payload"]["conversation_id"] == 7000
        assert call["evidence_payload"]["doc_urls"] == ["https://example.org/x"]

    @pytest.mark.asyncio
    async def test_service_missing_evidence_surfaces_as_error(self):
        from modules.services.condition_resolution_service import (
            MissingEvidenceError,
        )

        srv = _server()
        fake_db = _FakeDB()
        fake_service = _FakeService(raises=MissingEvidenceError("no conv id"))

        with patch(
            "modules.database.SessionLocal",
            return_value=fake_db,
        ), patch(
            "modules.services.condition_resolution_service.ConditionResolutionService",
            return_value=fake_service,
        ):
            # Tool guarantees the conversation_id is present in evidence,
            # so this only fires if the service rejects internally — but
            # we pin the surface anyway.
            result = await srv._resolve_condition_by_information(
                consent_record_id=100,
                condition_id="cond-1",
                conversation_id=7000,
                reasoning="x",
            )
        assert result["success"] is False


class TestApprovalGateMetadata:
    """Verify the tools that should be approval-gated declare it via
    the ``@mcp_tool(approval_required=True)`` decorator. This catches
    accidental gate-bypass when the decorators are edited.

    The decorator stores its config on the wrapped function under
    ``_mcp_approval_required`` / ``_mcp_approval_tags`` /
    ``_mcp_approval_context`` — same attribute names BaseMCPServer
    reads when it builds the ToolDefinition registry.
    """

    def test_resolve_by_human_decision_is_approval_gated(self):
        from modules.mcp_servers.admin.tools.condition_resolution_tools import (
            ConditionResolutionToolsMixin,
        )
        method = ConditionResolutionToolsMixin._resolve_condition_by_human_decision
        assert getattr(method, "_mcp_tool", False) is True
        assert getattr(method, "_mcp_approval_required", False) is True
        tags = getattr(method, "_mcp_approval_tags", None) or []
        assert "human_required" in tags

    def test_record_platform_commitment_is_approval_gated(self):
        from modules.mcp_servers.admin.tools.condition_resolution_tools import (
            ConditionResolutionToolsMixin,
        )
        method = ConditionResolutionToolsMixin._record_platform_commitment
        assert getattr(method, "_mcp_tool", False) is True
        assert getattr(method, "_mcp_approval_required", False) is True

    def test_record_ecosystem_commitment_not_gated_by_default(self):
        from modules.mcp_servers.admin.tools.condition_resolution_tools import (
            ConditionResolutionToolsMixin,
        )
        method = ConditionResolutionToolsMixin._record_ecosystem_commitment
        assert getattr(method, "_mcp_tool", False) is True
        # tenants can still flag this via ecosystem_tool_approval_rules
        assert getattr(method, "_mcp_approval_required", False) is False

    def test_list_open_conditions_not_gated(self):
        """Read-only tools must not be approval-gated."""
        from modules.mcp_servers.admin.tools.condition_resolution_tools import (
            ConditionResolutionToolsMixin,
        )
        method = ConditionResolutionToolsMixin._list_open_conditions
        assert getattr(method, "_mcp_approval_required", False) is False
