import pytest
import os

@pytest.mark.conversations
@pytest.mark.skipif(
    os.getenv("PYTEST_DB_MODE", "").lower() == "shared",
    reason="This test creates test agents/conversations - skip in shared DB mode (post-seed)"
)
def test_conversation_flow_and_errors(client, agent_payload):
    r = client.post("/api/agents", json=agent_payload)
    assert r.status_code in (200, 201), r.text
    aid = r.json().get("id")
    assert aid, r.text
    cid = client.post("/api/conversations", json={"agent_id": aid}).json()["id"]

    # bad conv id ➡ 404
    assert client.post(
        "/api/conversations/99999/messages",
        json={"sender": "user", "content": "hey"},
    ).status_code == 404

    # post user message
    ru = client.post(
        f"/api/conversations/{cid}/messages",
        json={"sender": "user", "content": "Hello"},
    )
    assert ru.status_code == 200
    rep = ru.json()
    assert rep["sender"] == "agent"
    assert isinstance(rep["content"], str)

    # history has both
    hist = client.get(f"/api/conversations/{cid}/messages").json()
    assert any(m["sender"] == "user"  for m in hist)
    assert any(m["sender"] == "agent" for m in hist)
