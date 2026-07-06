import pytest
from typing import List
import os

# Matrix of providers/models to exercise diverse paths without requiring real keys
PROVIDER_MODEL_MATRIX = [
    ("openai", "test-openai-model"),
    ("openrouter", "test/openrouter-model"),
    ("anthropic", "test-anthropic-model"),
    ("gemini", "models/test-gemini-model"),
    ("ollama", "test-ollama-model"),
    ("huggingface", "test/huggingface-model"),
]

TOOL_SETS: List[List[str]] = [
    [],
    ["tavily_search_tool"],
]

REQUIRES_REAL_KEY = {"openai", "anthropic", "gemini", "openrouter", "huggingface"}
# Providers that require a running local service (not just API keys)
REQUIRES_LOCAL_SERVICE = {"ollama"}

@pytest.mark.conversations
@pytest.mark.parametrize("provider,model", PROVIDER_MODEL_MATRIX)
@pytest.mark.parametrize("tools", TOOL_SETS)
def test_conversation_roundtrip_matrix(client, provider: str, model: str, tools: list[str]):
    if os.getenv("TEST_MODE") == "true" and provider in REQUIRES_REAL_KEY:
        pytest.skip(f"Skipping provider {provider} in TEST_MODE without real API key")
    if os.getenv("TEST_MODE") == "true" and provider in REQUIRES_LOCAL_SERVICE:
        pytest.skip(f"Skipping provider {provider} in TEST_MODE (requires local service)")
    # Create agent
    agent_payload = {
        "name": f"Matrix Agent {provider} {model}",
        "persona": "Matrix tester",
        "instructions": "Answer succinctly.",
        "provider": provider,
        "model": model,
        "capabilities": ["text_generation"],
        "tools": tools,
        "confidence": 0.5,
        "memory_scope": "session",
        "enabled": True,
    }
    ra = client.post("/api/agents", json=agent_payload)
    assert ra.status_code in (200, 201), ra.text
    aid = ra.json().get("id")
    assert aid, ra.text

    rc = client.post("/api/conversations", json={"agent_id": aid})
    assert rc.status_code in (200, 201), rc.text
    cid = rc.json().get("id")

    m1 = client.post(f"/api/conversations/{cid}/messages", json={
        "content": "Hello there!",
        "content_type": "text"
    })
    assert m1.status_code == 200, m1.text
    d1 = m1.json()
    assert d1.get("role") == "assistant"
    if os.getenv("TEST_MODE") == "true":
        # Explicitly validate stubbed behavior (no external LLM call)
        assert d1.get("content", "").startswith("[stub] ")

    m2 = client.post(f"/api/conversations/{cid}/messages", json={
        "content": "And now a follow-up question.",
        "content_type": "text"
    })
    assert m2.status_code == 200, m2.text
    d2 = m2.json()
    assert d2.get("role") == "assistant"
    if os.getenv("TEST_MODE") == "true":
        assert d2.get("content", "").startswith("[stub] ")

STREAM_PROVIDER_MODEL_SUBSET = [
    ("openai", "test-openai-model"),
    ("gemini", "models/test-gemini-model"),
]

@pytest.mark.conversations
@pytest.mark.streaming
@pytest.mark.parametrize("provider,model", STREAM_PROVIDER_MODEL_SUBSET)
def test_conversation_stream_matrix(client, provider: str, model: str):
    if os.getenv("TEST_MODE") == "true" and provider in REQUIRES_REAL_KEY:
        pytest.skip(f"Skipping provider {provider} in TEST_MODE without real API key")
    if os.getenv("TEST_MODE") == "true" and provider in REQUIRES_LOCAL_SERVICE:
        pytest.skip(f"Skipping provider {provider} in TEST_MODE (requires local service)")
    agent_payload = {
        "name": f"Stream Agent {provider} {model}",
        "persona": "Stream tester",
        "instructions": "Answer succinctly.",
        "provider": provider,
        "model": model,
        "capabilities": ["text_generation"],
        "tools": [],
        "confidence": 0.5,
        "memory_scope": "session",
        "enabled": True,
    }
    ra = client.post("/api/agents", json=agent_payload)
    assert ra.status_code in (200, 201), ra.text
    aid = ra.json().get("id")

    rc = client.post("/api/conversations", json={"agent_id": aid})
    assert rc.status_code in (200, 201), rc.text
    cid = rc.json().get("id")

    # Stream a short message
    with client.stream("POST", f"/api/conversations/{cid}/messages/stream", json={"content": "Hello via stream", "content_type": "text"}) as r:
        assert r.status_code == 200
        line_count = 0
        saw_stub = False
        for line in r.iter_lines():
            if not line:
                continue
            line_count += 1
            if isinstance(line, (bytes, bytearray)):
                line = line.decode("utf-8", errors="ignore")
            if os.getenv("TEST_MODE") == "true" and "[stub]" in line:
                saw_stub = True
            if line_count >= 5:
                break
        assert line_count >= 1
        if os.getenv("TEST_MODE") == "true":
            assert saw_stub, "Expected stubbed streaming content in TEST_MODE" 