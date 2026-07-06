"""Unit tests for the DeepSeek provider client.

The DeepSeek client is **discovery-focused**: its job is to keep the
ProviderModel catalog in sync with reality (model retirements, new
releases like the V4 lineup shipping 2026-04-24). Chat completions still
route through the LiteLLM unified dispatcher.

These tests cover:

- ``list_models()`` happy path against the OpenAI-compatible response shape
- API-key gating (refuses to call ``/models`` when key is missing/placeholder)
- Quiet failure modes (401, 429, network error) — must return ``[]`` so
  ``ModelDiscoveryService`` falls through to the LiteLLM cost map and the
  YAML catalog rather than propagating an exception to the discovery loop
- Capability inference (the ``-reasoner`` / ``-r1`` / ``-pro`` family is
  marked ``is_reasoning_model: True`` and not tool-call-friendly; the
  ``-chat`` / ``-flash`` family is regular tool-capable chat)
- The ``chat()`` and ``embeddings()`` paths raise NotImplementedError with
  guidance, so a misroute surfaces loudly instead of failing deep in a
  request.
"""

from __future__ import annotations

from unittest.mock import patch, MagicMock

import pytest
import requests

from modules.providers.deepseek import Client as DeepSeekClient


def _fake_response(*, status: int = 200, json_payload=None, raises=None):
    """Build a requests.Response stand-in with the bits the client reads."""
    mock = MagicMock()
    mock.status_code = status
    if raises:
        mock.json.side_effect = raises
    else:
        mock.json.return_value = json_payload or {}
    mock.text = "" if json_payload is None else "<truncated>"
    return mock


def test_list_models_returns_normalized_entries_for_known_lineup():
    """The discovery service expects a normalized dict per model.

    Pin the V3 + V4 model families because both will coexist during the
    retirement window (deepseek-chat / deepseek-reasoner retire
    2026-07-24, V4-Pro / V4-Flash live now).
    """
    payload = {
        "object": "list",
        "data": [
            {"id": "deepseek-chat", "owned_by": "deepseek"},
            {"id": "deepseek-reasoner", "owned_by": "deepseek"},
            {"id": "deepseek-v4-flash", "owned_by": "deepseek"},
            {"id": "deepseek-v4-pro", "owned_by": "deepseek"},
        ],
    }
    client = DeepSeekClient(api_key="sk-deepseek-real")
    with patch("modules.providers.deepseek.requests.get") as get_mock:
        get_mock.return_value = _fake_response(json_payload=payload)
        models = client.list_models()

    ids = [m["id"] for m in models]
    assert ids == [
        "deepseek-chat",
        "deepseek-reasoner",
        "deepseek-v4-flash",
        "deepseek-v4-pro",
    ]

    by_id = {m["id"]: m for m in models}

    # `chat` and `flash` families are regular chat — tools yes, reasoning no.
    assert by_id["deepseek-chat"]["supports_function_calling"] is True
    assert by_id["deepseek-chat"]["capabilities"]["is_reasoning_model"] is False
    assert by_id["deepseek-v4-flash"]["supports_function_calling"] is True
    assert by_id["deepseek-v4-flash"]["capabilities"]["is_reasoning_model"] is False

    # `reasoner` and `-pro` families emit thinking-tag output and are not
    # tool-call-friendly via the chat endpoint.
    assert by_id["deepseek-reasoner"]["supports_function_calling"] is False
    assert by_id["deepseek-reasoner"]["capabilities"]["is_reasoning_model"] is True
    assert by_id["deepseek-v4-pro"]["supports_function_calling"] is False
    assert by_id["deepseek-v4-pro"]["capabilities"]["is_reasoning_model"] is True

    # We refuse to invent pricing — DeepSeek doesn't return it via API,
    # and inventing it would defeat the point of dynamic discovery.
    assert all(m["pricing"] is None for m in models)


def test_list_models_skips_when_api_key_missing_or_placeholder():
    """No network call should happen on a placeholder key (early skip)."""
    with patch("modules.providers.deepseek.requests.get") as get_mock:
        assert DeepSeekClient(api_key="").list_models() == []
        assert DeepSeekClient(api_key="placeholder-deepseek").list_models() == []
        get_mock.assert_not_called()


@pytest.mark.parametrize("status", [401, 403])
def test_list_models_auth_failure_returns_empty(status):
    client = DeepSeekClient(api_key="sk-deepseek-bad")
    with patch("modules.providers.deepseek.requests.get") as get_mock:
        get_mock.return_value = _fake_response(status=status)
        assert client.list_models() == []


@pytest.mark.parametrize("status", [429, 502, 503, 504])
def test_list_models_transient_failure_returns_empty(status):
    """Transient errors must not propagate — the sync loop retries on the next tick."""
    client = DeepSeekClient(api_key="sk-deepseek-real")
    with patch("modules.providers.deepseek.requests.get") as get_mock:
        get_mock.return_value = _fake_response(status=status)
        assert client.list_models() == []


def test_list_models_network_error_returns_empty():
    client = DeepSeekClient(api_key="sk-deepseek-real")
    with patch("modules.providers.deepseek.requests.get") as get_mock:
        get_mock.side_effect = requests.ConnectionError("dns")
        assert client.list_models() == []


def test_list_models_invalid_json_returns_empty():
    client = DeepSeekClient(api_key="sk-deepseek-real")
    with patch("modules.providers.deepseek.requests.get") as get_mock:
        get_mock.return_value = _fake_response(
            status=200, raises=ValueError("not json")
        )
        assert client.list_models() == []


def test_get_model_metadata_returns_matching_entry():
    payload = {"data": [{"id": "deepseek-chat", "owned_by": "deepseek"}]}
    client = DeepSeekClient(api_key="sk-deepseek-real")
    with patch("modules.providers.deepseek.requests.get") as get_mock:
        get_mock.return_value = _fake_response(json_payload=payload)
        meta = client.get_model_metadata("deepseek-chat")

    assert meta["model"]["id"] == "deepseek-chat"
    assert meta["capabilities"]["supports_function_calling"] is True


def test_chat_and_embeddings_raise_with_routing_guidance():
    """Misroutes must fail loudly, not pretend to work."""
    client = DeepSeekClient(api_key="sk-deepseek-real")
    with pytest.raises(NotImplementedError, match="LiteLLM"):
        client.chat([{"role": "user", "content": "hi"}])
    with pytest.raises(NotImplementedError, match="embeddings"):
        client.embeddings("hello")
