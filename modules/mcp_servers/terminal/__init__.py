"""
Terminal MCP Server

Autonomous terminal command execution for AI agents with guardrails
for catastrophic command prevention.

Design Philosophy:
- Agents are autonomous by default
- Guardrails prevent catastrophic mistakes (rm -rf /, dd to disk, etc.)
- All commands are audited for post-hoc review
- Rollback is prioritized over prevention
"""

from modules.mcp_servers.terminal.server import TerminalServer
from modules.mcp_servers.terminal.policy_engine import PolicyEngine

__all__ = ["TerminalServer", "PolicyEngine"]
