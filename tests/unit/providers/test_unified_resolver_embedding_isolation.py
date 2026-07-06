"""Regression tests for embedding-routing isolation in UnifiedModelResolver.

Pins the rule: an agent's chat model (stored in the legacy
``agent.provider`` / ``agent.model`` columns) MUST NEVER leak into a
non-text_generation capability lookup, even when the agent's chat
provider happens to match the resolver's requested provider.

The bug this guards against was observed live on 2026-05-23:
    EmbeddingService correctly resolved
    ``openrouter:qwen/qwen3-embedding-8b`` from
    ``capability_models.embedding``. The downstream
    ``LiteLLMUnified.embeddings()`` re-resolved with
    ``capability="embeddings"`` and the EmbeddingService caller's
    ``agent_id`` in scope. ``_get_agent_model``'s STEP 2 fallback then
    returned ``inclusionai/ling-2.6-flash`` (the agent's chat model)
    because ``agent.provider == "openrouter" == requested provider`` —
    capability was never checked. OpenRouter then rejected the call
    with ``Model inclusionai/ling-2.6-flash does not exist`` (it does
    exist as a chat model; it just isn't an embedding endpoint).

Two layered fixes are pinned here:
    1. ``_get_agent_model`` gates its STEP 2 legacy fallback to
       ``scope.capability == "text_generation"`` only (this file).
    2. ``LiteLLMUnified.embeddings()`` drops ``agent_id`` from the
       re-resolution scope so even mis-shaped agent config can't
       influence embedding routing through that path (pinned by the
       provider's embeddings test suite).
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from modules.providers.unified_model_resolver import (
    ModelResolutionScope,
    UnifiedModelResolver,
)


@pytest.fixture
def chat_agent_on_openrouter():
    """A typical chat agent: legacy columns set, no embedding override."""
    agent = MagicMock()
    agent.id = 42
    agent.provider = "openrouter"
    agent.model = "inclusionai/ling-2.6-flash"  # chat model, not embedding
    agent.settings = {}
    return agent


def _patch_session(agent):
    """Patch SessionLocal so ``_get_agent_model`` finds the given agent."""

    class _StubQuery:
        def __init__(self, result):
            self._result = result

        def filter(self, *_a, **_kw):
            return self

        def first(self):
            return self._result

    class _StubSession:
        def __init__(self, result):
            self._result = result

        def query(self, _model):
            return _StubQuery(self._result)

        def close(self):
            pass

    return patch(
        "modules.providers.unified_model_resolver.SessionLocal",
        lambda: _StubSession(agent),
    )


def test_chat_model_leaks_for_text_generation(chat_agent_on_openrouter):
    """Sanity: the legacy fallback DOES return the chat model for
    text_generation (so this isn't a "blanket-break the fallback" fix —
    the chat capability still relies on agent.provider/model columns)."""
    resolver = UnifiedModelResolver()
    scope = ModelResolutionScope(
        ecosystem_id=9,
        agent_id=42,
        capability="text_generation",
    )

    with _patch_session(chat_agent_on_openrouter):
        result = resolver._get_agent_model(scope, provider="openrouter")

    assert result == "inclusionai/ling-2.6-flash"


def test_chat_model_does_not_leak_for_embeddings(chat_agent_on_openrouter):
    """The regression: asking for embeddings on an agent whose chat
    happens to be on the same provider must NOT return the chat
    model. Returning None lets the resolver cascade to
    ``_get_ecosystem_default_model`` which reads
    ``model_config.embedding`` / ``capability_models.embedding``."""
    resolver = UnifiedModelResolver()
    scope = ModelResolutionScope(
        ecosystem_id=9,
        agent_id=42,
        capability="embeddings",
    )

    with _patch_session(chat_agent_on_openrouter):
        result = resolver._get_agent_model(scope, provider="openrouter")

    assert result is None, (
        "Agent's chat model leaked into the embedding path. "
        "_get_agent_model STEP 2 must gate on capability=text_generation."
    )


@pytest.mark.parametrize(
    "capability",
    ["embeddings", "embedding", "vision_analysis", "image_generation", "reasoning"],
)
def test_chat_model_does_not_leak_for_any_non_chat_capability(
    chat_agent_on_openrouter, capability
):
    """Every non-text_generation capability gets the same isolation —
    embeddings, embedding (singular), vision, image-gen, and reasoning
    each read from their own configuration source, not the agent's
    chat columns."""
    resolver = UnifiedModelResolver()
    scope = ModelResolutionScope(
        ecosystem_id=9,
        agent_id=42,
        capability=capability,
    )

    with _patch_session(chat_agent_on_openrouter):
        result = resolver._get_agent_model(scope, provider="openrouter")

    assert result is None, (
        f"Agent chat model leaked into capability={capability!r}. "
        f"Only text_generation should use the legacy agent.model column."
    )


def test_capability_specific_agent_config_still_wins():
    """STEP 1 (capability-specific agent.settings.model_config) is the
    intended escape hatch for agents that legitimately need a different
    embedding/vision/etc. model. That path is independent of the legacy
    columns and must still work after the STEP 2 gate."""
    agent = MagicMock()
    agent.id = 42
    agent.provider = "openrouter"
    agent.model = "inclusionai/ling-2.6-flash"
    agent.settings = {
        "model_config": {
            "embedding": {
                "provider": "openrouter",
                "model": "qwen/qwen3-embedding-8b",
            }
        }
    }

    resolver = UnifiedModelResolver()
    scope = ModelResolutionScope(
        ecosystem_id=9,
        agent_id=42,
        capability="embeddings",
    )

    with _patch_session(agent):
        result = resolver._get_agent_model(scope, provider="openrouter")

    assert result == "qwen/qwen3-embedding-8b"
