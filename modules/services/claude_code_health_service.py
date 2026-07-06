"""
Claude Code Health Service

Monitors the health and status of Claude Code integration.
Provides health checks, diagnostics, and status reporting.
"""

import asyncio
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

import aiohttp

from modules.providers.external_agents.runtimes.claude_code.config import (
    ClaudeCodeConfig,
    get_claude_code_config,
)

logger = logging.getLogger(__name__)


class ClaudeCodeHealthStatus(str, Enum):
    """Health status levels for Claude Code."""
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"
    NOT_CONFIGURED = "not_configured"
    CONFIG_ERROR = "config_error"


@dataclass
class ClaudeCodeHealthReport:
    """Health report for Claude Code."""
    status: ClaudeCodeHealthStatus
    message: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    # Configuration status
    config_valid: bool = False
    api_key_present: bool = False

    # Connectivity status
    gateway_reachable: bool = False
    gateway_url: Optional[str] = None
    version: Optional[str] = None

    # Session status
    active_sessions: int = 0

    # Error details
    error: Optional[str] = None
    error_details: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "status": self.status.value,
            "message": self.message,
            "timestamp": self.timestamp.isoformat(),
            "config_valid": self.config_valid,
            "api_key_present": self.api_key_present,
            "gateway_reachable": self.gateway_reachable,
            "gateway_url": self.gateway_url,
            "version": self.version,
            "active_sessions": self.active_sessions,
            "error": self.error,
            "error_details": self.error_details,
        }


