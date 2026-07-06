"""
A2A Protocol (Agent-to-Agent) Implementation

Google/Linux Foundation standard for agent-to-agent communication.
https://a2a-protocol.org/

This module provides:
- Agent Card generation and serving (/.well-known/agent.json)
- A2A task execution via JSON-RPC 2.0 (/a2a/v1/)
- SSE streaming for task updates
- Protocol version negotiation
"""

from modules.protocols.a2a.models import (
    A2AAgentCard,
    A2ASkill,
    A2ACapabilities,
    A2ASupportedInterface,
    A2AProvider,
    A2ASecurityScheme,
    A2ASignature,
)
from modules.protocols.a2a.generator import A2ACardGenerator
from modules.protocols.a2a.task_executor import A2ATaskExecutor

__all__ = [
    # Models
    "A2AAgentCard",
    "A2ASkill",
    "A2ACapabilities",
    "A2ASupportedInterface",
    "A2AProvider",
    "A2ASecurityScheme",
    "A2ASignature",
    # Generator
    "A2ACardGenerator",
    # Task Executor
    "A2ATaskExecutor",
]
