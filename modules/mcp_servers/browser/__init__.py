"""
Browser MCP Server

Unified browser automation interface supporting multiple backends:
- Playwright (local, free)
- Browserbase (cloud, with anti-detect and CAPTCHA solving)
"""

from .server import BrowserServer

__all__ = ["BrowserServer"]
