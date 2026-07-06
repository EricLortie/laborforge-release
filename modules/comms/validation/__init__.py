"""Provider validation framework.

A provider goes through 4 checks before ``enabled=True`` is set on its
:class:`CommsProviderInstance` row:

    1. Secrets present + format-valid.
    2. Auth handshake (no-op call against the provider's auth endpoint).
    3. Capability ping (one non-mutating call per declared capability).
    4. Webhook signing key registration (only if the provider declares
       ``messaging.receive_webhook``).

Result is a :class:`ProviderHealthStatus` written back to the row.
"""

from modules.comms.validation.health_status import (
    ProviderHealthState,
    ProviderHealthStatus,
)
from modules.comms.validation.validator import (
    ProviderValidator,
    ValidatableProvider,
    ValidationContext,
)

__all__ = [
    "ProviderHealthState",
    "ProviderHealthStatus",
    "ProviderValidator",
    "ValidatableProvider",
    "ValidationContext",
]
