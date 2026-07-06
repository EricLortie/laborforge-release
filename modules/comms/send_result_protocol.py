"""Structural type for ``instrumented_send`` result objects.

The wrapper accepts result types from four different channel modules:

  - ``modules.email_providers.base.EmailResult``
  - ``modules.phone_providers.base.OutboundProviderResult``
  - ``modules.communication_providers.base.CommunicationSendResult``
  - ``modules.messaging_providers.base.SendResult``

All four converged on the same shape (``success``, ``error_message``,
optional ``error_kind``, ``provider_message_id``) — but the wrapper
read them via ``getattr`` chains, which means a future provider that
returned ``.ok`` instead of ``.success`` would silently classify every
send as failed without static type-check feedback.

This module declares :class:`SendResultLike` as a runtime-checkable
``Protocol`` so:

  - Type checkers (mypy / pyright) flag any new result type that
    doesn't satisfy the contract.
  - Runtime ``isinstance(result, SendResultLike)`` checks work without
    forcing the channel modules to inherit a specific base.
  - The wrapper's ``_looks_successful`` / ``_classify_result_failure``
    helpers can read attributes directly with type-safe fallback.

Closes hardening backlog item P1-6.
"""

from __future__ import annotations

from typing import Optional, Protocol, runtime_checkable


@runtime_checkable
class SendResultLike(Protocol):
    """Structural shape the comms wrapper actually reads.

    Minimum viable contract — any result type the wrapper consumes
    must expose at least these two fields. Both legacy and new result
    types (EmailResult / OutboundProviderResult /
    CommunicationSendResult / SendResult) satisfy this.

    The wrapper *additionally* reads ``error_kind`` when present (the
    new messaging :class:`SendResult` sets it; the legacy types don't).
    See :class:`SendResultWithErrorKind` for the richer Protocol used
    for ``isinstance`` narrowing in the failure-classification path.
    """

    success: bool
    error_message: Optional[str]


@runtime_checkable
class SendResultWithErrorKind(Protocol):
    """SendResultLike + provider-supplied error classification.

    Used by :func:`_classify_result_failure` so it can trust the
    provider's error_kind when present rather than text-classifying
    the message. Only the new :class:`SendResult` (messaging) satisfies
    this today; legacy result types fall through to text classification.
    """

    success: bool
    error_message: Optional[str]
    error_kind: Optional[str]
