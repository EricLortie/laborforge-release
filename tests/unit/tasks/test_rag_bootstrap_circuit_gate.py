"""Tests for the embedding-provider circuit-breaker gate in
``modules.tasks.rag_bootstrap_tasks._embedding_circuit_open``.

Pins the 2026-06-02 fix: when the embedding provider's circuit is
open, the RAG bootstrap beat MUST NOT queue new RAG tasks.

Audit evidence on 2026-06-02 (post-PR #486):
- 189 paused RAG tasks accumulated over 4h because bootstrap kept
  queuing new work against OpenRouter while the shared-credential
  embedding provider was budget-exhausted.
- Cause: the existing ``_has_active_rag_task`` dedup only counts
  ``scheduled / queued / processing`` tasks; ``paused`` is excluded,
  so each beat cycle requeued new tasks for the same content.

A first fix shipped in PR #490 but had a bug: the caller passed
``EcosystemVectorProvider.provider_name`` (the vector STORAGE
backend, e.g. ``"pgvector"``) as the LLM provider. The circuit
lookup against ``"pgvector"`` found nothing and defaulted to
``CLOSED``, so the gate never fired — observed live at 270+ paused
tasks and still climbing post-#490.

This PR fixes that by parsing the LLM provider directly out of
``embedding_model`` (canonical ``"provider:model"`` format from
``ecosystem_vector_providers.embedding_model``), so the caller can
no longer pass the wrong value. The fix mirrors the chat path's
``ProviderHealthService.get_circuit_state`` check in
``modules/scheduler/__init__.py::_execute_agent_task``.
"""

from __future__ import annotations

import inspect
from unittest.mock import Mock, patch


# ---------------------------------------------------------------------------
# Embedding-model parser tests (the new helper that fixes the bug).
# ---------------------------------------------------------------------------


def test_parses_canonical_colon_format():
    """``ecosystem_vector_providers.embedding_model`` stores values
    in canonical ``"provider:model"`` colon-separated form. The
    parser must split that into the LLM provider name (used to query
    ``provider_circuit_breakers.provider``) and a slash-format model
    name (the format the circuit-breaker table actually stores)."""
    from modules.tasks.rag_bootstrap_tasks import _parse_embedding_model_ref

    provider, model = _parse_embedding_model_ref(
        "openrouter:qwen/qwen3-embedding-8b"
    )
    assert provider == "openrouter", (
        "LLM provider must be the prefix before ':' — not the vector "
        "storage backend like 'pgvector'. Passing 'pgvector' to "
        "get_circuit_state was the bug that left the gate inert."
    )
    assert model == "openrouter/qwen/qwen3-embedding-8b", (
        "Circuit-breaker storage format is slash-joined with provider "
        "prefix — e.g. 'openrouter/qwen/qwen3-embedding-8b'. Without "
        "this normalization the model lookup would miss."
    )


def test_parser_returns_none_on_missing_value():
    """A missing/empty embedding_model means the caller has no
    config — return (None, None) so the gate is skipped and bootstrap
    falls through to the per-task graceful-pause path."""
    from modules.tasks.rag_bootstrap_tasks import _parse_embedding_model_ref

    assert _parse_embedding_model_ref(None) == (None, None)
    assert _parse_embedding_model_ref("") == (None, None)


def test_parser_returns_none_on_malformed_value():
    """Values without a colon don't conform to the convention. Don't
    try to guess — fall through. (A future tightening could insist
    on the format and log a warning; today the contract is permissive.)"""
    from modules.tasks.rag_bootstrap_tasks import _parse_embedding_model_ref

    # No colon at all
    assert _parse_embedding_model_ref("openrouter/qwen/qwen3-embedding-8b") == (None, None)
    # Colon-only / empty halves
    assert _parse_embedding_model_ref(":model") == (None, None)
    assert _parse_embedding_model_ref("provider:") == (None, None)


def test_parser_strips_whitespace():
    """Defensive: don't fail on incidental whitespace around the
    separator (config sometimes round-trips through YAML/jsonb)."""
    from modules.tasks.rag_bootstrap_tasks import _parse_embedding_model_ref

    provider, model = _parse_embedding_model_ref(
        "  openrouter : qwen/qwen3-embedding-8b  "
    )
    assert provider == "openrouter"
    assert model == "openrouter/qwen/qwen3-embedding-8b"


# ---------------------------------------------------------------------------
# Helper-level tests — pure logic, no DB needed.
# ---------------------------------------------------------------------------


def _make_circuit_info(state_value):
    """Build a minimal CircuitInfo-like object the helper consumes."""
    info = Mock()
    state = Mock()
    state.value = state_value
    info.state = state
    info.last_error_type = "budget"
    return info


