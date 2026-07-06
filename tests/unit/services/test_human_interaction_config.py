"""Unit tests for the human-interaction routing resolver.

Covers the config layer (enabled flag, cadence) and the recipient-routing ladder —
humans are plural, routed by context (explicit user/role, this conversation's
participants, a configured audience, or all members). The DB helpers + full cascade
are also exercised live end-to-end on the seeded stack.
"""
from unittest.mock import MagicMock, patch

import modules.services.human_interaction_config as hic


# --------------------------- config layer --------------------------- #

def test_get_config_absent_returns_empty():
    with patch("modules.cascading_config.CascadingConfigManager") as CM:
        CM.return_value.get_setting.return_value = None
        assert hic.get_human_interaction_config(MagicMock(), 5) == {}


def test_is_enabled_defaults_true_when_unset():
    with patch.object(hic, "get_human_interaction_config", return_value={}):
        assert hic.is_enabled(MagicMock(), 5) is True


def test_is_enabled_respects_explicit_false():
    with patch.object(hic, "get_human_interaction_config", return_value={"enabled": False}):
        assert hic.is_enabled(MagicMock(), 5) is False


def test_cadence_reads_config_values():
    cfg = {"engagement": {"deadline_business_days": 9, "nudge_interval_business_days": 4, "max_nudges": 1}}
    with patch.object(hic, "get_human_interaction_config", return_value=cfg):
        assert hic.resolve_engagement_cadence(MagicMock(), 5) == {
            "deadline_business_days": 9,
            "nudge_interval_business_days": 4,
            "max_nudges": 1,
        }


def test_cadence_falls_back_to_defaults():
    with patch.object(hic, "get_human_interaction_config", return_value={}):
        assert hic.resolve_engagement_cadence(MagicMock(), 5) == hic._DEFAULT_CADENCE


# --------------------------- recipient routing --------------------------- #

def test_explicit_user_wins():
    # A named person is addressed directly; no role/context lookup needed.
    assert hic.resolve_recipients(MagicMock(), 5, target_user_id=42) == [42]


def test_explicit_role_addresses_many():
    with patch.object(hic, "members_with_roles", return_value=[3, 7, 9]):
        assert hic.resolve_recipients(MagicMock(), 5, target_role="admin") == [3, 7, 9]


def test_conversation_participants_preferred():
    cfg = {"routing": {"prefer_conversation_participants": True}}
    with patch.object(hic, "get_human_interaction_config", return_value=cfg), patch.object(
        hic, "conversation_humans", return_value=[11, 12]
    ):
        assert hic.resolve_recipients(MagicMock(), 5, conversation_id=99) == [11, 12]


def test_default_audience_roles_when_no_context():
    cfg = {"routing": {"default_audience_roles": ["owner", "admin"], "fallback_to_all_members": True}}
    with patch.object(hic, "get_human_interaction_config", return_value=cfg), patch.object(
        hic, "members_with_roles", return_value=[5, 8]
    ), patch.object(hic, "all_members", return_value=[1, 2, 3]):
        # no conversation, no explicit target -> the configured role audience (many)
        assert hic.resolve_recipients(MagicMock(), 5) == [5, 8]


def test_explicit_audience_user_ids_plus_roles():
    cfg = {"routing": {"default_audience_user_ids": [100], "default_audience_roles": ["admin"]}}
    with patch.object(hic, "get_human_interaction_config", return_value=cfg), patch.object(
        hic, "members_with_roles", return_value=[5]
    ):
        assert hic.resolve_recipients(MagicMock(), 5) == [100, 5]


def test_falls_back_to_all_members():
    cfg = {"routing": {"default_audience_roles": [], "fallback_to_all_members": True}}
    with patch.object(hic, "get_human_interaction_config", return_value=cfg), patch.object(
        hic, "members_with_roles", return_value=[]
    ), patch.object(hic, "all_members", return_value=[1, 2]):
        assert hic.resolve_recipients(MagicMock(), 5) == [1, 2]


def test_empty_when_no_fallback_and_nothing_matches():
    cfg = {"routing": {"default_audience_roles": [], "fallback_to_all_members": False}}
    with patch.object(hic, "get_human_interaction_config", return_value=cfg), patch.object(
        hic, "members_with_roles", return_value=[]
    ):
        assert hic.resolve_recipients(MagicMock(), 5) == []
