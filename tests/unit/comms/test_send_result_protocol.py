"""Unit tests for the typed SendResult Protocol (P1-6).

Verifies:
- All four channel result types satisfy ``SendResultLike`` at runtime.
- Only the messaging ``SendResult`` satisfies the richer
  ``SendResultWithErrorKind`` (legacy types lack ``error_kind``).
- The wrapper's classifier prefers the provider's explicit error_kind
  over text-classifying the message when the Protocol is satisfied.
- A future result type missing ``error_message`` (e.g. a rename to
  ``msg``) does NOT satisfy the Protocol — type checkers + the
  isinstance check would surface the mismatch.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import pytest

from modules.comms.send_result_protocol import (
    SendResultLike,
    SendResultWithErrorKind,
)


# ----- existing channel result types satisfy the minimal Protocol --------


def test_email_result_satisfies_send_result_like():
    from modules.email_providers.base import EmailResult
    r = EmailResult(success=True, error_message=None)
    assert isinstance(r, SendResultLike)


def test_outbound_provider_result_satisfies_send_result_like():
    from modules.phone_providers.base import OutboundProviderResult
    r = OutboundProviderResult(success=False, error_message="upstream 500")
    assert isinstance(r, SendResultLike)


def test_communication_send_result_satisfies_send_result_like():
    from modules.communication_providers.base import CommunicationSendResult
    r = CommunicationSendResult(
        success=True, provider_message_id="m1",
        provider_response={}, error_message=None,
    )
    assert isinstance(r, SendResultLike)


def test_messaging_send_result_satisfies_send_result_like():
    from modules.messaging_providers.base import SendResult
    r = SendResult(success=True)
    assert isinstance(r, SendResultLike)


# ----- only the messaging SendResult exposes error_kind -----------------


def test_messaging_send_result_satisfies_richer_protocol():
    from modules.messaging_providers.base import SendResult
    r = SendResult(success=False, error_message="429", error_kind="rate_limit")
    assert isinstance(r, SendResultWithErrorKind)


def test_legacy_email_result_lacks_error_kind_but_still_send_result_like():
    """EmailResult doesn't have an error_kind field — it satisfies the
    minimal Protocol but not the richer one. The wrapper falls back
    to text-classifying the error_message in that case."""
    from modules.email_providers.base import EmailResult
    r = EmailResult(success=False, error_message="429 rate limit")
    assert isinstance(r, SendResultLike)
    assert not isinstance(r, SendResultWithErrorKind)


# ----- a future result type missing the contract is rejected ------------


def test_future_result_missing_error_message_does_not_satisfy():
    """If a new provider author renames error_message → message, the
    Protocol check rejects it — surfaces as a ``not isinstance`` so
    the wrapper's fallback paths take over (and mypy would flag it
    statically too)."""
    @dataclass
    class WrongShape:
        success: bool
        message: Optional[str] = None  # NOT error_message

    obj = WrongShape(success=True)
    assert not isinstance(obj, SendResultLike)


def test_future_result_missing_success_does_not_satisfy():
    @dataclass
    class WrongShape:
        ok: bool  # NOT success
        error_message: Optional[str] = None

    obj = WrongShape(ok=True)
    assert not isinstance(obj, SendResultLike)


# ----- wrapper classifier prefers explicit error_kind over text ---------


def test_classifier_trusts_provider_supplied_error_kind(monkeypatch):
    """When the result satisfies SendResultWithErrorKind, the classifier
    uses error_kind directly — even if the error_message would
    text-classify differently."""
    from modules.comms.instrumented_send import _classify_result_failure
    from modules.messaging_providers.base import SendResult

    # error_message says "invalid" (would normally classify permanent)
    # but provider explicitly says transient — trust the provider.
    r = SendResult(
        success=False,
        error_message="invalid token (provider thinks it's transient)",
        error_kind="transient",
    )
    kind, _ = _classify_result_failure(r)
    assert kind == "transient"


def test_classifier_falls_back_to_text_when_no_error_kind():
    """Legacy result types (no error_kind) fall through to the existing
    text-classifier — backwards compat preserved."""
    from modules.comms.instrumented_send import _classify_result_failure
    from modules.email_providers.base import EmailResult

    r = EmailResult(success=False, error_message="429 too many requests")
    kind, _ = _classify_result_failure(r)
    assert kind == "rate_limit"
