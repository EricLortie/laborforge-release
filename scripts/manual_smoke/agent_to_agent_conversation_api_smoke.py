"""
Manual smoke script: agent-to-agent conversation via live API endpoints.

This is intentionally NOT part of the automated pytest suite.
It requires a running API server and seeded data.
"""

import os
import sys
import uuid
from datetime import datetime, timezone, timedelta

import jwt
import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from modules.database import get_db
from modules.models import Agent, User, UserEcosystemMembership

# API base URL for a running backend (configure as needed)
API_BASE_URL = os.getenv("LABORFORGE_API_BASE_URL", "http://localhost:8000")

# JWT secret should match backend config (configure via env)
JWT_SECRET = os.getenv("AUTH_SECRET", "CHANGE_ME")


def create_test_user_and_token(db):
    """Get existing test user and create JWT token."""
    print("Using existing test user...")

    test_user = db.query(User).filter(User.username == "eric1").first()
    if not test_user:
        raise RuntimeError("Seeded test user 'eric1' not found. Seed the database first.")

    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == test_user.id,
        UserEcosystemMembership.ecosystem_id == 1,
    ).first()

    if not membership:
        membership = UserEcosystemMembership(user_id=test_user.id, ecosystem_id=1, role="user")
        db.add(membership)
        db.commit()

    payload = {
        "sub": str(test_user.id),
        "email": test_user.email,
        "roles": ["user"],
        "ecosystems": [1],
        "exp": datetime.now(timezone.utc) + timedelta(hours=1),
    }
    token = jwt.encode(payload, JWT_SECRET, algorithm="HS256")
    return test_user, token


def get_system_agents(db):
    """Get existing system agents from database."""
    judge_agent = db.query(Agent).filter(Agent.name.like("%Judge%"), Agent.is_platform_agent == True).first()
    orchestrator_agent = db.query(Agent).filter(
        Agent.name.like("%Orchestrator%"), Agent.is_platform_agent == True
    ).first()

    if not judge_agent or not orchestrator_agent:
        raise RuntimeError("System agents not found. Ensure system agents are seeded.")

    return judge_agent, orchestrator_agent


def test_create_conversation_via_api(jwt_token: str, judge_agent: Agent) -> int:
    """Create a conversation using the real API endpoint."""
    headers = {"Authorization": f"Bearer {jwt_token}", "X-Ecosystem-ID": "1"}
    conversation_data = {"agent_id": judge_agent.id, "title": "API Smoke Conversation"}

    response = requests.post(f"{API_BASE_URL}/api/conversations", headers=headers, json=conversation_data, timeout=30)
    response.raise_for_status()
    return response.json()["id"]


def main():
    db = next(get_db())
    try:
        _, token = create_test_user_and_token(db)
        judge_agent, _ = get_system_agents(db)
        conversation_id = test_create_conversation_via_api(token, judge_agent)
        print(f"Created conversation: {conversation_id}")
    finally:
        db.close()


if __name__ == "__main__":
    main()


