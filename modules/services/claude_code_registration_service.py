"""Compatibility wrapper for the legacy Claude Code registration module."""

from modules.services.local_coding_agent_registration_service import (
    LOCAL_CODING_AGENT_DEFAULT_ALLOWED_MCP_SERVERS as CLAUDE_CODE_DEFAULT_ALLOWED_MCP_SERVERS,
    LOCAL_CODING_AGENT_DEFAULT_CATEGORIES as CLAUDE_CODE_DEFAULT_CATEGORIES,
    LocalCodingAgentRegistrationService as ClaudeCodeRegistrationService,
    bootstrap_local_coding_agent as bootstrap_claude_code,
    get_local_coding_agent_access_token as get_claude_code_access_token,
    get_local_coding_agent_status as get_claude_code_status,
    verify_stored_token,
)
