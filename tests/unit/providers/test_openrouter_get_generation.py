"""OpenRouter client `get_generation` — authoritative per-call cost lookup.

OpenRouter exposes the ACTUAL billed cost of a past call at
``GET /api/v1/generation?id=<gen-id>`` (``data.total_cost``). This is the only
number that reconciles with the invoice for streamed completions, where the
cost never rides the response ``usage`` block. The method must be resilient: a
404 (generation not finalized yet) or any transport error returns ``None`` so
the caller retries on a later pass — cost reconciliation must never raise.
"""

from unittest.mock import MagicMock, patch

from modules.providers.openrouter import Client


def _client():
    return Client(api_key="test-key")


def test_returns_data_and_hits_generation_endpoint_with_id():
    resp = MagicMock(status_code=200)
    resp.json.return_value = {
        "data": {"total_cost": 0.0042, "tokens_prompt": 10, "tokens_completion": 5}
    }
    with patch("modules.providers.openrouter.requests.get", return_value=resp) as get:
        data = _client().get_generation("gen-abc")

    assert data["total_cost"] == 0.0042
    args, kwargs = get.call_args
    assert kwargs["params"] == {"id": "gen-abc"}
    assert args[0].endswith("/generation")
    # auth header is forwarded
    assert kwargs["headers"]["Authorization"] == "Bearer test-key"


def test_none_on_404_not_finalized():
    resp = MagicMock(status_code=404, text="not found")
    with patch("modules.providers.openrouter.requests.get", return_value=resp):
        assert _client().get_generation("gen-missing") is None


def test_none_on_error_status():
    resp = MagicMock(status_code=500, text="boom")
    with patch("modules.providers.openrouter.requests.get", return_value=resp):
        assert _client().get_generation("gen-x") is None


def test_none_on_transport_exception():
    with patch("modules.providers.openrouter.requests.get", side_effect=Exception("network")):
        assert _client().get_generation("gen-x") is None


def test_none_on_empty_id_without_network_call():
    with patch("modules.providers.openrouter.requests.get") as get:
        assert _client().get_generation("") is None
    get.assert_not_called()


def test_none_when_data_missing_from_body():
    resp = MagicMock(status_code=200)
    resp.json.return_value = {}  # well-formed 200 but no data
    with patch("modules.providers.openrouter.requests.get", return_value=resp):
        assert _client().get_generation("gen-x") is None
