"""Tests for `modules.utils.get_embedding` cost-attribution wrapping.

The legacy implementation bypassed `litellm_cost_callback.call_context`,
so every embedding from `prompt_budget`, `ontology_service`,
`tool_embedding_service`, and the admin/test routes wrote a
`UnifiedCostRecord` with no primary attribution. Observed live: 100% of
unattributed cost records over 2-hour windows came through this single
function.

These tests pin:
  * `get_embedding` activates a `call_context` around the underlying
    provider call (so the litellm callback can read attribution).
  * The caller-supplied `operation` tag is propagated into the context.
  * When no operation is provided, the default
    `"embedding_legacy_utils"` is used — non-empty so the row attributes
    cleanly under `request_metadata.task_id`.
  * `agent_id` / `conversation_id` flow through when supplied.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest


@pytest.fixture(autouse=True)
def _provider_config_stub(monkeypatch):
    """Stub out CascadingConfigManager and get_llm_client so get_embedding
    runs without touching the live cascade or LLM providers."""

    class _StubCascadingConfigManager:
        def get_provider_config(self, _eco, _provider):
            return {
                "client_class": "modules.providers.test_stub:Client",
                "chat_model": "stub-chat",
                "embedding_model": "stub-embedding",
                "reasoning_model": "stub-chat",
                "default_embedding_model": "stub-embedding",
            }

        def get_vector_setting(self, _eco, _key, _default):
            return "openrouter:qwen/qwen3-embedding-8b"

    monkeypatch.setattr(
        "modules.cascading_config.CascadingConfigManager",
        _StubCascadingConfigManager,
    )


def _make_capturing_client():
    """Return a stub client whose `embeddings` records the active call_context."""
    captured = {}

    def _embed(text):
        from modules.providers.litellm_cost_callback import get_call_context
        captured["context"] = dict(get_call_context())
        captured["text"] = text
        return [0.1, 0.2, 0.3]

    client = MagicMock()
    client.embeddings.side_effect = _embed
    return client, captured


def test_get_embedding_activates_call_context(monkeypatch):
    """The base contract: calling `get_embedding` must enter a non-empty
    `call_context` before invoking the provider's `embeddings` method.
    Without the wrap, the litellm cost callback writes the row with no
    attribution."""
    from modules import utils

    client, captured = _make_capturing_client()
    monkeypatch.setattr("modules.providers.factory.get_llm_client", lambda *a, **kw: client)

    result = utils.get_embedding("hello world", ecosystem_id=42)

    assert result == [0.1, 0.2, 0.3]
    assert captured["context"], "no call_context active when client.embeddings was invoked"
    assert captured["context"].get("ecosystem_id") == 42


def test_default_operation_tag_lands_when_caller_doesnt_pass_one(monkeypatch):
    """If the caller doesn't pass `operation=`, the default
    `embedding_legacy_utils` must be set so the cost-attribution
    integrity check accepts the row as attributed."""
    from modules import utils

    client, captured = _make_capturing_client()
    monkeypatch.setattr("modules.providers.factory.get_llm_client", lambda *a, **kw: client)

    utils.get_embedding("payload", ecosystem_id=1)
    assert captured["context"].get("operation") == "embedding_legacy_utils"


def test_caller_supplied_operation_overrides_default(monkeypatch):
    """Hot-path callers like `prompt_budget` and `ontology_service`
    pass an explicit operation tag; verify it flows through to
    call_context."""
    from modules import utils

    client, captured = _make_capturing_client()
    monkeypatch.setattr("modules.providers.factory.get_llm_client", lambda *a, **kw: client)

    utils.get_embedding(
        "payload",
        ecosystem_id=1,
        operation="prompt_budget.query_embedding",
    )
    assert captured["context"].get("operation") == "prompt_budget.query_embedding"


def test_agent_id_and_conversation_id_flow_through(monkeypatch):
    """When the caller has agent/conversation context, those land in
    call_context (better primary attribution than just `operation`)."""
    from modules import utils

    client, captured = _make_capturing_client()
    monkeypatch.setattr("modules.providers.factory.get_llm_client", lambda *a, **kw: client)

    utils.get_embedding(
        "payload",
        ecosystem_id=42,
        agent_id=7,
        conversation_id=13,
        operation="conversation_context.embed",
    )
    ctx = captured["context"]
    assert ctx.get("agent_id") == 7
    assert ctx.get("conversation_id") == 13
    assert ctx.get("ecosystem_id") == 42
    assert ctx.get("operation") == "conversation_context.embed"


def test_provider_failure_propagates(monkeypatch):
    """Failure paths still raise so callers can decide retry/degrade
    semantics — the call_context wrap doesn't swallow."""
    from modules import utils

    client = MagicMock()
    client.embeddings.side_effect = RuntimeError("provider unreachable")
    monkeypatch.setattr("modules.providers.factory.get_llm_client", lambda *a, **kw: client)

    with pytest.raises(RuntimeError, match="provider unreachable"):
        utils.get_embedding("payload", ecosystem_id=1)
