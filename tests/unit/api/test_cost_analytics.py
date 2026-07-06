"""
Tests for Cost Analytics API

Tests the cost analytics endpoints including by-modality.
"""

import pytest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient


class TestCostAnalyticsEndpoints:
    """Tests for cost analytics API endpoints."""

    @pytest.fixture
    def mock_user(self):
        """Create a mock user."""
        user = MagicMock()
        user.id = 1
        user.is_superuser = True
        user.email = "test@example.com"
        return user

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = MagicMock()
        return db

    def test_by_modality_response_structure(self):
        """Test the by-modality response model structure."""
        from modules.api.cost_analytics import (
            CostByModalityResponse,
            ModalityCost,
        )

        # Create a sample response
        modality = ModalityCost(
            modality="embedding",
            display_name="Embeddings",
            total_cost_usd=1.50,
            record_count=100,
            known_cost_count=95,
            unknown_cost_count=5,
            total_input_tokens=500000,
        )

        response = CostByModalityResponse(
            modalities=[modality],
            total_cost_usd=1.50,
            total_records=100,
            unknown_pricing_count=5,
        )

        assert response.total_cost_usd == 1.50
        assert response.total_records == 100
        assert response.unknown_pricing_count == 5
        assert len(response.modalities) == 1
        assert response.modalities[0].modality == "embedding"

    def test_modality_cost_model(self):
        """Test ModalityCost model with different modalities."""
        from modules.api.cost_analytics import ModalityCost

        # LLM modality
        llm_cost = ModalityCost(
            modality="llm",
            display_name="LLM (Chat/Completion)",
            total_cost_usd=50.00,
            record_count=1000,
            known_cost_count=950,
            unknown_cost_count=50,
            total_input_tokens=5000000,
            total_output_tokens=1500000,
        )

        assert llm_cost.modality == "llm"
        assert llm_cost.total_input_tokens == 5000000
        assert llm_cost.total_output_tokens == 1500000

        # TTS modality
        tts_cost = ModalityCost(
            modality="tts",
            display_name="Text-to-Speech",
            total_cost_usd=10.00,
            record_count=50,
            known_cost_count=50,
            unknown_cost_count=0,
            total_characters=100000,
            total_duration_seconds=3600.0,
        )

        assert tts_cost.modality == "tts"
        assert tts_cost.total_characters == 100000
        assert tts_cost.total_duration_seconds == 3600.0

        # Image modality
        image_cost = ModalityCost(
            modality="image_gen",
            display_name="Image Generation",
            total_cost_usd=5.00,
            record_count=25,
            known_cost_count=25,
            unknown_cost_count=0,
            total_image_count=25,
        )

        assert image_cost.modality == "image_gen"
        assert image_cost.total_image_count == 25

    def test_modality_display_names(self):
        """Test modality display name mapping."""
        from modules.api.cost_analytics import MODALITY_DISPLAY_NAMES

        assert MODALITY_DISPLAY_NAMES["llm"] == "LLM (Chat/Completion)"
        assert MODALITY_DISPLAY_NAMES["embedding"] == "Embeddings"
        assert MODALITY_DISPLAY_NAMES["tts"] == "Text-to-Speech"
        assert MODALITY_DISPLAY_NAMES["stt"] == "Speech-to-Text"
        assert MODALITY_DISPLAY_NAMES["image_gen"] == "Image Generation"
        assert MODALITY_DISPLAY_NAMES["image_analysis"] == "Image Analysis"
        assert MODALITY_DISPLAY_NAMES["video_gen"] == "Video Generation"

    def test_parse_range_function(self):
        """Test the _parse_range helper function."""
        from modules.api.cost_analytics import _parse_range

        assert _parse_range("7d") == timedelta(days=7)
        assert _parse_range("30d") == timedelta(days=30)
        assert _parse_range("90d") == timedelta(days=90)
        # Default to 30d for unknown
        assert _parse_range("unknown") == timedelta(days=30)

    def test_require_scope_access_ecosystem_superuser(self, mock_user):
        """Test scope access for ecosystem scope with superuser."""
        from modules.api.cost_analytics import _require_scope_access

        mock_user.is_superuser = True

        result = _require_scope_access(
            scope="ecosystem",
            requested_ecosystem_id=5,
            header_ecosystem_id=1,
            user=mock_user,
        )

        # Superuser can access any ecosystem
        assert result == 5

    def test_require_scope_access_ecosystem_regular_user(self, mock_user):
        """Test scope access for ecosystem scope with regular user."""
        from modules.api.cost_analytics import _require_scope_access
        from fastapi import HTTPException

        mock_user.is_superuser = False

        # Regular user cannot access other ecosystems
        with pytest.raises(HTTPException) as exc_info:
            _require_scope_access(
                scope="ecosystem",
                requested_ecosystem_id=5,
                header_ecosystem_id=1,
                user=mock_user,
            )

        assert exc_info.value.status_code == 403

    def test_require_scope_access_platform_requires_superuser(self, mock_user):
        """Test platform scope requires superuser."""
        from modules.api.cost_analytics import _require_scope_access
        from fastapi import HTTPException

        mock_user.is_superuser = False

        with pytest.raises(HTTPException) as exc_info:
            _require_scope_access(
                scope="platform",
                requested_ecosystem_id=None,
                header_ecosystem_id=1,
                user=mock_user,
            )

        assert exc_info.value.status_code == 403

    def test_require_scope_access_invalid_scope(self, mock_user):
        """Test invalid scope raises error."""
        from modules.api.cost_analytics import _require_scope_access
        from fastapi import HTTPException

        with pytest.raises(HTTPException) as exc_info:
            _require_scope_access(
                scope="invalid",
                requested_ecosystem_id=None,
                header_ecosystem_id=1,
                user=mock_user,
            )

        assert exc_info.value.status_code == 400


