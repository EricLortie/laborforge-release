"""
Search Provider System

Unified search and web extraction provider architecture.
Provides consistent interface for web search, content extraction,
and web scraping across multiple providers (API-based, MCP servers, self-hosted).
"""

from .base import (
    BaseSearchProvider,
    SearchResult,
    SearchResponse,
    ExtractionResult
)
from .registry import SearchProviderRegistry, get_search_provider_registry

__all__ = [
    "BaseSearchProvider",
    "SearchResult",
    "SearchResponse",
    "ExtractionResult",
    "SearchProviderRegistry",
    "get_search_provider_registry",
]



