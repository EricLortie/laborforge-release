"""Tests for the agent-interaction audit service.

Unit-level coverage of the shape contract — that each public function
produces the documented output structure on representative inputs. The
heavy SQL aggregations are exercised end-to-end against the running DB
in tests/integration/services/test_agent_interaction_audit_live.py
(integration suite, not run here).

What these tests pin:

  1. Pair-key canonicalisation — _pair_key(a, b) == _pair_key(b, a)
  2. Empty-window behaviour — no agents in window → empty graph with
     correct shell
  3. get_agent_interaction_graph output shape conforms to the
     advertised schema (nodes/edges/hubs/isolates/stats)
  4. get_agent_pair_audit short-circuits on missing agent
  5. generate_ecosystem_interaction_report short-circuits on missing
     ecosystem

Mocks the DB session entirely — we're testing the dispatch + shape
logic, not the SQL.
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# 1. _pair_key canonicalisation
# ---------------------------------------------------------------------------


class TestPairKeyCanonicalisation:
    def test_pair_key_orders_ascending(self):
        from modules.services.agent_interaction_audit_service import _pair_key

        assert _pair_key(3, 5) == (3, 5)
        assert _pair_key(5, 3) == (3, 5)
        # Equal IDs — degenerate but shouldn't crash
        assert _pair_key(7, 7) == (7, 7)


# ---------------------------------------------------------------------------
# 2. Empty window — no agents in window
# ---------------------------------------------------------------------------


class TestEmptyWindow:
    def test_graph_with_no_active_agents_returns_empty_shell(self):
        from modules.services import agent_interaction_audit_service as svc

        with patch.object(svc, "SessionLocal") as session_factory, \
             patch.object(svc, "_load_agents_in_window", return_value=[]):
            mock_db = MagicMock()
            session_factory.return_value = mock_db

            result = svc.get_agent_interaction_graph(ecosystem_id=99, hours=24)

        assert result["success"] is True
        assert result["nodes"] == []
        assert result["edges"] == []
        assert result["hubs"] == []
        assert result["isolates"] == []
        assert result["stats"]["total_agents"] == 0
        assert result["stats"]["total_edges"] == 0
        assert result["ecosystem_id"] == 99
        mock_db.close.assert_called_once()


# ---------------------------------------------------------------------------
# 3. Graph output shape with synthetic edges
# ---------------------------------------------------------------------------


class TestGraphShape:
    def test_graph_assembles_nodes_edges_hubs_isolates(self):
        from modules.services import agent_interaction_audit_service as svc

        agents = [
            {"agent_id": 1, "agent_slug": "auditor",  "agent_name": "Auditor",
             "ecosystem_id": 1, "ecosystem_slug": "admin"},
            {"agent_id": 2, "agent_slug": "guard",    "agent_name": "Guard",
             "ecosystem_id": 1, "ecosystem_slug": "admin"},
            {"agent_id": 3, "agent_slug": "summarizer", "agent_name": "Summarizer",
             "ecosystem_id": 1, "ecosystem_slug": "admin"},
            {"agent_id": 4, "agent_slug": "lonely",   "agent_name": "Lonely",
             "ecosystem_id": 1, "ecosystem_slug": "admin"},
        ]

        with patch.object(svc, "SessionLocal", return_value=MagicMock()), \
             patch.object(svc, "_load_agents_in_window", return_value=agents), \
             patch.object(svc, "_shared_conversation_pairs",
                          return_value=[(1, 2, 5), (1, 3, 4), (2, 3, 2)]), \
             patch.object(svc, "_direct_message_pairs",
                          return_value=[(1, 2, 3)]), \
             patch.object(svc, "_shared_workflow_pairs", return_value=[]):

            result = svc.get_agent_interaction_graph(ecosystem_id=1, hours=24)

        # Nodes — sorted by degree desc
        assert result["success"] is True
        assert len(result["nodes"]) == 4
        # Agent 1 (auditor) has edges to 2 and 3 → degree 2
        # Agent 2 (guard) has edges to 1 and 3 → degree 2
        # Agent 3 (summarizer) has edges to 1 and 2 → degree 2
        # Agent 4 (lonely) has no edges → degree 0
        slug_degree = {n["agent_slug"]: n["degree"] for n in result["nodes"]}
        assert slug_degree["auditor"] == 2
        assert slug_degree["guard"] == 2
        assert slug_degree["summarizer"] == 2
        assert slug_degree["lonely"] == 0

        # Edges — 3 total (1-2, 1-3, 2-3)
        assert len(result["edges"]) == 3
        edge_weights = sorted([e["weight"] for e in result["edges"]], reverse=True)
        # 1-2: shared_conv=5 + direct_msg=3 = 8
        # 1-3: shared_conv=4 = 4
        # 2-3: shared_conv=2 = 2
        assert edge_weights == [8, 4, 2]

        # Highest-weight edge has both signals
        top_edge = result["edges"][0]
        assert top_edge["weight"] == 8
        assert top_edge["signals"]["shared_conversations"] == 5
        assert top_edge["signals"]["direct_messages"] == 3
        assert top_edge["signals"]["shared_workflows"] == 0

        # Isolates: agent 4
        assert len(result["isolates"]) == 1
        assert result["isolates"][0]["agent_slug"] == "lonely"

        # Stats
        assert result["stats"]["total_agents"] == 4
        assert result["stats"]["total_edges"] == 3
        # density = 3 / (4*3/2) = 3/6 = 0.5
        assert result["stats"]["density"] == 0.5

    def test_min_edge_weight_filters_below_threshold(self):
        from modules.services import agent_interaction_audit_service as svc

        agents = [
            {"agent_id": 1, "agent_slug": "a",  "agent_name": "A",
             "ecosystem_id": 1, "ecosystem_slug": "x"},
            {"agent_id": 2, "agent_slug": "b",  "agent_name": "B",
             "ecosystem_id": 1, "ecosystem_slug": "x"},
        ]
        with patch.object(svc, "SessionLocal", return_value=MagicMock()), \
             patch.object(svc, "_load_agents_in_window", return_value=agents), \
             patch.object(svc, "_shared_conversation_pairs",
                          return_value=[(1, 2, 1)]), \
             patch.object(svc, "_direct_message_pairs", return_value=[]), \
             patch.object(svc, "_shared_workflow_pairs", return_value=[]):

            # Threshold 2 — weight-1 edge is filtered out
            result = svc.get_agent_interaction_graph(min_edge_weight=2)

        assert result["edges"] == []
        # Both nodes still in list, both isolates
        assert len(result["nodes"]) == 2
        assert all(n["is_isolate"] for n in result["nodes"])


# ---------------------------------------------------------------------------
# 4. Pair audit: missing agent short-circuit
# ---------------------------------------------------------------------------


class TestPairAuditMissingAgent:
    def test_missing_agent_returns_error(self):
        from modules.services import agent_interaction_audit_service as svc

        with patch.object(svc, "SessionLocal", return_value=MagicMock()), \
             patch.object(svc, "_agent_basic_info", side_effect=[None, None]):
            result = svc.get_agent_pair_audit(agent_a_id=999, agent_b_id=1000, hours=24)

        assert result["success"] is False
        assert "999" in result["error"] and "1000" in result["error"]


# ---------------------------------------------------------------------------
# 5. Ecosystem report: missing ecosystem
# ---------------------------------------------------------------------------


class TestEcosystemReportMissing:
    def test_missing_ecosystem_returns_error(self):
        from modules.services import agent_interaction_audit_service as svc

        with patch.object(svc, "SessionLocal", return_value=MagicMock()), \
             patch.object(svc, "_ecosystem_basic_info", return_value=None):
            result = svc.generate_ecosystem_interaction_report(ecosystem_id=999, hours=24)

        assert result["success"] is False
        assert "999" in result["error"]
