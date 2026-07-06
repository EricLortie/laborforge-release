"""Regression guard: to_langchain_model must forward Ollama options to ChatLiteLLM.

The 2026-07-04 incident shape: the local-models overlay writes Ollama-specific
runtime options (``num_ctx`` AND ``think``) as TOP-LEVEL kwargs. ChatLiteLLM is a
pydantic model with ``extra="ignore"`` and only forwards Ollama options through
``model_kwargs`` — any unrecognized top-level kwarg is SILENTLY DROPPED.

``num_ctx`` was being relocated into ``model_kwargs``; ``think`` was not. So
``think=false`` never reached Ollama on the LangChain agent-chat path (the one
agents actually use via graph_executor). qwen3:8b kept its default reasoning
trace on, emitted ``<think>`` tokens that graph_executor strips, and left agent
content EMPTY — local agents replied with nothing.

The direct ``litellm.completion`` paths (seed / acompletion / chat_stream)
forward top-level ``think`` fine, so the gap only showed on ChatLiteLLM. These
tests pin the relocation at the ChatLiteLLM boundary so a regression is loud.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

import modules.providers.litellm_unified as lu
from modules.local_models_overlay import LOCAL_OLLAMA_NUM_CTX_DEFAULT
from modules.providers.runtime_call_spec import RuntimeCallSpec


def _build_langchain_model(litellm_model: str, provider: str):
    """Construct the provider with an explicit call_spec (bypasses the resolver)
    and return the real ChatLiteLLM to_langchain_model() produces.

    ``_test_mode_active`` is patched off so we build the real ChatLiteLLM rather
    than the FakeListChatModel stub — the stub never runs the relocation code.
    """
    spec = RuntimeCallSpec(
        provider_key=provider, litellm_model=litellm_model, overrides={}
    )
    with patch.object(lu, "_test_mode_active", return_value=False):
        provider_obj = lu.LiteLLMUnifiedProvider(
            provider=provider, ecosystem_id=1, runtime_call_spec=spec
        )
        return provider_obj.to_langchain_model()


def test_think_false_reaches_model_kwargs_for_qwen3(monkeypatch):
    """THE regression: a thinking ollama model (qwen3) must carry think=False in
    model_kwargs — not as a top-level kwarg ChatLiteLLM silently ignores."""
    monkeypatch.setenv("LF_LOCAL_MODELS_ENABLED", "1")
    model = _build_langchain_model("ollama_chat/qwen3:8b", "ollama")

    mk = getattr(model, "model_kwargs", {}) or {}
    assert "think" in mk, "think dropped from model_kwargs — ChatLiteLLM will ignore it"
    assert mk["think"] is False
    # ChatLiteLLM has no recognized top-level `think` field; if it ever leaked
    # there it would be silently dropped (the exact bug).
    assert not getattr(model, "think", None)


def test_num_ctx_also_reaches_model_kwargs_for_qwen3(monkeypatch):
    """num_ctx must ride alongside think in model_kwargs (regression 2026-05-12)."""
    monkeypatch.setenv("LF_LOCAL_MODELS_ENABLED", "1")
    model = _build_langchain_model("ollama_chat/qwen3:8b", "ollama")

    mk = getattr(model, "model_kwargs", {}) or {}
    assert mk.get("num_ctx") == LOCAL_OLLAMA_NUM_CTX_DEFAULT


def test_non_thinking_ollama_gets_num_ctx_but_not_think(monkeypatch):
    """qwen2.5 is not a thinking family — it gets num_ctx pinned but no think
    key (we never pass an unsupported option to a model that lacks it)."""
    monkeypatch.setenv("LF_LOCAL_MODELS_ENABLED", "1")
    model = _build_langchain_model("ollama_chat/qwen2.5:14b", "ollama")

    mk = getattr(model, "model_kwargs", {}) or {}
    assert "num_ctx" in mk
    assert "think" not in mk


def test_non_ollama_model_gets_no_ollama_options(monkeypatch):
    """A cloud model (openrouter) must not receive num_ctx/think at all."""
    monkeypatch.setenv("LF_LOCAL_MODELS_ENABLED", "1")
    model = _build_langchain_model(
        "openrouter/anthropic/claude-3-haiku", "openrouter"
    )

    mk = getattr(model, "model_kwargs", {}) or {}
    assert "num_ctx" not in mk
    assert "think" not in mk
