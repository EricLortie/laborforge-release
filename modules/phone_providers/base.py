"""
Base Phone Provider Interface

Defines the provider-agnostic interface for phone communications providers.
Providers are responsible for:
- Inbound webhooks (voice + sms) validation and response generation
- Outbound call and SMS sending
- Call updates (e.g., TwiML updates)

STT/TTS is not implemented by phone providers; it is handled by VoiceService/voice sidecar.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Optional


@dataclass
class PhoneProviderCredentials:
    """
    Provider credentials (provider-agnostic).

    For Twilio, credentials are expected to be stored in the secrets provider via:
    - api:twilio:api_key     -> auth_token (used for webhook signature validation)
    - api:twilio:config      -> JSON containing account_sid and optional api_key_sid/api_key_secret
    """

    provider: str
    auth_token: Optional[str] = None
    account_sid: Optional[str] = None
    api_key_sid: Optional[str] = None
    api_key_secret: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class InboundVoiceWebhook:
    """Inbound voice webhook payload (normalized minimal fields)."""
    provider: str
    to_number_e164: str
    from_number_e164: str
    provider_call_id: str
    raw_form: Dict[str, Any] = field(default_factory=dict)
    received_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class InboundSmsWebhook:
    """Inbound SMS webhook payload (normalized minimal fields)."""
    provider: str
    to_number_e164: str
    from_number_e164: str
    body: str
    provider_message_id: Optional[str] = None
    raw_form: Dict[str, Any] = field(default_factory=dict)
    received_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class OutboundSmsRequest:
    to_number_e164: str
    from_number_e164: str
    body: str
    status_callback_url: Optional[str] = None


@dataclass
class OutboundCallRequest:
    to_number_e164: str
    from_number_e164: str
    answer_url: str
    status_callback_url: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class OutboundProviderResult:
    success: bool
    provider_id: Optional[str] = None
    error_message: Optional[str] = None
    provider_response: Optional[Dict[str, Any]] = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class BasePhoneProvider(ABC):
    """Base interface for all phone providers."""

    def __init__(self) -> None:
        self.is_configured: bool = False
        self.config: Dict[str, Any] = {}

        # Provider capabilities (channel-based)
        self.supports_voice: bool = False
        self.supports_sms: bool = False
        self.supports_call_updates: bool = False
        self.supports_signature_validation: bool = False

    @abstractmethod
    async def configure(
        self,
        ecosystem_id: int,
        config: Dict[str, Any],
        credentials: PhoneProviderCredentials,
    ) -> None:
        """Configure provider instance for an ecosystem."""

    @abstractmethod
    def validate_webhook_signature(
        self,
        *,
        url: str,
        params: Dict[str, str],
        signature: Optional[str],
    ) -> bool:
        """Validate webhook signature if supported; return True if valid."""

    @abstractmethod
    def parse_inbound_voice_webhook(self, form: Dict[str, Any]) -> InboundVoiceWebhook:
        """Parse provider-specific inbound voice webhook into normalized structure."""

    @abstractmethod
    def parse_inbound_sms_webhook(self, form: Dict[str, Any]) -> InboundSmsWebhook:
        """Parse provider-specific inbound SMS webhook into normalized structure."""

    @abstractmethod
    def build_twiml_start_media_stream(
        self,
        *,
        stream_wss_url: str,
        greeting_text: Optional[str] = None,
    ) -> str:
        """Build TwiML that starts Media Streams for a call."""

    @abstractmethod
    def build_twiml_sms_response(self, body: str) -> str:
        """Build provider-specific TwiML (or equivalent) SMS response."""

    @abstractmethod
    async def send_sms(self, request: OutboundSmsRequest) -> OutboundProviderResult:
        """Send outbound SMS."""

    @abstractmethod
    async def start_outbound_call(self, request: OutboundCallRequest) -> OutboundProviderResult:
        """Start an outbound call."""

    @abstractmethod
    async def update_call_twiml(self, provider_call_id: str, twiml: str) -> OutboundProviderResult:
        """Update an active call with new TwiML (if supported)."""































