"""Unit tests for TCPA window resolution through the cascading config.

The cascade order is ecosystem.settings → admin.settings → library
defaults. Tests verify each level + the failure-degrades-to-default
behavior when the cascade lookup raises.
"""

from __future__ import annotations

from datetime import datetime, time, timezone
from unittest.mock import MagicMock, patch

import pytest

from modules.comms.instrumented_send import _load_tcpa_windows_from_cascade


def test_returns_none_when_cascade_returns_none():
    """No tenant override AND no admin default → None → caller falls
    through to library default."""
    mock_db = MagicMock()
    with patch(
        "modules.cascading_config.CascadingConfigManager"
    ) as MockCascade:
        MockCascade.return_value.get_setting.return_value = None
        result = _load_tcpa_windows_from_cascade(mock_db, ecosystem_id=42)
    assert result is None


def test_returns_admin_default_when_tenant_has_no_override():
    """Cascade resolves to admin's setting when tenant doesn't override."""
    admin_default = {"default": {"start": "08:00", "end": "21:00"}}
    mock_db = MagicMock()
    with patch(
        "modules.cascading_config.CascadingConfigManager"
    ) as MockCascade:
        MockCascade.return_value.get_setting.return_value = admin_default
        result = _load_tcpa_windows_from_cascade(mock_db, ecosystem_id=42)
    assert result == admin_default


def test_returns_tenant_override_when_present():
    """Cascade returns the tenant's value (the cascade itself enforces
    ecosystem-first; this test verifies our wrapper honors whatever it
    gets back)."""
    tenant_value = {
        "default": {"start": "09:00", "end": "20:00"},
        "voice": {"start": "10:00", "end": "19:00"},
    }
    mock_db = MagicMock()
    with patch(
        "modules.cascading_config.CascadingConfigManager"
    ) as MockCascade:
        MockCascade.return_value.get_setting.return_value = tenant_value
        result = _load_tcpa_windows_from_cascade(mock_db, ecosystem_id=42)
    assert result == tenant_value


def test_returns_none_on_cascade_exception():
    """Cascade lookup failure (DB closed mid-request, etc.) returns None
    rather than raising — TCPA enforcement degrades gracefully to library
    default rather than blowing up the send."""
    mock_db = MagicMock()
    with patch(
        "modules.cascading_config.CascadingConfigManager"
    ) as MockCascade:
        MockCascade.return_value.get_setting.side_effect = RuntimeError("db gone")
        result = _load_tcpa_windows_from_cascade(mock_db, ecosystem_id=42)
    assert result is None


def test_returns_none_on_corrupt_non_dict_value():
    """If somehow the setting got stored as a string / int / list (corrupt
    data), we ignore it and fall back to library default — better than
    crashing the send path."""
    mock_db = MagicMock()
    with patch(
        "modules.cascading_config.CascadingConfigManager"
    ) as MockCascade:
        MockCascade.return_value.get_setting.return_value = "not-a-dict"
        result = _load_tcpa_windows_from_cascade(mock_db, ecosystem_id=42)
    assert result is None


def test_returns_none_when_cascading_config_import_fails():
    """If the cascading_config module isn't importable for any reason,
    the helper returns None instead of crashing the send."""
    mock_db = MagicMock()
    with patch.dict("sys.modules", {"modules.cascading_config": None}):
        # importlib will raise ImportError for None entries; the helper's
        # try/except should swallow it.
        result = _load_tcpa_windows_from_cascade(mock_db, ecosystem_id=42)
    assert result is None


# ---------------------------------------------------------------------------
# Wrapper integration: explicit kwarg wins over cascade
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_explicit_tcpa_config_kwarg_skips_cascade_lookup(monkeypatch):
    """When the caller passes tcpa_windows_config explicitly, the wrapper
    must NOT call the cascading config (no DB hit)."""
    from modules.comms import instrumented_send as wrapper_mod

    cascade_calls = {"n": 0}

    def stub(*args, **kwargs):
        cascade_calls["n"] += 1
        return None

    monkeypatch.setattr(
        wrapper_mod, "_load_tcpa_windows_from_cascade", stub,
    )

    explicit = {"default": {"start": "00:00", "end": "23:59"}}
    fake_db = MagicMock()
    chain = MagicMock()
    chain.filter.return_value = chain
    chain.one_or_none.return_value = None
    chain.first.return_value = None
    fake_db.query.return_value = chain

    class _R:
        success = True
        error_message = None

    async def send():
        return _R()

    await wrapper_mod.instrumented_send(
        db=fake_db,
        ecosystem_id=1, channel="sms", provider_name="twilio",
        idempotency_key="k", payload={},
        send_coro=send,
        recipient="+12125551234",
        tcpa_windows_config=explicit,
    )
    assert cascade_calls["n"] == 0  # explicit kwarg wins


@pytest.mark.asyncio
async def test_no_explicit_kwarg_triggers_cascade_lookup(monkeypatch):
    """When tcpa_windows_config is omitted, the wrapper consults the
    cascading config exactly once per send."""
    from modules.comms import instrumented_send as wrapper_mod

    cascade_calls = {"n": 0}

    def stub(*args, **kwargs):
        cascade_calls["n"] += 1
        return None

    monkeypatch.setattr(
        wrapper_mod, "_load_tcpa_windows_from_cascade", stub,
    )

    fake_db = MagicMock()
    chain = MagicMock()
    chain.filter.return_value = chain
    chain.one_or_none.return_value = None
    chain.first.return_value = None
    fake_db.query.return_value = chain

    class _R:
        success = True
        error_message = None

    async def send():
        return _R()

    await wrapper_mod.instrumented_send(
        db=fake_db,
        ecosystem_id=1, channel="sms", provider_name="twilio",
        idempotency_key="k", payload={},
        send_coro=send,
        recipient="+12125551234",
    )
    assert cascade_calls["n"] == 1
