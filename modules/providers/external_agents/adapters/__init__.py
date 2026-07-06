"""
External Agent Protocol Adapters

Adapters translate between A2A protocol and provider-native protocols
for providers that don't natively support A2A.
"""

from modules.providers.external_agents.adapters.base import A2AAdapter
from modules.providers.external_agents.adapters.coding_agent import (
    CodingAgentAdapter,
    get_coding_agent_adapter,
)

__all__ = [
    "A2AAdapter",
    "CodingAgentAdapter",
    "get_coding_agent_adapter",
]
