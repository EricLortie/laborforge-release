"""
Unit Tests for OpenClaw Health Service

Tests the OpenClaw health monitoring, validation, and status tracking functionality.
"""

import pytest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch, mock_open
import json

from modules.services.openclaw_health_service import (
    OpenClawHealthService,
    OpenClawHealthReport,
    OpenClawStatus,
    check_openclaw_health,
    is_openclaw_available,
    get_openclaw_status,
)


class TestOpenClawStatus:
    """Tests for OpenClawStatus enum."""

    def test_status_values(self):
        """Test that all expected status values exist."""
        assert OpenClawStatus.HEALTHY.value == "healthy"
        assert OpenClawStatus.DEGRADED.value == "degraded"
        assert OpenClawStatus.UNAVAILABLE.value == "unavailable"
        assert OpenClawStatus.NOT_CONFIGURED.value == "not_configured"
        assert OpenClawStatus.CONFIG_ERROR.value == "config_error"


class TestOpenClawHealthReport:
    """Tests for OpenClawHealthReport dataclass."""

    def test_healthy_report(self):
        """Test healthy report properties."""
        report = OpenClawHealthReport(
            status=OpenClawStatus.HEALTHY,
            message="All systems operational",
        )
        assert report.is_healthy is True
        assert report.can_route_messages is True

    def test_degraded_report(self):
        """Test degraded report can still route messages."""
        report = OpenClawHealthReport(
            status=OpenClawStatus.DEGRADED,
            message="Running with warnings",
        )
        assert report.is_healthy is False
        assert report.can_route_messages is True  # Degraded can still route

    def test_unavailable_report(self):
        """Test unavailable report cannot route messages."""
        report = OpenClawHealthReport(
            status=OpenClawStatus.UNAVAILABLE,
            message="Gateway not responding",
        )
        assert report.is_healthy is False
        assert report.can_route_messages is False

    def test_not_configured_report(self):
        """Test not configured report cannot route messages."""
        report = OpenClawHealthReport(
            status=OpenClawStatus.NOT_CONFIGURED,
            message="OpenClaw not installed",
        )
        assert report.is_healthy is False
        assert report.can_route_messages is False

    def test_to_dict(self):
        """Test report serialization to dict."""
        report = OpenClawHealthReport(
            status=OpenClawStatus.HEALTHY,
            message="Test message",
            details={"model": "test-model"},
            checks=[{"name": "config", "passed": True}],
        )
        result = report.to_dict()

        assert result["status"] == "healthy"
        assert result["message"] == "Test message"
        assert result["is_healthy"] is True
        assert result["can_route_messages"] is True
        assert result["details"] == {"model": "test-model"}
        assert len(result["checks"]) == 1


