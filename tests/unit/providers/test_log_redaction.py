"""Regression tests: provider debug logs must not leak the raw API key.

Covers the secret-leak fix for the two INFO log sites in
``litellm_unified.py`` that previously dumped the full call dict verbatim:

    logger.info("LITELLM CALL DEBUG: full_params=%s", litellm_params)
    logger.info("LANGCHAIN WRAPPER DEBUG: full langchain_params=%s", langchain_params)

Both dicts carry the live provider key (``api_key``, named ``*_api_key``
variants, and bearer headers in ``extra_headers``). The assertions pin:
1. ``redact_sensitive_params`` masks every credential shape these dicts hold.
2. The masking preserves the non-secret fields developers debug with.
3. The real ``to_langchain_model`` log site emits redacted output.
"""

from __future__ import annotations

import logging

from unittest.mock import patch

import pytest

from modules.providers.log_redaction import (
    mask_secret_value,
    redact_sensitive_params,
)
from modules.providers.litellm_unified import LiteLLMUnifiedProvider
from modules.providers.runtime_call_spec import RuntimeCallSpec, create_runtime_call_spec


# A distinctive secret body. If this canary appears anywhere in a log /
# redacted dict, the redaction failed.
_CANARY = "REDACTIONCANARY0123456789abcdef"
_API_KEY = f"sk-or-v1-{_CANARY}"


# ---------------------------------------------------------------------------
# mask_secret_value
# ---------------------------------------------------------------------------

class TestMaskSecretValue:
    def test_keeps_nonsecret_prefix_and_length_only(self):
        masked = mask_secret_value(_API_KEY)
        assert _CANARY not in masked
        assert masked == f"sk-or-v1...(len={len(_API_KEY)})"

    def test_short_value_fully_redacted(self):
        assert mask_secret_value("sk-or") == "***REDACTED***"

    def test_non_string_fully_redacted(self):
        assert mask_secret_value(12345) == "***REDACTED***"
        assert mask_secret_value(None) == "***REDACTED***"


# ---------------------------------------------------------------------------
# redact_sensitive_params
# ---------------------------------------------------------------------------

class TestRedactSensitiveParams:
    def test_top_level_api_key_masked(self):
        out = redact_sensitive_params({"model": "openrouter/x", "api_key": _API_KEY})
        assert out["api_key"] == f"sk-or-v1...(len={len(_API_KEY)})"
        assert _CANARY not in repr(out)

    def test_named_provider_key_variants_masked(self):
        # The exact named fields injected for ChatLiteLLM.
        for field in ("openai_api_key", "anthropic_api_key", "openrouter_api_key"):
            out = redact_sensitive_params({field: _API_KEY})
            assert _CANARY not in repr(out), f"{field} leaked"

    def test_bearer_and_apikey_headers_masked_others_preserved(self):
        out = redact_sensitive_params(
            {
                "extra_headers": {
                    "Authorization": f"Bearer {_API_KEY}",
                    "X-Api-Key": _API_KEY,
                    "HTTP-Referer": "https://example.test/app",
                    "X-Title": "LaborForgeTest",
                }
            }
        )
        headers = out["extra_headers"]
        assert _CANARY not in repr(headers)
        # Non-secret routing headers must survive for debugging.
        assert headers["HTTP-Referer"] == "https://example.test/app"
        assert headers["X-Title"] == "LaborForgeTest"

    def test_nonsecret_fields_preserved(self):
        params = {
            "model": "openrouter/anthropic/claude-3-5-haiku",
            "messages": [{"role": "user", "content": "hello"}],
            "temperature": 0.7,
            "max_tokens": 4096,
            "api_base": "https://openrouter.ai/api/v1",
        }
        out = redact_sensitive_params({**params, "api_key": _API_KEY})
        for key, value in params.items():
            assert out[key] == value

    def test_max_tokens_not_treated_as_secret(self):
        # Regression guard: substring matching must not catch ``max_tokens``
        # (it contains "token") and clobber a useful int.
        out = redact_sensitive_params({"max_tokens": 4096})
        assert out["max_tokens"] == 4096

    def test_non_mapping_input_returned_unchanged(self):
        # Logging path must never raise on an unexpected type.
        assert redact_sensitive_params("not-a-dict") == "not-a-dict"


# ---------------------------------------------------------------------------
# Contract: the exact dicts the two leak sites build are safe once redacted.
# ---------------------------------------------------------------------------

def test_litellm_params_shape_is_safe_to_log():
    """Pins the line-1141 dict: RuntimeCallSpec.to_litellm_kwargs(...)."""
    spec = create_runtime_call_spec(
        "openrouter",
        "anthropic/claude-3-5-haiku-20241022",
        {
            "api_key": _API_KEY,
            "extra_headers": {"HTTP-Referer": "https://x.test", "X-Title": "T"},
        },
    )
    litellm_params = spec.to_litellm_kwargs(
        messages=[{"role": "user", "content": "hi"}],
        temperature=0.5,
        max_tokens=256,
    )
    # Pre-condition: the raw key really is in the unredacted dict.
    assert _CANARY in repr(litellm_params)

    safe = redact_sensitive_params(litellm_params)
    assert _CANARY not in repr(safe)
    # Still useful for debugging.
    assert safe["model"] == "openrouter/anthropic/claude-3-5-haiku-20241022"
    assert safe["messages"] == [{"role": "user", "content": "hi"}]


