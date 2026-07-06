"""
Capability Registry System

Provides unified discovery and management of capabilities across
MCP servers and traditional providers.
"""

from modules.capabilities.video_generation import (
    VideoCapabilityRegistry,
    get_video_capability_registry
)

__all__ = [
    'VideoCapabilityRegistry',
    'get_video_capability_registry',
]


