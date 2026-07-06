"""Parity between direct LiteLLM calls and ChatLiteLLM (LangGraph) auth kwargs."""

from __future__ import annotations

from modules.providers.litellm_unified import LiteLLMUnifiedProvider
from modules.providers.runtime_call_spec import RuntimeCallSpec


def test_merge_call_spec_overrides_sets_openrouter_named_key():
    spec = RuntimeCallSpec(
        provider_key="openrouter",
        litellm_model="openrouter/test/model-x",
        overrides={
            "api_key": "sk-or-test-key",
            "extra_headers": {
                "HTTP-Referer": "https://example.test/app",
                "X-Title": "LaborForgeTest",
            },
        },
    )
    p = object.__new__(LiteLLMUnifiedProvider)
    p.provider = "openrouter"
    p.call_spec = spec

    params: dict = {
        "model": spec.litellm_model,
        "extra_headers": {"HTTP-Referer": "http://localhost:5173", "X-Title": "Stale"},
    }
    LiteLLMUnifiedProvider._merge_call_spec_overrides_into_langchain_params(p, params)

    assert params["api_key"] == "sk-or-test-key"
    assert params["openrouter_api_key"] == "sk-or-test-key"
    assert params["extra_headers"]["HTTP-Referer"] == "https://example.test/app"
    assert params["extra_headers"]["X-Title"] == "LaborForgeTest"


def test_merge_call_spec_base_url_maps_to_api_base_for_anthropic():
    spec = RuntimeCallSpec(
        provider_key="anthropic",
        litellm_model="anthropic/claude-3-5-haiku-20241022",
        overrides={"api_key": "sk-ant-test", "base_url": "https://proxy.example/v1"},
    )
    p = object.__new__(LiteLLMUnifiedProvider)
    p.provider = "anthropic"
    p.call_spec = spec

    params: dict = {"model": spec.litellm_model}
    LiteLLMUnifiedProvider._merge_call_spec_overrides_into_langchain_params(p, params)

    assert params["api_key"] == "sk-ant-test"
    assert params["anthropic_api_key"] == "sk-ant-test"
    assert params["api_base"] == "https://proxy.example/v1"
