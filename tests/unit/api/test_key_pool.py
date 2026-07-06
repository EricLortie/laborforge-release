"""Unit tests for the donated-key-pool public intake/status router (Phase 2).

The endpoint functions are async and take their dependencies as plain args, so
we call them directly with a fake request/db and patch the engine + validation +
rate limiter. No live DB, no real provider calls. See
docs/architecture/DONATED_KEY_POOL.md.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from modules.api import key_pool as kp


def _req(ip="1.2.3.4"):
    return SimpleNamespace(client=SimpleNamespace(host=ip))


def _poolrow(status="active", balance=None, provider="openrouter", rid=1):
    return SimpleNamespace(id=rid, status=status, balance_usd=balance, provider=provider)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def test_mask_key_masks_middle():
    assert kp._mask_key("sk-or-abcdefghijkl") == "sk-or…ijkl"
    assert kp._mask_key("short") == "****"
    assert kp._mask_key("") == "****"


def test_validate_provider_key_openrouter_ok():
    # Balance is the KEY's remaining limit via _probe_openrouter_key (/auth/key),
    # not the donor's account total.
    with patch(
        "modules.services.provider_key_pool_service._probe_openrouter_key",
        return_value=(True, 5.0),
    ):
        ok, balance, err = kp._validate_provider_key("openrouter", "sk-or-xyz")
    assert ok is True and balance == 5.0 and err is None


def test_validate_provider_key_openrouter_rejected():
    with patch(
        "modules.services.provider_key_pool_service._probe_openrouter_key",
        return_value=(False, None),
    ):
        ok, balance, err = kp._validate_provider_key("openrouter", "sk-or-bad")
    assert ok is False and balance is None and "rejected" in err


def test_validate_provider_key_unsupported():
    ok, balance, err = kp._validate_provider_key("anthropic", "sk-ant-xyz")
    assert ok is False and balance is None and "not supported" in err


# ---------------------------------------------------------------------------
# donate endpoint
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_donate_key_success():
    svc = MagicMock()
    svc.is_enabled.return_value = True
    svc.record_donation.return_value = _poolrow(rid=42)
    svc.list_pool.return_value = [_poolrow(rid=42), _poolrow(rid=7, status="exhausted")]
    data = kp.DonateKeyRequest(provider="openrouter", api_key="sk-or-abcdefghijkl", donor_label="Ada")

    with patch.object(kp, "enforce_rate_limit"), \
         patch.object(kp, "ProviderKeyPoolService", return_value=svc), \
         patch.object(kp, "_validate_provider_key", return_value=(True, 12.5, None)):
        resp = await kp.donate_key(_req(), data, ecosystem_slug=None, db=MagicMock(), ecosystem_id=1)

    assert resp.success is True
    assert resp.provider == "openrouter"
    assert resp.balance_usd == 12.5
    assert resp.pool_position == 1  # only the active row counts as selectable
    assert resp.masked_key == "sk-or…ijkl"
    svc.record_donation.assert_called_once()


@pytest.mark.asyncio
async def test_donate_key_rejected_when_toggle_off():
    svc = MagicMock()
    svc.is_enabled.return_value = False
    data = kp.DonateKeyRequest(api_key="sk-or-abcdefghijkl")
    with patch.object(kp, "enforce_rate_limit"), \
         patch.object(kp, "ProviderKeyPoolService", return_value=svc):
        with pytest.raises(HTTPException) as ei:
            await kp.donate_key(_req(), data, ecosystem_slug=None, db=MagicMock(), ecosystem_id=1)
    assert ei.value.status_code == 403
    svc.record_donation.assert_not_called()


@pytest.mark.asyncio
async def test_donate_key_unsupported_provider():
    svc = MagicMock()
    svc.is_enabled.return_value = True
    data = kp.DonateKeyRequest(provider="cohere", api_key="xx-abcdefghijkl")
    with patch.object(kp, "enforce_rate_limit"), \
         patch.object(kp, "ProviderKeyPoolService", return_value=svc):
        with pytest.raises(HTTPException) as ei:
            await kp.donate_key(_req(), data, ecosystem_slug=None, db=MagicMock(), ecosystem_id=1)
    assert ei.value.status_code == 400
    svc.record_donation.assert_not_called()


@pytest.mark.asyncio
async def test_donate_key_validation_failure_not_stored():
    svc = MagicMock()
    svc.is_enabled.return_value = True
    data = kp.DonateKeyRequest(provider="openrouter", api_key="sk-or-abcdefghijkl")
    with patch.object(kp, "enforce_rate_limit"), \
         patch.object(kp, "ProviderKeyPoolService", return_value=svc), \
         patch.object(kp, "_validate_provider_key", return_value=(False, None, "key rejected by provider")):
        with pytest.raises(HTTPException) as ei:
            await kp.donate_key(_req(), data, ecosystem_slug=None, db=MagicMock(), ecosystem_id=1)
    assert ei.value.status_code == 400
    svc.record_donation.assert_not_called()


@pytest.mark.asyncio
async def test_donate_key_rate_limited_before_validation():
    data = kp.DonateKeyRequest(provider="openrouter", api_key="sk-or-abcdefghijkl")
    with patch.object(kp, "enforce_rate_limit", side_effect=HTTPException(status_code=429, detail="rl")), \
         patch.object(kp, "_validate_provider_key") as validate:
        with pytest.raises(HTTPException) as ei:
            await kp.donate_key(_req(), data, ecosystem_slug=None, db=MagicMock(), ecosystem_id=1)
    assert ei.value.status_code == 429
    validate.assert_not_called()  # rate limit short-circuits before any provider round-trip


# ---------------------------------------------------------------------------
# status endpoint
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_status_aggregates_selectable_and_balance():
    svc = MagicMock()
    svc.is_enabled.return_value = True
    svc.list_pool.return_value = [
        _poolrow(status="active", balance=10),
        _poolrow(status="untested", balance=5),
        _poolrow(status="exhausted", balance=99),   # excluded from count + total
        _poolrow(status="active", balance=None),     # counted, contributes no balance
    ]
    with patch.object(kp, "ProviderKeyPoolService", return_value=svc):
        resp = await kp.get_public_key_pool_status(ecosystem_slug=None, db=MagicMock(), ecosystem_id=1)
    assert resp.enabled is True
    assert resp.key_count == 3
    assert resp.fallback_usd == 15.0
    assert "openrouter" in resp.supported_providers


@pytest.mark.asyncio
async def test_status_disabled_empty_pool():
    svc = MagicMock()
    svc.is_enabled.return_value = False
    svc.list_pool.return_value = []
    with patch.object(kp, "ProviderKeyPoolService", return_value=svc):
        resp = await kp.get_public_key_pool_status(ecosystem_slug=None, db=MagicMock(), ecosystem_id=1)
    assert resp.enabled is False
    assert resp.key_count == 0
    assert resp.fallback_usd is None
