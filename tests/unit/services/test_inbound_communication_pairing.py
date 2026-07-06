"""Unit tests for DM pairing-code hardening in
``InboundCommunicationService`` — bundles B-2 (TTL + always-rotate +
single-use), B-3 (entropy + per-code attempts counter), and B-14
(concurrent-write race protection via row lock).

Documented in ``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md`` §"Bugs and
slop". Methods covered:

- ``_extract_pairing_code`` — current 9-digit shape + legacy 6-digit
  fallback for in-flight entries from before B-3 shipped.
- ``_generate_pairing_code`` — 10^9 entropy.
- ``_pairing_entry_is_valid`` — TTL, used-marker, attempts lockout,
  malformed-entry rejection.
- ``_lock_binding_for_pairing`` — re-fetches with ``SELECT FOR UPDATE``.
- ``_ensure_pairing_code`` — always rotates, persists, uses the lock.
- ``_approve_pairing`` — accepts valid code (single-use, allowlist),
  rejects wrong code (increments attempts), rejects expired / used /
  locked-out / missing entries.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from modules.services.inbound_communication_service import (
    InboundCommunicationService,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_db_with_locked_binding(locked_binding):
    """Return a MagicMock ``db`` whose
    ``.query(...).filter(...).with_for_update().first()`` returns
    ``locked_binding`` and tracks the ``with_for_update`` call."""
    db = MagicMock()
    chain = MagicMock()
    chain.filter.return_value = chain
    chain.with_for_update.return_value = chain
    chain.first.return_value = locked_binding
    db.query.return_value = chain
    return db, chain


def _make_service(*, db):
    return InboundCommunicationService(db=db, ecosystem_id=1)


def _binding(id=10, binding_config=None):
    b = MagicMock()
    b.id = id
    b.binding_config = binding_config if binding_config is not None else {}
    return b


def _now_iso(offset_seconds: int = 0) -> str:
    return (
        datetime.now(timezone.utc) + timedelta(seconds=offset_seconds)
    ).isoformat()


# ---------------------------------------------------------------------------
# _extract_pairing_code
# ---------------------------------------------------------------------------


def test_extract_pairing_code_matches_9_digit():
    service = _make_service(db=MagicMock())
    assert service._extract_pairing_code("the code is 123456789 here") == "123456789"


def test_extract_pairing_code_falls_back_to_legacy_6_digit():
    """Pending entries from before B-3 had 6-digit codes. Until they age
    out of the TTL window, the extractor should still surface them."""
    service = _make_service(db=MagicMock())
    assert service._extract_pairing_code("legacy code 654321") == "654321"


def test_extract_pairing_code_prefers_9_when_both_present():
    """If a message somehow contains both shapes, the 9-digit one wins."""
    service = _make_service(db=MagicMock())
    assert (
        service._extract_pairing_code("123456 and 987654321")
        == "987654321"
    )


def test_extract_pairing_code_returns_none_when_absent():
    service = _make_service(db=MagicMock())
    assert service._extract_pairing_code("no digits here, sorry") is None


def test_extract_pairing_code_returns_none_for_empty():
    service = _make_service(db=MagicMock())
    assert service._extract_pairing_code("") is None
    assert service._extract_pairing_code(None) is None


# ---------------------------------------------------------------------------
# _generate_pairing_code
# ---------------------------------------------------------------------------


def test_generate_pairing_code_is_9_digits():
    """B-3: 10^9 space, formatted to a fixed 9-character width so leading
    zeros are preserved (a random 5 should produce ``"000000005"``)."""
    service = _make_service(db=MagicMock())
    with patch(
        "modules.services.inbound_communication_service.secrets.randbelow",
        return_value=5,
    ):
        code = service._generate_pairing_code()
    assert code == "000000005"
    assert len(code) == InboundCommunicationService.PAIRING_CODE_DIGITS
    assert code.isdigit()


def test_generate_pairing_code_uses_secrets_randbelow_with_10e9():
    service = _make_service(db=MagicMock())
    with patch(
        "modules.services.inbound_communication_service.secrets.randbelow",
        return_value=123456789,
    ) as r:
        service._generate_pairing_code()
    r.assert_called_once_with(10 ** 9)


# ---------------------------------------------------------------------------
# _pairing_entry_is_valid
# ---------------------------------------------------------------------------


def test_pairing_entry_invalid_when_none_or_malformed():
    service = _make_service(db=MagicMock())
    assert service._pairing_entry_is_valid(None) is False
    assert service._pairing_entry_is_valid({}) is False
    assert service._pairing_entry_is_valid({"code": ""}) is False
    assert service._pairing_entry_is_valid({"code": "1"}) is False  # no created_at
    assert service._pairing_entry_is_valid("not a dict") is False


def test_pairing_entry_invalid_when_used_at_set():
    service = _make_service(db=MagicMock())
    entry = {
        "code": "111111111",
        "created_at": _now_iso(),
        "used_at": _now_iso(),
    }
    assert service._pairing_entry_is_valid(entry) is False


def test_pairing_entry_invalid_when_attempts_at_threshold():
    """At ``PAIRING_MAX_FAILED_ATTEMPTS`` the entry is dead; the next
    inbound from this sender will rotate."""
    service = _make_service(db=MagicMock())
    entry = {
        "code": "111111111",
        "created_at": _now_iso(),
        "failed_attempts": InboundCommunicationService.PAIRING_MAX_FAILED_ATTEMPTS,
    }
    assert service._pairing_entry_is_valid(entry) is False


def test_pairing_entry_invalid_when_expired():
    service = _make_service(db=MagicMock())
    expired = _now_iso(
        offset_seconds=-(InboundCommunicationService.PAIRING_CODE_TTL_SECONDS + 1)
    )
    entry = {"code": "111111111", "created_at": expired}
    assert service._pairing_entry_is_valid(entry) is False


def test_pairing_entry_valid_for_fresh_legacy_entry():
    """An entry from before B-3 (6-digit code, no used_at /
    failed_attempts fields) is still valid while inside the TTL."""
    service = _make_service(db=MagicMock())
    entry = {"code": "654321", "created_at": _now_iso()}
    assert service._pairing_entry_is_valid(entry) is True


# ---------------------------------------------------------------------------
# _lock_binding_for_pairing
# ---------------------------------------------------------------------------


def test_lock_binding_uses_with_for_update():
    """B-14: pairing writes hold a row lock on the binding so concurrent
    same-sender inbounds serialize."""
    locked = _binding(id=42)
    db, chain = _make_db_with_locked_binding(locked)
    service = _make_service(db=db)

    result = service._lock_binding_for_pairing(42)

    assert result is locked
    chain.with_for_update.assert_called_once()
    chain.first.assert_called_once()


# ---------------------------------------------------------------------------
# _ensure_pairing_code
# ---------------------------------------------------------------------------


def test_ensure_pairing_code_rotates_on_every_call():
    """B-2: a prior pending entry must NOT be reused on subsequent
    inbounds — always rotate so a leaked-but-never-redeemed code can't
    be replayed later."""
    binding = _binding(
        binding_config={
            "dm_pending": {
                "sender-A": {
                    "code": "111111111",
                    "created_at": _now_iso(-60),
                    "failed_attempts": 0,
                    "used_at": None,
                },
            },
        },
    )
    db, _ = _make_db_with_locked_binding(binding)
    service = _make_service(db=db)

    with patch(
        "modules.services.inbound_communication_service.secrets.randbelow",
        return_value=222222222,
    ):
        new_code = service._ensure_pairing_code(binding, "sender-A")

    assert new_code == "222222222"
    # Stored entry was overwritten with the new code, fresh created_at,
    # used_at reset, failed_attempts reset.
    stored = binding.binding_config["dm_pending"]["sender-A"]
    assert stored["code"] == "222222222"
    assert stored["used_at"] is None
    assert stored["failed_attempts"] == 0


def test_ensure_pairing_code_takes_row_lock():
    binding = _binding(binding_config={})
    db, chain = _make_db_with_locked_binding(binding)
    service = _make_service(db=db)

    service._ensure_pairing_code(binding, "sender-A")

    chain.with_for_update.assert_called_once()


def test_ensure_pairing_code_commits():
    binding = _binding(binding_config={})
    db, _ = _make_db_with_locked_binding(binding)
    service = _make_service(db=db)

    service._ensure_pairing_code(binding, "sender-A")

    db.add.assert_called_with(binding)
    db.commit.assert_called_once()


# ---------------------------------------------------------------------------
# _approve_pairing
# ---------------------------------------------------------------------------


def test_approve_pairing_success_adds_to_allowlist_and_removes_pending():
    binding = _binding(
        binding_config={
            "dm_pending": {
                "sender-A": {
                    "code": "111111111",
                    "created_at": _now_iso(),
                    "failed_attempts": 0,
                    "used_at": None,
                },
            },
        },
    )
    db, _ = _make_db_with_locked_binding(binding)
    service = _make_service(db=db)

    ok = service._approve_pairing(binding, "sender-A", "111111111")

    assert ok is True
    assert "sender-A" in binding.binding_config["dm_allowlist"]
    assert "sender-A" not in binding.binding_config["dm_pending"]
    db.commit.assert_called_once()


def test_approve_pairing_wrong_code_increments_failed_attempts():
    binding = _binding(
        binding_config={
            "dm_pending": {
                "sender-A": {
                    "code": "111111111",
                    "created_at": _now_iso(),
                    "failed_attempts": 0,
                    "used_at": None,
                },
            },
        },
    )
    db, _ = _make_db_with_locked_binding(binding)
    service = _make_service(db=db)

    ok = service._approve_pairing(binding, "sender-A", "999999999")

    assert ok is False
    entry = binding.binding_config["dm_pending"]["sender-A"]
    assert entry["failed_attempts"] == 1
    # The entry remains so the sender can try again until lockout.
    assert entry["code"] == "111111111"


def test_approve_pairing_rejects_after_max_failed_attempts():
    """B-3: once the attempts counter hits the cap, even the right code
    is rejected. Caller must then call ``_ensure_pairing_code`` to
    rotate before further attempts succeed."""
    binding = _binding(
        binding_config={
            "dm_pending": {
                "sender-A": {
                    "code": "111111111",
                    "created_at": _now_iso(),
                    "failed_attempts": InboundCommunicationService.PAIRING_MAX_FAILED_ATTEMPTS,
                    "used_at": None,
                },
            },
        },
    )
    db, _ = _make_db_with_locked_binding(binding)
    service = _make_service(db=db)

    ok = service._approve_pairing(binding, "sender-A", "111111111")

    assert ok is False


def test_approve_pairing_rejects_expired_code():
    binding = _binding(
        binding_config={
            "dm_pending": {
                "sender-A": {
                    "code": "111111111",
                    "created_at": _now_iso(
                        -(InboundCommunicationService.PAIRING_CODE_TTL_SECONDS + 5)
                    ),
                    "failed_attempts": 0,
                    "used_at": None,
                },
            },
        },
    )
    db, _ = _make_db_with_locked_binding(binding)
    service = _make_service(db=db)

    ok = service._approve_pairing(binding, "sender-A", "111111111")

    assert ok is False


def test_approve_pairing_rejects_when_no_pending_entry():
    binding = _binding(binding_config={"dm_pending": {}})
    db, _ = _make_db_with_locked_binding(binding)
    service = _make_service(db=db)

    ok = service._approve_pairing(binding, "ghost-sender", "111111111")

    assert ok is False


def test_approve_pairing_takes_row_lock():
    binding = _binding(
        binding_config={
            "dm_pending": {
                "sender-A": {
                    "code": "111111111",
                    "created_at": _now_iso(),
                    "failed_attempts": 0,
                    "used_at": None,
                },
            },
        },
    )
    db, chain = _make_db_with_locked_binding(binding)
    service = _make_service(db=db)

    service._approve_pairing(binding, "sender-A", "111111111")

    chain.with_for_update.assert_called_once()


def test_approve_pairing_accepts_legacy_six_digit_entry():
    """An entry from before B-3 (6-digit code, no extra fields) is
    consumable until it ages out. This guarantees a clean migration:
    in-flight pending entries don't strand their senders."""
    binding = _binding(
        binding_config={
            "dm_pending": {
                "sender-A": {
                    "code": "654321",
                    "created_at": _now_iso(),
                    # No failed_attempts, no used_at — legacy shape.
                },
            },
        },
    )
    db, _ = _make_db_with_locked_binding(binding)
    service = _make_service(db=db)

    ok = service._approve_pairing(binding, "sender-A", "654321")

    assert ok is True
    assert "sender-A" in binding.binding_config["dm_allowlist"]


