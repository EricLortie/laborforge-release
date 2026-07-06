"""
OpenClaw Health Service

Provides health monitoring, validation, and status tracking for the OpenClaw integration.
This service is used by:
- Startup validation to ensure OpenClaw is properly configured
- Pre-flight checks before routing messages to OpenClaw
- System health endpoint to report OpenClaw status
- External agent router to determine fallback behavior
"""

import asyncio
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from modules.openclaw_gate import is_openclaw_enabled, openclaw_disabled_reason

logger = logging.getLogger(__name__)


class OpenClawStatus(Enum):
    """OpenClaw integration status."""
    HEALTHY = "healthy"
    DEGRADED = "degraded"  # Running but with issues
    UNAVAILABLE = "unavailable"  # Not running or not responding
    NOT_CONFIGURED = "not_configured"  # Not installed/onboarded
    CONFIG_ERROR = "config_error"  # Configuration issues (e.g., invalid model)


@dataclass
class OpenClawHealthReport:
    """Health report for OpenClaw integration."""
    status: OpenClawStatus
    message: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    details: Dict[str, Any] = field(default_factory=dict)
    checks: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def is_healthy(self) -> bool:
        return self.status == OpenClawStatus.HEALTHY

    @property
    def can_route_messages(self) -> bool:
        """Whether messages can be routed to OpenClaw."""
        return self.status in (OpenClawStatus.HEALTHY, OpenClawStatus.DEGRADED)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status.value,
            "message": self.message,
            "timestamp": self.timestamp.isoformat(),
            "is_healthy": self.is_healthy,
            "can_route_messages": self.can_route_messages,
            "details": self.details,
            "checks": self.checks,
        }


