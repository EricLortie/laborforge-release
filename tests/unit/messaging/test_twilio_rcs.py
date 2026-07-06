"""Unit tests for the Twilio RCS messaging provider.

Same shape as the Twilio WhatsApp tests — httpx mocked at the
AsyncClient level, focusing on request shaping (Messaging Service Sid
routing), response classification (RCS-specific permanent codes),
health-check (account + Messaging Service two-step probe), and inbound
parsing.
"""

from __future__ import annotations

from typing import Any, Dict, Optional
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from modules.comms.validation import ProviderHealthState
from modules.messaging_providers.base import MediaAttachment, TemplateSpec
from modules.messaging_providers.twilio_rcs import TwilioRCSProvider


def _provider(**overrides) -> TwilioRCSProvider:
    config = {
        "twilio_account_sid": "ACfake",
        "twilio_auth_token": "tokenfake",
        "twilio_messaging_service_sid": "MGfake",
    }
    config.update(overrides)
    return TwilioRCSProvider(ecosystem_id=1, config=config)


def _mock_response(status: int, body: Optional[Dict[str, Any]] = None) -> httpx.Response:
    request = httpx.Request("POST", "https://api.twilio.com/x")
    return httpx.Response(
        status_code=status,
        json=body or {},
        request=request,
    )


# ----- declared interface --------------------------------------------------


def test_required_secrets_lists_three_keys():
    p = _provider()
    assert set(p.required_secrets()) == {
        "twilio_account_sid", "twilio_auth_token", "twilio_messaging_service_sid",
    }


def test_supported_capabilities_excludes_template_v1():
    """RCS template / rich-card support is explicitly deferred — see
    twilio_rcs.py module docstring."""
    p = _provider()
    caps = p.supported_capabilities()
    assert "messaging.send" in caps
    assert "messaging.send_media" in caps
    assert "messaging.receive_webhook" in caps
    assert "messaging.send_template" not in caps


# ----- send: success + request shape --------------------------------------


