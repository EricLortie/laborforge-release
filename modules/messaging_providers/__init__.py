"""Universal messaging providers — Phase 1.

Channels: WhatsApp, Telegram, Signal, RCS, iMessage, plus SMS as a
fallback for the same agent-facing surface. The agent calls one tool
``send_message(channel, to, body, ...)``; the platform routes to the
tenant's configured provider via the Phase 0 routing layer.

Each provider implements :class:`BaseMessagingProvider` (`base.py`) and
ships a manifest at
``imports/packages/comms_providers/<name>/provider.yaml`` that the
seeder reads to register the provider.

See docs/architecture/EXTERNAL_COMMS_PHASE1_MESSAGING_AND_INBOUND_VOICE.md
for the full spec.
"""

from modules.messaging_providers.base import (
    BaseMessagingProvider,
    InboundMessage,
    MediaAttachment,
    MessageChannel,
    SendResult,
    TemplateSpec,
)
from modules.messaging_providers.factory import (
    MessagingProviderFactory,
    get_messaging_provider,
)

# Side-effect import: registers DLQ retry + health-check handlers with
# modules.tasks.comms_tasks for every Phase 1 channel. Wrapped because
# Celery imports this package without the worker context wired up; if
# registration fails for any reason, sends still work — only the DLQ
# drain is degraded.
try:
    from modules.messaging_providers import dlq_handlers  # noqa: F401
except Exception as _e:  # pragma: no cover
    import logging as _logging
    _logging.getLogger(__name__).warning(
        "messaging DLQ handlers not registered: %s", _e,
    )

__all__ = [
    "BaseMessagingProvider",
    "InboundMessage",
    "MediaAttachment",
    "MessageChannel",
    "MessagingProviderFactory",
    "SendResult",
    "TemplateSpec",
    "get_messaging_provider",
]
