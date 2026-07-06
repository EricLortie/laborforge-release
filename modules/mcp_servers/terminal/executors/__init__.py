"""
Terminal Executors - Tiered Execution Architecture

Provides multiple execution backends for terminal commands:

Tier 1: DirectExecutor
  - Simple subprocess execution
  - For quick, trusted commands
  - Lowest latency, no isolation

Tier 2: ClaudeCodeExecutor
  - Invokes Claude Code CLI for complex tasks
  - Natural language → code → execution
  - Best for development workflows

Tier 3: E2BSandboxExecutor
  - Firecracker microVM isolation via E2B
  - For untrusted or agent-generated code
  - Maximum security, higher latency

The ExecutorRouter automatically selects the appropriate tier
based on command classification, risk score, and task complexity.
"""

from modules.mcp_servers.terminal.executors.base import (
    BaseExecutor,
    ExecutionRequest,
    ExecutionResult,
    ExecutionTier,
)
from modules.mcp_servers.terminal.executors.direct import DirectExecutor
from modules.mcp_servers.terminal.executors.claude_code import ClaudeCodeExecutor
from modules.mcp_servers.terminal.executors.e2b_sandbox import E2BSandboxExecutor
from modules.mcp_servers.terminal.executors.router import ExecutorRouter

__all__ = [
    "BaseExecutor",
    "ExecutionRequest",
    "ExecutionResult",
    "ExecutionTier",
    "DirectExecutor",
    "ClaudeCodeExecutor",
    "E2BSandboxExecutor",
    "ExecutorRouter",
]
