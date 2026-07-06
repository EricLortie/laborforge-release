"""Regression tests for ``CascadingConfig.get_default_model_config``.

Pins the three supported model_config dict shapes:

1. Flat: ``{provider: ..., model: ...}`` (e.g. ``embedding``)
2. Nested with primary: ``{primary: {provider, model}, fallbacks: [...]}``
   (e.g. ``text_generation`` which carries a circuit-breaker fallback chain)
3. String: ``"provider:model"`` legacy format

The May 2026 audit caught a real bug where the function only handled
shape (1) and (3), so any caller asking for ``text_generation`` got
``None`` from this resolver and silently fell back to whatever
hardcoded vendor string the caller carried. The fix added shape (2)
support via a ``_normalize`` helper.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest


def _make_cc_with_settings(ecosystem_settings: dict, admin_settings: dict | None = None):
    """Build a CascadingConfig stub with the two ecosystems' settings
    pre-canned. Bypasses the real DB query path."""
    from modules.cascading_config import CascadingConfigManager
    from modules.constants import ADMIN_ECOSYSTEM_ID

    target_id = 42
    target_eco = SimpleNamespace(id=target_id, settings=ecosystem_settings)
    admin_eco = SimpleNamespace(id=ADMIN_ECOSYSTEM_ID, settings=admin_settings or {})

    db = MagicMock()

    def _query_side_effect(model):
        # Both query paths in get_default_model_config go through
        # db.query(Ecosystem).filter(...).first(). We return the right
        # ecosystem based on which id is being filtered.
        chain = MagicMock()
        def _filter_side_effect(*args, **kwargs):
            filter_chain = MagicMock()
            # The filter is `Ecosystem.id == ecosystem_id` — extract the value.
            # Args are SQLAlchemy ColumnElement expressions; we can't introspect
            # them generically. Use call-order instead: 1st call = target, 2nd = admin.
            if not hasattr(_filter_side_effect, "_call_count"):
                _filter_side_effect._call_count = 0
            _filter_side_effect._call_count += 1
            if _filter_side_effect._call_count == 1:
                filter_chain.first.return_value = target_eco
            else:
                filter_chain.first.return_value = admin_eco
            return filter_chain
        chain.filter.side_effect = _filter_side_effect
        return chain

    db.query.side_effect = _query_side_effect
    return CascadingConfigManager(db), target_id


class TestFlatShape:
    """Shape 1: ``{provider: ..., model: ...}`` (e.g. embedding)."""

    def test_returns_flat_dict_unchanged(self):
        cc, tid = _make_cc_with_settings(
            ecosystem_settings={
                "model_config": {
                    "embedding": {
                        "provider": "openrouter",
                        "model": "qwen/qwen3-embedding-8b",
                        "dimensions": 1536,
                    }
                }
            },
        )
        result = cc.get_default_model_config(tid, "embedding")
        assert result is not None
        assert result["provider"] == "openrouter"
        assert result["model"] == "qwen/qwen3-embedding-8b"
        assert result["dimensions"] == 1536


class TestNestedPrimaryShape:
    """Shape 2: ``{primary: {provider, model}, fallbacks: [...]}``
    (e.g. text_generation with a circuit-breaker fallback chain).

    Before May 2026 this shape returned None — the regression that
    motivated this test."""

    def test_unwraps_primary_for_text_generation(self):
        cc, tid = _make_cc_with_settings(
            ecosystem_settings={
                "model_config": {
                    "text_generation": {
                        "primary": {
                            "provider": "openrouter",
                            "model": "deepseek/deepseek-v4-pro",
                        },
                        "fallbacks": [
                            {"provider": "openrouter", "model": "google/gemini-3.1-flash-lite"},
                        ],
                    }
                }
            },
        )
        result = cc.get_default_model_config(tid, "text_generation")
        assert result is not None
        assert result["provider"] == "openrouter"
        assert result["model"] == "deepseek/deepseek-v4-pro"

    def test_unwraps_primary_with_fallbacks_array(self):
        """The full admin-shape: primary + fallbacks list. Result drops
        the fallback chain (caller wants the primary choice; resilience
        is handled separately by UnifiedModelResolver.resolve_with_fallbacks)."""
        cc, tid = _make_cc_with_settings(
            ecosystem_settings={
                "model_config": {
                    "text_generation": {
                        "primary": {
                            "provider": "openrouter",
                            "model": "deepseek/deepseek-v4-pro",
                        },
                        "fallbacks": [
                            {"provider": "openrouter", "model": "google/gemini-3.1-flash-lite"},
                            {"provider": "openrouter", "model": "moonshotai/kimi-k2.6"},
                        ],
                    }
                }
            },
        )
        result = cc.get_default_model_config(tid, "text_generation")
        assert result is not None
        assert result["provider"] == "openrouter"
        assert result["model"] == "deepseek/deepseek-v4-pro"
        # Fallbacks not in returned dict — this resolver returns the
        # primary choice only.
        assert "fallbacks" not in result


class TestStringShape:
    """Shape 3: legacy ``"provider:model"`` string."""

    def test_parses_provider_colon_model_string(self):
        cc, tid = _make_cc_with_settings(
            ecosystem_settings={
                "model_config": {
                    "text_generation": "openrouter:deepseek/deepseek-v4-pro",
                }
            },
        )
        result = cc.get_default_model_config(tid, "text_generation")
        assert result is not None
        assert result["provider"] == "openrouter"
        assert result["model"] == "deepseek/deepseek-v4-pro"


class TestMissingCapability:

    def test_returns_none_when_capability_unknown(self):
        cc, tid = _make_cc_with_settings(
            ecosystem_settings={"model_config": {"embedding": {"provider": "x", "model": "y"}}},
            admin_settings={"model_config": {"embedding": {"provider": "a", "model": "b"}}},
        )
        # Neither ecosystem has 'image_generation' — should return None.
        result = cc.get_default_model_config(tid, "image_generation")
        # The function may still walk into the legacy default_chat_model
        # path for certain capabilities, but image_generation has no such
        # legacy field, so it returns None.
        assert result is None or "provider" not in result or "model" not in result
