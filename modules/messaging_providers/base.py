"""Universal-messaging provider abstract base + canonical data shapes.

Every Phase 1+ messaging provider (WhatsApp, Telegram, Signal, RCS,
iMessage, SMS-flavored) implements :class:`BaseMessagingProvider`.
The shared shapes here keep the agent-facing
``send_message(channel, ...)`` MCP tool channel-agnostic — it doesn't
need to know whether the underlying provider is Twilio's WhatsApp API
or Telegram's Bot API.

Design notes:

- Send + receive are async. Most modern messaging APIs are HTTP+JSON;
  ``httpx.AsyncClient`` is the recommended transport.
- ``idempotency_key`` is required on send so the Phase 0 DLQ can
  deduplicate retries without each provider rolling its own.
- ``health_check`` returns a :class:`ProviderHealthStatus` from the
  Phase 0 validation framework — same dataclass the validator produces.
- ``parse_inbound_webhook`` returns ``None`` on providers that don't
  support inbound (default behavior).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Mapping, Optional, Set

from modules.comms.validation import ProviderHealthStatus


class MessageChannel(str, Enum):
    """Stable strings used in routing config + MCP tool params."""
    WHATSAPP = "whatsapp"
    TELEGRAM = "telegram"
    SIGNAL = "signal"
    RCS = "rcs"
    IMESSAGE = "imessage"
    SMS = "sms"


@dataclass(frozen=True)
class MediaAttachment:
    """One media item attached to an outbound message.

    ``url`` and ``content`` are mutually exclusive — caller picks one.
    Providers that only accept URLs will refuse content; providers that
    upload bytes will refuse URLs. The factory-level routing respects
    declared capabilities so the agent never sees a "unsupported" error
    for a channel that doesn't accept media.
    """
    kind: str  # 'image' | 'video' | 'audio' | 'document'
    mime_type: str
    url: Optional[str] = None
    content: Optional[bytes] = None
    filename: Optional[str] = None
    caption: Optional[str] = None


@dataclass(frozen=True)
class TemplateSpec:
    """Reference to a pre-approved template (WhatsApp/RCS only).

    ``variables`` are positional or named depending on the provider —
    Twilio WhatsApp uses positional ({{1}}, {{2}}); Meta WA Cloud API
    accepts named bindings. The provider class normalizes either input.
    """
    name: str
    language: str = "en"
    variables: Mapping[str, str] = field(default_factory=dict)
    namespace: Optional[str] = None  # WhatsApp template namespace


@dataclass(frozen=True)
class SendResult:
    """Uniform send result across every messaging provider.

    Mirrors the shape of ``EmailResult`` / ``OutboundProviderResult``
    on purpose — the Phase 0 instrumented_send wrapper duck-types
    ``.success`` and ``.error_message`` so this just slots in.
    """
    success: bool
    provider_message_id: Optional[str] = None
    provider_response: Mapping[str, Any] = field(default_factory=dict)
    error_message: Optional[str] = None
    error_kind: Optional[str] = None  # 'transient' | 'permanent' | 'rate_limit'


@dataclass(frozen=True)
class InboundMessage:
    """Normalized inbound message from any provider's webhook.

    ``raw`` carries the unparsed provider payload so downstream services
    can dig deeper if they need provider-specific fields without forcing
    everything into this struct.
    """
    provider_name: str
    channel: str
    from_address: str  # E.164 phone, Telegram user id, Signal number, etc.
    to_address: Optional[str]
    body: Optional[str]
    media: List[MediaAttachment] = field(default_factory=list)
    provider_message_id: Optional[str] = None
    in_reply_to: Optional[str] = None
    received_at: Optional[str] = None  # ISO 8601 if provider supplies it
    raw: Mapping[str, Any] = field(default_factory=dict)


class BaseMessagingProvider(ABC):
    """Abstract messaging-provider base.

    Subclasses MUST set ``name`` (registered string, e.g. 'twilio_whatsapp')
    and ``channel`` (one of :class:`MessageChannel`). They MUST implement
    :meth:`send_message`, :meth:`health_check`, :meth:`required_secrets`,
    and :meth:`supported_capabilities`.

    Inbound is opt-in — the default :meth:`parse_inbound_webhook` returns
    None so providers without webhook support don't need to override it.
    """

    name: str = ""
    channel: str = ""

    def __init__(self, *, ecosystem_id: int, config: Dict[str, Any]) -> None:
        self.ecosystem_id = ecosystem_id
        self.config = config or {}

    # ----- abstract --------------------------------------------------------

    @abstractmethod
    async def send_message(
        self,
        *,
        to: str,
        body: Optional[str],
        idempotency_key: str,
        media: Optional[List[MediaAttachment]] = None,
        template: Optional[TemplateSpec] = None,
        in_reply_to: Optional[str] = None,
    ) -> SendResult:
        """Send a single message. Returns a :class:`SendResult`."""

    @abstractmethod
    async def health_check(self) -> ProviderHealthStatus:
        """Run the provider's health check. Same dataclass shape as the
        Phase 0 ProviderValidator output."""

    @abstractmethod
    def required_secrets(self) -> List[str]:
        """Names of required secret config keys. The Phase 0 validator
        checks all of these are populated before the provider goes live."""

    @abstractmethod
    def supported_capabilities(self) -> Set[str]:
        """Capability strings this provider satisfies, e.g.
        {'messaging.send', 'messaging.send_template'}."""

    # ----- defaults --------------------------------------------------------

    async def parse_inbound_webhook(
        self, *, headers: Mapping[str, str], body: bytes
    ) -> Optional[InboundMessage]:
        """Default: provider doesn't support inbound webhooks."""
        return None

    def validate_webhook_signature(
        self, *, url: str, headers: Mapping[str, str], body: bytes,
    ) -> bool:
        """Verify the webhook came from the upstream provider.

        Default returns True ("no signature validation"). Providers that
        sign webhooks (Twilio's X-Twilio-Signature, Telegram's secret-token
        header, Meta's X-Hub-Signature) MUST override this. The webhook
        router refuses any provider whose ``supports_signed_webhooks()``
        returns True if this method returns False.
        """
        return True

    def supports_signed_webhooks(self) -> bool:
        """True if this provider's ``validate_webhook_signature`` does
        real cryptographic validation. The webhook router refuses to mount
        a public endpoint for a provider that returns False from this AND
        doesn't sit behind some other auth layer. Defaults to False."""
        return False

    async def validate_auth(self) -> bool:
        """Default: assume health_check covers auth. Override if the
        4-step validator should run a cheaper auth-only probe."""
        status = await self.health_check()
        return status.state.value in ("healthy", "degraded")

    async def validate_capabilities(self) -> Mapping[str, bool]:
        """Default: report every declared capability as available.
        Providers with optional features should override."""
        return {cap: True for cap in self.supported_capabilities()}

    async def validate_webhook_registration(self) -> bool:
        """Default: True (skip the check). Providers that need webhook
        signing-key exchange override this."""
        return True
