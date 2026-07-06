"""Tests for A2A listing normalization."""

from modules.federation.a2a_listing import extract_a2a_listings


def test_extract_prefers_agents_key():
    data = {"agents": [{"id": "agent:ops", "name": "Ops"}]}
    assert extract_a2a_listings(data)[0]["slug"] == "ops"


def test_extract_skills_key_and_agent_prefix():
    data = {
        "skills": [
            {"id": "agent:research-agent", "name": "Research"},
            {"id": "platform:join_conversation", "name": "Join"},
        ]
    }
    out = extract_a2a_listings(data)
    assert out[0]["slug"] == "research-agent"
    assert out[1].get("id") == "platform:join_conversation"
