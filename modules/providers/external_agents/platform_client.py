"""Generic Local Coding Agent platform client exports."""

from modules.providers.external_agents.runtimes.claude_code import platform_client as _legacy_platform_client

LocalCodingAgentPlatformClient = _legacy_platform_client.ClaudeCodePlatformClient
PlatformHealthStatus = _legacy_platform_client.PlatformHealthStatus
PlatformToolResult = _legacy_platform_client.PlatformToolResult
get_platform_client = _legacy_platform_client.get_platform_client

__all__ = [
    "LocalCodingAgentPlatformClient",
    "PlatformHealthStatus",
    "PlatformToolResult",
    "get_platform_client",
]
