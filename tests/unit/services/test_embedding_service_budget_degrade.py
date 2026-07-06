"""Pin the zero-credit launch contract at the EmbeddingService boundary:
a provider-side 402 / "insufficient credits" reaches the structured degraded
result (reason="call_failed", budget detail) after ONE provider attempt,
fast — no retry ladder, no slot-wait, in every environment.

Observed violation (June 2026 laborforge.io deterministic launch): tool calls
backed by embeddings blocked ~60s+ before erroring instead of returning
stored_without_embedding / SearchDiagnostics degraded results within seconds.
"""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from modules.providers.llm_errors import LLMBudgetError
from modules.services.embedding_service import EmbeddingService

OPENROUTER_402 = (
    'litellm.APIError: APIError: OpenrouterException - {"error":{"message":'
    '"Insufficient credits. Add more using https://openrouter.ai/settings/credits",'
    '"code":402}}'
)


class _BudgetExhaustedProvider:
    """Stands in for LiteLLMUnifiedProvider: every embeddings() call raises
    the exact error shape the real provider layer produces on a 402."""

    calls = 0

    def __init__(self, **kwargs):
        # embed() reads call_spec.overrides before pinning the embedding model.
        self.call_spec = SimpleNamespace(overrides={})

    def embeddings(self, *args, **kwargs):
        type(self).calls += 1
        raise LLMBudgetError(
            message=f"LLM embeddings budget exhausted: {OPENROUTER_402}",
            provider="openrouter",
            model="openrouter/test-embed",
        )


@pytest.fixture
def service(monkeypatch):
    import modules.providers.litellm_unified as litellm_unified

    monkeypatch.setattr(
        litellm_unified, "LiteLLMUnifiedProvider", _BudgetExhaustedProvider
    )
    _BudgetExhaustedProvider.calls = 0

    svc = EmbeddingService(db=None)  # db only feeds model resolution, stubbed below
    monkeypatch.setattr(
        svc,
        "_resolve_embedding_model",
        lambda ecosystem_id: ("openrouter", "test-embed", "openrouter:test-embed"),
    )
    return svc


def test_402_degrades_in_one_fast_attempt(service):
    start = time.time()
    result = service.embed("bug hunt probe", ecosystem_id=1, operation="unit_test")
    elapsed = time.time() - start

    # Degrade LOUDLY: structured result, not an exception, not a bare success.
    assert result.ok is False
    assert result.degraded is True
    assert result.reason == "call_failed"
    assert "LLMBudgetError" in (result.error_detail or "")
    assert "budget exhausted" in (result.error_detail or "")
    assert result.provider == "openrouter"

    # Degrade FAST: exactly one provider attempt, no retry ladder, well
    # inside any tool-call timeout.
    assert _BudgetExhaustedProvider.calls == 1
    assert elapsed < 2.0


def test_repeated_402s_never_accumulate_retries(service):
    """Three saves on a zero-credit stack = three single attempts. The
    in-process budget cooldown (litellm_prefix_guard) additionally
    short-circuits real litellm calls; at this boundary we pin that the
    service itself never adds attempts."""
    for _ in range(3):
        result = service.embed("another probe", ecosystem_id=1, operation="unit_test")
        assert result.degraded is True

    assert _BudgetExhaustedProvider.calls == 3
