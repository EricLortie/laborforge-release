"""
Unit tests for RuntimeCallSpec — the canonical model route builder.

Covers:
- Happy paths: direct provider and proxy (openrouter) hosting
- Defensive normalization: redundant provider prefix is stripped
- Invariants: double-prefix / mismatched provider / whitespace rejected
- Correlation ID formatting
"""

import pytest

from modules.providers.runtime_call_spec import (
    RuntimeCallSpec,
    create_runtime_call_spec,
)


class TestCreateRuntimeCallSpec:
    """create_runtime_call_spec is the factory — normalization happens here."""

    def test_direct_provider_simple_model(self):
        spec = create_runtime_call_spec("openai", "gpt-4", {})
        assert spec.provider_key == "openai"
        assert spec.litellm_model == "openai/gpt-4"

    def test_openrouter_three_part_route_preserved(self):
        """provider=openrouter + model=vendor/name must route as openrouter/vendor/name."""
        spec = create_runtime_call_spec("openrouter", "google/gemini-2.5-flash", {})
        assert spec.litellm_model == "openrouter/google/gemini-2.5-flash"

    def test_redundant_provider_prefix_stripped(self):
        """
        Defensive normalization: if seeds/UI produce provider=openai + model=openai/gpt-4,
        the canonical route must be openai/gpt-4, NOT openai/openai/gpt-4. This ensures
        circuit breaker / telemetry keys stay consistent with the non-prefixed form.
        """
        spec = create_runtime_call_spec("openai", "openai/gpt-4", {})
        assert spec.litellm_model == "openai/gpt-4"

    def test_redundant_prefix_stripped_for_anthropic(self):
        spec = create_runtime_call_spec("anthropic", "anthropic/claude-3-5-sonnet", {})
        assert spec.litellm_model == "anthropic/claude-3-5-sonnet"

    def test_redundant_prefix_not_stripped_when_different_vendor(self):
        """openrouter/openai/gpt-4 is a LEGITIMATE three-part route — do not strip."""
        spec = create_runtime_call_spec("openrouter", "openai/gpt-4", {})
        assert spec.litellm_model == "openrouter/openai/gpt-4"

    def test_gemini_models_prefix_stripped(self):
        """Google SDK's 'models/' prefix must be removed."""
        spec = create_runtime_call_spec("gemini", "models/gemini-2.0-flash", {})
        assert spec.litellm_model == "gemini/gemini-2.0-flash"

    def test_whitespace_in_model_stripped(self):
        spec = create_runtime_call_spec("openai", "  gpt-4  ", {})
        assert spec.litellm_model == "openai/gpt-4"

    def test_empty_model_raises(self):
        with pytest.raises(ValueError):
            create_runtime_call_spec("openai", "", {})

    def test_overrides_preserved(self):
        spec = create_runtime_call_spec("openai", "gpt-4", {"api_key": "sk-test", "temperature": 0.7})
        assert spec.overrides["api_key"] == "sk-test"
        assert spec.overrides["temperature"] == 0.7


class TestRuntimeCallSpecInvariants:
    """Direct construction must also catch malformed routes."""

    def test_unprefixed_route_rejected(self):
        with pytest.raises(AssertionError, match="Unprefixed route"):
            RuntimeCallSpec(provider_key="openai", litellm_model="gpt-4", overrides={})

    def test_provider_mismatch_rejected(self):
        with pytest.raises(AssertionError, match="Route/provider mismatch"):
            RuntimeCallSpec(provider_key="openai", litellm_model="anthropic/claude", overrides={})

    def test_whitespace_in_route_rejected(self):
        with pytest.raises(AssertionError, match="Whitespace"):
            RuntimeCallSpec(provider_key="openai", litellm_model=" openai/gpt-4", overrides={})

    def test_empty_model_part_rejected(self):
        with pytest.raises(AssertionError, match="Empty model part"):
            RuntimeCallSpec(provider_key="openai", litellm_model="openai/", overrides={})

    def test_double_prefix_rejected_on_direct_construction(self):
        """
        If caller bypasses the factory, the invariant must still catch a double-prefixed
        route. This prevents inconsistent circuit breaker / health metric keys.
        """
        with pytest.raises(AssertionError, match="Double-prefixed route"):
            RuntimeCallSpec(
                provider_key="openai",
                litellm_model="openai/openai/gpt-4",
                overrides={},
            )

    def test_legitimate_three_part_route_accepted(self):
        """openrouter/openai/gpt-4 passes — model part is 'openai/gpt-4', not openrouter-prefixed."""
        spec = RuntimeCallSpec(
            provider_key="openrouter",
            litellm_model="openrouter/openai/gpt-4",
            overrides={},
        )
        assert spec.litellm_model == "openrouter/openai/gpt-4"


class TestToLiteLLMKwargs:
    def test_model_set_from_spec_overrides_kwargs(self):
        spec = create_runtime_call_spec("openai", "gpt-4", {"api_key": "sk-test"})
        kwargs = spec.to_litellm_kwargs(model="some-other-model", temperature=0.5)
        assert kwargs["model"] == "openai/gpt-4"  # spec wins
        assert kwargs["temperature"] == 0.5
        assert kwargs["api_key"] == "sk-test"


class TestCorrelationId:
    def test_includes_route_always(self):
        spec = create_runtime_call_spec("openai", "gpt-4", {})
        corr = spec.get_correlation_id(conversation_id=1, agent_id=2, request_id="req-abc")
        assert "route:openai/gpt-4" in corr
        assert "conv:1" in corr
        assert "agent:2" in corr
        assert "req:req-abc" in corr
