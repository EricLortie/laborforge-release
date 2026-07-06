"""Unit tests for modules/local_models_overlay.apply_to_litellm_params.

The runtime overlay is what keeps onboarding from timing out 100 % of the
time in local-models mode. The seeded ProviderModel claims the model has a
32K window; ollama auto-shrinks to 4K when VRAM is tight; and our default
``max_tokens=4096`` then leaves *zero* input budget. ``apply_to_litellm_params``
is the single line of defense that pins both values to something realistic at
call time. Cover it independently of the litellm_unified call graph so a
regression here is loud, not silent (the 2026-05-12 incident shape).
"""

from __future__ import annotations

import os
from unittest.mock import patch

import pytest

from modules.local_models_overlay import (
    LOCAL_OLLAMA_EMBED_KEEP_ALIVE_DEFAULT,
    LOCAL_OLLAMA_EMBED_NUM_GPU_DEFAULT,
    LOCAL_OLLAMA_MAX_PREDICT_DEFAULT,
    LOCAL_OLLAMA_NUM_CTX_DEFAULT,
    apply_to_litellm_params,
    apply_to_ollama_embedding_params,
    get_ollama_embed_keep_alive,
    get_ollama_embed_num_gpu,
    get_ollama_max_predict,
    get_ollama_num_ctx,
)


# ---------------------------------------------------------------------------
# Gating: model-prefix only (NOT the LF_LOCAL_MODELS_ENABLED env var, which
# is seed-time-only and isn't propagated to the api/worker containers)
# ---------------------------------------------------------------------------


def test_applies_to_ollama_calls_even_when_env_flag_unset(monkeypatch):
    """Critical regression guard for the 2026-05-12 incident.

    Previously this function was gated on ``LF_LOCAL_MODELS_ENABLED`` —
    which is set during seed but NOT in the runtime api/worker containers.
    Result: hook was a silent no-op in production, ollama auto-shrank the
    context window to 4 K, and 10 %% of LLM calls timed out at 300 s.

    The fix moved the gate to the model prefix alone. This test pins it:
    even when the env flag is explicitly absent, an ollama-routed call
    still gets num_ctx + max_tokens pinned.
    """
    monkeypatch.delenv("LF_LOCAL_MODELS_ENABLED", raising=False)
    params = {"model": "ollama_chat/qwen2.5:14b", "max_tokens": 4096}
    apply_to_litellm_params(params)
    assert params["num_ctx"] == LOCAL_OLLAMA_NUM_CTX_DEFAULT
    assert params["max_tokens"] == LOCAL_OLLAMA_MAX_PREDICT_DEFAULT


def test_noop_when_provider_not_ollama_regardless_of_env(monkeypatch):
    """Non-ollama providers (openrouter etc.) are untouched — both with
    and without the seed-time env flag set."""
    for env_setting in (True, False):
        if env_setting:
            monkeypatch.setenv("LF_LOCAL_MODELS_ENABLED", "1")
        else:
            monkeypatch.delenv("LF_LOCAL_MODELS_ENABLED", raising=False)
        params = {"model": "openrouter/anthropic/claude-3-haiku", "max_tokens": 4096}
        out = apply_to_litellm_params(params)
        assert "num_ctx" not in out
        assert out["max_tokens"] == 4096


# ---------------------------------------------------------------------------
# Hot path: local-mode + ollama_chat
# ---------------------------------------------------------------------------


def test_injects_num_ctx_for_ollama_chat_prefix(monkeypatch):
    monkeypatch.setenv("LF_LOCAL_MODELS_ENABLED", "1")
    params = {"model": "ollama_chat/qwen2.5:14b", "max_tokens": 4096}
    apply_to_litellm_params(params)
    assert params["num_ctx"] == LOCAL_OLLAMA_NUM_CTX_DEFAULT


def test_injects_num_ctx_for_legacy_ollama_prefix(monkeypatch):
    """Legacy ``ollama/`` prefix (no _chat) must also be caught."""
    monkeypatch.setenv("LF_LOCAL_MODELS_ENABLED", "1")
    params = {"model": "ollama/qwen2.5:14b"}
    apply_to_litellm_params(params)
    assert params["num_ctx"] == LOCAL_OLLAMA_NUM_CTX_DEFAULT


