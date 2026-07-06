"""
Unit tests for LiveKit Token Service.

Tests token generation, room name parsing, and URL generation.
"""

import pytest
from unittest.mock import patch, MagicMock


class TestLiveKitTokenService:
    """Tests for LiveKitTokenService."""

    def test_generate_room_name_full(self):
        """Test room name generation with all parts."""
        from modules.livekit.token_service import LiveKitTokenService

        service = LiveKitTokenService(api_key="test", api_secret="secret123456789012345678901234567890")
        room_name = service.generate_room_name(
            ecosystem_slug="admin",
            agent_slug="concierge",
            session_id="sess_abc123"
        )

        assert room_name == "admin:concierge:sess_abc123"

    def test_generate_room_name_auto_session(self):
        """Test room name generation with auto-generated session ID."""
        from modules.livekit.token_service import LiveKitTokenService

        service = LiveKitTokenService(api_key="test", api_secret="secret123456789012345678901234567890")
        room_name = service.generate_room_name(
            ecosystem_slug="laborforge",
            agent_slug="assistant"
        )

        assert room_name.startswith("laborforge:assistant:sess_")
        # Session ID should be URL-safe base64
        parts = room_name.split(":")
        assert len(parts) == 3
        assert parts[2].startswith("sess_")

    def test_parse_room_name_full(self):
        """Test parsing a full room name."""
        from modules.livekit.token_service import LiveKitTokenService

        service = LiveKitTokenService(api_key="test", api_secret="secret123456789012345678901234567890")
        result = service.parse_room_name("admin:concierge:sess_xyz789")

        assert result["ecosystem_slug"] == "admin"
        assert result["agent_slug"] == "concierge"
        assert result["session_id"] == "sess_xyz789"

    def test_parse_room_name_with_colon_in_session(self):
        """Test parsing room name where session ID contains colons."""
        from modules.livekit.token_service import LiveKitTokenService

        service = LiveKitTokenService(api_key="test", api_secret="secret123456789012345678901234567890")
        result = service.parse_room_name("admin:agent:sess:with:colons")

        assert result["ecosystem_slug"] == "admin"
        assert result["agent_slug"] == "agent"
        assert result["session_id"] == "sess:with:colons"

    def test_parse_room_name_minimal(self):
        """Test parsing room name with only two parts."""
        from modules.livekit.token_service import LiveKitTokenService

        service = LiveKitTokenService(api_key="test", api_secret="secret123456789012345678901234567890")
        result = service.parse_room_name("admin:concierge")

        assert result["ecosystem_slug"] == "admin"
        assert result["agent_slug"] == "concierge"
        assert result["session_id"] == ""

    def test_get_livekit_url_default(self):
        """Test getting the default LiveKit URL."""
        from modules.livekit.token_service import LiveKitTokenService

        with patch.dict('os.environ', {}, clear=True):
            service = LiveKitTokenService(api_key="test", api_secret="secret123456789012345678901234567890")
            url = service.get_livekit_url()
            assert url == "wss://laborforge.localhost/livekit"

    def test_get_livekit_url_from_env(self):
        """Test getting LiveKit URL from environment."""
        from modules.livekit.token_service import LiveKitTokenService

        with patch.dict('os.environ', {"LIVEKIT_EXTERNAL_URL": "wss://voice.example.com"}):
            service = LiveKitTokenService(api_key="test", api_secret="secret123456789012345678901234567890")
            url = service.get_livekit_url()
            assert url == "wss://voice.example.com"

    def test_get_internal_url_default(self):
        """Test getting the default internal URL."""
        from modules.livekit.token_service import LiveKitTokenService

        with patch.dict('os.environ', {}, clear=True):
            service = LiveKitTokenService(api_key="test", api_secret="secret123456789012345678901234567890")
            url = service.get_internal_url()
            assert url == "ws://livekit:7880"

    def test_create_mock_token(self):
        """Test mock token creation (when livekit SDK not available)."""
        from modules.livekit.token_service import LiveKitTokenService
        from datetime import timedelta

        service = LiveKitTokenService(api_key="devkey", api_secret="secret123456789012345678901234567890")
        token = service._create_mock_token(
            room_name="test:agent:session",
            participant_identity="user_42",
            participant_name="Test User",
            ttl=timedelta(hours=1)
        )

        # Mock token is base64 encoded
        assert "." in token
        parts = token.split(".")
        assert len(parts) == 3  # header.payload.signature


class TestParseRoomNameFunction:
    """Tests for the standalone parse_room_name function in agent_worker."""

    def test_parse_full_room_name(self):
        """Test parsing a complete room name."""
        from modules.livekit.agent_worker import parse_room_name

        result = parse_room_name("admin:concierge:sess_abc123")

        assert result["ecosystem_slug"] == "admin"
        assert result["agent_slug"] == "concierge"
        assert result["session_id"] == "sess_abc123"

    def test_parse_room_name_two_parts(self):
        """Test parsing room name with two parts."""
        from modules.livekit.agent_worker import parse_room_name

        result = parse_room_name("laborforge:assistant")

        assert result["ecosystem_slug"] == "laborforge"
        assert result["agent_slug"] == "assistant"
        assert result["session_id"] == "default"

    def test_parse_room_name_single_part(self):
        """Test parsing room name with single part (fallback)."""
        from modules.livekit.agent_worker import parse_room_name

        result = parse_room_name("just-a-string")

        # Should fallback to admin ecosystem
        assert result["ecosystem_slug"] == "admin"
        assert result["agent_slug"] == "concierge"
        assert result["session_id"] == "just-a-string"
