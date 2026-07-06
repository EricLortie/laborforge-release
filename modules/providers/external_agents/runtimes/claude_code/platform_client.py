"""
Local Coding Agent Platform Client.

HTTP client for the trusted Local Coding Agent profile to interact with
LaborForge platform APIs using the registered external agent access token.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import aiohttp

logger = logging.getLogger(__name__)


@dataclass
class PlatformToolResult:
    """Result from executing a platform tool."""
    success: bool
    tool: str
    result: Optional[Any] = None
    error: Optional[str] = None
    execution_time_ms: int = 0
    request_id: Optional[str] = None


@dataclass
class PlatformHealthStatus:
    """Platform health status."""
    status: str
    services: Dict[str, bool] = field(default_factory=dict)
    details: Dict[str, Any] = field(default_factory=dict)


class ClaudeCodePlatformClient:
    """
    HTTP client for platform API access.

    Uses the stored external agent access token to authenticate
    with the LaborForge API.
    """

    def __init__(
        self,
        access_token: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: int = 120,
    ):
        """
        Initialize platform client.

        Args:
            access_token: External agent access token (loaded from config if not provided)
            base_url: Platform API base URL
            timeout: Request timeout in seconds
        """
        from modules.utils.api_base_url import get_api_base_url

        self._access_token = access_token
        self._base_url = base_url or get_api_base_url()
        self._timeout = aiohttp.ClientTimeout(total=timeout, connect=30)
        self._session: Optional[aiohttp.ClientSession] = None

    @property
    def access_token(self) -> Optional[str]:
        """Get access token, loading from config if needed."""
        if self._access_token is None:
            from modules.services.local_coding_agent_registration_service import (
                get_local_coding_agent_access_token,
            )
            self._access_token = get_local_coding_agent_access_token()
        return self._access_token

    def _get_base_url(self) -> str:
        """Get base URL."""
        return self._base_url.rstrip("/")

    async def _get_session(self) -> aiohttp.ClientSession:
        """Get or create HTTP session."""
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=self._timeout)
        return self._session

    def _get_auth_headers(self) -> Dict[str, str]:
        """Get authentication headers."""
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        token = self.access_token
        if token:
            headers["Authorization"] = f"Bearer {token}"

        return headers

    async def close(self):
        """Close HTTP session."""
        if self._session and not self._session.closed:
            await self._session.close()

    async def health_check(self) -> PlatformHealthStatus:
        """
        Check platform health.

        Returns:
            PlatformHealthStatus with service status
        """
        try:
            session = await self._get_session()
            async with session.get(
                f"{self._get_base_url()}/health",
                headers=self._get_auth_headers(),
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return PlatformHealthStatus(
                        status=data.get("status", "unknown"),
                        services=data.get("services", {}),
                        details=data,
                    )
                else:
                    return PlatformHealthStatus(
                        status="error",
                        details={"http_status": resp.status},
                    )
        except Exception as e:
            logger.error(f"Platform health check failed: {e}")
            return PlatformHealthStatus(
                status="unreachable",
                details={"error": str(e)},
            )

    async def execute_tool(
        self,
        tool_name: str,
        params: Optional[Dict[str, Any]] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> PlatformToolResult:
        """
        Execute a platform MCP tool.

        Args:
            tool_name: Name of the tool to execute
            params: Tool parameters
            context: Optional execution context

        Returns:
            PlatformToolResult with execution result
        """
        if not self.access_token:
            return PlatformToolResult(
                success=False,
                tool=tool_name,
                error="No access token available. Run bootstrap first.",
            )

        try:
            session = await self._get_session()
            payload = {
                "tool": tool_name,
                "params": params or {},
                "context": context or {},
            }

            start_time = datetime.now(timezone.utc)

            async with session.post(
                f"{self._get_base_url()}/api/external/tools/execute",
                headers=self._get_auth_headers(),
                json=payload,
            ) as resp:
                duration_ms = int(
                    (datetime.now(timezone.utc) - start_time).total_seconds() * 1000
                )

                if resp.status == 200:
                    data = await resp.json()
                    return PlatformToolResult(
                        success=data.get("success", False),
                        tool=tool_name,
                        result=data.get("result"),
                        error=data.get("error", {}).get("message") if data.get("error") else None,
                        execution_time_ms=data.get("execution_time_ms", duration_ms),
                        request_id=data.get("request_id"),
                    )
                elif resp.status == 401:
                    return PlatformToolResult(
                        success=False,
                        tool=tool_name,
                        error="Authentication failed. Token may be invalid or expired.",
                        execution_time_ms=duration_ms,
                    )
                elif resp.status == 403:
                    return PlatformToolResult(
                        success=False,
                        tool=tool_name,
                        error="Permission denied for this tool.",
                        execution_time_ms=duration_ms,
                    )
                elif resp.status == 429:
                    return PlatformToolResult(
                        success=False,
                        tool=tool_name,
                        error="Rate limit exceeded.",
                        execution_time_ms=duration_ms,
                    )
                else:
                    error_text = await resp.text()
                    return PlatformToolResult(
                        success=False,
                        tool=tool_name,
                        error=f"HTTP {resp.status}: {error_text[:200]}",
                        execution_time_ms=duration_ms,
                    )

        except aiohttp.ClientError as e:
            return PlatformToolResult(
                success=False,
                tool=tool_name,
                error=f"Connection error: {str(e)}",
            )
        except Exception as e:
            logger.error(f"Tool execution failed: {e}", exc_info=True)
            return PlatformToolResult(
                success=False,
                tool=tool_name,
                error=str(e),
            )

    async def list_available_tools(self) -> List[Dict[str, Any]]:
        """List available platform tools (just the tool list).

        Backwards-compatible: returns only the list of visible tools.
        New consumers should prefer ``get_tools_payload`` to also see the
        ``categorized_exclusions`` block, which explains why specific
        tools that exist in the registry were excluded from this agent's
        scope (server not allowed, category not allowed, policy denied,
        etc.). Without that block, callers can only guess between
        "tool doesn't exist" and "tool exists but you can't see it".
        """
        payload = await self.get_tools_payload()
        return payload.get("tools", [])

    async def get_tools_payload(self) -> Dict[str, Any]:
        """Return the full ``/api/external/tools/available`` response.

        Includes ``tools``, ``rate_limits``, and ``categorized_exclusions``.
        See :class:`modules.api.external_tools.AvailableToolsResponse` for
        the exclusion shape and reason vocabulary.
        """
        if not self.access_token:
            return {}

        try:
            session = await self._get_session()
            async with session.get(
                f"{self._get_base_url()}/api/external/tools/available",
                headers=self._get_auth_headers(),
            ) as resp:
                if resp.status == 200:
                    return await resp.json()
                logger.warning(f"Failed to list tools: HTTP {resp.status}")
                return {}
        except Exception as e:
            logger.error(f"Failed to list tools: {e}")
            return {}

    async def get_diagnostics(self) -> Dict[str, Any]:
        """
        Get platform diagnostics.

        Calls the diagnostics MCP server's system_triage tool.

        Returns:
            Diagnostic information
        """
        result = await self.execute_tool("system_triage")
        if result.success:
            return result.result or {}
        return {"error": result.error}

    async def get_integrity_report(self) -> Dict[str, Any]:
        """
        Get latest integrity report.

        Returns:
            Integrity report data
        """
        result = await self.execute_tool("integrity_report")
        if result.success:
            return result.result or {}
        return {"error": result.error}

    async def run_integrity_check(self, mode: str = "light") -> Dict[str, Any]:
        """
        Run an integrity check.

        Args:
            mode: Check mode ('light' or 'deep')

        Returns:
            Check result
        """
        result = await self.execute_tool(
            "integrity_run",
            params={"mode": mode},
        )
        if result.success:
            return result.result or {}
        return {"error": result.error}

    async def get_logs(
        self,
        category: Optional[str] = None,
        level: str = "error",
        hours: int = 24,
    ) -> Dict[str, Any]:
        """
        Get platform logs.

        Args:
            category: Log category filter
            level: Minimum log level
            hours: Hours of logs to fetch

        Returns:
            Log entries
        """
        result = await self.execute_tool(
            "diagnose_logs",
            params={
                "category": category,
                "level": level,
                "hours": hours,
            },
        )
        if result.success:
            return result.result or {}
        return {"error": result.error}

    async def run_tests(
        self,
        test_path: Optional[str] = None,
        markers: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Run platform tests.

        Args:
            test_path: Specific test path
            markers: Pytest markers

        Returns:
            Test results
        """
        result = await self.execute_tool(
            "test_run",
            params={
                "path": test_path,
                "markers": markers,
            },
        )
        if result.success:
            return result.result or {}
        return {"error": result.error}

    async def get_agent_info(self, agent_slug: str) -> Dict[str, Any]:
        """
        Get agent diagnostic information.

        Args:
            agent_slug: Agent slug or ID

        Returns:
            Agent info
        """
        result = await self.execute_tool(
            "diagnose_agent",
            params={"agent_identifier": agent_slug},
        )
        if result.success:
            return result.result or {}
        return {"error": result.error}


# Singleton instance
_platform_client: Optional[ClaudeCodePlatformClient] = None


def get_platform_client() -> ClaudeCodePlatformClient:
    """Get platform client singleton."""
    global _platform_client
    if _platform_client is None:
        _platform_client = ClaudeCodePlatformClient()
    return _platform_client


async def reset_platform_client():
    """Reset platform client (for testing)."""
    global _platform_client
    if _platform_client:
        await _platform_client.close()
    _platform_client = None