def test_caps_max_tokens_when_caller_overshoots(monkeypatch):
    monkeypatch.setenv("LF_LOCAL_MODELS_ENABLED", "1")
    params = {"model": "ollama_chat/qwen2.5:14b", "max_tokens": 4096}
    apply_to_litellm_params(params)
    assert params["max_tokens"] == LOCAL_OLLAMA_MAX_PREDICT_DEFAULT


def test_caps_max_tokens_when_unset(monkeypatch):
    """A missing max_tokens shouldn't get a 32-bit-int default from litellm."""
    monkeypatch.setenv("LF_LOCAL_MODELS_ENABLED", "1")
    params = {"model": "ollama_chat/qwen2.5:14b"}
    apply_to_litellm_params(params)
    assert params["max_tokens"] == LOCAL_OLLAMA_MAX_PREDICT_DEFAULT


def test_preserves_explicit_small_max_tokens(monkeypatch):
    """A caller-provided value that's *smaller* than the cap is respected."""
    monkeypatch.setenv("LF_LOCAL_MODELS_ENABLED", "1")
    params = {"model": "ollama_chat/qwen2.5:14b", "max_tokens": 256}
    apply_to_litellm_params(params)
    assert params["max_tokens"] == 256  # not raised to the cap


def test_preserves_explicit_num_ctx(monkeypatch):
    """A caller-provided num_ctx (e.g. tight summarization) is respected."""
    monkeypatch.setenv("LF_LOCAL_MODELS_ENABLED", "1")
    params = {"model": "ollama_chat/qwen2.5:14b", "num_ctx": 2048, "max_tokens": 4096}
    apply_to_litellm_params(params)
    assert params["num_ctx"] == 2048
    assert params["max_tokens"] == LOCAL_OLLAMA_MAX_PREDICT_DEFAULT


# ---------------------------------------------------------------------------
# Env-var tunability
# ---------------------------------------------------------------------------


def test_env_override_for_num_ctx(monkeypatch):
    monkeypatch.setenv("LF_LOCAL_MODELS_ENABLED", "1")
    monkeypatch.setenv("LF_LOCAL_MODELS_OLLAMA_NUM_CTX", "16384")
    assert get_ollama_num_ctx() == 16384

    params = {"model": "ollama_chat/qwen2.5:14b"}
    apply_to_litellm_params(params)
    assert params["num_ctx"] == 16384


def test_env_override_for_max_predict(monkeypatch):
    monkeypatch.setenv("LF_LOCAL_MODELS_ENABLED", "1")
    monkeypatch.setenv("LF_LOCAL_MODELS_OLLAMA_MAX_PREDICT", "2048")
    assert get_ollama_max_predict() == 2048

    params = {"model": "ollama_chat/qwen2.5:14b", "max_tokens": 8192}
    apply_to_litellm_params(params)
    assert params["max_tokens"] == 2048


def test_invalid_env_falls_back_to_default(monkeypatch):
    monkeypatch.setenv("LF_LOCAL_MODELS_ENABLED", "1")
    monkeypatch.setenv("LF_LOCAL_MODELS_OLLAMA_NUM_CTX", "not-a-number")
    assert get_ollama_num_ctx() == LOCAL_OLLAMA_NUM_CTX_DEFAULT


# ---------------------------------------------------------------------------
# Mutation contract
# ---------------------------------------------------------------------------


def test_returns_same_dict_object(monkeypatch):
    """Hook mutates in place AND returns; callers may use either form."""
    monkeypatch.setenv("LF_LOCAL_MODELS_ENABLED", "1")
    params = {"model": "ollama_chat/qwen2.5:14b"}
    returned = apply_to_litellm_params(params)
    assert returned is params


def test_handles_missing_model_key(monkeypatch):
    """Defensive: degenerate input shouldn't raise."""
    monkeypatch.setenv("LF_LOCAL_MODELS_ENABLED", "1")
    out = apply_to_litellm_params({})
    assert "num_ctx" not in out  # nothing to gate on, leave alone


# ---------------------------------------------------------------------------
# Embedding hook: apply_to_ollama_embedding_params
#
# The embedding analogue of apply_to_litellm_params. Pins the local embedder to
# CPU (num_gpu=0) + keeps it warm (keep_alive) so it never evicts the
# GPU-resident chat model on a shared consumer GPU. Root cause of the
# "memory hit rate 0%%" degradation on an 8 GB box: bge-m3 and the chat model
# fought over the single GPU/model slot and embedding calls hung 90-120 s.
# ---------------------------------------------------------------------------


