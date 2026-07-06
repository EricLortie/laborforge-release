"""Unit tests for the Telegram Bot API messaging provider.

Same shape as the Twilio WhatsApp tests — httpx mocked at the AsyncClient
level, focusing on request shaping + response classification.
"""

from __future__ import annotations

from typing import Any, Dict, Optional
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from modules.comms.validation import ProviderHealthState
from modules.messaging_providers.base import MediaAttachment
from modules.messaging_providers.telegram import TelegramProvider


def _provider(**overrides) -> TelegramProvider:
    config = {"telegram_bot_token": "12345:fake-token"}
    config.update(overrides)
    return TelegramProvider(ecosystem_id=1, config=config)


def _ok(result: Dict[str, Any]) -> httpx.Response:
    return httpx.Response(
        status_code=200,
        json={"ok": True, "result": result},
        request=httpx.Request("POST", "https://api.telegram.org/x"),
    )


def _err(status: int, description: str) -> httpx.Response:
    return httpx.Response(
        status_code=status,
        json={"ok": False, "description": description},
        request=httpx.Request("POST", "https://api.telegram.org/x"),
    )


# ----- declared interface --------------------------------------------------


def test_required_secrets_lists_bot_token_only():
    p = _provider()
    assert p.required_secrets() == ["telegram_bot_token"]


def test_supported_capabilities_excludes_template():
    p = _provider()
    caps = p.supported_capabilities()
    assert "messaging.send_template" not in caps
    assert "messaging.send" in caps


# ----- send: text path ----------------------------------------------------


