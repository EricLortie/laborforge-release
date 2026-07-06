"""The litellm cost callback must record OpenRouter's provider-authoritative cost.

With OpenRouter usage-accounting enabled, the actual billed amount rides the
response as ``usage.cost`` (USD). The callback must prefer that over litellm's
locally-computed ``response_cost`` (which is absent for ~98% of our calls), so
the ledger reconciles with the OpenRouter bill instead of a stale catalog
estimate.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from modules.providers import litellm_cost_callback as cb


def _run(usage, hidden, response_id=None):
    """Drive _record_success with a faked response, capturing the UsageRecord
    handed to UnifiedCostService.record_usage.

    ``response_id`` overrides the response ``.id`` (the OpenRouter ``gen-`` id);
    defaults to the litellm call id so existing cases are unaffected.
    """
    resp = SimpleNamespace(
        usage=usage,
        _hidden_params=hidden,
        id=response_id if response_id is not None else hidden.get("litellm_call_id", "gen-x"),
        model="openrouter/deepseek/deepseek-v4-pro",
    )
    kwargs = {"model": "openrouter/deepseek/deepseek-v4-pro"}
    captured = {}

    class _FakeUCS:
        def __init__(self, db):
            pass

        def record_usage(self, record):
            captured["record"] = record

    with patch("modules.database.SessionLocal", return_value=MagicMock()), patch(
        "modules.services.unified_cost_service.UnifiedCostService", _FakeUCS
    ), patch.object(cb, "get_call_context", return_value={"ecosystem_id": 1, "agent_id": 5}):
        cb._record_success(kwargs, resp, None, None)
    return captured.get("record")


def test_prefers_openrouter_usage_cost_over_litellm_estimate():
    # usage.cost (OpenRouter actual) must win over the much lower response_cost.
    rec = _run(
        {"prompt_tokens": 1000, "completion_tokens": 500, "cost": 0.0042},
        {"response_cost": 0.001, "litellm_call_id": "gen-a"},
    )
    assert rec is not None
    assert rec.provider_reported_cost_usd == 0.0042


def test_falls_back_to_litellm_response_cost_when_no_usage_cost():
    rec = _run(
        {"prompt_tokens": 1000, "completion_tokens": 500},
        {"response_cost": 0.001, "litellm_call_id": "gen-b"},
    )
    assert rec.provider_reported_cost_usd == 0.001


def test_none_when_neither_reported():
    # Providers that report nothing → None → catalog fallback downstream.
    rec = _run(
        {"prompt_tokens": 1000, "completion_tokens": 500},
        {"litellm_call_id": "gen-c"},
    )
    assert rec.provider_reported_cost_usd is None


def test_token_counts_still_recorded_with_usage_cost():
    rec = _run(
        {"prompt_tokens": 1200, "completion_tokens": 300, "total_tokens": 1500, "cost": 0.01},
        {"response_cost": None, "litellm_call_id": "gen-d"},
    )
    assert rec.input_tokens == 1200
    assert rec.output_tokens == 300
    assert rec.provider_reported_cost_usd == 0.01


def test_captures_openrouter_generation_id_when_usage_cost_absent():
    # Streamed agent turn: usage carries tokens but NO cost (litellm drops the
    # non-standard cost field when aggregating stream chunks). The OpenRouter
    # generation id must still be captured into request_metadata so the
    # provider-reported reconcile can fetch the authoritative cost later.
    rec = _run(
        {"prompt_tokens": 1000, "completion_tokens": 500},
        {"litellm_call_id": "11111111-2222-3333-4444-555555555555"},
        response_id="gen-1781555543-fOhnUO3TZvHeMugZsZum",
    )
    assert rec.provider_reported_cost_usd is None  # no in-band cost on the stream
    assert rec.request_metadata["generation_id"] == "gen-1781555543-fOhnUO3TZvHeMugZsZum"
    # idempotency key stays litellm's UUID — distinct from the gen id
    assert rec.idempotency_key == "11111111-2222-3333-4444-555555555555"


def test_no_generation_id_for_non_openrouter_response_id():
    # Anthropic etc. report ids like ``msg_…`` — not a ``gen-`` id. Don't store
    # one; the reconcile only queries OpenRouter's generation API.
    rec = _run(
        {"prompt_tokens": 10, "completion_tokens": 2, "cost": 0.0001},
        {"litellm_call_id": "abc-123"},
        response_id="msg_01ABCDEF",
    )
    assert "generation_id" not in (rec.request_metadata or {})
