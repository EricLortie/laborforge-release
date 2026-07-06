"""Unit tests for chat_session_hud_service."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from modules.services.chat_session_hud_service import build_chat_session_hud


def _conversation(**overrides):
    base = {
        "id": 101,
        "ecosystem_id": 1,
        "agent_id": 5,
        "conversation_metadata": {},
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _agent(**overrides):
    base = {
        "id": 5,
        "ecosystem_id": 1,
        "enabled": True,
        "chat_policy": "rate_limited",
        "chat_rate_limits": {"per_hour": 20, "per_day": 200},
        "tools": ["health_quick"],
        "model": "test-model",
        "provider": "openrouter",
        "settings": {},
        "avatar_enabled": False,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


class TestChatSessionHUDService:
    @patch("modules.services.chat_session_hud_service._compute_context_metrics")
    @patch("modules.services.chat_session_hud_service._build_chat_quota")
    @patch("modules.services.chat_session_hud_service._build_agent_block")
    @patch("modules.services.chat_session_hud_service._build_capabilities")
    def test_public_surface_redacts_action_quota(
        self,
        mock_caps,
        mock_agent_block,
        mock_chat_quota,
        mock_context,
    ):
        mock_context.return_value = {
            "current_tokens": 100,
            "model_context_limit": 128000,
            "usage_percentage": 0.08,
            "tools_count": 1,
            "file_count": 0,
            "status": "ok",
        }
        mock_chat_quota.return_value = {
            "policy": "rate_limited",
            "limit_per_hour": 20,
            "limit_per_day": 200,
            "remaining": 17,
            "resets_at": None,
            "rate_limited": False,
        }
        mock_agent_block.return_value = {
            "health_status": "healthy",
            "health_reason": None,
            "operating_mode": None,
            "chat_policy": "rate_limited",
        }
        mock_caps.return_value = {
            "show_context_meter": True,
            "show_chat_quota": True,
            "show_action_quota": False,
            "show_operating_modes": False,
            "show_presentation_modes": True,
            "show_voice_controls": False,
            "show_cost_metrics": False,
        }

        db = MagicMock()
        report = build_chat_session_hud(
            db,
            conversation=_conversation(),
            agent=_agent(),
            viewer=None,
            include_action_quota=False,
        )

        payload = report.to_dict()
        assert payload["schema_version"] == 1
        assert payload["surface"] == "public"
        assert payload["action_quota"] is None
        assert payload["capabilities"]["show_action_quota"] is False
        assert payload["chat_quota"]["remaining"] == 17

    @patch("modules.api.conversations._calculate_full_context_tokens")
    @patch("modules.services.chat_session_hud_service.AccessPolicyChecker")
    def test_build_chat_quota_remaining(self, mock_checker_cls, mock_tokens):
        mock_tokens.return_value = {
            "total_tokens": 500,
            "context_limit": 128000,
            "usage_percentage": 0.4,
            "breakdown": None,
            "conversation_history_count": 2,
            "tool_count": 1,
        }
        checker = MagicMock()
        checker.can_interact.return_value = SimpleNamespace(
            allowed=True,
            rate_limit_remaining=3,
            rate_limit_reset=None,
        )
        mock_checker_cls.return_value = checker

        db = MagicMock()
        db.query.return_value.filter.return_value.count.return_value = 0
        db.query.return_value.filter.return_value.first.return_value = None

        report = build_chat_session_hud(
            db,
            conversation=_conversation(),
            agent=_agent(),
            viewer=None,
            ip_address="127.0.0.1",
        )

        assert report.chat_quota["remaining"] == 3
        assert report.context["current_tokens"] == 500

    @patch("modules.services.chat_session_hud_service._build_action_quota")
    @patch("modules.services.chat_session_hud_service._compute_context_metrics")
    @patch("modules.services.chat_session_hud_service._build_chat_quota")
    @patch("modules.services.chat_session_hud_service._build_agent_block")
    @patch("modules.services.chat_session_hud_service._build_capabilities")
    def test_authenticated_includes_action_quota_when_enabled(
        self,
        mock_caps,
        mock_agent_block,
        mock_chat_quota,
        mock_context,
        mock_action_quota,
    ):
        mock_context.return_value = {"current_tokens": 0, "model_context_limit": 128000, "usage_percentage": 0.0, "tools_count": 0, "file_count": 0, "status": "ok"}
        mock_chat_quota.return_value = {"policy": "open", "limit_per_hour": 100, "limit_per_day": 1000, "remaining": None, "resets_at": None, "rate_limited": False}
        mock_agent_block.return_value = {"health_status": "healthy", "health_reason": None, "operating_mode": "default", "chat_policy": "open"}
        mock_caps.return_value = {
            "show_context_meter": True,
            "show_chat_quota": True,
            "show_action_quota": True,
            "show_operating_modes": True,
            "show_presentation_modes": True,
            "show_voice_controls": False,
            "show_cost_metrics": True,
        }
        mock_action_quota.return_value = {
            "current_action_points": 80,
            "max_action_points": 100,
            "usage_percentage": 80.0,
            "quota_exhausted": False,
            "suspended": False,
            "quota_profile": "standard",
        }

        viewer = SimpleNamespace(id=1, is_superuser=False)
        db = MagicMock()
        report = build_chat_session_hud(
            db,
            conversation=_conversation(),
            agent=_agent(chat_policy="open"),
            viewer=viewer,
            include_action_quota=True,
        )

        assert report.surface == "authenticated"
        assert report.action_quota is not None
        assert report.action_quota["current_action_points"] == 80
