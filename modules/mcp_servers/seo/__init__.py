"""
SEO MCP Server

Tool surface for agents to create/update standardized SEO metadata for public /discover/* pages.
Primary consumer: Summarizer agent (asynchronous post-summary hooks).
"""

from .server import SEOServer

__all__ = ["SEOServer"]