def test_approve_pairing_falls_back_to_unlocked_binding_when_lock_returns_none():
    """If the row-lock query returns None (deleted row, test stack
    without a real transactional DB), the helper falls back to the
    passed-in binding so behavior degrades gracefully."""
    binding = _binding(
        binding_config={
            "dm_pending": {
                "sender-A": {
                    "code": "111111111",
                    "created_at": _now_iso(),
                    "failed_attempts": 0,
                    "used_at": None,
                },
            },
        },
    )
    db, chain = _make_db_with_locked_binding(None)  # lock query → None
    service = _make_service(db=db)

    ok = service._approve_pairing(binding, "sender-A", "111111111")

    assert ok is True
    assert "sender-A" in binding.binding_config["dm_allowlist"]


# ---------------------------------------------------------------------------
# _send_pairing_confirmation (B-10)
# ---------------------------------------------------------------------------


def test_send_pairing_confirmation_swallows_send_failure(caplog):
    """B-10: a failure to send the "Pairing confirmed" DM must not
    raise — the sender is already in ``dm_allowlist`` and their next
    inbound will get a real reply, which is the load-bearing signal
    that pairing worked. The failure logs at WARNING (promoted from
    DEBUG) so silent failures are visible in normal log levels."""
    from modules.communication_providers.base import (
        InboundCommunicationMessage,
    )

    db = MagicMock()
    service = _make_service(db=db)
    inbound = InboundCommunicationMessage(
        provider_name="discord",
        channel_id="ch-1",
        text="111111111",
        message_id="msg-1",
        sender_id="sender-A",
    )
    provider = MagicMock(id=7)

    with patch(
        "modules.services.inbound_communication_service.CommunicationService"
    ) as Cls:
        instance = Cls.return_value
        instance.send_message.side_effect = RuntimeError("provider down")
        with caplog.at_level("WARNING"):
            # Must NOT raise
            service._send_pairing_confirmation(inbound, provider)

    matching = [
        r for r in caplog.records
        if "Failed to send pairing confirmation" in r.getMessage()
        and r.levelname == "WARNING"
    ]
    assert matching, (
        "Expected a WARNING-level log entry for the failed confirmation"
    )


def test_send_pairing_confirmation_success_path_does_not_log_warning(caplog):
    from modules.communication_providers.base import (
        InboundCommunicationMessage,
    )

    db = MagicMock()
    service = _make_service(db=db)
    inbound = InboundCommunicationMessage(
        provider_name="discord",
        channel_id="ch-1",
        text="111111111",
        message_id="msg-1",
        sender_id="sender-A",
    )
    provider = MagicMock(id=7)

    with patch(
        "modules.services.inbound_communication_service.CommunicationService"
    ):
        with caplog.at_level("WARNING"):
            service._send_pairing_confirmation(inbound, provider)

    warnings = [r for r in caplog.records if r.levelname == "WARNING"]
    assert not warnings
