import pytest
import os

@pytest.mark.conversations
@pytest.mark.skipif(
    os.getenv("PYTEST_DB_MODE", "").lower() == "shared",
    reason="This test creates test agents/conversations - skip in shared DB mode (post-seed)"
)
def test_chat_endpoint_validation_and_echo(client, agent_payload):
    r = client.post("/api/agents", json=agent_payload)
    assert r.status_code in (200, 201), r.text
    aid = r.json().get("id")
    assert aid, r.text

    # missing body is not applicable to /api/agents/{id}/chat (deprecated). Use conversations API.
    # Basic roundtrip via conversations API
    conv = client.post("/api/conversations", json={"agent_id": aid}).json()
    cid = conv.get("id")
    assert cid, conv
    # missing content ➡ 422
    assert client.post(f"/api/conversations/{cid}/messages", json={}).status_code == 422

    # post a user message and expect 200
    ru = client.post(
        f"/api/conversations/{cid}/messages",
        json={"content": "Hi!", "content_type": "text"},
    )
    assert ru.status_code == 200, ru.text
    data = ru.json()
    assert data.get("role") == "assistant"
    # NOTE: In TEST_MODE, responses are locally stubbed (no external LLM call)
    if os.getenv("TEST_MODE") == "true":
        assert data.get("content", "").startswith("[stub] ")

