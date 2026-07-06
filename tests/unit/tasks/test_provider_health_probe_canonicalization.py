"""Pin the regression: the provider health probe must canonicalize a
breaker's stored model id against the catalog before calling, so breakers
keyed on an accepted SHORT model id can actually recover.

Why this exists
---------------
The platform deliberately accepts short model ids (``deepseek-v4-pro``)
alongside the catalog's canonical vendor-prefixed id
(``deepseek/deepseek-v4-pro``) — save-time validation, the
``providers.agent_model_references`` integrity check, and call-time
resolution all treat the short form as valid.

But circuit breakers get keyed on whatever string the recording path
passed, so the same logical model spawns several breaker keys. The
recovery probe used to compose ``<provider>/<model>`` naively, turning a
breaker keyed on ``openrouter/deepseek-v4-pro`` into a call OpenRouter
rejects (it wants the vendor segment ``deepseek/``). That breaker could
NEVER close, and ``providers.circuit_breakers_reference_valid_models``
flagged it as a permanent zombie. Observed live 2026-06-12: eco 9 breaker
``openrouter/deepseek-v4-pro`` stuck ``half_open`` while the same agents'
``deepseek-v4-pro`` breakers closed via real calls.

What this file pins
-------------------
1. ``_canonical_litellm_model_id`` composes the provider-prefixed canonical
   id from a catalog snapshot, avoids double-prefix, and fails open
   (returns None) on miss / db error / blank input.
2. ``_probe_pair`` calls litellm with the canonical override when given one,
   but still credits the breaker on the ORIGINAL ``(provider, model)`` —
   that's what lets the short-form-keyed breaker close.
3. Without an override the naive composition is preserved (so a
   genuinely-absent model still composes naively, still fails, and still
   surfaces as a manual operator action).
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from modules.tasks.provider_health_probe import (
    _canonical_litellm_model_id,
    _probe_pair,
)


# ---------------------------------------------------------------------
# _canonical_litellm_model_id — catalog resolution
# ---------------------------------------------------------------------


def _db_returning(snapshot):
    """A MagicMock session whose query(...).filter(...).first() yields ``snapshot``."""
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = snapshot
    return db


def test_canonical_resolves_short_form_to_provider_prefixed_id():
    """The live regression: a breaker keyed on the short or provider+short
    form resolves to the provider's canonical vendor-prefixed litellm id."""
    snap = SimpleNamespace(
        model_id="deepseek/deepseek-v4-pro",
        model_name="deepseek/deepseek-v4-pro",
    )
    db = _db_returning(snap)
    assert (
        _canonical_litellm_model_id(db, "openrouter", "openrouter/deepseek-v4-pro")
        == "openrouter/deepseek/deepseek-v4-pro"
    )
    assert (
        _canonical_litellm_model_id(db, "openrouter", "deepseek-v4-pro")
        == "openrouter/deepseek/deepseek-v4-pro"
    )


def test_canonical_avoids_double_provider_prefix():
    """If a snapshot id were already provider-prefixed, don't double it."""
    snap = SimpleNamespace(
        model_id="openrouter/deepseek/deepseek-v4-pro", model_name=None
    )
    db = _db_returning(snap)
    assert (
        _canonical_litellm_model_id(db, "openrouter", "deepseek-v4-pro")
        == "openrouter/deepseek/deepseek-v4-pro"
    )


def test_canonical_fail_open_when_no_snapshot():
    """A genuinely-absent model has no snapshot → return None so the caller
    falls back to naive composition (preserving the 'won't recover' signal)."""
    db = _db_returning(None)
    assert (
        _canonical_litellm_model_id(db, "openrouter", "inclusionai/ling-2.6-flash")
        is None
    )


def test_canonical_fail_open_on_db_error():
    """A catalog-query failure must never break the probe — fail open."""
    db = MagicMock()
    db.query.side_effect = RuntimeError("catalog db unreachable")
    assert _canonical_litellm_model_id(db, "openrouter", "deepseek-v4-pro") is None