class TestCostTimeSeriesEndpoint:
    """Tests for the time-series endpoint."""

    def test_time_series_response_model(self):
        """Test time series response model structure."""
        from modules.api.cost_analytics import (
            CostTimeSeriesResponse,
            CostTimeSeriesDataPoint,
            CostComparison,
        )

        data_point = CostTimeSeriesDataPoint(
            date="2024-01-15",
            cost_usd=10.50,
            input_tokens=50000,
            output_tokens=15000,
            message_count=100,
        )

        comparison = CostComparison(
            previous_total=45.00,
            current_total=52.00,
            change_percent=15.5,
            direction="up",
        )

        response = CostTimeSeriesResponse(
            scope="ecosystem",
            range="30d",
            granularity="day",
            series=[data_point],
            comparison=comparison,
        )

        assert response.scope == "ecosystem"
        assert response.range == "30d"
        assert len(response.series) == 1
        assert response.comparison.direction == "up"


class TestCostByAgentEndpoint:
    """Tests for the by-agent endpoint."""

    def test_agent_cost_model(self):
        """Test AgentCost model structure."""
        from modules.api.cost_analytics import AgentCost

        agent_cost = AgentCost(
            agent_id=5,
            agent_name="Summarizer",
            agent_slug="summarizer",
            total_cost_usd=45.23,
            input_tokens=1200000,
            output_tokens=350000,
            message_count=187,
            conversation_count=45,
            avg_cost_per_conversation=1.005,
        )

        assert agent_cost.agent_id == 5
        assert agent_cost.agent_name == "Summarizer"
        assert agent_cost.total_cost_usd == 45.23
        assert agent_cost.avg_cost_per_conversation == 1.005


class TestCostByModelEndpoint:
    """Tests for the by-model endpoint."""

    def test_model_cost_model(self):
        """Test ModelCost model structure."""
        from modules.api.cost_analytics import ModelCost

        model_cost = ModelCost(
            provider="anthropic",
            model_name="claude-3-5-sonnet-20241022",
            total_cost_usd=67.89,
            input_tokens=2000000,
            output_tokens=500000,
            message_count=234,
            input_price_per_1m=3.00,
            output_price_per_1m=15.00,
        )

        assert model_cost.provider == "anthropic"
        assert model_cost.model_name == "claude-3-5-sonnet-20241022"
        assert model_cost.input_price_per_1m == 3.00


class TestWorkflowCostsEndpoint:
    """Tests for the workflow costs endpoint."""

    def test_workflow_cost_entry_model(self):
        """Test WorkflowCostEntry model structure."""
        from modules.api.cost_analytics import WorkflowCostEntry

        workflow = WorkflowCostEntry(
            workflow_id=10,
            workflow_name="Document Generation",
            workflow_slug="doc-gen",
            execution_count=50,
            total_cost_usd=25.00,
            total_input_tokens=500000,
            total_output_tokens=150000,
            avg_cost_per_execution=0.50,
        )

        assert workflow.workflow_id == 10
        assert workflow.execution_count == 50
        assert workflow.avg_cost_per_execution == 0.50
