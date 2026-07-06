#!/usr/bin/env python3
"""
Admin Provider-Matrix Post-Boot Tests

Runs a simple streaming test against dedicated admin ecosystem test agents to verify
prompt contracts, tool execution, and streaming/invoke fallbacks. Designed to run
inside the API container. Safe to run multiple times.

Usage (inside container):
  python scripts/admin_provider_matrix_postboot.py [--restart]

If --restart is provided, prompts will say "The system has just come back online".
Otherwise: "The system has just come online".
"""

import os
import sys
import time
import argparse

sys.path.append('/app')

from modules.database import SessionLocal
from modules.models import Agent
from modules.langgraph.factory import LangGraphAgentFactory

ADMIN_TEST_AGENT_SLUGS = [
    # Function-calling
    "admin-test-openrouter-tools",
    "admin-test-gemini-tools",
    # ReAct
    "admin-test-hf-react",
    "admin-test-ollama-react",
    # Missing key path
    "admin-test-anthropic-missing",
]

TEST_MESSAGES = {
    "function_calling": (
        "The system has just {boot_phrase}. This is an automated test of your tool-calling "
        "capability. Please determine the current weather for Halifax using tools and briefly "
        "explain which tools you used and why."
    ),
    "react": (
        "The system has just {boot_phrase}. This is an automated test of your ReAct tool flow. "
        "Please determine the current weather for Halifax using tools via ReAct and briefly "
        "explain which tools you used and why."
    ),
    "missing": (
        "The system has just {boot_phrase}. This is an automated test of missing API key behavior. "
        "Attempt a simple tool task and report a clear, human-readable error if your provider is "
        "not configured."
    ),
}


def classify(agent: Agent) -> str:
    provider = (agent.provider or "").lower()
    if provider in ("openai", "openrouter", "gemini", "anthropic"):
        if provider == "anthropic":
            return "missing"  # intentional missing key path in tests
        return "function_calling"
    # Default to ReAct for HF/Ollama/others
    return "react"


def run_test_for_agent(db, agent: Agent, restart: bool) -> None:
    print(f"\n=== Running test for agent: {agent.name} ({agent.provider}/{agent.model}) ===")
    mode = classify(agent)
    boot_phrase = "come back online" if restart else "come online"
    message_template = TEST_MESSAGES.get(mode, TEST_MESSAGES["react"])
    message = message_template.format(boot_phrase=boot_phrase)

    agent_config = {
        "agent_id": agent.id,
        "name": agent.name,
        "instructions": agent.instructions,
        "tools": agent.tools,
        "model": agent.model,
        "provider": agent.provider,
        "ecosystem_id": 1,
        "is_platform_agent": True,
    }

    try:
        agent_instance = LangGraphAgentFactory.create_agent(agent_config, db_session=db)
        print("✅ Agent instance created")

        content_chars = 0
        tool_usage_count = 0
        errors = []

        print("🔄 Streaming test message...")
        for chunk in agent_instance.stream(message):
            ctype = chunk.get("type")
            if ctype == "content" and chunk.get("content"):
                sys.stdout.write(chunk["content"])  # raw stream to stdout
                content_chars += len(chunk["content"])
            elif ctype in ("tool_usage", "tool_usage_details", "tool_call"):
                tool_usage_count += 1
                print(f"\n🔧 Tool event: {chunk}")
            elif ctype == "error":
                errors.append(chunk.get("error", "unknown error"))
        print("\n--- END OF STREAM ---\n")

        print(f"📊 Summary for {agent.slug}:")
        print(f"  Provider/Model: {agent.provider}/{agent.model}")
        print(f"  Mode: {mode}")
        print(f"  Content chars: {content_chars}")
        print(f"  Tool events: {tool_usage_count}")
        if errors:
            print(f"  Errors: {errors}")
        else:
            print("  Errors: None")

    except Exception as e:
        print(f"❌ Test error for agent {agent.slug}: {e}")
        import traceback
        traceback.print_exc()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--restart", action="store_true", help="Use 'come back online' phrasing")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        agents = (
            db.query(Agent)
            .filter(Agent.slug.in_(ADMIN_TEST_AGENT_SLUGS))
            .order_by(Agent.slug.asc())
            .all()
        )
        if not agents:
            print("⚠️ No admin test agents found. Ensure CSV seeding has run.")
            return 1

        for agent in agents:
            run_test_for_agent(db, agent, args.restart)
            # polite pause between tests
            time.sleep(0.5)

        print("\n✅ Admin provider-matrix post-boot tests complete")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main()) 