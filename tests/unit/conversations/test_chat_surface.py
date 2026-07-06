"""Tests for the ChatSurface metadata helper.

Pins the contract for the per-surface defaults that get merged into
every ``execute_turn`` metadata dict so the cost classifier and
telemetry pipelines see a consistent shape regardless of which wrapper
drove the turn.
"""

import pytest

from modules.conversations.chat_surface import (
    ChatSurface,
    STREAM_TIMEOUT_S,
    default_activity_category,
    default_turn_metadata,
)


class TestDefaultActivityCategory:
    @pytest.mark.parametrize(
        "surface,expected",
        [
            (ChatSurface.AUTH_STREAMED, "interactive_chat"),
            (ChatSurface.AUTH_BUFFERED, "interactive_chat"),
            (ChatSurface.PUBLIC_STREAMED, "interactive_chat"),
            (ChatSurface.A2A_SENDMESSAGE, "interactive_chat"),
            (ChatSurface.A2A_SENDMESSAGE_STREAMING, "interactive_chat"),
            (ChatSurface.MCP_INVOKE_AGENT, "interactive_chat"),
            (ChatSurface.SUB_AGENT, "interactive_chat"),
            (ChatSurface.MULTI_AGENT, "interactive_chat"),
            (ChatSurface.AGENT_MENTION, "interactive_chat"),
            (ChatSurface.VOICE_WS, "interactive_chat"),
            (ChatSurface.VIDEO_WS, "interactive_chat"),
            (ChatSurface.INBOUND_EMAIL, "interactive_chat"),
            (ChatSurface.INBOUND_SMS, "interactive_chat"),
            (ChatSurface.INBOUND_MESSAGING, "interactive_chat"),
            (ChatSurface.SCHEDULED_AUTONOMY, "autonomous_tasks"),
            (ChatSurface.INTERNAL_WORKFLOW, "autonomous_tasks"),
            (ChatSurface.CURATOR_BACKGROUND, "autonomous_tasks"),
            (ChatSurface.SYNTHETIC_TURN, "autonomous_tasks"),
        ],
    )
    def test_known_surfaces_map_correctly(self, surface, expected):
        assert default_activity_category(surface) == expected


class TestDefaultTurnMetadata:
    def test_minimal_returns_activity_and_telemetry(self):
        md = default_turn_metadata(ChatSurface.AUTH_STREAMED)
        assert md["activity_category"] == "interactive_chat"
        assert md["telemetry"]["surface"] == "auth_streamed"

    def test_autonomous_surface_uses_autonomous_category(self):
        md = default_turn_metadata(ChatSurface.SCHEDULED_AUTONOMY)
        assert md["activity_category"] == "autonomous_tasks"
        assert md["telemetry"]["surface"] == "scheduled_autonomy"

    def test_extra_keys_pass_through(self):
        md = default_turn_metadata(
            ChatSurface.A2A_SENDMESSAGE,
            extra={"is_a2a": True, "custom_tag": 42},
        )
        assert md["is_a2a"] is True
        assert md["custom_tag"] == 42

    def test_extra_overrides_activity_category(self):
        """Caller can force a different activity_category via extra."""
        md = default_turn_metadata(
            ChatSurface.SCHEDULED_AUTONOMY,
            extra={"activity_category": "interactive_chat"},
        )
        assert md["activity_category"] == "interactive_chat"

    def test_extra_telemetry_merges_not_replaces(self):
        """When extra has a telemetry dict, it merges into the surface tag,
        doesn't blow it away — so callers can add their own telemetry
        without losing the canonical surface."""
        md = default_turn_metadata(
            ChatSurface.PUBLIC_STREAMED,
            extra={"telemetry": {"client_version": "0.42"}},
        )
        assert md["telemetry"]["surface"] == "public_streamed"
        assert md["telemetry"]["client_version"] == "0.42"

    def test_caller_can_override_surface_via_extra_telemetry(self):
        """If the caller explicitly sets telemetry.surface, that wins.
        Rare but useful for fan-out turns where a single call is on
        behalf of another surface."""
        md = default_turn_metadata(
            ChatSurface.INTERNAL_WORKFLOW,
            extra={"telemetry": {"surface": "scheduled_autonomy"}},
        )
        assert md["telemetry"]["surface"] == "scheduled_autonomy"

    def test_returns_a_fresh_dict_not_a_module_level_reference(self):
        """Callers will mutate the returned dict; make sure two calls
        don't share state."""
        a = default_turn_metadata(ChatSurface.AUTH_STREAMED)
        b = default_turn_metadata(ChatSurface.AUTH_STREAMED)
        a["leaked"] = True
        assert "leaked" not in b


class TestStreamTimeout:
    def test_stream_timeout_is_1200_seconds(self):
        """The authenticated streaming endpoint historically used 1200s;
        the public streaming endpoint had no equivalent. Both should
        use this constant."""
        assert STREAM_TIMEOUT_S == 1200


class TestSurfaceEnumValues:
    def test_surface_enum_values_are_lowercase_snake_case(self):
        """Reporting / dashboards may grep on these literal strings.
        Pin the format so we don't accidentally rename one."""
        for s in ChatSurface:
            assert s.value == s.value.lower(), f"{s.name} should be lowercase"
            assert " " not in s.value, f"{s.name} should not contain spaces"
            assert s.value.replace("_", "").isalnum(), f"{s.name} should be snake_case alphanumeric"
