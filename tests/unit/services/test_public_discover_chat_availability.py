"""Guest /discover chat availability vs tenant-oriented degradation checks."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest


@patch("modules.activity_control.gates.check_activity_allowed")
def test_public_discover_none_when_interactive_chat_allowed(mock_gate):
    mock_gate.return_value = SimpleNamespace(allowed=True)
    db = MagicMock()
    db.query.return_value.filter.return_value.first.side_effect = [None, None]

    from modules.services.degradation_message_service import check_public_discover_chat_availability

    agent = SimpleNamespace(id=1, name="Bot", ecosystem_id=10)
    assert check_public_discover_chat_availability(db, agent) is None

    mock_gate.assert_called_once()
    assert mock_gate.call_args.kwargs["category"] == "interactive_chat"
    assert mock_gate.call_args.kwargs["ecosystem_id"] == 10
    assert mock_gate.call_args.kwargs["agent_id"] == 1


@patch("modules.activity_control.gates.check_activity_allowed")
def test_public_discover_dict_when_interactive_chat_paused(mock_gate):
    mock_gate.return_value = SimpleNamespace(
        allowed=False,
        reason="Interactive surface paused",
        scope="ecosystem",
    )
    db = MagicMock()
    db.query.return_value.filter.return_value.first.side_effect = [None, None]

    from modules.services.degradation_message_service import check_public_discover_chat_availability

    agent = SimpleNamespace(id=2, name="Bot", ecosystem_id=20)
    out = check_public_discover_chat_availability(db, agent)
    assert out is not None
    assert out["available"] is False
    assert out["status"] == "activity_paused"
    assert "Interactive surface paused" in (out.get("detail") or out.get("message") or "")
