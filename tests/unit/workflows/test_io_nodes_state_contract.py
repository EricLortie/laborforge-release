"""Regression tests for the I/O nodes' workflow-state contract.

HTTPResponseNode, EmailSendNode and NotificationNode read their inputs from
``state.get("data", {}).get(<key>)`` -- a key that never exists in WorkflowState
-- so they always raised "key not found" even when the key was present in the
real ``state.state`` dict. They also returned their output under a
``{"data": ...}`` envelope (only surviving via the base wrapper's return shim).

The fix aligns them with the convention used elsewhere: read inputs from the
dynamic ``state.state`` dict (via ``_get_input_value``) and return outputs under
``{"state": ...}``.

EmailSendNode/NotificationNode reach external services (SMTP via EmailService,
DB via NotificationService); those collaborators are stubbed so the tests
exercise the *contract* (read + return), not the side effect.
"""

import pytest

from modules.workflows.nodes.base import NodeExecutionError
from modules.workflows.nodes.io import (
    HTTPResponseNode,
    EmailSendNode,
    NotificationNode,
)
from modules.workflows.state import create_initial_state, merge_state_updates


def _state(input_state, ecosystem_id=1):
    return create_initial_state(
        workflow_id=1, execution_id=1, ecosystem_id=ecosystem_id, input_state=input_state
    )


class _StubDB:
    def close(self):
        pass

    def rollback(self):
        pass


# ---------------------------------------------------------------------------
# HTTPResponseNode (pure -- no external collaborators)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_http_response_reads_from_state_and_returns_under_state():
    node = HTTPResponseNode(
        node_id="resp", config={"response_key": "payload", "status_code": 201}
    )
    state = _state({"payload": {"ok": True}})

    result = await node.execute(state)

    assert "state" in result
    assert "data" not in result
    assert result["state"]["http_response_sent"] is True
    assert result["state"]["response_status"] == 201
    assert result["state"]["response_data"] == {"ok": True}


@pytest.mark.asyncio
async def test_http_response_missing_key_raises():
    node = HTTPResponseNode(node_id="resp", config={"response_key": "absent"})

    with pytest.raises(NodeExecutionError):
        await node.execute(_state({}))


@pytest.mark.asyncio
async def test_http_response_output_merges_into_state_state():
    node = HTTPResponseNode(node_id="resp", config={"response_key": "payload"})
    state = _state({"payload": {"hello": "world"}})

    merged = merge_state_updates(state, await node.execute(state))

    assert merged.state["http_response_sent"] is True
    assert merged.state["response_data"] == {"hello": "world"}


# ---------------------------------------------------------------------------
# EmailSendNode (EmailService + SessionLocal stubbed)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_email_send_reads_body_from_state_and_returns_under_state(monkeypatch):
    class _Result:
        success = True
        message_id = "m1"
        error_message = None

    class _Svc:
        def __init__(self, db, ecosystem_id):
            pass

        async def send_email(self, **kwargs):
            return _Result()

    monkeypatch.setattr(
        "modules.services.email_service.EmailService", _Svc, raising=True
    )
    monkeypatch.setattr("modules.database.SessionLocal", lambda: _StubDB(), raising=True)

    node = EmailSendNode(
        node_id="mail",
        config={"to": "a@b.c", "subject": "Hi", "body_key": "body"},
    )
    state = _state({"body": "Hello there"})

    result = await node.execute(state)

    # Body was found in state.state (else this raises before the send), and the
    # output lands under "state".
    assert "data" not in result
    assert result["state"]["email_sent"] is True
    assert result["state"]["recipient"] == "a@b.c"


@pytest.mark.asyncio
async def test_email_send_missing_body_key_raises():
    node = EmailSendNode(
        node_id="mail",
        config={"to": "a@b.c", "subject": "Hi", "body_key": "absent"},
    )

    with pytest.raises(NodeExecutionError):
        await node.execute(_state({}))


# ---------------------------------------------------------------------------
# NotificationNode (NotificationService + SessionLocal stubbed)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_notification_reads_message_from_state_and_returns_under_state(monkeypatch):
    class _Notif:
        id = 123

    class _Svc:
        def __init__(self, db, ecosystem_id):
            pass

        async def create_notification(self, **kwargs):
            return _Notif()

    monkeypatch.setattr(
        "modules.services.notification_service.NotificationService", _Svc, raising=True
    )
    monkeypatch.setattr("modules.database.SessionLocal", lambda: _StubDB(), raising=True)

    node = NotificationNode(
        node_id="notif", config={"title": "T", "message_key": "msg"}
    )
    # ecosystem_id comes from execution context; recipient from state.state.
    state = _state({"msg": "Body", "triggered_by_user_id": 5})

    result = await node.execute(state)

    assert "data" not in result
    assert result["state"]["notification_sent"] is True
    assert result["state"]["recipient_count"] == 1


@pytest.mark.asyncio
async def test_notification_missing_message_key_raises():
    node = NotificationNode(
        node_id="notif", config={"title": "T", "message_key": "absent"}
    )

    with pytest.raises(NodeExecutionError):
        await node.execute(_state({}))