@pytest.mark.asyncio
async def test_send_text_calls_send_message_endpoint():
    p = _provider()
    with patch("modules.messaging_providers.telegram.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.post = AsyncMock(return_value=_ok({"message_id": 42}))

        result = await p.send_message(
            to="123456",
            body="hello",
            idempotency_key="k1",
        )

    assert result.success is True
    assert result.provider_message_id == "42"
    posted_url = client_inst.post.call_args.args[0]
    assert posted_url.endswith("/sendMessage")
    posted_data = client_inst.post.call_args.kwargs["data"]
    assert posted_data["chat_id"] == "123456"
    assert posted_data["text"] == "hello"


# ----- send: media paths ---------------------------------------------------


@pytest.mark.asyncio
async def test_send_single_image_uses_send_photo_endpoint():
    p = _provider()
    with patch("modules.messaging_providers.telegram.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.post = AsyncMock(return_value=_ok({"message_id": 7}))

        result = await p.send_message(
            to="123",
            body=None,
            idempotency_key="k",
            media=[MediaAttachment(kind="image", mime_type="image/png", url="https://x/i.png")],
        )

    assert result.success is True
    assert client_inst.post.call_args.args[0].endswith("/sendPhoto")


@pytest.mark.asyncio
async def test_send_caption_with_image_attaches_caption():
    p = _provider()
    with patch("modules.messaging_providers.telegram.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.post = AsyncMock(return_value=_ok({"message_id": 8}))

        result = await p.send_message(
            to="123",
            body="see this",
            idempotency_key="k",
            media=[MediaAttachment(kind="image", mime_type="image/png", url="https://x/i.png")],
        )

    assert result.success is True
    posted = client_inst.post.call_args.kwargs["data"]
    assert posted["caption"] == "see this"


@pytest.mark.asyncio
async def test_template_param_rejected_permanently():
    from modules.messaging_providers.base import TemplateSpec
    p = _provider()
    result = await p.send_message(
        to="123", body="x", idempotency_key="k",
        template=TemplateSpec(name="ignored"),
    )
    assert result.success is False
    assert result.error_kind == "permanent"


@pytest.mark.asyncio
async def test_media_without_url_rejected_permanently():
    p = _provider()
    result = await p.send_message(
        to="123", body=None, idempotency_key="k",
        media=[MediaAttachment(kind="image", mime_type="image/png", content=b"raw")],
    )
    assert result.success is False
    assert result.error_kind == "permanent"


# ----- error classification ------------------------------------------------


@pytest.mark.asyncio
async def test_chat_not_found_classifies_permanent():
    p = _provider()
    with patch("modules.messaging_providers.telegram.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.post = AsyncMock(return_value=_err(400, "Bad Request: chat not found"))

        result = await p.send_message(to="999", body="hi", idempotency_key="k")
    assert result.success is False
    assert result.error_kind == "permanent"


@pytest.mark.asyncio
async def test_429_classifies_rate_limit():
    p = _provider()
    with patch("modules.messaging_providers.telegram.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.post = AsyncMock(return_value=_err(429, "Too Many Requests"))

        result = await p.send_message(to="999", body="hi", idempotency_key="k")
    assert result.error_kind == "rate_limit"


@pytest.mark.asyncio
async def test_5xx_classifies_transient():
    p = _provider()
    with patch("modules.messaging_providers.telegram.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.post = AsyncMock(return_value=_err(503, "Service Unavailable"))

        result = await p.send_message(to="999", body="hi", idempotency_key="k")
    assert result.error_kind == "transient"


# ----- health check + webhook validation ----------------------------------


@pytest.mark.asyncio
async def test_health_check_get_me_ok_returns_healthy():
    p = _provider()
    with patch("modules.messaging_providers.telegram.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.get = AsyncMock(return_value=_ok({"id": 1, "username": "fake_bot"}))

        status = await p.health_check()
    assert status.state == ProviderHealthState.HEALTHY


@pytest.mark.asyncio
async def test_health_check_401_classifies_misconfigured():
    p = _provider()
    with patch("modules.messaging_providers.telegram.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.get = AsyncMock(return_value=_err(401, "Unauthorized"))

        status = await p.health_check()
    assert status.state == ProviderHealthState.MISCONFIGURED


@pytest.mark.asyncio
async def test_webhook_validation_passes_when_url_matches():
    p = _provider(webhook_url="https://example.com/hook")
    with patch("modules.messaging_providers.telegram.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.get = AsyncMock(
            return_value=_ok({"url": "https://example.com/hook"})
        )

        ok = await p.validate_webhook_registration()
    assert ok is True


@pytest.mark.asyncio
async def test_webhook_validation_fails_when_url_mismatches():
    p = _provider(webhook_url="https://example.com/hook")
    with patch("modules.messaging_providers.telegram.httpx.AsyncClient") as MockClient:
        client_inst = MockClient.return_value.__aenter__.return_value
        client_inst.get = AsyncMock(
            return_value=_ok({"url": "https://wrong.example.com/different"})
        )

        ok = await p.validate_webhook_registration()
    assert ok is False


@pytest.mark.asyncio
async def test_webhook_validation_returns_true_when_no_url_configured():
    p = _provider()  # no webhook_url
    ok = await p.validate_webhook_registration()
    assert ok is True


# ----- inbound webhook parsing --------------------------------------------


@pytest.mark.asyncio
async def test_parse_inbound_webhook_extracts_chat_message():
    p = _provider()
    payload = {
        "update_id": 1,
        "message": {
            "message_id": 100,
            "from": {"id": 555, "username": "alice"},
            "chat": {"id": 555, "type": "private"},
            "text": "hello bot",
        },
    }
    import json
    msg = await p.parse_inbound_webhook(
        headers={}, body=json.dumps(payload).encode(),
    )
    assert msg is not None
    assert msg.from_address == "555"
    assert msg.body == "hello bot"
    assert msg.provider_message_id == "100"
    assert msg.media == []


@pytest.mark.asyncio
async def test_parse_inbound_webhook_returns_none_for_non_message_updates():
    p = _provider()
    import json
    msg = await p.parse_inbound_webhook(
        headers={},
        body=json.dumps({"update_id": 1, "callback_query": {"id": "x"}}).encode(),
    )
    assert msg is None
