"""Keyless local providers must count as 'live' for routing + health-check collection.

Regression guard: gating them on a stored API key produced an empty health-check provider set in
local mode, which left ecosystem.llm_provider_health uncomputed and degraded ecosystems unable to
recover (the agent fleet stayed gated despite a healthy local backbone).
"""
from modules.providers.routing_provider import _provider_has_live_credentials


def test_keyless_local_providers_are_live_without_an_api_key():
    # ollama/lmstudio/localai need no API key — liveness is health, not a credential.
    # db is unused on this path (the function short-circuits before any DB call).
    for p in ("ollama", "lmstudio", "localai", "Ollama", "  OLLAMA  "):
        assert _provider_has_live_credentials(None, 1, p) is True


def test_non_keyless_provider_without_credentials_is_not_live():
    # A keyed cloud provider with no resolvable credentials is not live.
    assert _provider_has_live_credentials(None, 1, "openrouter") is False
    assert _provider_has_live_credentials(None, 1, "") is False
