"""Unit tests: interactive chat must stay available under background-only degradation pauses."""

from unittest.mock import MagicMock

import pytest

from modules.activity_control.gates import (
    _paused_mode_blocks_category,
    check_activity_allowed,
)
from modules.constants import ADMIN_ECOSYSTEM_ID


def test_paused_mode_blocks_category_task_failure_degradation_allows_chat():
    cfg = {
        "mode": "paused",
        "source": "degradation",
        "threshold_key": "ecosystem.task_failure_rate",
        "reason": "Critical: Percentage of scheduled tasks that fail",
        "block": {},
    }
    assert _paused_mode_blocks_category(cfg, "interactive_chat") is False


def test_paused_mode_blocks_category_empty_block_manual_pause_blocks_chat():
    cfg = {"mode": "paused", "reason": "Maintenance window", "block": {}}
    assert _paused_mode_blocks_category(cfg, "interactive_chat") is True


def test_paused_mode_blocks_category_llm_health_still_blocks_chat():
    cfg = {
        "mode": "paused",
        "source": "degradation",
        "threshold_key": "ecosystem.llm_provider_health",
        "reason": "Critical: Average health score of configured LLM providers",
        "block": {"interactive_chat": True},
    }
    assert _paused_mode_blocks_category(cfg, "interactive_chat") is True


def test_paused_mode_legacy_reason_without_threshold_key_allows_chat():
    cfg = {
        "mode": "paused",
        "reason": "Critical: Percentage of scheduled tasks that fail",
        "block": {},
    }
    assert _paused_mode_blocks_category(cfg, "interactive_chat") is False


@pytest.mark.parametrize(
    "category,expect_allowed",
    [
        ("interactive_chat", True),
        ("autonomous_tasks", False),
    ],
)
def test_check_activity_allowed_system_task_failure_pause(category, expect_allowed):
    tenant_eco = MagicMock()
    tenant_eco.id = 42
    tenant_eco.is_active = True
    tenant_eco.settings = {}

    admin_eco = MagicMock()
    admin_eco.id = ADMIN_ECOSYSTEM_ID
    admin_eco.settings = {
        "activity_control": {
            "mode": "paused",
            "source": "degradation",
            "threshold_key": "ecosystem.task_failure_rate",
            "reason": "Critical: Percentage of scheduled tasks that fail",
            "block": {
                "interactive_chat": True,
                "autonomous_tasks": True,
                "agent_to_agent": True,
                "inbound_email": True,
                "mcp_tool_calls": True,
                "curator_artifacts": True,
            },
        }
    }

    db = MagicMock()
    first_seq = MagicMock(side_effect=[tenant_eco, admin_eco])
    db.query.return_value.filter.return_value.first = first_seq

    decision = check_activity_allowed(db, ecosystem_id=42, category=category)
    assert decision.allowed is expect_allowed
