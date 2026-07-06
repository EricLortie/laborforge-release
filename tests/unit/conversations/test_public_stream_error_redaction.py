"""Public chat streams must not leak raw DB / driver traces to the browser."""

from modules.conversations.graph_executor import ConversationGraphExecutor


def test_client_safe_error_message_public_endpoint_is_generic():
    ge = ConversationGraphExecutor.__new__(ConversationGraphExecutor)
    raw = (
        "psycopg.OperationalError: consuming input failed: server closed the connection "
        "unexpectedly\nDETAIL: ... long libpq ..."
    )
    out = ge._client_safe_error_message(raw, {"public_endpoint": True})
    assert "psycopg" not in out.lower()
    assert "consuming input" not in out.lower()
    assert "ref:" in out


def test_client_safe_error_message_member_keeps_body_under_cap():
    ge = ConversationGraphExecutor.__new__(ConversationGraphExecutor)
    raw = "x" * 12000
    out = ge._client_safe_error_message(raw, {"public_endpoint": False}, max_non_public_chars=5000)
    assert len(out) == 5001
    assert out.endswith("…")
