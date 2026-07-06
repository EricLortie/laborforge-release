"""
Video Editing Module

Provider-agnostic video editing integration supporting multiple NLEs:
- DaVinci Resolve (via MCP server)
- Premiere Pro (via CEP/UXP - future)
- Final Cut Pro (via AppleScript - future)

Architecture:
- types.py: Generic data classes (Project, Timeline, Clip, etc.)
- base.py: Abstract VideoEditingProvider interface
- factory.py: Provider instantiation
- davinci_provider.py: DaVinci Resolve implementation
"""

from modules.video_editing.types import (
    VideoEditingCapability,
    ProviderInfo,
    Project,
    Timeline,
    Clip,
    Effect,
    ColorCorrection,
    Marker,
    RenderSettings,
    RenderJob,
    RenderStatus,
    TrackType,
    MarkerColor,
    MediaItem,
    Transition,
    RenderPreset,
)
from modules.video_editing.base import VideoEditingProvider
from modules.video_editing.factory import VideoEditingProviderFactory

__all__ = [
    # Types
    "VideoEditingCapability",
    "ProviderInfo",
    "Project",
    "Timeline",
    "Clip",
    "Effect",
    "ColorCorrection",
    "Marker",
    "RenderSettings",
    "RenderJob",
    "RenderStatus",
    "TrackType",
    "MarkerColor",
    "MediaItem",
    "Transition",
    "RenderPreset",
    # Base
    "VideoEditingProvider",
    # Factory
    "VideoEditingProviderFactory",
]
