"""
External Agent Providers

This module provides integration with external agent runtimes and services
that communicate via the A2A (Agent-to-Agent) protocol.

Provider Types:
- A2A_NATIVE: Direct A2A protocol (federation, cloud providers)
- LOCAL_RUNTIME: Local container (OpenClaw)
- MANAGED_SERVICE: Cloud API (ElevenLabs)
- FRAMEWORK: SDK-based (Claude Agent SDK)
"""

from modules.providers.external_agents.types import ExternalAgentProviderType
from modules.providers.external_agents.registry import (
    ExternalAgentRegistry,
    get_external_agent_client,
)

__all__ = [
    "ExternalAgentProviderType",
    "ExternalAgentRegistry",
    "get_external_agent_client",
]