class OpenClawHealthService:
    """
    Service for monitoring and validating OpenClaw integration health.

    Features:
    - Configuration validation (model, token, etc.)
    - Gateway health checks with retry logic
    - Token extraction and validation
    - Cached health status to avoid excessive checks
    """

    # Configuration
    GATEWAY_URL = os.getenv("OPENCLAW_GATEWAY_URL", "http://openclaw:18789")
    GATEWAY_TOKEN = os.getenv("OPENCLAW_GATEWAY_TOKEN", "")

    # Health check cache
    _last_health_check: Optional[OpenClawHealthReport] = None
    _health_check_interval = timedelta(seconds=30)

    # Known invalid models that break OpenClaw
    INVALID_MODELS = {"openrouter/auto", "auto", ""}

    # Paths to check for configuration
    CONFIG_PATHS = [
        Path("/app/data/openclaw/openclaw.json"),
        Path("data/openclaw/openclaw.json"),
    ]

    TOKEN_PATHS = [
        Path("/app/data/openclaw/.gateway_token"),
        Path("data/openclaw/.gateway_token"),
    ]

    def __init__(self):
        self._http_client: Optional[httpx.AsyncClient] = None

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client."""
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(timeout=10.0)
        return self._http_client

    async def close(self):
        """Close HTTP client."""
        if self._http_client and not self._http_client.is_closed:
            await self._http_client.aclose()
            self._http_client = None

    # =========================================================================
    # Health Checks
    # =========================================================================

    async def check_health(self, force: bool = False) -> OpenClawHealthReport:
        """
        Perform comprehensive health check of OpenClaw integration.

        Args:
            force: If True, bypass cache and perform fresh check

        Returns:
            OpenClawHealthReport with status and details
        """
        if not is_openclaw_enabled():
            report = OpenClawHealthReport(
                status=OpenClawStatus.NOT_CONFIGURED,
                message=openclaw_disabled_reason(),
                details={"explicit_enable_required": True},
            )
            self._last_health_check = report
            return report

        # Return cached result if still valid
        if not force and self._last_health_check:
            age = datetime.now(timezone.utc) - self._last_health_check.timestamp
            if age < self._health_check_interval:
                return self._last_health_check

        checks = []
        details = {}

        # Check 1: Configuration exists
        config_check = self._check_configuration()
        checks.append(config_check)
        if not config_check["passed"]:
            report = OpenClawHealthReport(
                status=OpenClawStatus.NOT_CONFIGURED,
                message=config_check["message"],
                checks=checks,
                details=details,
            )
            self._last_health_check = report
            return report

        details["config_path"] = config_check.get("config_path")

        # Check 2: Model configuration is valid
        model_check = self._check_model_configuration(config_check.get("config_path"))
        checks.append(model_check)
        if not model_check["passed"]:
            report = OpenClawHealthReport(
                status=OpenClawStatus.CONFIG_ERROR,
                message=model_check["message"],
                checks=checks,
                details=details,
            )
            self._last_health_check = report
            return report

        details["model"] = model_check.get("model")

        # Check 3: Gateway token available
        token_check = self._check_gateway_token()
        checks.append(token_check)
        if not token_check["passed"]:
            # Token missing is degraded, not fatal
            details["token_status"] = "missing"
        else:
            details["token_status"] = "available"

        # Check 4: Gateway responding
        gateway_check = await self._check_gateway_health()
        checks.append(gateway_check)

        if not gateway_check["passed"]:
            report = OpenClawHealthReport(
                status=OpenClawStatus.UNAVAILABLE,
                message=gateway_check["message"],
                checks=checks,
                details=details,
            )
            self._last_health_check = report
            return report

        details["gateway_url"] = self.GATEWAY_URL
        details["response_time_ms"] = gateway_check.get("response_time_ms")

        # All checks passed
        all_passed = all(c["passed"] for c in checks)

        report = OpenClawHealthReport(
            status=OpenClawStatus.HEALTHY if all_passed else OpenClawStatus.DEGRADED,
            message="OpenClaw integration is healthy" if all_passed else "OpenClaw integration has warnings",
            checks=checks,
            details=details,
        )

        self._last_health_check = report
        return report

    def _check_configuration(self) -> Dict[str, Any]:
        """Check if OpenClaw configuration exists."""
        for path in self.CONFIG_PATHS:
            if path.exists():
                return {
                    "name": "configuration",
                    "passed": True,
                    "message": f"Configuration found at {path}",
                    "config_path": str(path),
                }

        return {
            "name": "configuration",
            "passed": False,
            "message": "OpenClaw configuration not found. Run installation via launcher.",
        }

    def _check_model_configuration(self, config_path: Optional[str]) -> Dict[str, Any]:
        """Check if model configuration is valid (not openrouter/auto)."""
        if not config_path:
            return {
                "name": "model_config",
                "passed": False,
                "message": "Cannot check model - no config path",
            }

        try:
            import json
            with open(config_path) as f:
                config = json.load(f)

            primary_model = config.get("agents", {}).get("defaults", {}).get("model", {}).get("primary", "")
            models_list = config.get("agents", {}).get("defaults", {}).get("models", {})

            # Check primary model
            if primary_model in self.INVALID_MODELS:
                return {
                    "name": "model_config",
                    "passed": False,
                    "message": f"Invalid primary model '{primary_model}'. OpenClaw onboarding sets this incorrectly.",
                    "model": primary_model,
                    "fix": "Run OpenClaw install via launcher to patch the model configuration.",
                }

            # Check models list for invalid entries
            invalid_in_list = [m for m in models_list.keys() if m in self.INVALID_MODELS]
            if invalid_in_list:
                return {
                    "name": "model_config",
                    "passed": False,
                    "message": f"Invalid models in list: {invalid_in_list}",
                    "model": primary_model,
                    "invalid_models": invalid_in_list,
                }

            return {
                "name": "model_config",
                "passed": True,
                "message": f"Model configuration valid: {primary_model}",
                "model": primary_model,
            }

        except Exception as e:
            return {
                "name": "model_config",
                "passed": False,
                "message": f"Failed to read model configuration: {e}",
            }

    def _check_gateway_token(self) -> Dict[str, Any]:
        """Check if gateway token is available."""
        # Check environment variable first
        if self.GATEWAY_TOKEN:
            return {
                "name": "gateway_token",
                "passed": True,
                "message": "Gateway token available from environment",
                "source": "environment",
            }

        # Check token files
        for path in self.TOKEN_PATHS:
            if path.exists():
                try:
                    token = path.read_text().strip()
                    if token:
                        return {
                            "name": "gateway_token",
                            "passed": True,
                            "message": f"Gateway token found at {path}",
                            "source": str(path),
                        }
                except Exception:
                    pass

        return {
            "name": "gateway_token",
            "passed": False,
            "message": "Gateway token not found. Authentication may fail.",
        }

    async def _check_gateway_health(self, retries: int = 3) -> Dict[str, Any]:
        """
        Check if OpenClaw gateway is responding.

        Args:
            retries: Number of retry attempts

        Returns:
            Check result dict
        """
        client = await self._get_client()
        last_error = None

        for attempt in range(retries):
            try:
                start_time = datetime.now(timezone.utc)

                # Build request with optional auth
                headers = {}
                token = self._get_token()
                if token:
                    headers["Authorization"] = f"Bearer {token}"

                response = await client.get(
                    f"{self.GATEWAY_URL}/health",
                    headers=headers,
                )

                elapsed_ms = (datetime.now(timezone.utc) - start_time).total_seconds() * 1000

                if response.status_code == 200:
                    return {
                        "name": "gateway_health",
                        "passed": True,
                        "message": f"Gateway responding (attempt {attempt + 1})",
                        "response_time_ms": round(elapsed_ms, 2),
                        "status_code": response.status_code,
                    }
                else:
                    last_error = f"Gateway returned status {response.status_code}"

            except httpx.ConnectError as e:
                last_error = f"Connection failed: {e}"
            except httpx.TimeoutException:
                last_error = "Gateway timeout"
            except Exception as e:
                last_error = f"Unexpected error: {e}"

            # Wait before retry
            if attempt < retries - 1:
                await asyncio.sleep(1 * (attempt + 1))  # Exponential backoff

        return {
            "name": "gateway_health",
            "passed": False,
            "message": f"Gateway not responding after {retries} attempts: {last_error}",
            "gateway_url": self.GATEWAY_URL,
        }

    def _get_token(self) -> Optional[str]:
        """Get gateway token from environment or file."""
        if self.GATEWAY_TOKEN:
            return self.GATEWAY_TOKEN

        for path in self.TOKEN_PATHS:
            if path.exists():
                try:
                    token = path.read_text().strip()
                    if token:
                        return token
                except Exception:
                    pass

        return None

    # =========================================================================
    # Quick Checks (for routing decisions)
    # =========================================================================

    async def is_available(self) -> bool:
        """
        Quick check if OpenClaw is available for routing.

        Uses cached health check if available, otherwise performs fresh check.
        """
        report = await self.check_health()
        return report.can_route_messages

    def is_configured(self) -> bool:
        """
        Synchronous check if OpenClaw is configured.

        Does not check if gateway is running.
        """
        for path in self.CONFIG_PATHS:
            if path.exists():
                return True
        return False

    # =========================================================================
    # Validation
    # =========================================================================

    async def validate_startup(self) -> OpenClawHealthReport:
        """
        Validate OpenClaw configuration at startup.

        Called during API startup to ensure OpenClaw is properly configured.
        Logs warnings but does not prevent startup.

        Returns:
            Health report
        """
        logger.info("[OpenClaw] Validating integration configuration...")

        report = await self.check_health(force=True)

        if report.status == OpenClawStatus.NOT_CONFIGURED:
            logger.info("[OpenClaw] Not configured - external agent routing will use fallback")
        elif report.status == OpenClawStatus.CONFIG_ERROR:
            logger.warning(f"[OpenClaw] Configuration error: {report.message}")
            for check in report.checks:
                if not check.get("passed"):
                    if "fix" in check:
                        logger.warning(f"[OpenClaw] Fix: {check['fix']}")
        elif report.status == OpenClawStatus.UNAVAILABLE:
            logger.warning(f"[OpenClaw] Gateway unavailable: {report.message}")
        elif report.status == OpenClawStatus.DEGRADED:
            logger.warning(f"[OpenClaw] Running in degraded mode: {report.message}")
        else:
            logger.info(f"[OpenClaw] Integration healthy - {report.details.get('model', 'unknown model')}")

        return report

    def get_status_summary(self) -> Dict[str, Any]:
        """
        Get current status summary for system health endpoint.

        Returns cached status if available.
        """
        if self._last_health_check:
            return self._last_health_check.to_dict()

        # Return basic status if no health check performed yet
        return {
            "status": "unknown",
            "message": "No health check performed yet",
            "is_healthy": False,
            "can_route_messages": False,
        }


# Global instance
openclaw_health_service = OpenClawHealthService()


# =========================================================================
# Convenience Functions
# =========================================================================

async def check_openclaw_health(force: bool = False) -> OpenClawHealthReport:
    """Check OpenClaw health (convenience function)."""
    return await openclaw_health_service.check_health(force)


async def is_openclaw_available() -> bool:
    """Check if OpenClaw is available for routing (convenience function)."""
    return await openclaw_health_service.is_available()


def get_openclaw_status() -> Dict[str, Any]:
    """Get OpenClaw status summary (convenience function)."""
    return openclaw_health_service.get_status_summary()
