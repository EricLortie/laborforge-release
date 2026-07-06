"""
Skill Registry Adapters

Implementations for fetching skills from external registries.
Each adapter transforms registry-specific formats to the common
ExternalSkillContent format.
"""

from .clawhub import ClawHubAdapter
from .mcp_registry import MCPRegistryAdapter

__all__ = [
    "ClawHubAdapter",
    "MCPRegistryAdapter",
]
