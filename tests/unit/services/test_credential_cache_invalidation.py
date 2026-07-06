"""Unit test for ``UnifiedCredentialService._invalidate_credential_cache``
fault-tolerance (B-8 in ``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md``).

Before B-8 a raise from the cache backend during post-write
invalidation propagated up to the caller — the credential write had
already committed to the DB, so the caller's transaction was
half-applied (write succeeded, cache wasn't invalidated, exception
surfaced). The fix wraps the invalidate call in try/except and logs
at WARNING so the failure is visible without breaking the write path.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest


def _make_service():
    """Build an ``UnifiedCredentialService`` with minimal mocking.

    The class normally wants ``db`` and ``ecosystem_id`` — we provide
    just enough for the invalidate path. The cache manager is patched
    per test.
    """
    from modules.services.credential_service import UnifiedCredentialService

    return UnifiedCredentialService(db=MagicMock(), ecosystem_id=1)


def test_invalidate_credential_cache_swallows_backend_failure(caplog):
    """Cache backend raising must NOT propagate — DB write has already
    committed, and the worst-case fallout is one TTL window of stale
    reads. The failure must surface in logs at WARNING level."""
    service = _make_service()
    fake_cache = MagicMock()
    fake_cache.invalidate_credential.side_effect = RuntimeError("redis down")

    with patch(
        "modules.services.credential_service._get_cache_manager",
        return_value=fake_cache,
    ):
        with caplog.at_level("WARNING"):
            # Must NOT raise
            service._invalidate_credential_cache("openai:api_key")

    matching = [
        r for r in caplog.records
        if "Credential cache invalidation failed" in r.getMessage()
        and r.levelname == "WARNING"
    ]
    assert matching, (
        "Expected a WARNING-level log entry for the failed invalidation"
    )


def test_invalidate_credential_cache_calls_backend_when_available():
    service = _make_service()
    fake_cache = MagicMock()

    with patch(
        "modules.services.credential_service._get_cache_manager",
        return_value=fake_cache,
    ):
        service._invalidate_credential_cache("openai:api_key")

    fake_cache.invalidate_credential.assert_called_once_with(
        1, "openai:api_key"
    )


def test_invalidate_credential_cache_noop_when_no_backend():
    """If no cache manager is configured (returns None from the
    accessor), invalidate is a silent no-op — there's nothing to
    invalidate."""
    service = _make_service()
    with patch(
        "modules.services.credential_service._get_cache_manager",
        return_value=None,
    ):
        # Must not raise.
        service._invalidate_credential_cache("openai:api_key")