def test_circuit_open_returns_reason_string():
    """When ``get_circuit_state`` reports ``state.value == 'open'``
    on any scope, the helper returns a non-None reason string that
    the bootstrap loop uses to skip this content."""
    from modules.tasks.rag_bootstrap_tasks import _embedding_circuit_open

    fake_service = Mock()
    fake_service.get_circuit_state.return_value = _make_circuit_info("open")

    with patch(
        "modules.services.provider_health_service.ProviderHealthService",
        return_value=fake_service,
    ):
        reason = _embedding_circuit_open(
            db=Mock(),
            ecosystem_id=1,
            embedding_model="openrouter:qwen/qwen3-embedding-8b",
        )

    assert reason is not None, (
        "Open circuit must produce a reason string so the bootstrap "
        "loop logs why content was skipped"
    )
    assert "circuit_open" in reason, (
        f"reason should be prefixed with circuit_open for log grep-ability; "
        f"got {reason!r}"
    )


def test_circuit_closed_returns_none():
    """When the circuit is closed on every check scope, the helper
    returns None so bootstrap proceeds to queue work normally."""
    from modules.tasks.rag_bootstrap_tasks import _embedding_circuit_open

    fake_service = Mock()
    fake_service.get_circuit_state.return_value = _make_circuit_info("closed")

    with patch(
        "modules.services.provider_health_service.ProviderHealthService",
        return_value=fake_service,
    ):
        reason = _embedding_circuit_open(
            db=Mock(),
            ecosystem_id=1,
            embedding_model="openrouter:qwen/qwen3-embedding-8b",
        )

    assert reason is None, (
        "Closed circuit must return None so bootstrap proceeds to queue "
        "the content normally"
    )


def test_half_open_is_treated_as_closed():
    """``half_open`` is the recovery-probe state — one request is
    allowed through to test the provider. Treating it as closed lets
    bootstrap queue ONE task to act as that probe; if it fails, the
    state flips back to ``open`` and subsequent sweeps stop again.
    Treating half_open as open would never let the system recover."""
    from modules.tasks.rag_bootstrap_tasks import _embedding_circuit_open

    fake_service = Mock()
    fake_service.get_circuit_state.return_value = _make_circuit_info("half_open")

    with patch(
        "modules.services.provider_health_service.ProviderHealthService",
        return_value=fake_service,
    ):
        reason = _embedding_circuit_open(
            db=Mock(),
            ecosystem_id=1,
            embedding_model="openrouter:qwen/qwen3-embedding-8b",
        )

    assert reason is None, (
        "half_open must allow probe traffic — returning a skip reason "
        "would prevent the recovery probe and the system would never "
        "rediscover that the provider is healthy"
    )


def test_no_embedding_model_returns_none():
    """If we can't determine the embedding provider from the config,
    fall through to the per-task graceful-pause path rather than
    blocking bootstrap entirely. (Defensive: a misconfigured row
    shouldn't take the whole sweep down.)"""
    from modules.tasks.rag_bootstrap_tasks import _embedding_circuit_open

    reason = _embedding_circuit_open(
        db=Mock(),
        ecosystem_id=1,
        embedding_model=None,
    )

    assert reason is None


def test_health_service_exception_returns_none():
    """If ``ProviderHealthService`` itself errors, the helper must
    NOT take bootstrap down with it. Returning None lets bootstrap
    proceed; if the underlying call really is broken, the per-task
    ``_is_graceful_rag_pause`` path will catch the budget error
    cleanly. The circuit gate is a courtesy, not a contract."""
    from modules.tasks.rag_bootstrap_tasks import _embedding_circuit_open

    fake_service = Mock()
    fake_service.get_circuit_state.side_effect = RuntimeError("db unavailable")

    with patch(
        "modules.services.provider_health_service.ProviderHealthService",
        return_value=fake_service,
    ):
        reason = _embedding_circuit_open(
            db=Mock(),
            ecosystem_id=1,
            embedding_model="openrouter:qwen/qwen3-embedding-8b",
        )

    assert reason is None, (
        "Health-service errors must not block bootstrap — per-task "
        "graceful pause still catches the real failure downstream"
    )


