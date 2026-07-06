"""Unit tests for `_split_provider_model` canonicalization.

The cost-callback's job is to extract a stable ``(provider, model)`` tuple
from LiteLLM's response so the cost recorder writes records keyed the
same way the pricing catalog is keyed. Before the fix:

- LiteLLM set ``custom_llm_provider="ollama_chat"`` for tool-capable ollama
- The extractor returned that string verbatim
- The cost recorder wrote ``provider='ollama_chat'`` to unified_cost_records
- The pricing lookup queried ``ProviderModel.provider == 'ollama_chat'``,
  found nothing (catalog row is ``provider='ollama'``), and bucketed
  the record as ``pricing_status='unknown'``

After the fix the extractor canonicalizes via ``canonical_provider_name``
before returning, so all four storage paths see ``ollama``.
"""

from __future__ import annotations

import pytest

from modules.providers.litellm_cost_callback import (
    _split_provider_model,
)


# ---------------------------------------------------------------------------
# Path 1/2: trust LiteLLM's `custom_llm_provider`
# ---------------------------------------------------------------------------


def test_ollama_chat_via_hidden_params_canonicalized():
    """The 2026-05-12 fix path: LiteLLM emits `ollama_chat`, we store `ollama`."""
    provider, model = _split_provider_model(
        kwargs={"model": "ollama_chat/qwen2.5:14b"},
        response_obj=None,
        hidden_params={"custom_llm_provider": "ollama_chat"},
    )
    assert provider == "ollama"
    assert model == "qwen2.5:14b"


def test_ollama_chat_via_kwargs_canonicalized():
    """Same path but `custom_llm_provider` arrives via kwargs instead of hidden."""
    provider, model = _split_provider_model(
        kwargs={
            "model": "ollama_chat/qwen2.5:14b",
            "custom_llm_provider": "ollama_chat",
        },
        response_obj=None,
        hidden_params={},
    )
    assert provider == "ollama"
    assert model == "qwen2.5:14b"


def test_legacy_ollama_route_unchanged():
    """Legacy ``ollama/`` prefix keeps stripping correctly."""
    provider, model = _split_provider_model(
        kwargs={"model": "ollama/qwen2.5:14b"},
        response_obj=None,
        hidden_params={"custom_llm_provider": "ollama"},
    )
    assert provider == "ollama"
    assert model == "qwen2.5:14b"


def test_openrouter_sub_vendor_path_still_works():
    """Regression: the openrouter <sub-vendor>/<sub-model> path must keep working.

    OpenRouter emits ``custom_llm_provider='openrouter'`` while the model
    string is ``deepseek/deepseek-v4-flash`` — stripping the leading
    ``deepseek/`` would corrupt the catalog key. The earlier prefix-equal
    check is what guards this; my fix preserves that.
    """
    provider, model = _split_provider_model(
        kwargs={"model": "deepseek/deepseek-v4-flash"},
        response_obj=None,
        hidden_params={"custom_llm_provider": "openrouter"},
    )
    assert provider == "openrouter"
    assert model == "deepseek/deepseek-v4-flash"  # NOT stripped


# ---------------------------------------------------------------------------
# Path 3: fall back to "<provider>/<model>" prefix
# ---------------------------------------------------------------------------


def test_ollama_chat_prefix_only_canonicalized():
    """No custom_llm_provider available — just the model string with a prefix."""
    provider, model = _split_provider_model(
        kwargs={"model": "ollama_chat/qwen2.5:14b"},
        response_obj=None,
        hidden_params={},
    )
    assert provider == "ollama"
    assert model == "qwen2.5:14b"


def test_unknown_prefix_passes_through():
    provider, model = _split_provider_model(
        kwargs={"model": "new_provider_v3/some-model"},
        response_obj=None,
        hidden_params={},
    )
    assert provider == "new_provider_v3"
    assert model == "some-model"


# ---------------------------------------------------------------------------
# Path 4: honest unknown
# ---------------------------------------------------------------------------


def test_unprefixed_model_with_no_provider_is_unknown():
    provider, model = _split_provider_model(
        kwargs={"model": "some-model"},
        response_obj=None,
        hidden_params={},
    )
    assert provider == "unknown"
    assert model == "some-model"
