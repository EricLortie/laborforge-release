"""Circuit-breaker health must resolve by BASE provider bucket.

ProviderCircuitBreaker rows are keyed by base provider ("openrouter"), but
rate-limiter callers pass modality buckets ("openrouter:embeddings") and
LiteLLM transport variants ("openrouter_chat"). An open circuit must be
visible to all of them — during the June 2026 zero-credit launch the
suffixed lookup missed the circuit row, so embedding calls re-paid a doomed
provider round-trip on every single call instead of fail-fasting in
wait_for_llm_slot.
"""

from __future__ import annotations

import time

import pytest

from modules.providers.llm_rate_limiter import LLMRateLimiter, wait_for_llm_slot


@pytest.fixture
def limiter():
    """Fresh rate limiter in memory-only mode (no Redis)."""
    rate_limiter = LLMRateLimiter()
    rate_limiter._redis_client = None
    rate_limiter._get_redis_client = lambda: None
    rate_limiter.reset_state()
    return rate_limiter


@pytest.fixture(autouse=True)
def reset_global_state():
    """Isolate the module-level singleton from other suites."""
    import modules.providers.llm_rate_limiter as module

    original = module._llm_rate_limiter
    module._llm_rate_limiter = None
    yield
    module._llm_rate_limiter = original


def _fake_session_factory(state: str = "open"):
    """SessionLocal stand-in returning a provider-level circuit in `state`."""

    class _Row:
        pass

    row = _Row()
    row.state = state

    class _Query:
        def filter(self, *args, **kwargs):
            return self

        def first(self):
            return row

        def count(self):
            return 0

    class _Session:
        def query(self, *args, **kwargs):
            return _Query()

        def close(self):
            pass

    return lambda: _Session()


class TestProviderHealthBucketResolution:
    def test_embeddings_bucket_sees_open_circuit(self, limiter, monkeypatch):
        import modules.database as database

        monkeypatch.setattr(database, "SessionLocal", _fake_session_factory("open"))
        limiter._health_cache.clear()
        assert limiter._get_provider_health("openrouter:embeddings") == "unhealthy"
        assert limiter._get_provider_health("openrouter_chat") == "unhealthy"
        assert limiter._get_provider_health("openrouter") == "unhealthy"

    def test_half_open_circuit_is_degraded_for_buckets(self, limiter, monkeypatch):
        import modules.database as database

        monkeypatch.setattr(
            database, "SessionLocal", _fake_session_factory("half_open")
        )
        limiter._health_cache.clear()
        assert limiter._get_provider_health("openrouter:embeddings") == "degraded"

    def test_wait_for_llm_slot_fails_fast_for_embeddings_bucket(
        self, limiter, monkeypatch
    ):
        """The fast-degrade contract: with the provider circuit OPEN, an
        embeddings-bucket caller must get the fail-fast TimeoutError in well
        under 2 seconds — not poll the slot loop to its timeout (60s of 30s
        sleeps on pre-A3 builds, the exact shape of the June 2026 uniform
        ~60s tool-call stalls)."""
        import modules.database as database
        import modules.providers.llm_rate_limiter as module

        monkeypatch.setattr(database, "SessionLocal", _fake_session_factory("open"))
        monkeypatch.setattr(module, "_llm_rate_limiter", limiter)
        limiter._health_cache.clear()

        start = time.time()
        with pytest.raises(TimeoutError, match="failing fast"):
            wait_for_llm_slot("openrouter:embeddings", timeout=60)
        assert time.time() - start < 2.0


class TestPoolFailoverBypassesOpenCircuit:
    """Gate-#2 fix: an OPEN provider circuit must NOT block a call when a
    donated-key-pool failover key is available for the ecosystem — the call
    fails over to the pool key, so blocking it would defeat the recovery.
    See docs/architecture/DONATED_KEY_POOL.md.
    """

    def test_open_circuit_with_pool_failover_grants_slot(self, limiter, monkeypatch):
        import modules.database as database
        import modules.providers.llm_rate_limiter as module

        monkeypatch.setattr(database, "SessionLocal", _fake_session_factory("open"))
        monkeypatch.setattr(module, "_llm_rate_limiter", limiter)
        monkeypatch.setattr(module, "_pool_failover_available", lambda provider, eco: True)
        limiter._health_cache.clear()

        # Open circuit + pool key -> downgraded to degraded, slot granted (served).
        result = wait_for_llm_slot("openrouter", timeout=5, ecosystem_id=1)
        assert result.allowed is True

    def test_open_circuit_without_pool_still_fails_fast(self, limiter, monkeypatch):
        import modules.database as database
        import modules.providers.llm_rate_limiter as module

        monkeypatch.setattr(database, "SessionLocal", _fake_session_factory("open"))
        monkeypatch.setattr(module, "_llm_rate_limiter", limiter)
        monkeypatch.setattr(module, "_pool_failover_available", lambda provider, eco: False)
        limiter._health_cache.clear()

        with pytest.raises(TimeoutError, match="failing fast"):
            wait_for_llm_slot("openrouter", timeout=5, ecosystem_id=1)

    def test_pool_failover_available_no_ecosystem_is_false(self):
        from modules.providers.llm_rate_limiter import _pool_failover_available

        assert _pool_failover_available("openrouter", None) is False