def test_three_scope_check_matches_chat_preflight():
    """The helper must check the same three scopes the chat
    preflight in ``_execute_agent_task`` checks: ecosystem-pinned,
    global-model, and global-provider. Any open breaker on any
    scope is sufficient to skip the content. This catches the
    shared-credential failure case — when chat opens an
    ecosystem-scope breaker, bootstrap on a different ecosystem
    might still need to know about the global-provider breaker.

    Also pins the **correct** provider/model values being passed —
    the original bug was that we called get_circuit_state with
    provider='pgvector', which never matched any circuit row."""
    from modules.tasks.rag_bootstrap_tasks import _embedding_circuit_open

    fake_service = Mock()
    # Return a closed CircuitInfo every call (we only care about call args).
    fake_service.get_circuit_state.return_value = _make_circuit_info("closed")

    with patch(
        "modules.services.provider_health_service.ProviderHealthService",
        return_value=fake_service,
    ):
        _embedding_circuit_open(
            db=Mock(),
            ecosystem_id=42,
            embedding_model="openrouter:qwen/qwen3-embedding-8b",
        )

    # Three scopes, in this order.
    calls = fake_service.get_circuit_state.call_args_list
    assert len(calls) == 3, (
        f"Expected 3 scope checks (ecosystem / global-model / "
        f"global-provider); got {len(calls)}"
    )

    # Critically: every call must pass provider='openrouter', NOT
    # 'pgvector' (the vector storage backend). That was the live
    # post-#490 bug.
    for idx, (_, kwargs) in enumerate(calls):
        assert kwargs.get("provider") == "openrouter", (
            f"Call {idx}: provider must be the LLM provider parsed "
            f"from embedding_model ('openrouter'), NOT the vector "
            f"storage backend. Got {kwargs.get('provider')!r}."
        )

    # First check: ecosystem-pinned, model-pinned (slash-format).
    _, first_kwargs = calls[0]
    assert first_kwargs.get("ecosystem_id") == 42
    assert first_kwargs.get("model") == "openrouter/qwen/qwen3-embedding-8b", (
        "Circuit-breaker storage uses provider-prefix slash format; "
        "passing the raw 'provider:model' colon form would miss the row."
    )
    # Second check: global model.
    _, second_kwargs = calls[1]
    assert second_kwargs.get("ecosystem_id") is None
    assert second_kwargs.get("model") == "openrouter/qwen/qwen3-embedding-8b"
    # Third check: global provider, no model.
    _, third_kwargs = calls[2]
    assert third_kwargs.get("ecosystem_id") is None
    assert third_kwargs.get("model") is None


# ---------------------------------------------------------------------------
# Regression guard for the post-#490 bug
# ---------------------------------------------------------------------------


def test_does_not_query_with_storage_backend_name():
    """This is the exact bug PR #490 shipped with: the caller passed
    ``EcosystemVectorProvider.provider_name`` (= ``"pgvector"``) as
    the LLM provider. Circuit lookup against ``"pgvector"`` returned
    no row → defaulted to CLOSED → gate inert → 270+ paused tasks
    accumulated.

    The new helper parses the LLM provider out of ``embedding_model``
    itself, so the caller cannot make this mistake again. This test
    confirms the helper never invokes the health service with a
    storage-backend-shaped name."""
    from modules.tasks.rag_bootstrap_tasks import _embedding_circuit_open

    fake_service = Mock()
    fake_service.get_circuit_state.return_value = _make_circuit_info("closed")

    with patch(
        "modules.services.provider_health_service.ProviderHealthService",
        return_value=fake_service,
    ):
        _embedding_circuit_open(
            db=Mock(),
            ecosystem_id=1,
            embedding_model="openrouter:qwen/qwen3-embedding-8b",
        )

    forbidden_provider_names = {"pgvector", "chromadb", "weaviate", "qdrant"}
    for _, kwargs in fake_service.get_circuit_state.call_args_list:
        assert kwargs.get("provider") not in forbidden_provider_names, (
            f"Helper called get_circuit_state with a vector-storage "
            f"backend name ({kwargs.get('provider')!r}); that's the "
            f"original PR #490 bug. The LLM provider parsed from "
            f"embedding_model is what circuit_breakers indexes on."
        )


# ---------------------------------------------------------------------------
# Source-introspection drift guards
# ---------------------------------------------------------------------------


def test_bootstrap_loop_calls_circuit_gate():
    """``_bootstrap_pending_rag_impl`` must call
    ``_embedding_circuit_open`` and increment a
    ``skipped_circuit_open`` counter when it returns a non-None
    reason. Drift guard via source introspection so we notice if
    someone removes the gate."""
    from modules.tasks import rag_bootstrap_tasks

    source = inspect.getsource(rag_bootstrap_tasks._bootstrap_pending_rag_impl)
    assert "_embedding_circuit_open(" in source, (
        "_bootstrap_pending_rag_impl must call _embedding_circuit_open "
        "as a pre-flight; without it, the beat queues new tasks against "
        "a known-degraded embedding provider and they all end up paused"
    )
    assert "skipped_circuit_open" in source, (
        "The skip counter must be threaded through results so operators "
        "can see why bootstrap was a no-op during degradation"
    )


def test_bootstrap_loop_does_not_pass_storage_backend_to_gate():
    """Drift guard: the call site must not regress to passing
    ``provider.provider_name`` (the vector-storage backend) as the
    LLM provider to the gate. The new helper signature doesn't
    accept ``embedding_provider`` at all, so this guards against
    re-introducing it via a future refactor."""
    from modules.tasks import rag_bootstrap_tasks

    source = inspect.getsource(rag_bootstrap_tasks._bootstrap_pending_rag_impl)
    # The bad parameter name MUST NOT appear in the call to
    # _embedding_circuit_open. (It may appear elsewhere in the file
    # for logging context — that's why this assertion looks at the
    # impl source only, not the module source.)
    assert "embedding_provider=" not in source, (
        "Don't pass embedding_provider to _embedding_circuit_open — "
        "the helper parses the LLM provider from embedding_model "
        "itself. Re-adding embedding_provider invites the original "
        "PR #490 bug (callers passed 'pgvector' instead of 'openrouter')."
    )
