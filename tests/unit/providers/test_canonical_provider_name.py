"""Unit tests for `canonical_provider_name`.

This helper exists to keep cost records, pricing lookups, and integrity
checks sharing one provider key per actual provider. The motivating case
was 2026-05-12: LiteLLM dispatched tool-capable ollama calls through the
``custom_llm_provider="ollama_chat"`` route, the cost callback stored
``provider="ollama_chat"`` on each record, and the ProviderModel pricing
catalog (keyed ``provider="ollama"``) didn't match. Result: 101 cost
records sat at ``pricing_status='unknown'`` despite the catalog having
the (zero) price right there. The integrity check kept counting them.

These tests pin:

- ``ollama_chat`` canonicalizes to ``ollama``
- Other known LiteLLM/proxy routing variants behave the same
- Unknown inputs pass through unchanged (never coerce to a default —
  silent misattribution is worse than honest "unknown")
- Empty / None inputs return empty string
"""

from __future__ import annotations

import pytest

from modules.providers.normalize_decision import canonical_provider_name


# ---------------------------------------------------------------------------
# Headline case — the 2026-05-12 bug
# ---------------------------------------------------------------------------


def test_ollama_chat_canonicalizes_to_ollama():
    assert canonical_provider_name("ollama_chat") == "ollama"


def test_ollama_chat_uppercase_input_is_normalized_too():
    """Inputs come from LiteLLM/agent config/YAML — case-insensitive intake."""
    assert canonical_provider_name("OLLAMA_CHAT") == "ollama"
    assert canonical_provider_name(" Ollama_Chat ") == "ollama"


def test_already_canonical_passes_through():
    assert canonical_provider_name("ollama") == "ollama"
    assert canonical_provider_name("openai") == "openai"
    assert canonical_provider_name("anthropic") == "anthropic"


# ---------------------------------------------------------------------------
# Other known aliases
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "alias, canonical",
    [
        ("vertex", "vertex_ai"),
        ("google_vertex_ai", "vertex_ai"),
        ("google-vertex-ai", "vertex_ai"),
        ("vertex_ai_gemini", "vertex_ai"),
        ("hf", "huggingface"),
    ],
)
def test_known_aliases(alias: str, canonical: str):
    assert canonical_provider_name(alias) == canonical


# ---------------------------------------------------------------------------
# Pass-through behavior
# ---------------------------------------------------------------------------


def test_unknown_provider_passes_through_unchanged():
    """Honest unknown beats biased default — mis-attribution is the worst case."""
    assert canonical_provider_name("some_new_provider_2027") == "some_new_provider_2027"


def test_unknown_provider_is_still_lowercased():
    """Pass-through normalizes case so storage keys stay stable."""
    assert canonical_provider_name("Anthropic-XL") == "anthropic-xl"


# ---------------------------------------------------------------------------
# Defensive edge cases
# ---------------------------------------------------------------------------


def test_none_returns_empty_string():
    assert canonical_provider_name(None) == ""


def test_empty_returns_empty_string():
    assert canonical_provider_name("") == ""
    assert canonical_provider_name("   ") == ""


def test_non_string_input_is_coerced():
    """Defensive — some callers may pass an Enum or other non-string."""
    class Stringy:
        def __str__(self):
            return "ollama_chat"

    assert canonical_provider_name(Stringy()) == "ollama"  # type: ignore[arg-type]
