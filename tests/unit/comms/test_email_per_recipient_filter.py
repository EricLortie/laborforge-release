"""Unit tests for per-recipient opt-out filtering in email_service.

Verifies the helper that splits a recipient list into (sendable, blocked)
based on per-address opt-out state. The end-to-end send_email path is
DB-dependent; the helper is the unit-testable seam.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from modules.services.email_service import _split_opted_out


def _opt_out_svc(*, opted_out_addrs):
    """Mock OptOutService whose is_opted_out returns True only for the
    given addresses (matched after lowercase)."""
    svc = MagicMock()
    opted_out_lower = {a.lower() for a in opted_out_addrs}

    def fake_is_opted_out(*, ecosystem_id, channel, recipient):
        return (recipient or "").lower() in opted_out_lower

    svc.is_opted_out.side_effect = fake_is_opted_out
    return svc


def test_split_partitions_by_opt_out_state():
    svc = _opt_out_svc(opted_out_addrs={"blocked@example.com"})
    sendable, blocked = _split_opted_out(
        svc, ecosystem_id=1,
        addresses=["good@example.com", "blocked@example.com", "ok@example.com"],
    )
    assert sendable == ["good@example.com", "ok@example.com"]
    assert blocked == ["blocked@example.com"]


def test_split_preserves_order():
    """Position-dependent metadata (per-recipient personalization)
    relies on order. Both lists keep their original ordering."""
    svc = _opt_out_svc(opted_out_addrs={"b@x.com", "d@x.com"})
    sendable, blocked = _split_opted_out(
        svc, ecosystem_id=1,
        addresses=["a@x.com", "b@x.com", "c@x.com", "d@x.com", "e@x.com"],
    )
    assert sendable == ["a@x.com", "c@x.com", "e@x.com"]
    assert blocked == ["b@x.com", "d@x.com"]


def test_split_handles_empty_list():
    svc = _opt_out_svc(opted_out_addrs=set())
    sendable, blocked = _split_opted_out(svc, ecosystem_id=1, addresses=[])
    assert sendable == []
    assert blocked == []


def test_split_skips_falsey_addresses():
    """Empty strings / None entries (defensive) get dropped silently
    rather than poisoning the lists."""
    svc = _opt_out_svc(opted_out_addrs=set())
    sendable, blocked = _split_opted_out(
        svc, ecosystem_id=1,
        addresses=["", None, "real@example.com", ""],
    )
    assert sendable == ["real@example.com"]
    assert blocked == []


def test_split_all_opted_out_returns_empty_sendable():
    svc = _opt_out_svc(opted_out_addrs={"a@x.com", "b@x.com"})
    sendable, blocked = _split_opted_out(
        svc, ecosystem_id=1, addresses=["a@x.com", "b@x.com"],
    )
    assert sendable == []
    assert blocked == ["a@x.com", "b@x.com"]


def test_split_no_opt_outs_passes_all_through():
    svc = _opt_out_svc(opted_out_addrs=set())
    sendable, blocked = _split_opted_out(
        svc, ecosystem_id=1, addresses=["a@x.com", "b@x.com", "c@x.com"],
    )
    assert sendable == ["a@x.com", "b@x.com", "c@x.com"]
    assert blocked == []