@pytest.mark.asyncio
async def test_send_uses_messaging_service_sid_not_from_address():
    """RCS routes through MessagingServiceSid (Twilio's RCS sender
    binding); there's no `From` field per-message."""
    p = _provider()
    fake_resp = _mock_response(201, {"sid": "SM_RCS_1"})
    with patch("modules.messaging_providers.twilio_rcs.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.post = AsyncMock(return_value=fake_resp)

        result = await p.send_message(
            to="+15559876543",
            body="hello via RCS",
            idempotency_key="k1",
        )

    assert result.success is True
    assert result.provider_message_id == "SM_RCS_1"
    posted = client_inst.post.call_args.kwargs.get("data") or client_inst.post.call_args.args[1]
    assert posted["MessagingServiceSid"] == "MGfake"
    assert posted["To"] == "+15559876543"
    assert posted["Body"] == "hello via RCS"
    # No From — Messaging Service handles sender selection.
    assert "From" not in posted


@pytest.mark.asyncio
async def test_template_param_rejected_permanently():
    """V1 explicitly doesn't support templates; refuse cleanly so the
    agent gets a clear error rather than a silent failure."""
    p = _provider()
    result = await p.send_message(
        to="+15559876543",
        body=None,
        template=TemplateSpec(name="HXabc"),
        idempotency_key="k",
    )
    assert result.success is False
    assert result.error_kind == "permanent"
    assert "template" in result.error_message.lower()


@pytest.mark.asyncio
async def test_send_with_media_url_attaches_correctly():
    p = _provider()
    fake_resp = _mock_response(201, {"sid": "SM_RCS_2"})
    with patch("modules.messaging_providers.twilio_rcs.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.post = AsyncMock(return_value=fake_resp)

        result = await p.send_message(
            to="+15559876543",
            body="check this out",
            idempotency_key="k",
            media=[MediaAttachment(kind="image", mime_type="image/png", url="https://x/i.png")],
        )

    assert result.success is True
    posted = client_inst.post.call_args.kwargs["data"]
    assert posted["MediaUrl"] == "https://x/i.png"


@pytest.mark.asyncio
async def test_send_media_without_url_rejected_permanently():
    p = _provider()
    result = await p.send_message(
        to="+15559876543",
        body=None,
        idempotency_key="k",
        media=[MediaAttachment(kind="image", mime_type="image/png", content=b"raw")],
    )
    assert result.success is False
    assert result.error_kind == "permanent"


@pytest.mark.asyncio
async def test_send_with_no_body_or_media_fails_permanently():
    p = _provider()
    result = await p.send_message(
        to="+15559876543", body=None, idempotency_key="k",
    )
    assert result.success is False
    assert result.error_kind == "permanent"


# ----- send: error classification -----------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("twilio_code", [21211, 63003, 63007, 63031])
async def test_known_permanent_codes_classify_permanent(twilio_code):
    """RCS-specific permanent error codes (carrier doesn't support
    channel, sender not registered, rich content rejected by device)."""
    p = _provider()
    fake_resp = _mock_response(400, {"code": twilio_code, "message": "rcs"})
    with patch("modules.messaging_providers.twilio_rcs.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.post = AsyncMock(return_value=fake_resp)
        result = await p.send_message(to="+15559876543", body="x", idempotency_key="k")
    assert result.success is False
    assert result.error_kind == "permanent"


@pytest.mark.asyncio
async def test_429_classifies_rate_limit():
    p = _provider()
    fake_resp = _mock_response(429, {"message": "Too Many Requests"})
    with patch("modules.messaging_providers.twilio_rcs.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.post = AsyncMock(return_value=fake_resp)
        result = await p.send_message(to="+15559876543", body="x", idempotency_key="k")
    assert result.error_kind == "rate_limit"


@pytest.mark.asyncio
async def test_5xx_classifies_transient():
    p = _provider()
    fake_resp = _mock_response(503, {"message": "Service Unavailable"})
    with patch("modules.messaging_providers.twilio_rcs.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.post = AsyncMock(return_value=fake_resp)
        result = await p.send_message(to="+15559876543", body="x", idempotency_key="k")
    assert result.error_kind == "transient"


@pytest.mark.asyncio
async def test_network_error_classifies_transient():
    p = _provider()
    with patch("modules.messaging_providers.twilio_rcs.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.post = AsyncMock(side_effect=httpx.ConnectError("boom"))
        result = await p.send_message(to="+15559876543", body="x", idempotency_key="k")
    assert result.success is False
    assert result.error_kind == "transient"


# ----- health check (two-step: account + messaging service) ---------------


@pytest.mark.asyncio
async def test_health_check_returns_healthy_when_both_probes_pass():
    p = _provider()
    with patch("modules.messaging_providers.twilio_rcs.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.get = AsyncMock(side_effect=[
            _mock_response(200, {"sid": "ACfake"}),                       # account
            _mock_response(200, {"sid": "MGfake", "friendly_name": "x"}), # messaging service
        ])
        status = await p.health_check()
    assert status.state == ProviderHealthState.HEALTHY


@pytest.mark.asyncio
async def test_health_check_misconfigured_when_messaging_service_404():
    """Account credentials valid but the Messaging Service Sid wasn't
    registered — common config drift after a tenant rotates senders."""
    p = _provider()
    with patch("modules.messaging_providers.twilio_rcs.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.get = AsyncMock(side_effect=[
            _mock_response(200, {"sid": "ACfake"}),
            _mock_response(404, {"message": "not found"}),
        ])
        status = await p.health_check()
    assert status.state == ProviderHealthState.MISCONFIGURED
    assert "Messaging Service" in status.last_error


@pytest.mark.asyncio
async def test_health_check_misconfigured_when_account_401():
    p = _provider()
    with patch("modules.messaging_providers.twilio_rcs.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.get = AsyncMock(return_value=_mock_response(401, {}))
        status = await p.health_check()
    assert status.state == ProviderHealthState.MISCONFIGURED


@pytest.mark.asyncio
async def test_health_check_misconfigured_when_secret_missing():
    p = _provider(twilio_messaging_service_sid="")
    status = await p.health_check()
    assert status.state == ProviderHealthState.MISCONFIGURED


# ----- inbound webhook ----------------------------------------------------


@pytest.mark.asyncio
async def test_parse_inbound_webhook_extracts_normalized_message():
    p = _provider()
    body = (
        "From=%2B15559876543"
        "&To=%2B15551234567"
        "&Body=hi+from+RCS"
        "&MessageSid=SM_RCS_IN"
        "&NumMedia=1"
        "&MediaUrl0=https%3A%2F%2Fexample.com%2Fimg.jpg"
        "&MediaContentType0=image%2Fjpeg"
    ).encode("utf-8")

    msg = await p.parse_inbound_webhook(headers={}, body=body)
    assert msg is not None
    assert msg.from_address == "+15559876543"
    assert msg.to_address == "+15551234567"
    assert msg.body == "hi from RCS"
    assert msg.provider_message_id == "SM_RCS_IN"
    assert len(msg.media) == 1
    assert msg.media[0].kind == "image"


# ----- signature validation (same algorithm as WhatsApp) ------------------


def test_supports_signed_webhooks():
    assert _provider().supports_signed_webhooks() is True


def test_signature_fails_for_missing_header():
    p = _provider()
    assert p.validate_webhook_signature(
        url="https://example.com/x", headers={}, body=b"From=anything",
    ) is False


def test_signature_passes_for_valid_request():
    """Same algorithm as Twilio WhatsApp — proven separately. Just
    confirm the RCS provider wires the same path."""
    import base64
    import hashlib
    import hmac
    from urllib.parse import urlencode

    auth_token = "secret-token-rcs"
    p = _provider(twilio_auth_token=auth_token)
    url = "https://example.com/api/messaging/webhooks/twilio_rcs/1"
    params = {"From": "+15559876543", "Body": "hi", "MessageSid": "SMRCS"}

    signed = url + "".join(f"{k}{params[k]}" for k in sorted(params.keys()))
    sig = base64.b64encode(
        hmac.new(auth_token.encode(), signed.encode(), hashlib.sha1).digest()
    ).decode()

    body = urlencode(params).encode()
    assert p.validate_webhook_signature(
        url=url, headers={"X-Twilio-Signature": sig}, body=body,
    ) is True
