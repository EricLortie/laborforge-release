"""
Ontology Verification Task Seeder

Creates a post-reset verification task that has an agent use ontology MCP tools
to verify the ontology system is operational.

This follows the established paradigm from seed_system_bootstrap_task.py where
critical subsystems are verified by agents shortly after reset.

The Admin agent will:
1. Query the ontology schema using MCP tools
2. Verify entity types and relationship types are seeded
3. Check ontology statistics
4. Create a verification report

Created: 2026-01-19
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from modules.models import Agent, Task, Ecosystem, OntologyVersion
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.services.task_service import TaskService, DedupeStrategy

logger = logging.getLogger(__name__)


def seed_ontology_verification_task(db: Session) -> Optional[Task]:
    """
    Seed a post-reset ontology verification task for the Admin agent.

    This task runs shortly after system startup/reset to:
    1. Verify ontology MCP server is responding
    2. Check ontology schema is properly seeded
    3. Verify entity types and relationship types exist
    4. Generate an ontology health report

    Args:
        db: Database session

    Returns:
        Task instance or None if Admin agent not found

    Raises:
        ValueError: If task creation fails unexpectedly
    """
    logger.info("Seeding ontology verification task...")

    # Get Admin agent
    admin_agent = db.query(Agent).filter(
        Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
        Agent.slug == "admin"
    ).first()

    if not admin_agent:
        logger.warning("Admin agent not found - skipping ontology verification task")
        return None

    # Get current ontology stats for context
    ontology_context = _gather_ontology_context(db)

    task_description = f"""
Post-Reset Ontology System Verification - High Priority

CONTEXT:
The LaborForge system has completed a reset/seed operation.
This task verifies the Ontology subsystem is operational and properly configured.

CURRENT ONTOLOGY STATE (from seeding):
{ontology_context}

YOUR RESPONSIBILITIES:

== PHASE 1: MCP SERVER CONNECTIVITY ==
1. Use `get_ontology_schema` to verify the ontology MCP server responds
2. Confirm the schema contains expected structure (entity_types, relationship_types, terminology)
3. Note any connection errors or timeouts

== PHASE 2: SCHEMA VALIDATION ==
1. Use `list_entity_types` to enumerate available entity types
2. Verify core types exist: Person, Organization, Concept, Event, Location, Document, Topic
3. Use `list_relationship_types` to check relationship definitions
4. Verify relationships like: works_for, related_to, part_of, created_by exist

== PHASE 3: STATISTICS CHECK ==
1. Use `get_ontology_stats` to gather metrics
2. Record:
   - Total entity types defined
   - Total relationship types defined
   - Total entities (may be 0 after fresh reset)
   - Terminology entries count

== PHASE 4: BASIC FUNCTIONALITY TEST ==
1. Use `get_terminology` to verify terminology resolution works
2. Use `search_entities` with empty query to test search functionality
3. Note any errors or unexpected behavior

== PHASE 5: VERIFICATION REPORT ==
After completing checks, use `save_agent_memory` to record findings:
- Category: "system_verification"
- Content should include:
  - Ontology MCP Server Status: operational/degraded/failed
  - Schema Validation: passed/failed (with details)
  - Entity Types Count: X types defined
  - Relationship Types Count: X types defined
  - Terminology Entries: X entries
  - Search Functionality: working/not working
  - Overall Status: VERIFIED / NEEDS_ATTENTION / FAILED
  - Any Issues: list specific problems found
  - Timestamp of verification

GUIDELINES:
- If MCP server is unreachable, try once more after 30 seconds
- Record all findings even if some checks fail
- This verification provides baseline for ontology health monitoring
- Flag critical issues that would prevent knowledge graph operations

Time Limit: Complete within 5 minutes of task execution.

Expected Outcome: Ontology system verified operational, verification memory saved.
    """

    # Create verification task using TaskService with deterministic ID
    task_id = "ontology_verification_admin"
    service = TaskService(db)
    result = service.create_task(
        task_id=task_id,
        task_type="ontology_verification",
        dedupe_strategy=DedupeStrategy.TASK_ID,
        ecosystem_id=ADMIN_ECOSYSTEM_ID,
        created_by="system",
        created_by_agent_id=admin_agent.id,
        provider="system",
        action_type="verification",
        description=f"Post-Reset Ontology System Verification\n\n{task_description}",
        task_category="system",
        target_agent_id=admin_agent.id,
        priority="high",
        status="scheduled",
        # Run 3 minutes after seeding (after bootstrap and health check)
        scheduled_for=datetime.now(timezone.utc) + timedelta(minutes=3),
        function_name="execute_agent_task",
        function_params={
            "target_agent_id": admin_agent.id,
            "target_agent_name": admin_agent.name,
            "task_type": "ontology_verification"
        },
        input_data={
            "agent_id": admin_agent.id,
            "verification_type": "ontology",
            "auto_generated": True,
            "triggered_by": "post_reset_seed",
            "seeded_at": datetime.now(timezone.utc).isoformat(),
            "mcp_server": "ontology",
            "expected_tools": [
                "get_ontology_schema",
                "list_entity_types",
                "list_relationship_types",
                "get_terminology",
                "search_entities",
                "get_ontology_stats"
            ]
        },
        max_retries=2,
        retry_delay=60,
        execution_timeout=300,
    )

    if result.skipped:
        logger.info(
            "[SEED_ONTOLOGY_VERIFY] Ontology verification task already exists: task_id=%s",
            result.task.task_id if result.task else task_id
        )
        return result.task

    if not result.created or not result.task:
        raise ValueError(f"Failed to create ontology verification task: {result.skip_reason}")

    verification_task = result.task
    logger.info(f"Ontology verification task created: {verification_task.task_id}")
    logger.info("Admin will execute ontology verification 3 minutes after seeding")

    return verification_task


def _gather_ontology_context(db: Session) -> str:
    """
    Gather current ontology state from database for task context.

    This provides the agent with baseline information about what was seeded.
    """
    lines = []

    try:
        # Get ontology versions per ecosystem
        versions = db.query(OntologyVersion).filter(
            OntologyVersion.is_active == True
        ).all()

        if versions:
            lines.append(f"Active Ontology Versions: {len(versions)}")
            for v in versions[:5]:  # Show first 5
                eco = db.query(Ecosystem).filter(Ecosystem.id == v.ecosystem_id).first()
                eco_name = eco.name if eco else f"Ecosystem {v.ecosystem_id}"

                # Count types from schema
                schema = v.schema_json or {}
                entity_count = len(schema.get("entity_types", []))
                rel_count = len(schema.get("relationship_types", []))
                term_count = len(schema.get("terminology", {}).get("mappings", []))

                lines.append(f"  - {eco_name}: {entity_count} entity types, {rel_count} relationship types, {term_count} terms")
        else:
            lines.append("No active ontology versions found (may need seeding)")

    except Exception as e:
        lines.append(f"Could not query ontology state: {e}")

    return "\n".join(lines) if lines else "No ontology context available"
