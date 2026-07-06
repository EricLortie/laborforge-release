"""Unit tests for the check_oversight tool (human-interaction server).

The AEP introspection surface: agents ask what oversight applies to a
capability before acting. Pure-unit — db mocked, resolver patched.
"""

import pytest
from unittest.mock import MagicMock, patch

from modules.services.oversight_policy_service import (
    OVERSIGHT_LEVEL_RANKS,
    OversightDecision,
)


class TestCheckOversight:
    @pytest.fixture
    def server(self):
        from modules.mcp_servers.human_interaction.server import (
            HumanInteractionServer,
        )
        return HumanInteractionServer()

    @pytest.fixture
    def mock_db(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        return db

    def test_registered(self, server):
        assert "check_oversight" in server._tool_definitions
        tool = server._tool_definitions["check_oversight"]
        assert tool.description
        assert "oversight" in tool.description.lower()

    @pytest.mark.asyncio
    async def test_requires_capability(self, server, mock_db):
        with patch.object(server, "_get_db_session", return_value=mock_db):
            result = await server._check_oversight(
                capability="", ecosystem_id=1, agent_id=2,
            )
        assert result["status"] == "error"
        assert "capability" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_requires_ecosystem_id(self, server, mock_db):
        with patch.object(server, "_get_db_session", return_value=mock_db):
            result = await server._check_oversight(
                capability="content.create", ecosystem_id=None, agent_id=2,
            )
        assert result["status"] == "error"
        assert "ecosystem_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_returns_legible_decision(self, server, mock_db):
        decision = OversightDecision(
            level="agent_review",
            rank=OVERSIGHT_LEVEL_RANKS["agent_review"],
            enforcement="log_only",
            capability="admin.diagnostics",
            source="policy:admin.*",
            floors_applied=(),
            reason="'admin.diagnostics' requires oversight level 'agent_review' per policy:admin.*.",
        )
        with patch.object(server, "_get_db_session", return_value=mock_db), \
             patch(
                 "modules.services.oversight_policy_service."
                 "OversightPolicyService.decide",
                 return_value=decision,
             ):
            result = await server._check_oversight(
                capability="admin.diagnostics", ecosystem_id=1, agent_id=2,
            )

        assert result["status"] == "success"
        assert result["level"] == "agent_review"
        assert result["human_free"] is True       # L2 involves no humans
        assert result["would_block"] is False     # log_only never blocks
        assert result["reason"]
        # Ladder is returned in rank order for agent legibility.
        assert result["ladder"][0] == "autonomous"
        assert result["ladder"][-1] == "forbidden"

    @pytest.mark.asyncio
    async def test_would_block_true_when_enforced_blocking(self, server, mock_db):
        decision = OversightDecision(
            level="human_approval",
            rank=OVERSIGHT_LEVEL_RANKS["human_approval"],
            enforcement="enforced",
            capability="communication.send",
            source="region:PIPEDA:communication.*",
            reason="r",
        )
        with patch.object(server, "_get_db_session", return_value=mock_db), \
             patch(
                 "modules.services.oversight_policy_service."
                 "OversightPolicyService.decide",
                 return_value=decision,
             ):
            result = await server._check_oversight(
                capability="communication.send", ecosystem_id=1, agent_id=2,
            )
        assert result["would_block"] is True
        assert result["human_free"] is False
