"""Regression test for the RAG vector-embedding call signature.

`BaseVectorProvider._get_embedding_from_providers` used to call the unified
provider as ``client.embeddings(text, model=clean_model_name, ...)``. But
``LiteLLMUnifiedProvider.embeddings()`` has **no ``model`` parameter** (it
resolves the embedding model internally from ecosystem config, by design). So
on the prod content-vectorization path (`use_litellm=True` is hardcoded) the
primary call raised ``TypeError`` on *every* RAG embed and silently fell back to
the bare ``client.embeddings(text)`` — which drops conversation/workflow/skill/
request_metadata attribution and doubled the call attempts. Observed live
2026-06-16: 132 ``TypeError: ...embeddings() got an unexpected keyword argument
'model'`` during a prod_launch seed.

This test pins the fixed contract by using a stub whose ``embeddings`` has the
*real* signature (no ``model`` kwarg), so passing ``model=`` would genuinely
raise ``TypeError`` and trigger the lossy fallback — making the assertions fail
on the buggy code and pass on the fix.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest


def _make_real_signature_client():
    """A client whose embeddings() matches LiteLLMUnifiedProvider.embeddings —
    i.e. it accepts the attribution kwargs but NOT ``model``. Records every call
    so we can assert there was exactly one (no TypeError fallback) and that the
    attribution kwargs survived."""
    calls: list[dict] = []

    def _embed(
        text,
        conversation_id=None,
        message_id=None,
        workflow_execution_id=None,
        skill_execution_id=None,
        request_metadata=None,
        idempotency_key=None,
    ):
        calls.append(
            {
                "text": text,
                "conversation_id": conversation_id,
                "workflow_execution_id": workflow_execution_id,
                "skill_execution_id": skill_execution_id,
                "request_metadata": request_metadata,
            }
        )
        return [0.1, 0.2, 0.3]

    client = MagicMock()
    client.embeddings = _embed
    # LiteLLMUnifiedProvider records its own embedding usage; setting this True
    # mirrors prod so _get_embedding_from_providers skips the extra cost-record
    # path (not under test here).
    client.records_own_embedding_usage = True
    return client, calls


def _stub_provider(ecosystem_id: int = 42):
    from modules.providers.vector.base import BaseVectorProvider

    class _StubVectorProvider(BaseVectorProvider):
        def _initialize_client(self):  # no live backend in a unit test
            self.client = None

    # Allow instantiation without implementing every abstract collection/search
    # method — none of them are exercised by _get_embedding_from_providers.
    _StubVectorProvider.__abstractmethods__ = frozenset()
    return _StubVectorProvider(ecosystem_id=ecosystem_id, connection_config={})


def test_vector_embedding_omits_model_and_preserves_attribution(monkeypatch):
    client, calls = _make_real_signature_client()
    monkeypatch.setattr(
        "modules.providers.factory.get_llm_client", lambda *a, **kw: client
    )

    provider = _stub_provider(ecosystem_id=42)
    result = provider._get_embedding_from_providers(
        "hello world",
        "openrouter:qwen/qwen3-embedding-8b",
        request_metadata={"operation": "vector.embedding"},
        conversation_id=13,
        workflow_execution_id=21,
        skill_execution_id=34,
    )

    assert result == [0.1, 0.2, 0.3]
    # Exactly one call: the buggy code TypeError'd on the primary (model=) and
    # fell back to a second bare embeddings(text) call.
    assert len(calls) == 1, f"expected a single embeddings() call, got {len(calls)}"

    c = calls[0]
    # The fix must carry attribution through (the lossy fallback dropped these).
    assert c["conversation_id"] == 13
    assert c["workflow_execution_id"] == 21
    assert c["skill_execution_id"] == 34
    assert c["request_metadata"] == {"operation": "vector.embedding"}
