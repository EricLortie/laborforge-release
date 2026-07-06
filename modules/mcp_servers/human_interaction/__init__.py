"""
Human Interaction MCP Server

Agent-to-human workflow tools including user discovery, contact, and escalation.
Enables human-in-the-loop workflows, approval requests, and proactive agent
communication with users.
"""

from modules.mcp_servers.human_interaction.server import HumanInteractionServer

__all__ = ["HumanInteractionServer"]
