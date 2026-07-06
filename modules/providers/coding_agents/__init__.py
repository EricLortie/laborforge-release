"""
Coding Agent Provider Abstraction

Provides a unified interface for AI coding agents (Claude Code, Cursor, Aider, etc.)
with pluggable backend support.
"""

from modules.providers.coding_agents.base import (
    BaseCodingAgentBackend,
    CodingAgentConfig,
    CodingTask,
    CodingTaskResult,
    CodingCapability,
)
from modules.providers.coding_agents.factory import (
    get_coding_agent_backend,
    get_available_backends,
    register_backend,
)

__all__ = [
    "BaseCodingAgentBackend",
    "CodingAgentConfig",
    "CodingTask",
    "CodingTaskResult",
    "CodingCapability",
    "get_coding_agent_backend",
    "get_available_backends",
    "register_backend",
]
