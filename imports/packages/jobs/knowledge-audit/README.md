# Knowledge Audit

Periodic review of ecosystem knowledge, instance awareness, and platform memories
for accuracy, currency, and consistency.

## Category

operations

## Purpose

Ensures agents have accurate foundational knowledge about the platform state:

- **Instance Awareness**: Verifies agents know which instance they're on (dev/staging/prod)
- **Platform State**: Checks that status information (alpha, budget, capabilities) is current
- **Ecosystem Knowledge**: Reviews ecosystem_knowledge memories for consistency
- **Cross-Reference**: Validates memories against actual platform configuration

## Scheduled Tasks

- **Weekly Knowledge Audit** (Mondays 8 AM): Full review of all knowledge areas
- **Instance Awareness Check** (Daily 6 AM): Quick verification of instance identity

## Required MCP Servers

memory, content, admin

## Tools

- list_agent_memories
- recall_agent_memory
- save_agent_memory
- search_agent_memories
- rag_search_content
- get_platform_stats

## Installation

This job is installed in: admin

## Assignment

Assigned to: Auditor (admin ecosystem)

## Version

1.0.0

---

*Package generated for LaborForge platform.*
