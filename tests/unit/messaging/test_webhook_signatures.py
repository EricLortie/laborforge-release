"""Unit tests for webhook signature validation in messaging providers.

Twilio: HMAC-SHA1 over (URL + sorted-key-then-value concat) with the
auth token, base64. Telegram: constant-time comparison against a
secret token in the X-Telegram-Bot-Api-Secret-Token header.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from urllib.parse import urlencode

from modules.messaging_providers.telegram import TelegramProvider
from modules.messaging_providers.twilio_whatsapp import TwilioWhatsAppProvider


# ----- Twilio --------------------------------------------------------------


def _twilio_signature(auth_token: str, url: str, params: dict) -> str:
    signed = url + "".join(f"{k}{params[k]}" for k in sorted(params.keys()))
    digest = hmac.new(auth_token.encode(), signed.encode(), hashlib.sha1).digest()
    return base64.b64encode(digest).decode()


def test_twilio_supports_signed_webhooks():
    p = TwilioWhatsAppProvider(ecosystem_id=1, config={
        "twilio_account_sid": "ACfake",
        "twilio_auth_token": "tokenfake",
        "twilio_whatsapp_number": "+15551234567",
    })
    assert p.supports_signed_webhooks() is True


def test_twilio_signature_passes_for_valid_request():
    auth_token = "secret-token-123"
    p = TwilioWhatsAppProvider(ecosystem_id=1, config={
        "twilio_account_sid": "ACfake",
        "twilio_auth_token": auth_token,
        "twilio_whatsapp_number": "+15551234567",
    })
    url = "https://example.com/api/messaging/webhooks/twilio_whatsapp/1"
    params = {
        "From": "whatsapp:+15559876543",
        "To": "whatsapp:+15551234567",
        "Body": "hello",
        "MessageSid": "SM999",
    }
    body = urlencode(params).encode()
    sig = _twilio_signature(auth_token, url, params)

    assert p.validate_webhook_signature(
        url=url, headers={"X-Twilio-Signature": sig}, body=body,
    ) is True


def test_twilio_signature_fails_for_tampered_body():
    auth_token = "secret-token-123"
    p = TwilioWhatsAppProvider(ecosystem_id=1, config={
        "twilio_account_sid": "ACfake",
        "twilio_auth_token": auth_token,
        "twilio_whatsapp_number": "+15551234567",
    })
    url = "https://example.com/api/messaging/webhooks/twilio_whatsapp/1"
    real_params = {"From": "whatsapp:+15559876543", "Body": "hello"}
    tampered_params = {"From": "whatsapp:+15559876543", "Body": "evil"}
    sig = _twilio_signature(auth_token, url, real_params)

    body = urlencode(tampered_params).encode()
    assert p.validate_webhook_signature(
        url=url, headers={"X-Twilio-Signature": sig}, body=body,
    ) is False


def test_twilio_signature_fails_for_missing_header():
    p = TwilioWhatsAppProvider(ecosystem_id=1, config={
        "twilio_account_sid": "ACfake",
        "twilio_auth_token": "x",
        "twilio_whatsapp_number": "+15551234567",
    })
    assert p.validate_webhook_signature(
        url="https://example.com/x", headers={}, body=b"From=anything",
    ) is False


def test_twilio_signature_fails_when_no_auth_token_configured():
    p = TwilioWhatsAppProvider(ecosystem_id=1, config={
        "twilio_account_sid": "ACfake",
        "twilio_auth_token": "",  # missing
        "twilio_whatsapp_number": "+15551234567",
    })
    assert p.validate_webhook_signature(
        url="https://example.com/x",
        headers={"X-Twilio-Signature": "anything"},
        body=b"",
    ) is False


# ----- Telegram ------------------------------------------------------------


def test_telegram_unsigned_when_no_secret_configured():
    p = TelegramProvider(ecosystem_id=1, config={"telegram_bot_token": "fake"})
    assert p.supports_signed_webhooks() is False
    assert p.validate_webhook_signature(
        url="https://example.com/x", headers={}, body=b"{}",
    ) is False


def test_telegram_signature_passes_with_matching_secret():
    p = TelegramProvider(ecosystem_id=1, config={
        "telegram_bot_token": "fake",
        "webhook_secret_token": "shared-secret-xyz",
    })
    assert p.supports_signed_webhooks() is True
    assert p.validate_webhook_signature(
        url="https://example.com/x",
        headers={"X-Telegram-Bot-Api-Secret-Token": "shared-secret-xyz"},
        body=b"{}",
    ) is True


def test_telegram_signature_fails_with_wrong_secret():
    p = TelegramProvider(ecosystem_id=1, config={
        "telegram_bot_token": "fake",
        "webhook_secret_token": "shared-secret-xyz",
    })
    assert p.validate_webhook_signature(
        url="https://example.com/x",
        headers={"X-Telegram-Bot-Api-Secret-Token": "different-secret"},
        body=b"{}",
    ) is False


def test_telegram_signature_fails_with_missing_header():
    p = TelegramProvider(ecosystem_id=1, config={
        "telegram_bot_token": "fake",
        "webhook_secret_token": "xyz",
    })
    assert p.validate_webhook_signature(
        url="https://example.com/x", headers={}, body=b"{}",
    ) is False
