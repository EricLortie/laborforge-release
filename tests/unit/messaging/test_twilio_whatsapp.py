"""Unit tests for the Twilio WhatsApp messaging provider.

httpx is mocked at the AsyncClient level so no real network calls happen.
The tests focus on:
  - request shaping (URL, headers, params)
  - response parsing (success + each failure-classification path)
  - inbound webhook parsing
  - the validator's required-secrets / capabilities reporting
"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from modules.comms.validation import ProviderHealthState
from modules.messaging_providers.twilio_whatsapp import TwilioWhatsAppProvider


def _provider(**overrides) -> TwilioWhatsAppProvider:
    config = {
        "twilio_account_sid": "ACfake",
        "twilio_auth_token": "tokenfake",
        "twilio_whatsapp_number": "+15551234567",
    }
    config.update(overrides)
    return TwilioWhatsAppProvider(ecosystem_id=1, config=config)


def _mock_response(status: int, body: Optional[Dict[str, Any]] = None) -> httpx.Response:
    """Minimal fake httpx.Response — only the bits the provider reads."""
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
        "twilio_account_sid", "twilio_auth_token", "twilio_whatsapp_number",
    }


def test_supported_capabilities_includes_template_and_webhook():
    p = _provider()
    caps = p.supported_capabilities()
    assert "messaging.send" in caps
    assert "messaging.send_template" in caps
    assert "messaging.receive_webhook" in caps


# ----- send: success -------------------------------------------------------


@pytest.mark.asyncio
async def test_send_text_success_returns_message_sid():
    p = _provider()
    fake_resp = _mock_response(201, {"sid": "SM123", "status": "queued"})
    with patch("modules.messaging_providers.twilio_whatsapp.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.post = AsyncMock(return_value=fake_resp)

        result = await p.send_message(
            to="+15559876543",
            body="hello",
            idempotency_key="k1",
        )

    assert result.success is True
    assert result.provider_message_id == "SM123"
    # Request body should have the WhatsApp-prefixed numbers.
    call_args = client_inst.post.call_args
    posted = call_args.kwargs.get("data") or call_args.args[1]
    assert posted["To"].startswith("whatsapp:")
    assert posted["From"].startswith("whatsapp:")
    assert posted["Body"] == "hello"


@pytest.mark.asyncio
async def test_send_template_uses_content_sid():
    from modules.messaging_providers.base import TemplateSpec
    p = _provider()
    fake_resp = _mock_response(201, {"sid": "SM456"})
    with patch("modules.messaging_providers.twilio_whatsapp.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.post = AsyncMock(return_value=fake_resp)

        result = await p.send_message(
            to="+15559876543",
            body=None,
            template=TemplateSpec(name="HXabc123", variables={"1": "Eric"}),
            idempotency_key="k2",
        )

    assert result.success is True
    posted = client_inst.post.call_args.kwargs["data"]
    assert posted["ContentSid"] == "HXabc123"
    assert json.loads(posted["ContentVariables"]) == {"1": "Eric"}


@pytest.mark.asyncio
async def test_send_with_no_body_or_template_fails_permanently():
    p = _provider()
    result = await p.send_message(
        to="+15559876543", body=None, idempotency_key="k3",
    )
    assert result.success is False
    assert result.error_kind == "permanent"


# ----- send: error classification -----------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "twilio_code,expected_kind",
    [
        (21211, "permanent"),    # invalid 'To' number
        (63016, "permanent"),    # outside 24-hour window without template
        (63018, "permanent"),    # template not approved
    ],
)
async def test_known_permanent_codes_classify_permanent(twilio_code, expected_kind):
    p = _provider()
    fake_resp = _mock_response(400, {"code": twilio_code, "message": "details"})
    with patch("modules.messaging_providers.twilio_whatsapp.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.post = AsyncMock(return_value=fake_resp)
        result = await p.send_message(to="+15559876543", body="x", idempotency_key="k")
    assert result.success is False
    assert result.error_kind == expected_kind


@pytest.mark.asyncio
async def test_429_classifies_rate_limit():
    p = _provider()
    fake_resp = _mock_response(429, {"message": "Too Many Requests"})
    with patch("modules.messaging_providers.twilio_whatsapp.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.post = AsyncMock(return_value=fake_resp)
        result = await p.send_message(to="+15559876543", body="x", idempotency_key="k")
    assert result.error_kind == "rate_limit"


@pytest.mark.asyncio
async def test_5xx_classifies_transient():
    p = _provider()
    fake_resp = _mock_response(503, {"message": "Service Unavailable"})
    with patch("modules.messaging_providers.twilio_whatsapp.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.post = AsyncMock(return_value=fake_resp)
        result = await p.send_message(to="+15559876543", body="x", idempotency_key="k")
    assert result.error_kind == "transient"


@pytest.mark.asyncio
async def test_network_error_classifies_transient():
    p = _provider()
    with patch("modules.messaging_providers.twilio_whatsapp.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.post = AsyncMock(side_effect=httpx.ConnectError("boom"))
        result = await p.send_message(to="+15559876543", body="x", idempotency_key="k")
    assert result.success is False
    assert result.error_kind == "transient"


# ----- health check --------------------------------------------------------


@pytest.mark.asyncio
async def test_health_check_returns_healthy_on_200():
    p = _provider()
    with patch("modules.messaging_providers.twilio_whatsapp.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.get = AsyncMock(return_value=_mock_response(200, {"sid": "ACfake"}))
        status = await p.health_check()
    assert status.state == ProviderHealthState.HEALTHY


@pytest.mark.asyncio
async def test_health_check_401_classifies_misconfigured():
    p = _provider()
    with patch("modules.messaging_providers.twilio_whatsapp.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.get = AsyncMock(return_value=_mock_response(401, {}))
        status = await p.health_check()
    assert status.state == ProviderHealthState.MISCONFIGURED


@pytest.mark.asyncio
async def test_health_check_missing_secret_short_circuits_misconfigured():
    p = _provider(twilio_auth_token="")
    status = await p.health_check()
    assert status.state == ProviderHealthState.MISCONFIGURED


# ----- inbound webhook ----------------------------------------------------


@pytest.mark.asyncio
async def test_parse_inbound_webhook_extracts_normalized_message():
    p = _provider()
    body = (
        "From=whatsapp:%2B15559876543"
        "&To=whatsapp:%2B15551234567"
        "&Body=hi+there"
        "&MessageSid=SM999"
        "&NumMedia=1"
        "&MediaUrl0=https%3A%2F%2Fexample.com%2Fimg.jpg"
        "&MediaContentType0=image%2Fjpeg"
    ).encode("utf-8")

    msg = await p.parse_inbound_webhook(headers={}, body=body)
    assert msg is not None
    assert msg.from_address == "+15559876543"
    assert msg.to_address == "+15551234567"
    assert msg.body == "hi there"
    assert msg.provider_message_id == "SM999"
    assert len(msg.media) == 1
    assert msg.media[0].kind == "image"
    assert msg.media[0].url == "https://example.com/img.jpg"
