"""
Twilio Phone Provider

Implements voice + sms transport using Twilio Programmable Voice and Messaging.

Important:
- STT/TTS is handled by VoiceService (voice sidecar). This provider only handles transport.
- Webhook signature validation uses the Twilio auth token.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, Optional

from modules.phone_providers.base import (
    BasePhoneProvider,
    PhoneProviderCredentials,
    InboundVoiceWebhook,
    InboundSmsWebhook,
    OutboundSmsRequest,
    OutboundCallRequest,
    OutboundProviderResult,
)
from modules.providers.external_service_rate_limiter import (
    ServiceRateLimitScope,
    acquire_service_slot,
    release_service_slot,
    record_service_error,
)

logger = logging.getLogger(__name__)


class TwilioPhoneProvider(BasePhoneProvider):
    def __init__(self) -> None:
        super().__init__()
        self.supports_voice = True
        self.supports_sms = True
        self.supports_call_updates = True
        self.supports_signature_validation = True

        self._account_sid: Optional[str] = None
        self._auth_token: Optional[str] = None
        self._api_key_sid: Optional[str] = None
        self._api_key_secret: Optional[str] = None
        self._ecosystem_id: Optional[int] = None
        self._rate_limit_scope: Optional[ServiceRateLimitScope] = None

        self._client = None

    async def configure(
        self,
        ecosystem_id: int,
        config: Dict[str, Any],
        credentials: PhoneProviderCredentials,
    ) -> None:
        """
        Configure Twilio provider.

        Expected credentials:
        - credentials.account_sid
        - credentials.auth_token (required for webhook signature validation; also works for REST auth)
        - optional credentials.api_key_sid / credentials.api_key_secret (preferred for REST if provided)
        """
        self.config = config or {}

        self._account_sid = credentials.account_sid
        self._auth_token = credentials.auth_token
        self._api_key_sid = credentials.api_key_sid
        self._api_key_secret = credentials.api_key_secret

        if not self._account_sid:
            raise ValueError("Twilio account_sid is required")

        # REST auth: prefer API key/secret when present; otherwise auth token.
        try:
            from twilio.rest import Client
        except Exception as e:
            raise ImportError(
                f"Twilio provider requires the 'twilio' Python package. Error: {e}"
            ) from e

        if self._api_key_sid and self._api_key_secret:
            self._client = Client(self._api_key_sid, self._api_key_secret, self._account_sid)
        elif self._auth_token:
            self._client = Client(self._account_sid, self._auth_token)
        else:
            raise ValueError("Twilio auth_token (or API key/secret) is required")

        self._ecosystem_id = ecosystem_id

        # Create rate limit scope using account SID as the API key identifier
        api_key_hash = ServiceRateLimitScope.hash_api_key(self._account_sid) if self._account_sid else None
        self._rate_limit_scope = ServiceRateLimitScope(
            service_type="phone",
            provider="twilio",
            api_key_id=api_key_hash,
            ecosystem_id=self._ecosystem_id,
        )

        self.is_configured = True
        logger.info("Twilio phone provider configured (ecosystem_id=%s)", ecosystem_id)

    async def validate_credentials(self) -> OutboundProviderResult:
        """Confirm the Twilio account_sid + REST auth are valid via a cheap
        authenticated read (fetch the account). Fails on a bad SID / auth token
        without sending anything. Blocking twilio call is offloaded to a thread."""
        if not self._client or not self._account_sid:
            return OutboundProviderResult(success=False, error_message="Twilio client not configured")
        try:
            acct = await asyncio.to_thread(self._client.api.accounts(self._account_sid).fetch)
            return OutboundProviderResult(
                success=True,
                provider_id=getattr(acct, "sid", None),
                provider_response={
                    "status": getattr(acct, "status", None),
                    "friendly_name": getattr(acct, "friendly_name", None),
                },
            )
        except Exception as e:  # noqa: BLE001
            logger.warning("Twilio validate_credentials failed: %s", e)
            return OutboundProviderResult(success=False, error_message=str(e))

    def validate_webhook_signature(
        self,
        *,
        url: str,
        params: Dict[str, str],
        signature: Optional[str],
    ) -> bool:
        if not self._auth_token:
            return False
        if not signature:
            return False
        try:
            from twilio.request_validator import RequestValidator
        except Exception:
            return False

        try:
            validator = RequestValidator(self._auth_token)
            return bool(validator.validate(url, params, signature))
        except Exception as e:
            logger.warning("Twilio signature validation failed: %s", e)
            return False

    def parse_inbound_voice_webhook(self, form: Dict[str, Any]) -> InboundVoiceWebhook:
        # Twilio sends form-encoded payload. Keys include From, To, CallSid.
        to_number = str(form.get("To") or "")
        from_number = str(form.get("From") or "")
        call_sid = str(form.get("CallSid") or "")
        if not call_sid:
            raise ValueError("Missing CallSid in Twilio voice webhook")
        return InboundVoiceWebhook(
            provider="twilio",
            to_number_e164=to_number,
            from_number_e164=from_number,
            provider_call_id=call_sid,
            raw_form={k: form.get(k) for k in form.keys()},
        )

    def parse_inbound_sms_webhook(self, form: Dict[str, Any]) -> InboundSmsWebhook:
        to_number = str(form.get("To") or "")
        from_number = str(form.get("From") or "")
        body = str(form.get("Body") or "")
        message_sid = form.get("MessageSid")
        return InboundSmsWebhook(
            provider="twilio",
            to_number_e164=to_number,
            from_number_e164=from_number,
            body=body,
            provider_message_id=str(message_sid) if message_sid else None,
            raw_form={k: form.get(k) for k in form.keys()},
        )

    def build_twiml_start_media_stream(
        self,
        *,
        stream_wss_url: str,
        greeting_text: Optional[str] = None,
    ) -> str:
        try:
            from twilio.twiml.voice_response import VoiceResponse, Connect, Stream
        except Exception as e:
            raise ImportError(
                f"Twilio provider requires the 'twilio' Python package. Error: {e}"
            ) from e

        vr = VoiceResponse()
        if greeting_text:
            vr.say(greeting_text)

        connect = Connect()
        connect.append(Stream(url=stream_wss_url))
        vr.append(connect)

        # Keep the call alive; Twilio will keep streaming until ended.
        vr.pause(length=60)
        return str(vr)

    def build_twiml_sms_response(self, body: str) -> str:
        try:
            from twilio.twiml.messaging_response import MessagingResponse
        except Exception as e:
            raise ImportError(
                f"Twilio provider requires the 'twilio' Python package. Error: {e}"
            ) from e

        mr = MessagingResponse()
        mr.message(body or "")
        return str(mr)

    async def send_sms(self, request: OutboundSmsRequest) -> OutboundProviderResult:
        if not self._client:
            return OutboundProviderResult(success=False, error_message="Twilio client not configured")

        # Check rate limit before making request
        if self._rate_limit_scope:
            rate_result = acquire_service_slot(self._rate_limit_scope)
            if not rate_result.allowed:
                logger.warning("Twilio rate limited: %s", rate_result.reason)
                return OutboundProviderResult(
                    success=False,
                    error_message=f"Rate limited: {rate_result.reason}"
                )

        try:
            msg = self._client.messages.create(
                to=request.to_number_e164,
                from_=request.from_number_e164,
                body=request.body,
                status_callback=request.status_callback_url,
            )
            return OutboundProviderResult(
                success=True,
                provider_id=getattr(msg, "sid", None),
                provider_response={"sid": getattr(msg, "sid", None)},
            )
        except Exception as e:
            logger.error("Twilio send_sms failed: %s", e)
            # Record rate limit errors for cooldown
            if self._rate_limit_scope and ("429" in str(e) or "rate" in str(e).lower()):
                record_service_error(self._rate_limit_scope, str(e))
            return OutboundProviderResult(success=False, error_message=str(e))
        finally:
            if self._rate_limit_scope:
                release_service_slot(self._rate_limit_scope)

    async def start_outbound_call(self, request: OutboundCallRequest) -> OutboundProviderResult:
        if not self._client:
            return OutboundProviderResult(success=False, error_message="Twilio client not configured")

        # Check rate limit before making request
        if self._rate_limit_scope:
            rate_result = acquire_service_slot(self._rate_limit_scope)
            if not rate_result.allowed:
                logger.warning("Twilio rate limited: %s", rate_result.reason)
                return OutboundProviderResult(
                    success=False,
                    error_message=f"Rate limited: {rate_result.reason}"
                )

        try:
            call = self._client.calls.create(
                to=request.to_number_e164,
                from_=request.from_number_e164,
                url=request.answer_url,
                status_callback=request.status_callback_url,
                status_callback_event=["initiated", "ringing", "answered", "completed"],
            )
            return OutboundProviderResult(
                success=True,
                provider_id=getattr(call, "sid", None),
                provider_response={"sid": getattr(call, "sid", None)},
            )
        except Exception as e:
            logger.error("Twilio start_outbound_call failed: %s", e)
            # Record rate limit errors for cooldown
            if self._rate_limit_scope and ("429" in str(e) or "rate" in str(e).lower()):
                record_service_error(self._rate_limit_scope, str(e))
            return OutboundProviderResult(success=False, error_message=str(e))
        finally:
            if self._rate_limit_scope:
                release_service_slot(self._rate_limit_scope)

    async def update_call_twiml(self, provider_call_id: str, twiml: str) -> OutboundProviderResult:
        if not self._client:
            return OutboundProviderResult(success=False, error_message="Twilio client not configured")

        # Check rate limit before making request
        if self._rate_limit_scope:
            rate_result = acquire_service_slot(self._rate_limit_scope)
            if not rate_result.allowed:
                logger.warning("Twilio rate limited: %s", rate_result.reason)
                return OutboundProviderResult(
                    success=False,
                    error_message=f"Rate limited: {rate_result.reason}"
                )

        try:
            call = self._client.calls(provider_call_id).update(twiml=twiml)
            return OutboundProviderResult(
                success=True,
                provider_id=getattr(call, "sid", None),
                provider_response={"sid": getattr(call, "sid", None)},
            )
        except Exception as e:
            logger.error("Twilio update_call_twiml failed: %s", e)
            # Record rate limit errors for cooldown
            if self._rate_limit_scope and ("429" in str(e) or "rate" in str(e).lower()):
                record_service_error(self._rate_limit_scope, str(e))
            return OutboundProviderResult(success=False, error_message=str(e))
        finally:
            if self._rate_limit_scope:
                release_service_slot(self._rate_limit_scope)