class ClaudeCodeHealthService:
    """
    Service for monitoring Claude Code health.

    Provides:
    - Configuration validation
    - Gateway connectivity checks
    - Version information
    - Session status
    - Diagnostic information
    """

    def __init__(self, config: Optional[ClaudeCodeConfig] = None):
        """Initialize health service."""
        self._config = config
        self._last_health_check: Optional[ClaudeCodeHealthReport] = None
        self._last_check_time: Optional[datetime] = None
        self._cache_ttl_seconds = 30

    @property
    def config(self) -> ClaudeCodeConfig:
        """Get configuration."""
        if self._config is None:
            self._config = get_claude_code_config()
        return self._config

    async def check_health(self, force: bool = False) -> ClaudeCodeHealthReport:
        """
        Check Claude Code health.

        Args:
            force: Force fresh check, ignoring cache

        Returns:
            Health report
        """
        # Check cache
        if not force and self._last_health_check and self._last_check_time:
            age = (datetime.now(timezone.utc) - self._last_check_time).total_seconds()
            if age < self._cache_ttl_seconds:
                return self._last_health_check

        # Perform health check
        report = await self._perform_health_check()

        # Cache result
        self._last_health_check = report
        self._last_check_time = datetime.now(timezone.utc)

        return report

    async def _perform_health_check(self) -> ClaudeCodeHealthReport:
        """Perform actual health check."""
        # Step 1: Check configuration
        config_check = self._check_configuration()
        if config_check.status != ClaudeCodeHealthStatus.HEALTHY:
            return config_check

        # Step 2: Check gateway connectivity
        gateway_check = await self._check_gateway()

        return gateway_check

    def _check_configuration(self) -> ClaudeCodeHealthReport:
        """Check configuration validity."""
        try:
            config = self.config

            # Check API key
            api_key = config.api_key or os.environ.get("ANTHROPIC_API_KEY")
            if not api_key:
                return ClaudeCodeHealthReport(
                    status=ClaudeCodeHealthStatus.CONFIG_ERROR,
                    message="No API key configured",
                    config_valid=False,
                    api_key_present=False,
                    error="Missing ANTHROPIC_API_KEY or CLAUDE_CODE_API_KEY",
                )

            # Check gateway URL
            if not config.gateway_url:
                return ClaudeCodeHealthReport(
                    status=ClaudeCodeHealthStatus.CONFIG_ERROR,
                    message="No gateway URL configured",
                    config_valid=False,
                    api_key_present=True,
                    error="Missing gateway_url in configuration",
                )

            return ClaudeCodeHealthReport(
                status=ClaudeCodeHealthStatus.HEALTHY,
                message="Configuration valid",
                config_valid=True,
                api_key_present=True,
                gateway_url=config.gateway_url,
            )

        except Exception as e:
            return ClaudeCodeHealthReport(
                status=ClaudeCodeHealthStatus.CONFIG_ERROR,
                message="Configuration error",
                error=str(e),
            )

    async def _check_gateway(self) -> ClaudeCodeHealthReport:
        """Check gateway connectivity."""
        config = self.config

        try:
            timeout = aiohttp.ClientTimeout(total=10)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                url = f"{config.gateway_url.rstrip('/')}/health"
                async with session.get(url) as resp:
                    if resp.status == 200:
                        data = await resp.json()

                        return ClaudeCodeHealthReport(
                            status=ClaudeCodeHealthStatus.HEALTHY,
                            message="Claude Code is healthy",
                            config_valid=True,
                            api_key_present=True,
                            gateway_reachable=True,
                            gateway_url=config.gateway_url,
                            version=data.get("version", "unknown"),
                            active_sessions=data.get("sessions", 0),
                        )
                    else:
                        return ClaudeCodeHealthReport(
                            status=ClaudeCodeHealthStatus.DEGRADED,
                            message=f"Gateway returned status {resp.status}",
                            config_valid=True,
                            api_key_present=True,
                            gateway_reachable=False,
                            gateway_url=config.gateway_url,
                            error=f"HTTP {resp.status}",
                        )

        except asyncio.TimeoutError:
            return ClaudeCodeHealthReport(
                status=ClaudeCodeHealthStatus.UNAVAILABLE,
                message="Gateway timeout",
                config_valid=True,
                api_key_present=True,
                gateway_reachable=False,
                gateway_url=config.gateway_url,
                error="Connection timeout",
            )
        except aiohttp.ClientConnectorError as e:
            return ClaudeCodeHealthReport(
                status=ClaudeCodeHealthStatus.UNAVAILABLE,
                message="Cannot connect to gateway",
                config_valid=True,
                api_key_present=True,
                gateway_reachable=False,
                gateway_url=config.gateway_url,
                error=str(e),
            )
        except Exception as e:
            return ClaudeCodeHealthReport(
                status=ClaudeCodeHealthStatus.UNAVAILABLE,
                message="Health check failed",
                config_valid=True,
                api_key_present=True,
                gateway_reachable=False,
                gateway_url=config.gateway_url,
                error=str(e),
            )

    async def get_diagnostics(self) -> Dict[str, Any]:
        """Get detailed diagnostics."""
        health = await self.check_health(force=True)

        diagnostics = {
            "health": health.to_dict(),
            "configuration": {
                "gateway_url": self.config.gateway_url,
                "timeout_seconds": self.config.timeout_seconds,
                "max_turns": self.config.max_turns,
                "workspace_path": self.config.workspace_path,
                "allowed_tools": self.config.allowed_tools,
                "capabilities": self.config.capabilities,
            },
            "environment": {
                "api_key_set": bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("CLAUDE_CODE_API_KEY")),
                "gateway_url_env": os.environ.get("CLAUDE_CODE_GATEWAY_URL"),
            },
        }

        # Add version info if available
        if health.gateway_reachable:
            try:
                timeout = aiohttp.ClientTimeout(total=10)
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    url = f"{self.config.gateway_url.rstrip('/')}/agents"
                    async with session.get(url) as resp:
                        if resp.status == 200:
                            data = await resp.json()
                            diagnostics["agents"] = data.get("agents", [])
            except Exception as e:
                diagnostics["agents_error"] = str(e)

        return diagnostics

    def is_available(self) -> bool:
        """Check if Claude Code appears to be available (cached)."""
        if self._last_health_check:
            return self._last_health_check.status in (
                ClaudeCodeHealthStatus.HEALTHY,
                ClaudeCodeHealthStatus.DEGRADED,
            )
        return False

    def get_status_summary(self) -> Dict[str, Any]:
        """Get a brief status summary."""
        if self._last_health_check:
            return {
                "status": self._last_health_check.status.value,
                "message": self._last_health_check.message,
                "last_check": self._last_check_time.isoformat() if self._last_check_time else None,
            }

        return {
            "status": "unknown",
            "message": "No health check performed",
            "last_check": None,
        }


# Singleton instance
_health_service: Optional[ClaudeCodeHealthService] = None


def get_claude_code_health_service() -> ClaudeCodeHealthService:
    """Get Claude Code health service singleton."""
    global _health_service
    if _health_service is None:
        _health_service = ClaudeCodeHealthService()
    return _health_service


async def check_claude_code_health(force: bool = False) -> ClaudeCodeHealthReport:
    """Convenience function to check Claude Code health."""
    service = get_claude_code_health_service()
    return await service.check_health(force)
