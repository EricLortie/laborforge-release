"""
Vision MCP Server Package

Provides image analysis capabilities using vision-capable LLMs.
Tools include image analysis, OCR, descriptions, document analysis, and chart extraction.
"""

from .server import VisionServer

__all__ = ["VisionServer"]
