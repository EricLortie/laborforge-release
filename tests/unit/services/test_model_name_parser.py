"""Unit tests for the canonical model-name parser.

The load-bearing case is the Ollama "model:tag" form. A naive ``split(":")[-1]``
collapses ``ollama:qwen3:8b`` to ``8b`` — a model the provider 404s on, which
scored local-model health critical and spuriously degraded every local-mode
ecosystem during a full seed. ``parse_provider_model`` must split on the FIRST
colon only, preserving the tag. This pins that contract.
"""

from __future__ import annotations

import pytest

from modules.services.model_name_parser import parse_provider_model


@pytest.mark.parametrize(
    "value,expected",
    [
        # Ollama "provider:model:tag" — the regression: tag must survive.
        ("ollama:qwen3:8b", ("ollama", "qwen3:8b")),
        ("ollama:bge-m3", ("ollama", "bge-m3")),
        ("ollama:gemma3:4b", ("ollama", "gemma3:4b")),
        ("ollama:gemma3:12b-it-qat:latest", ("ollama", "gemma3:12b-it-qat:latest")),
        # Cloud colon form with a nested slash model — slash is preserved.
        ("openrouter:anthropic/claude-sonnet-4", ("openrouter", "anthropic/claude-sonnet-4")),
        # LiteLLM slash form.
        ("openrouter/google/gemini-2.5", ("openrouter", "google/gemini-2.5")),
        # Bare model name — no provider prefix, no separator.
        ("gpt-4o", ("", "gpt-4o")),
    ],
)
def test_parse_provider_model_preserves_tags(value, expected):
    assert parse_provider_model(value) == expected


def test_ollama_tag_is_not_collapsed_to_bare_tag():
    """The exact bug: the model half must be the full ``qwen3:8b``, never ``8b``."""
    _, model = parse_provider_model("ollama:qwen3:8b")
    assert model == "qwen3:8b"
    assert model != "8b"


def test_empty_and_none_are_safe():
    assert parse_provider_model("") == ("", "")
    assert parse_provider_model(None) == ("", "")  # type: ignore[arg-type]