class TestOpenClawHealthService:
    """Tests for OpenClawHealthService."""

    @pytest.fixture
    def service(self):
        """Create a fresh service instance."""
        return OpenClawHealthService()

    def test_check_configuration_not_found(self, service):
        """Test configuration check when no config exists."""
        with patch.object(Path, "exists", return_value=False):
            result = service._check_configuration()

        assert result["name"] == "configuration"
        assert result["passed"] is False
        assert "not found" in result["message"].lower()

    def test_check_configuration_found(self, service, tmp_path):
        """Test configuration check when config exists."""
        # Create a temporary config file
        config_file = tmp_path / "openclaw.json"
        config_file.write_text("{}")

        # Patch the CONFIG_PATHS to use our temp file
        with patch.object(service, "CONFIG_PATHS", [config_file]):
            result = service._check_configuration()

        assert result["name"] == "configuration"
        assert result["passed"] is True
        assert "found" in result["message"].lower()

    def test_check_model_configuration_valid(self, service, tmp_path):
        """Test model configuration check with valid model."""
        config_file = tmp_path / "openclaw.json"
        config = {
            "agents": {
                "defaults": {
                    "model": {
                        "primary": "openrouter/google/gemini-2.5-flash-lite"
                    },
                    "models": {
                        "openrouter/google/gemini-2.5-flash-lite": {"alias": "Gemini"}
                    }
                }
            }
        }
        config_file.write_text(json.dumps(config))

        result = service._check_model_configuration(str(config_file))

        assert result["name"] == "model_config"
        assert result["passed"] is True
        assert result["model"] == "openrouter/google/gemini-2.5-flash-lite"

    def test_check_model_configuration_invalid_openrouter_auto(self, service, tmp_path):
        """Test model configuration check detects invalid openrouter/auto."""
        config_file = tmp_path / "openclaw.json"
        config = {
            "agents": {
                "defaults": {
                    "model": {
                        "primary": "openrouter/auto"
                    }
                }
            }
        }
        config_file.write_text(json.dumps(config))

        result = service._check_model_configuration(str(config_file))

        assert result["name"] == "model_config"
        assert result["passed"] is False
        assert "openrouter/auto" in result["message"].lower()

    def test_check_model_configuration_invalid_in_list(self, service, tmp_path):
        """Test model configuration check detects invalid model in list."""
        config_file = tmp_path / "openclaw.json"
        config = {
            "agents": {
                "defaults": {
                    "model": {
                        "primary": "openrouter/google/gemini-2.5-flash-lite"
                    },
                    "models": {
                        "openrouter/auto": {"alias": "Auto"},
                        "openrouter/google/gemini-2.5-flash-lite": {"alias": "Gemini"}
                    }
                }
            }
        }
        config_file.write_text(json.dumps(config))

        result = service._check_model_configuration(str(config_file))

        assert result["name"] == "model_config"
        assert result["passed"] is False
        assert "openrouter/auto" in result.get("invalid_models", [])

    def test_check_gateway_token_from_environment(self, service):
        """Test gateway token check from environment variable."""
        with patch.object(service, "GATEWAY_TOKEN", "test-token-123"):
            result = service._check_gateway_token()

        assert result["name"] == "gateway_token"
        assert result["passed"] is True
        assert result["source"] == "environment"

    def test_check_gateway_token_from_file(self, service, tmp_path):
        """Test gateway token check from file."""
        token_file = tmp_path / ".gateway_token"
        token_file.write_text("test-token-from-file")

        with patch.object(service, "GATEWAY_TOKEN", ""):
            with patch.object(service, "TOKEN_PATHS", [token_file]):
                result = service._check_gateway_token()

        assert result["name"] == "gateway_token"
        assert result["passed"] is True

    def test_check_gateway_token_not_found(self, service):
        """Test gateway token check when no token exists."""
        with patch.object(service, "GATEWAY_TOKEN", ""):
            with patch.object(service, "TOKEN_PATHS", []):
                result = service._check_gateway_token()

        assert result["name"] == "gateway_token"
        assert result["passed"] is False

    @pytest.mark.asyncio
    async def test_check_gateway_health_success(self, service):
        """Test gateway health check with successful response."""
        mock_response = MagicMock()
        mock_response.status_code = 200

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)

        with patch.object(service, "_get_client", return_value=mock_client):
            with patch.object(service, "_get_token", return_value="test-token"):
                result = await service._check_gateway_health(retries=1)

        assert result["name"] == "gateway_health"
        assert result["passed"] is True
        assert "response_time_ms" in result

    @pytest.mark.asyncio
    async def test_check_gateway_health_failure(self, service):
        """Test gateway health check with connection failure."""
        import httpx

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(side_effect=httpx.ConnectError("Connection refused"))

        with patch.object(service, "_get_client", return_value=mock_client):
            result = await service._check_gateway_health(retries=1)

        assert result["name"] == "gateway_health"
        assert result["passed"] is False
        assert "not responding" in result["message"].lower()

    @pytest.mark.asyncio
    async def test_check_health_not_configured(self, service):
        """Test full health check when OpenClaw is not configured."""
        with patch.object(service, "_check_configuration", return_value={
            "name": "configuration",
            "passed": False,
            "message": "Configuration not found",
        }):
            report = await service.check_health(force=True)

        assert report.status == OpenClawStatus.NOT_CONFIGURED
        assert not report.is_healthy
        assert not report.can_route_messages

    @pytest.mark.asyncio
    async def test_check_health_config_error(self, service):
        """Test full health check with configuration error."""
        with patch.object(service, "_check_configuration", return_value={
            "name": "configuration",
            "passed": True,
            "message": "Config found",
            "config_path": "/test/config.json",
        }):
            with patch.object(service, "_check_model_configuration", return_value={
                "name": "model_config",
                "passed": False,
                "message": "Invalid model: openrouter/auto",
            }):
                report = await service.check_health(force=True)

        assert report.status == OpenClawStatus.CONFIG_ERROR
        assert not report.is_healthy

    @pytest.mark.asyncio
    async def test_check_health_cache_behavior(self, service):
        """Test that health check results are cached."""
        # First call - fresh check
        with patch.object(service, "_check_configuration", return_value={
            "name": "configuration",
            "passed": True,
            "config_path": "/test/config.json",
        }):
            with patch.object(service, "_check_model_configuration", return_value={
                "name": "model_config",
                "passed": True,
                "model": "test-model",
            }):
                with patch.object(service, "_check_gateway_token", return_value={
                    "name": "gateway_token",
                    "passed": True,
                }):
                    with patch.object(service, "_check_gateway_health", new_callable=AsyncMock, return_value={
                        "name": "gateway_health",
                        "passed": True,
                        "response_time_ms": 50,
                    }) as mock_gateway_check:
                        report1 = await service.check_health(force=True)
                        report2 = await service.check_health(force=False)

        # Gateway check should only be called once due to caching
        assert mock_gateway_check.call_count == 1
        assert report1.status == report2.status

    def test_is_configured(self, service, tmp_path):
        """Test synchronous configuration check."""
        config_file = tmp_path / "openclaw.json"
        config_file.write_text("{}")

        with patch.object(service, "CONFIG_PATHS", [config_file]):
            assert service.is_configured() is True

        with patch.object(service, "CONFIG_PATHS", []):
            assert service.is_configured() is False

    @pytest.mark.asyncio
    async def test_validate_startup_logs_appropriate_messages(self, service):
        """Test startup validation logs appropriate messages."""
        with patch.object(service, "check_health", new_callable=AsyncMock, return_value=OpenClawHealthReport(
            status=OpenClawStatus.HEALTHY,
            message="All systems operational",
            details={"model": "test-model"},
        )):
            report = await service.validate_startup()

        assert report.status == OpenClawStatus.HEALTHY


class TestConvenienceFunctions:
    """Tests for module-level convenience functions."""

    @pytest.mark.asyncio
    async def test_check_openclaw_health(self):
        """Test check_openclaw_health convenience function."""
        with patch(
            "modules.services.openclaw_health_service.openclaw_health_service.check_health",
            new_callable=AsyncMock,
            return_value=OpenClawHealthReport(
                status=OpenClawStatus.HEALTHY,
                message="OK",
            ),
        ):
            report = await check_openclaw_health()
            assert report.status == OpenClawStatus.HEALTHY

    @pytest.mark.asyncio
    async def test_is_openclaw_available(self):
        """Test is_openclaw_available convenience function."""
        with patch(
            "modules.services.openclaw_health_service.openclaw_health_service.is_available",
            new_callable=AsyncMock,
            return_value=True,
        ):
            result = await is_openclaw_available()
            assert result is True

    def test_get_openclaw_status(self):
        """Test get_openclaw_status convenience function."""
        with patch(
            "modules.services.openclaw_health_service.openclaw_health_service.get_status_summary",
            return_value={"status": "healthy"},
        ):
            result = get_openclaw_status()
            assert result["status"] == "healthy"
