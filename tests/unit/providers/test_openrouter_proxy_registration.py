"""Tests for OpenRouter cross-provider model registration.

When OpenRouter sync ingests a proxied model like ``deepseek/deepseek-chat``,
``_register_proxied_model_for_underlying_provider`` mirrors that into the
underlying provider's catalog (``provider="deepseek"`` /
``model_name="deepseek-chat"``). Without this mirror, operators picking
"DeepSeek" in the model dropdown only see whatever was YAML-seeded at app
startup, and the V4 lineup that OpenRouter is currently proxying never
shows up under the DeepSeek heading.

Precedence rules pinned here:

- ``data_source="provider_api"`` (native sync from the upstream's own
  /v1/models) ALWAYS wins. We never clobber a native row.
- ``data_source="openrouter_proxy"`` (rows we own) get refreshed from OR.
- ``data_source`` in {"curated" (YAML seed), "litellm", "manual"} gets
  overwritten and re-marked as openrouter_proxy.
- Missing row gets created with data_source=openrouter_proxy.

Plus edge cases: bare model id (no slash), openrouter-internal models
(``openrouter/auto``), negative-sentinel pricing.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

import pytest

from modules.providers.model_metadata import (
    _register_proxied_model_for_underlying_provider,
)


class _FakeRowQuery:
    def __init__(self, result):
        self._result = result

    def filter(self, *_args, **_kwargs):
        return self

    def first(self):
        return self._result


class _FakeDB:
    def __init__(self, existing_row=None):
        self.existing_row = existing_row
        self.added = []

    def query(self, _model):
        return _FakeRowQuery(self.existing_row)

    def add(self, obj):
        self.added.append(obj)


# OpenRouter's /models payload shape (the bits we read).
_DEEPSEEK_V4_PRO_OR_DATA = {
    "id": "deepseek/deepseek-v4-pro",
    "name": "DeepSeek V4 Pro",
    "description": "Reasoning model with 1M context",
    "context_length": 1_000_000,
    "pricing": {"prompt": "0.00000174", "completion": "0.00000348"},
    "supports_function_calling": False,
    "supports_streaming": True,
}


# ---------------------------------------------------------------------------
# Create path
# ---------------------------------------------------------------------------

def test_creates_underlying_row_when_missing():
    db = _FakeDB(existing_row=None)
    wrote = _register_proxied_model_for_underlying_provider(db, _DEEPSEEK_V4_PRO_OR_DATA)
    assert wrote is True
    assert len(db.added) == 1
    row = db.added[0]
    assert row.provider == "deepseek"
    assert row.model_name == "deepseek-v4-pro"
    assert row.model_id == "deepseek/deepseek-v4-pro"
    assert row.data_source == "openrouter_proxy"
    # OpenRouter pricing is per-token strings; we convert to per-1M USD.
    assert float(row.input_price_per_1m_tokens) == pytest.approx(1.74)
    assert float(row.output_price_per_1m_tokens) == pytest.approx(3.48)
    assert row.context_window == 1_000_000
    assert row.supports_function_calling is False
    assert row.is_available is True
    assert row.is_deprecated is False


# ---------------------------------------------------------------------------
# Update paths — precedence by data_source
# ---------------------------------------------------------------------------

def test_skips_when_existing_row_is_native_provider_api():
    """A native sync from DeepSeek's own /v1/models must never be clobbered."""
    native_row = SimpleNamespace(
        data_source="provider_api",
        input_price_per_1m_tokens=0.99,
        output_price_per_1m_tokens=1.99,
        context_window=64_000,
        supports_function_calling=True,
        supports_streaming=True,
        is_available=True,
        is_deprecated=False,
        deprecation_date=None,
        verification_method="api_sync",
        last_verified=None,
        verified_by="native",
    )
    db = _FakeDB(existing_row=native_row)
    wrote = _register_proxied_model_for_underlying_provider(db, _DEEPSEEK_V4_PRO_OR_DATA)
    assert wrote is False
    # Native data is untouched.
    assert native_row.input_price_per_1m_tokens == 0.99
    assert native_row.context_window == 64_000


def test_refreshes_when_existing_row_is_openrouter_proxy():
    proxy_row = SimpleNamespace(
        data_source="openrouter_proxy",
        input_price_per_1m_tokens=2.50,  # stale
        output_price_per_1m_tokens=5.00,  # stale
        input_price_per_1k_tokens=None,
        output_price_per_1k_tokens=None,
        context_window=128_000,  # stale
        supports_function_calling=True,
        supports_streaming=True,
        is_available=True,
        is_deprecated=False,
        deprecation_date=None,
        verification_method=None,
        last_verified=None,
        verified_by=None,
    )
    db = _FakeDB(existing_row=proxy_row)
    wrote = _register_proxied_model_for_underlying_provider(db, _DEEPSEEK_V4_PRO_OR_DATA)
    assert wrote is True
    # Refreshed from OR snapshot.
    assert float(proxy_row.input_price_per_1m_tokens) == pytest.approx(1.74)
    assert float(proxy_row.output_price_per_1m_tokens) == pytest.approx(3.48)
    assert proxy_row.context_window == 1_000_000
    assert proxy_row.supports_function_calling is False
    assert proxy_row.last_verified is not None


@pytest.mark.parametrize("stale_source", ["curated", "litellm", "manual"])
def test_overwrites_stale_yaml_or_litellm_seeded_row(stale_source):
    """YAML seed and LiteLLM static data are both staler than OpenRouter live."""
    seeded_row = SimpleNamespace(
        data_source=stale_source,
        input_price_per_1m_tokens=0.55,  # stale Jan-2026 deepseek-reasoner number
        output_price_per_1m_tokens=2.19,
        input_price_per_1k_tokens=None,
        output_price_per_1k_tokens=None,
        context_window=64_000,
        supports_function_calling=True,
        supports_streaming=True,
        is_available=True,
        is_deprecated=False,
        deprecation_date=None,
        verification_method=None,
        last_verified=None,
        verified_by=None,
    )
    db = _FakeDB(existing_row=seeded_row)
    wrote = _register_proxied_model_for_underlying_provider(db, _DEEPSEEK_V4_PRO_OR_DATA)
    assert wrote is True
    assert seeded_row.data_source == "openrouter_proxy"
    assert float(seeded_row.input_price_per_1m_tokens) == pytest.approx(1.74)


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

def test_skips_bare_model_id_without_vendor_prefix():
    """OpenRouter's own router-style 'auto' has no slash; nothing to mirror."""
    db = _FakeDB()
    wrote = _register_proxied_model_for_underlying_provider(
        db, {"id": "auto", "pricing": {"prompt": "0.00001", "completion": "0.00002"}}
    )
    assert wrote is False
    assert db.added == []


def test_skips_openrouter_internal_models():
    """`openrouter/auto` is a meta-router, not a real upstream model."""
    db = _FakeDB()
    wrote = _register_proxied_model_for_underlying_provider(
        db, {"id": "openrouter/auto", "pricing": {"prompt": "0", "completion": "0"}}
    )
    assert wrote is False
    assert db.added == []


def test_handles_negative_sentinel_pricing():
    """OpenRouter returns -1 to mean 'no pricing available'. Don't blow up."""
    payload = dict(_DEEPSEEK_V4_PRO_OR_DATA)
    payload["pricing"] = {"prompt": "-1", "completion": "-1"}
    db = _FakeDB(existing_row=None)
    wrote = _register_proxied_model_for_underlying_provider(db, payload)
    assert wrote is True
    row = db.added[0]
    assert row.input_price_per_1m_tokens is None
    assert row.output_price_per_1m_tokens is None
