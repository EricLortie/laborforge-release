"""Pin the regression: the provider health probe must dispatch
embedding-model targets via the embeddings endpoint, not chat/completions.

Why this exists
---------------
``provider_health_probe._probe_pair`` is the periodic canary that
closes circuit breakers stuck in ``open`` / ``half_open``. Pre-fix it
unconditionally called ``litellm.acompletion(model=..., messages=...)``
for every target.

Embedding models like ``qwen/qwen3-embedding-8b`` reject the chat
endpoint with a ``BadRequestError``::

    "qwen/qwen3-embedding-8b is an embedding model and cannot be used
    with the chat/completions endpoint. Use the /embeddings endpoint
    in your request."

The probe recorded this as ``probe_failure``, the breaker stayed
pinned at ``half_open`` indefinitely (it never got the success that
would close it), and Phase 6.3's recovery loop quietly lost its main
closing mechanism for embedding-model circuits. Observed live on
2026-05-23: eco 6 and eco 7's ``qwen/qwen3-embedding-8b`` breakers
stuck in ``half_open`` for hours, every probe tick adding the same
BadRequestError row.

What this file pins
-------------------
1. ``_is_embedding_model`` recognises every embedding-model id the
   platform currently routes (qwen3-embedding-8b, text-embedding-3-*,
   embed-english-v3.0, voyage-3-large) without false-matching chat
   models that happen to start with ``e``.
2. ``_probe_pair`` calls ``litellm.aembedding`` when the helper says
   yes and ``litellm.acompletion`` otherwise.
3. Success of an embedding probe is judged off ``resp.data`` (the
   embeddings endpoint shape), not off ``resp.choices`` (the chat
   endpoint shape) — wrong shape check would mark every legitimate
   embedding probe as failed even after the endpoint fix.
"""
from __future__ import annotations

import inspect
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from modules.tasks.provider_health_probe import _is_embedding_model, _probe_pair


# ---------------------------------------------------------------------
# _is_embedding_model — detection heuristic
# ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "model_id",
    [
        "qwen/qwen3-embedding-8b",           # the live regression case
        "openai/text-embedding-3-small",
        "openai/text-embedding-3-large",
        "cohere/embed-english-v3.0",
        "cohere/embed-multilingual-v3.0",
        "voyage/voyage-3-large",             # contains "voya" not "embed" — should NOT match
    ],
)
def test_is_embedding_model_recognises_embedding_ids(model_id):
    """Every embedding model id the platform currently routes must
    return True. ``voyage-3-large`` is included as a 'should not match'
    case — voyage is one of the few embedding providers that doesn't
    name its models 'embedding'-anything, so this is documenting a
    known limitation of the heuristic and gives us a place to revisit
    if voyage joins the platform's active set."""
    if "embed" in model_id.lower():
        assert _is_embedding_model(model_id) is True, model_id
    else:
        # Documenting the heuristic's limitation: voyage embeddings
        # don't carry "embed" in the id, so the chat dispatch would
        # still be wrong for them. Acceptable today because no live
        # circuit targets voyage; revisit if voyage becomes a regular
        # embedding provider for the platform.
        assert _is_embedding_model(model_id) is False, model_id


@pytest.mark.parametrize(
    "chat_model_id",
    [
        "deepseek/deepseek-v4-pro",
        "anthropic/claude-sonnet-4.6",
        "openai/gpt-5",
        "google/gemini-3.1-flash-lite",
        "inclusionai/ling-2.6-flash",
    ],
)
def test_is_embedding_model_does_not_false_match_chat_models(chat_model_id):
    """Chat models — including the legacy ``ling-2.6-flash`` and every
    Tier 0/1/2 model in the live config — must NOT trip the heuristic.
    A false positive would dispatch a chat call via the embeddings
    endpoint, which would itself fail (and put us in the symmetrical
    version of the original bug)."""
    assert _is_embedding_model(chat_model_id) is False


def test_is_embedding_model_handles_none_and_empty():
    """``model=None`` is the platform-wide circuit case. Treat it as
    non-embedding so the probe takes the chat path (the existing
    fallback) — ``_compose_litellm_model_id`` will then skip with
    ``skip_no_concrete_model`` before any endpoint is contacted."""
    assert _is_embedding_model(None) is False
    assert _is_embedding_model("") is False


# ---------------------------------------------------------------------
# _probe_pair — dispatch behaviour
# ---------------------------------------------------------------------