def test_langchain_params_shape_is_safe_to_log():
    """Pins the line-2622 dict, built via the real override-merge path."""
    spec = RuntimeCallSpec(
        provider_key="openrouter",
        litellm_model="openrouter/test/model-x",
        overrides={
            "api_key": _API_KEY,
            "extra_headers": {"HTTP-Referer": "https://x.test", "X-Title": "T"},
        },
    )
    p = object.__new__(LiteLLMUnifiedProvider)
    p.provider = "openrouter"
    p.call_spec = spec

    langchain_params = {"model": spec.litellm_model}
    LiteLLMUnifiedProvider._merge_call_spec_overrides_into_langchain_params(
        p, langchain_params
    )
    # Pre-condition: both api_key AND the named variant carry the raw key.
    assert langchain_params["api_key"] == _API_KEY
    assert langchain_params["openrouter_api_key"] == _API_KEY

    safe = redact_sensitive_params(langchain_params)
    assert _CANARY not in repr(safe)


# ---------------------------------------------------------------------------
# Real log site: to_langchain_model() must emit redacted output.
# ---------------------------------------------------------------------------

class _DummyChatLiteLLM:
    """Stand-in for langchain_litellm.ChatLiteLLM (no network on construct)."""

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.model = kwargs.get("model")


def test_to_langchain_model_log_is_redacted(monkeypatch, caplog):
    """End-to-end guard for the LANGCHAIN WRAPPER DEBUG log (line 2622)."""
    # Bypass the TEST_MODE stub so the real wrapper path (with the debug log)
    # actually runs.
    monkeypatch.delenv("TEST_MODE", raising=False)

    spec = RuntimeCallSpec(
        provider_key="openrouter",
        litellm_model="openrouter/test/model-x",
        overrides={
            "api_key": _API_KEY,
            "extra_headers": {
                "Authorization": f"Bearer {_API_KEY}",
                "HTTP-Referer": "https://x.test",
            },
        },
    )
    p = object.__new__(LiteLLMUnifiedProvider)
    p.provider = "openrouter"
    p.call_spec = spec
    p.model = spec.litellm_model
    p.native_model = "test/model-x"
    p.litellm_config = {}
    # Neutralize the auxiliary param mutators; keep the real override-merge so
    # the credentials actually land in langchain_params before the log line.
    p._get_reasoning_effort = lambda: None
    p._merge_provider_config = lambda params: None
    p._apply_reasoning_metadata_request_defaults = lambda params: None
    p._apply_hosting_custom_llm_provider = lambda params: None

    with patch("langchain_litellm.ChatLiteLLM", _DummyChatLiteLLM):
        with caplog.at_level(logging.INFO, logger="modules.providers.litellm_unified"):
            model = p.to_langchain_model()

    # The wrapper still constructed a model with the real key (functionality
    # intact) — but the LOG must not contain the secret.
    assert isinstance(model, _DummyChatLiteLLM)
    assert model.kwargs["api_key"] == _API_KEY  # real key still passed through

    assert "LANGCHAIN WRAPPER DEBUG" in caplog.text  # the log line still fires
    assert _CANARY not in caplog.text  # ...but the secret is gone
    assert "sk-or-v1...(len=" in caplog.text  # masked form present


# ---------------------------------------------------------------------------
# RuntimeCallSpec log sites route overrides through the shared redactor, so
# they cover named variants / auth headers, not just the bare api_key.
# ---------------------------------------------------------------------------

class TestRuntimeCallSpecRedaction:
    def _spec(self) -> RuntimeCallSpec:
        return RuntimeCallSpec(
            provider_key="openrouter",
            litellm_model="openrouter/test/model-x",
            overrides={
                "api_key": _API_KEY,
                "extra_headers": {
                    "Authorization": f"Bearer {_API_KEY}",
                    "HTTP-Referer": "https://x.test",
                },
            },
        )

    def test_repr_masks_api_key_and_auth_headers(self):
        text = repr(self._spec())
        assert _CANARY not in text
        assert "sk-or-v1" in text  # non-secret prefix retained for debugging
        assert "HTTP-Referer" in text  # routing header preserved

    def test_log_call_details_emits_redacted(self, caplog):
        with caplog.at_level(logging.INFO, logger="modules.providers.runtime_call_spec"):
            self._spec().log_call_details(conversation_id=1, agent_id=2)
        assert "LLM_CALL" in caplog.text
        assert _CANARY not in caplog.text