def test_embed_pins_cpu_and_keep_alive_for_ollama(monkeypatch):
    """The hot path: an ollama embedding call gets num_gpu=0 + keep_alive."""
    monkeypatch.delenv("LF_LOCAL_MODELS_EMBED_NUM_GPU", raising=False)
    monkeypatch.delenv("LF_LOCAL_MODELS_EMBED_KEEP_ALIVE", raising=False)
    params = {"model": "ollama/bge-m3:latest", "input": ["hi"]}
    apply_to_ollama_embedding_params(params)
    assert params["num_gpu"] == LOCAL_OLLAMA_EMBED_NUM_GPU_DEFAULT == 0
    assert params["keep_alive"] == LOCAL_OLLAMA_EMBED_KEEP_ALIVE_DEFAULT


def test_embed_applies_even_when_env_flag_unset(monkeypatch):
    """Gated on the ollama prefix, NOT LF_LOCAL_MODELS_ENABLED — that flag is
    seed-time-only and absent in the runtime api/worker containers (same
    incident shape as the chat hook)."""
    monkeypatch.delenv("LF_LOCAL_MODELS_ENABLED", raising=False)
    params = {"model": "ollama_chat/bge-m3"}
    apply_to_ollama_embedding_params(params)
    assert params["num_gpu"] == 0
    assert "keep_alive" in params


def test_embed_noop_for_non_ollama(monkeypatch):
    """Cloud embedding providers (openai etc.) are untouched."""
    params = {"model": "openai/text-embedding-3-small", "input": ["hi"]}
    out = apply_to_ollama_embedding_params(params)
    assert "num_gpu" not in out
    assert "keep_alive" not in out


def test_embed_respects_caller_supplied_values(monkeypatch):
    """A caller that already set num_gpu/keep_alive (e.g. a big-VRAM tenant
    wanting GPU embeddings) is respected — idempotent, non-clobbering."""
    params = {"model": "ollama/bge-m3", "num_gpu": 99, "keep_alive": "-1"}
    apply_to_ollama_embedding_params(params)
    assert params["num_gpu"] == 99
    assert params["keep_alive"] == "-1"


def test_embed_does_not_add_chat_only_options(monkeypatch):
    """Embedding calls must NOT pick up the chat-only num_ctx/max_tokens/think
    — those are meaningless for an embedder and belong to the chat hook."""
    params = {"model": "ollama/bge-m3"}
    apply_to_ollama_embedding_params(params)
    assert "num_ctx" not in params
    assert "max_tokens" not in params
    assert "think" not in params


def test_embed_env_override_num_gpu(monkeypatch):
    """Larger-VRAM deployments can put the embedder back on the GPU."""
    monkeypatch.setenv("LF_LOCAL_MODELS_EMBED_NUM_GPU", "999")
    assert get_ollama_embed_num_gpu() == 999
    params = {"model": "ollama/bge-m3"}
    apply_to_ollama_embedding_params(params)
    assert params["num_gpu"] == 999


def test_embed_env_override_keep_alive(monkeypatch):
    monkeypatch.setenv("LF_LOCAL_MODELS_EMBED_KEEP_ALIVE", "-1")
    assert get_ollama_embed_keep_alive() == "-1"
    params = {"model": "ollama/bge-m3"}
    apply_to_ollama_embedding_params(params)
    assert params["keep_alive"] == "-1"


def test_embed_invalid_num_gpu_env_falls_back(monkeypatch):
    monkeypatch.setenv("LF_LOCAL_MODELS_EMBED_NUM_GPU", "not-an-int")
    assert get_ollama_embed_num_gpu() == LOCAL_OLLAMA_EMBED_NUM_GPU_DEFAULT


def test_embed_returns_same_dict_object(monkeypatch):
    params = {"model": "ollama/bge-m3"}
    assert apply_to_ollama_embedding_params(params) is params


def test_embed_handles_missing_model_key(monkeypatch):
    out = apply_to_ollama_embedding_params({})
    assert "num_gpu" not in out