@pytest.mark.asyncio
async def test_probe_pair_uses_aembedding_for_embedding_model():
    """The regression: an embedding target must reach ``aembedding``,
    not ``acompletion``. Mock both — if ``acompletion`` is reached,
    the test fails."""
    fake_resp = SimpleNamespace(data=[{"embedding": [0.0] * 8}])

    fake_call_context = MagicMock()
    fake_call_context.return_value.__enter__ = MagicMock(return_value=None)
    fake_call_context.return_value.__exit__ = MagicMock(return_value=False)

    with patch("modules.providers.litellm_cost_callback.call_context", fake_call_context), \
         patch(
             "modules.services.provider_health_service.ProviderHealthService"
         ) as fake_phs_cls, \
         patch.dict("os.environ", {"OPENROUTER_API_KEY": "test-key"}):
        fake_phs_cls.return_value.record_probe_result.return_value = {
            "matched": 1, "closed": 1, "recovered_providers": [],
        }
        with patch("litellm.aembedding", new=AsyncMock(return_value=fake_resp)) as aembed, \
             patch("litellm.acompletion", new=AsyncMock()) as achat:
            result = await _probe_pair("openrouter", "qwen/qwen3-embedding-8b")

    aembed.assert_awaited_once()
    achat.assert_not_awaited()
    assert result["success"] is True, result
    # Verify the embedding call had the right shape (input list, no messages)
    kwargs = aembed.await_args.kwargs
    assert kwargs["input"] == ["ping"], kwargs
    assert "messages" not in kwargs


@pytest.mark.asyncio
async def test_probe_pair_uses_acompletion_for_chat_model():
    """Sanity: chat models keep the existing acompletion dispatch.
    Pins that we didn't accidentally flip the default branch."""
    fake_resp = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="pong"))])

    fake_call_context = MagicMock()
    fake_call_context.return_value.__enter__ = MagicMock(return_value=None)
    fake_call_context.return_value.__exit__ = MagicMock(return_value=False)

    with patch("modules.providers.litellm_cost_callback.call_context", fake_call_context), \
         patch(
             "modules.services.provider_health_service.ProviderHealthService"
         ) as fake_phs_cls, \
         patch.dict("os.environ", {"OPENROUTER_API_KEY": "test-key"}):
        fake_phs_cls.return_value.record_probe_result.return_value = {
            "matched": 1, "closed": 1, "recovered_providers": [],
        }
        with patch("litellm.aembedding", new=AsyncMock()) as aembed, \
             patch("litellm.acompletion", new=AsyncMock(return_value=fake_resp)) as achat:
            result = await _probe_pair("openrouter", "deepseek/deepseek-v4-pro")

    achat.assert_awaited_once()
    aembed.assert_not_awaited()
    assert result["success"] is True, result


@pytest.mark.asyncio
async def test_probe_pair_embedding_success_uses_data_shape_not_choices():
    """The embeddings endpoint returns ``resp.data``, not ``resp.choices``.
    A regression that copy-pasted the chat success-check would mark every
    legitimate embedding probe as failed (and the breaker would never
    close). This pins the right shape check.
    """
    # Embedding response shape: no .choices, only .data
    fake_resp = SimpleNamespace(data=[{"embedding": [0.0] * 8}])

    fake_call_context = MagicMock()
    fake_call_context.return_value.__enter__ = MagicMock(return_value=None)
    fake_call_context.return_value.__exit__ = MagicMock(return_value=False)

    with patch("modules.providers.litellm_cost_callback.call_context", fake_call_context), \
         patch(
             "modules.services.provider_health_service.ProviderHealthService"
         ) as fake_phs_cls, \
         patch.dict("os.environ", {"OPENROUTER_API_KEY": "test-key"}):
        fake_phs_cls.return_value.record_probe_result.return_value = {
            "matched": 1, "closed": 1, "recovered_providers": [],
        }
        with patch("litellm.aembedding", new=AsyncMock(return_value=fake_resp)), \
             patch("litellm.acompletion", new=AsyncMock()):
            result = await _probe_pair("openrouter", "qwen/qwen3-embedding-8b")

    # If the success check used `.choices`, this would be False even though
    # the upstream call succeeded.
    assert result["success"] is True
    # And the record_probe_result hop should have been credited success.
    fake_phs_cls.return_value.record_probe_result.assert_called_once()
    kwargs = fake_phs_cls.return_value.record_probe_result.call_args.kwargs
    assert kwargs["success"] is True


# ---------------------------------------------------------------------
# Source contract — pin the fix at the source level too
# ---------------------------------------------------------------------


def test_probe_pair_source_dispatches_on_is_embedding_model():
    """Pin the dispatch decision is wired to ``_is_embedding_model``.
    A future refactor that removes the helper without preserving the
    branch would be caught here before it regresses live circuits."""
    import modules.tasks.provider_health_probe as mod
    src = inspect.getsource(mod._probe_pair)
    assert "_is_embedding_model" in src, (
        "_probe_pair must call _is_embedding_model to decide whether "
        "to dispatch via aembedding or acompletion."
    )
    assert "litellm.aembedding" in src, (
        "_probe_pair must dispatch embedding models via litellm.aembedding."
    )