def test_canonical_none_for_blank_inputs():
    db = MagicMock()
    assert _canonical_litellm_model_id(db, "openrouter", None) is None
    assert _canonical_litellm_model_id(db, "", "deepseek-v4-pro") is None
    assert _canonical_litellm_model_id(None, "openrouter", "deepseek-v4-pro") is None


# ---------------------------------------------------------------------
# _probe_pair — override is used for the CALL, original pair for crediting
# ---------------------------------------------------------------------


def _patched_probe_env():
    """call_context + ProviderHealthService stubs shared by the dispatch tests."""
    fake_call_context = MagicMock()
    fake_call_context.return_value.__enter__ = MagicMock(return_value=None)
    fake_call_context.return_value.__exit__ = MagicMock(return_value=False)
    return fake_call_context


@pytest.mark.asyncio
async def test_probe_pair_calls_override_but_credits_original_pair():
    """THE fix: probe the canonical id, but credit the breaker on the
    original stored ``(provider, model)`` so the short-form-keyed breaker
    (e.g. eco 9's ``openrouter/deepseek-v4-pro``) actually closes."""
    fake_resp = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="pong"))]
    )
    fake_call_context = _patched_probe_env()

    with patch(
        "modules.providers.litellm_cost_callback.call_context", fake_call_context
    ), patch(
        "modules.services.provider_health_service.ProviderHealthService"
    ) as fake_phs_cls, patch.dict(
        "os.environ", {"OPENROUTER_API_KEY": "test-key"}
    ):
        fake_phs_cls.return_value.record_probe_result.return_value = {
            "matched": 1,
            "closed": 1,
            "recovered_providers": [],
        }
        with patch(
            "litellm.acompletion", new=AsyncMock(return_value=fake_resp)
        ) as achat, patch("litellm.aembedding", new=AsyncMock()):
            result = await _probe_pair(
                "openrouter",
                "openrouter/deepseek-v4-pro",
                call_model_override="openrouter/deepseek/deepseek-v4-pro",
            )

    # The CALL used the canonical override...
    achat.assert_awaited_once()
    assert achat.await_args.kwargs["model"] == "openrouter/deepseek/deepseek-v4-pro"
    # ...but the breaker is credited on the ORIGINAL stored pair, which is
    # how the short-form-keyed zombie breaker gets closed.
    rec_kwargs = fake_phs_cls.return_value.record_probe_result.call_args.kwargs
    assert rec_kwargs["provider"] == "openrouter"
    assert rec_kwargs["model"] == "openrouter/deepseek-v4-pro"
    assert rec_kwargs["success"] is True
    assert result["success"] is True


@pytest.mark.asyncio
async def test_probe_pair_without_override_uses_naive_composition():
    """No override (model didn't resolve in the catalog) → keep the existing
    naive ``<provider>/<model>`` composition unchanged."""
    fake_resp = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="pong"))]
    )
    fake_call_context = _patched_probe_env()

    with patch(
        "modules.providers.litellm_cost_callback.call_context", fake_call_context
    ), patch(
        "modules.services.provider_health_service.ProviderHealthService"
    ) as fake_phs_cls, patch.dict(
        "os.environ", {"OPENROUTER_API_KEY": "test-key"}
    ):
        fake_phs_cls.return_value.record_probe_result.return_value = {
            "matched": 0,
            "closed": 0,
            "recovered_providers": [],
        }
        with patch(
            "litellm.acompletion", new=AsyncMock(return_value=fake_resp)
        ) as achat, patch("litellm.aembedding", new=AsyncMock()):
            result = await _probe_pair("openrouter", "deepseek/deepseek-v4-pro")

    achat.assert_awaited_once()
    assert achat.await_args.kwargs["model"] == "openrouter/deepseek/deepseek-v4-pro"
    assert result["success"] is True
