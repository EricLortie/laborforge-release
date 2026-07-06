"""Unit tests for OpenRouter extended-pricing extraction.

Covers ``_extract_extended_openrouter_pricing`` — the helper that pulls the
cache-tier and per-image pricing fields the main sync loop historically
dropped (``input_cache_read``, ``input_cache_write``, ``image``). Populating
these is what lets ``UnifiedCostService`` route cache_read tokens to the cheap
cache rate (instead of full input rate + ``estimated`` status) and gives
vision calls a per-image catalog price.
"""

import pytest

from modules.providers.model_metadata import _extract_extended_openrouter_pricing


def test_extract_cache_and_image_pricing_converts_units():
    """Token rates convert per-token → per-1M; per-image passes through raw."""
    pricing = {
        # prompt/completion are handled by the main loop, not this helper.
        "prompt": "0.0000005",
        "completion": "0.000003",
        "input_cache_read": "0.000000125",   # × 1e6 → 0.125 / 1M
        "input_cache_write": "0.000000625",  # × 1e6 → 0.625 / 1M
        "image": "0.002",                     # raw per-image USD
    }

    out = _extract_extended_openrouter_pricing(pricing)

    assert out["cache_read_input_price_per_1m_tokens"] == pytest.approx(0.125)
    assert out["cache_write_input_price_per_1m_tokens"] == pytest.approx(0.625)
    assert out["image_input_price"] == pytest.approx(0.002)
    # The helper owns ONLY the extended fields — prompt/completion stay with
    # the main sync loop so we don't double-map them.
    assert "input_price_per_1m_tokens" not in out
    assert "output_price_per_1m_tokens" not in out


def test_extract_returns_only_present_keys():
    """Missing fields are omitted, never written as None (which would clobber)."""
    out = _extract_extended_openrouter_pricing({"input_cache_read": "0.000001"})

    assert set(out.keys()) == {"cache_read_input_price_per_1m_tokens"}
    assert out["cache_read_input_price_per_1m_tokens"] == pytest.approx(1.0)


def test_extract_skips_negative_sentinels_and_garbage():
    """OpenRouter uses -1 for 'no price'; unparseable strings are skipped."""
    out = _extract_extended_openrouter_pricing(
        {"input_cache_read": "-1", "input_cache_write": "n/a", "image": "-1"}
    )
    assert out == {}


def test_extract_tolerates_non_dict_and_empty():
    assert _extract_extended_openrouter_pricing(None) == {}
    assert _extract_extended_openrouter_pricing({}) == {}
    assert _extract_extended_openrouter_pricing("not-a-dict") == {}


def test_extract_handles_numeric_values_not_just_strings():
    """OpenRouter returns strings, but tolerate numbers if the shape changes."""
    out = _extract_extended_openrouter_pricing(
        {"input_cache_read": 0.000001, "image": 0.0015}
    )
    assert out["cache_read_input_price_per_1m_tokens"] == pytest.approx(1.0)
    assert out["image_input_price"] == pytest.approx(0.0015)
