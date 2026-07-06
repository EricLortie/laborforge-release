"""
Memory Provider Package

Provides a provider abstraction for agent memory storage, enabling ecosystems
to choose between native PostgreSQL, Mem0, or future providers.

Usage:
    from modules.providers.memory import get_memory_provider

    provider = get_memory_provider(db, ecosystem_id)
    provider.put(namespace, memory_id, {"text": "content", "importance": 0.8})
    results = provider.search(namespace, "query", limit=5)
"""

from modules.providers.memory.base import (
    BaseMemoryProvider,
    MemoryItem,
    SearchResult,
)
from modules.providers.memory.factory import (
    MemoryProviderFactory,
    get_memory_provider,
)

__all__ = [
    "BaseMemoryProvider",
    "MemoryItem",
    "SearchResult",
    "MemoryProviderFactory",
    "get_memory_provider",
]
