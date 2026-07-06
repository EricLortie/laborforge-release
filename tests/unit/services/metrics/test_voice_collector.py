"""
Tests for VoiceMetricsCollector

Tests the voice and phone messaging metrics collection.
"""

import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch, PropertyMock

from modules.services.metrics.voice import VoiceMetricsCollector


class TestVoiceMetricsCollectorInstantiation:
    """Tests for VoiceMetricsCollector initialization."""

    def test_collector_instantiates(self):
        """Collector should instantiate with db session."""
        mock_db = MagicMock()
        collector = VoiceMetricsCollector(mock_db)
        assert collector.db == mock_db


class TestVoiceMetricsCollect:
    """Tests for VoiceMetricsCollector.collect() method."""

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = MagicMock()
        # Default: all queries return empty results
        db.query.return_value.count.return_value = 0
        db.query.return_value.filter.return_value.count.return_value = 0
        db.query.return_value.filter.return_value.scalar.return_value = None
        return db

    @pytest.fixture
    def collector(self, mock_db):
        """Create a collector instance."""
        return VoiceMetricsCollector(mock_db)

    def test_collect_returns_dict(self, collector):
        """Collect should return a dictionary."""
        result = collector.collect()
        assert isinstance(result, dict)

    def test_collect_has_required_keys(self, collector):
        """Collect should return all required metric keys."""
        result = collector.collect()

        required_keys = [
            "voice_sessions_total",
            "voice_sessions_active",
            "voice_sessions_ended",
            "voice_sessions_failed",
            "voice_sessions_expired",
            "voice_sessions_recent",
            "avg_session_duration_sec",
            "phone_messages_total",
            "phone_messages_inbound",
            "phone_messages_outbound",
            "phone_messages_recent",
            "phone_messages_delivered",
            "phone_messages_failed",
            "time_range",
            "collected_at",
        ]

        for key in required_keys:
            assert key in result, f"Missing key: {key}"

    def test_collect_returns_zeros_for_empty_db(self, collector):
        """Should return zeros when database is empty."""
        result = collector.collect()

        assert result["voice_sessions_total"] == 0
        assert result["phone_messages_total"] == 0

    def test_collect_includes_time_range(self, collector):
        """Should include the time_range parameter."""
        result = collector.collect(time_range="7d")
        assert result["time_range"] == "7d"

    def test_collect_includes_timestamp(self, collector):
        """Should include collected_at timestamp."""
        result = collector.collect()
        assert "collected_at" in result
        # Should be a valid ISO timestamp
        datetime.fromisoformat(result["collected_at"].replace("Z", "+00:00"))


class TestVoiceMetricsPublicFilter:
    """Tests for VoiceMetricsCollector.get_public_metrics() method."""

    @pytest.fixture
    def collector(self):
        """Create a collector instance."""
        return VoiceMetricsCollector(MagicMock())

    def test_get_public_metrics_returns_dict(self, collector):
        """get_public_metrics should return a dictionary."""
        full_metrics = {
            "voice_sessions_total": 100,
            "voice_sessions_active": 5,
            "voice_sessions_ended": 90,
            "avg_session_duration_sec": 120.5,
            "phone_messages_total": 500,
            "phone_messages_inbound": 250,
            "phone_messages_outbound": 250,
        }

        result = collector.get_public_metrics(full_metrics)
        assert isinstance(result, dict)

    def test_get_public_metrics_has_camel_case_keys(self, collector):
        """Public metrics should use camelCase keys for frontend."""
        full_metrics = {
            "voice_sessions_total": 100,
            "voice_sessions_active": 5,
            "voice_sessions_ended": 90,
            "avg_session_duration_sec": 120.5,
            "phone_messages_total": 500,
            "phone_messages_inbound": 250,
            "phone_messages_outbound": 250,
        }

        result = collector.get_public_metrics(full_metrics)

        # Should have camelCase keys
        assert "voiceSessions" in result
        assert "voiceSessionsActive" in result
        assert "phoneMessages" in result

        # Should NOT have snake_case keys
        assert "voice_sessions_total" not in result

    def test_get_public_metrics_maps_values_correctly(self, collector):
        """Values should be mapped correctly."""
        full_metrics = {
            "voice_sessions_total": 100,
            "voice_sessions_active": 5,
            "voice_sessions_ended": 90,
            "avg_session_duration_sec": 120.5,
            "phone_messages_total": 500,
            "phone_messages_inbound": 250,
            "phone_messages_outbound": 250,
        }

        result = collector.get_public_metrics(full_metrics)

        assert result["voiceSessions"] == 100
        assert result["voiceSessionsActive"] == 5
        assert result["voiceSessionsEnded"] == 90
        assert result["avgSessionDurationSec"] == 120.5
        assert result["phoneMessages"] == 500
        assert result["phoneMessagesInbound"] == 250
        assert result["phoneMessagesOutbound"] == 250

    def test_get_public_metrics_handles_missing_keys(self, collector):
        """Should handle missing keys gracefully."""
        result = collector.get_public_metrics({})

        assert result["voiceSessions"] == 0
        assert result["phoneMessages"] == 0
