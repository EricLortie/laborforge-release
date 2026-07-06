"""Tests for ``LiteLLMUnifiedProvider._build_usage_idempotency_key``.

Regression coverage for the May 2026 metering-inflation incident. The
key-builder previously emitted a stable key whenever ANY label-value pair
was attached — including categorical labels like ``op:sync_chat`` that
every distinct LLM call of that operation shares. Result: the unified
cost service treated unrelated calls as duplicates of each other and
accumulated their tokens into one row.

These tests pin the post-fix invariant: the key is stable only when a
genuine per-call discriminator (``request_id`` or ``message_id``) is
present. Without one, a nonce is appended so every call gets a unique key.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest


def _make_client():
    """Return a bare LiteLLMUnifiedProvider without provider wiring.

    ``_build_usage_idempotency_key`` is a pure method on the class — it
    only reads ``self.provider``, ``self.ecosystem_id``, and
    ``self._native_model_name``. We stub those rather than constructing
    a real client (which would require resolver, config manager, DB).
    """
    from modules.providers.litellm_unified import LiteLLMUnifiedProvider

    client = LiteLLMUnifiedProvider.__new__(LiteLLMUnifiedProvider)
    client.provider = "openrouter"
    client.ecosystem_id = 1
    return client


class TestIdempotencyKeyNonce:

    def test_op_only_key_appends_nonce(self):
        """A key built from ONLY ``operation`` must get a nonce — every
        ``op:sync_chat`` call would otherwise collide on the same key."""
        client = _make_client()
        key_a = client._build_usage_idempotency_key(
            modality="llm",
            model_name="anthropic/claude-sonnet-4.6",
            operation="sync_chat",
        )
        key_b = client._build_usage_idempotency_key(
            modality="llm",
            model_name="anthropic/claude-sonnet-4.6",
            operation="sync_chat",
        )
        assert "nonce:" in key_a
        assert "nonce:" in key_b
        assert key_a != key_b, "two distinct sync_chat calls must not collide"

    def test_per_aggregate_only_appends_nonce(self):
        """Conversation / workflow / skill IDs are NOT per-call. Multiple
        LLM calls can share a ``conv:`` value (e.g. tool-using turns). Key
        must still get a nonce."""
        client = _make_client()
        key_a = client._build_usage_idempotency_key(
            modality="llm",
            model_name="anthropic/claude-sonnet-4.6",
            conversation_id=42,
            workflow_execution_id=7,
            operation="sync_chat",
        )
        key_b = client._build_usage_idempotency_key(
            modality="llm",
            model_name="anthropic/claude-sonnet-4.6",
            conversation_id=42,
            workflow_execution_id=7,
            operation="sync_chat",
        )
        assert "nonce:" in key_a
        assert "nonce:" in key_b
        assert key_a != key_b

    def test_request_id_is_stable_no_nonce(self):
        """``request_id`` IS per-call. Same request_id ⇒ same key (dedup
        works), no nonce."""
        client = _make_client()
        key_a = client._build_usage_idempotency_key(
            modality="llm",
            model_name="anthropic/claude-sonnet-4.6",
            request_id="litellm-call-abc123",
            operation="sync_chat",
        )
        key_b = client._build_usage_idempotency_key(
            modality="llm",
            model_name="anthropic/claude-sonnet-4.6",
            request_id="litellm-call-abc123",
            operation="sync_chat",
        )
        assert "nonce:" not in key_a
        assert key_a == key_b
        assert "req:litellm-call-abc123" in key_a

    def test_message_id_is_stable_no_nonce(self):
        """``message_id`` IS per-call (one chat turn). Same message_id ⇒
        same key, no nonce."""
        client = _make_client()
        key_a = client._build_usage_idempotency_key(
            modality="llm",
            model_name="anthropic/claude-sonnet-4.6",
            message_id=999,
            operation="sync_chat",
        )
        key_b = client._build_usage_idempotency_key(
            modality="llm",
            model_name="anthropic/claude-sonnet-4.6",
            message_id=999,
            operation="sync_chat",
        )
        assert "nonce:" not in key_a
        assert key_a == key_b
        assert "msg:999" in key_a

    def test_different_request_ids_yield_different_keys(self):
        client = _make_client()
        key_a = client._build_usage_idempotency_key(
            modality="llm",
            model_name="anthropic/claude-sonnet-4.6",
            request_id="call-A",
        )
        key_b = client._build_usage_idempotency_key(
            modality="llm",
            model_name="anthropic/claude-sonnet-4.6",
            request_id="call-B",
        )
        assert key_a != key_b
        assert "nonce:" not in key_a
        assert "nonce:" not in key_b

    def test_no_discriminator_at_all_gets_nonce(self):
        """Bare key with just modality/provider/model/eco still gets a
        nonce. Same as old behaviour for this edge case."""
        client = _make_client()
        key_a = client._build_usage_idempotency_key(
            modality="llm",
            model_name="anthropic/claude-sonnet-4.6",
        )
        key_b = client._build_usage_idempotency_key(
            modality="llm",
            model_name="anthropic/claude-sonnet-4.6",
        )
        assert "nonce:" in key_a
        assert key_a != key_b
