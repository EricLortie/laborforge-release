"""
Ontology Initialization Task Seeder

Creates a post-reset task for The Ontologist to bootstrap the knowledge graph
with foundational platform entities.

Unlike the verification task (which checks the ontology is operational),
this task actually populates the knowledge graph with initial entities
representing the platform's core structure: ecosystems, agents, and key concepts.

Created: 2026-01-20
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional, List, Dict, Any

from sqlalchemy.orm import Session

from modules.models import Agent, Task, Ecosystem
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.services.task_service import TaskService, DedupeStrategy

logger = logging.getLogger(__name__)


def seed_ontology_initialization_task(db: Session) -> Optional[Task]:
    """
    Seed a post-reset ontology initialization task for The Ontologist.

    This task runs after system startup/reset to:
    1. Create foundational entities for all system ecosystems
    2. Create entities for system agents
    3. Map relationships between agents and ecosystems
    4. Create core concept entities for the platform

    Args:
        db: Database session

    Returns:
        Task instance or None if Ontologist agent not found
    """
    logger.info("Seeding ontology initialization task...")

    # Get The Ontologist agent
    ontologist = db.query(Agent).filter(
        Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
        Agent.slug == "ontologist"
    ).first()

    if not ontologist:
        logger.warning("Ontologist agent not found - skipping ontology initialization task")
        return None

    # Gather context about what needs to be seeded
    initialization_context = _gather_initialization_context(db)

    task_description = f"""
Post-Reset Ontology Initialization - High Priority

CONTEXT:
The LaborForge system has completed a reset/seed operation. The ontology schema
is seeded with entity types and relationship types, but the knowledge graph
itself is empty. Your job is to bootstrap it with foundational platform entities.

PLATFORM STATE:
{initialization_context}

YOUR MISSION:
Bootstrap a minimal, high-quality knowledge graph with ONLY the structural entities
that define the platform. This is not a data dump—it's the skeleton that future
extractions will hang on. Less is more. Every entity must earn its place.

EXTRACTION PHILOSOPHY (apply even during bootstrap):
- Only entities that will definitely be referenced again
- Only relationships that add queryable structure
- Confidence 1.0 for everything (these are definitional facts)
- If uncertain whether something belongs, leave it out

== PHASE 1: VERIFY SCHEMA ==
1. Use `get_ontology_schema` to confirm the schema is ready
2. If not ready, save a memory and exit—do not proceed without schema

== PHASE 2: CREATE ECOSYSTEM ENTITIES (exactly 3) ==
Create Organization entities for the three system ecosystems only:

```
add_entity(
    entity_type="Organization",
    name="[Ecosystem Name]",  # e.g., "Admin", "LaborForge", "The Lofts"
    properties={{
        "type": "ecosystem",
        "slug": "[slug]",
        "is_system": true
    }},
    description="[One sentence: what this ecosystem does]",
    source_context="Platform bootstrap"
)
```

== PHASE 3: CREATE PRIMARY AGENT ENTITIES (exactly 3-5) ==
Create Person entities ONLY for primary agents who own their ecosystem:

- Admin (admin ecosystem)
- The Manager (laborforge ecosystem)
- The Host (the-lofts ecosystem)

Optionally include yourself (The Ontologist) and Summarizer as key system agents.

```
add_entity(
    entity_type="Person",
    name="[Agent Name]",
    properties={{
        "role": "[their primary role]",
        "is_agent": true,
        "agent_slug": "[slug]"
    }},
    description="[One sentence: what they do]",
    source_context="Platform bootstrap"
)
```

== PHASE 4: MAP RELATIONSHIPS ==
Create structural relationships (works_for, manages):

```
add_relationship(
    source_entity_id=[agent_id],
    target_entity_id=[ecosystem_id],
    relationship_type="works_for",
    properties={{"role": "primary_agent"}},
    confidence=1.0
)
```

Skip `collaborates_with`—that's too vague for bootstrap. Let it emerge organically.

== PHASE 5: SKIP CONCEPTS ==
Do NOT create abstract concept entities ("Employee-as-a-Service", "Knowledge Graph", etc.).
These are generic terms that don't add queryable structure. The graph is about
concrete entities and their relationships, not definitions.

== PHASE 6: VERIFY AND REPORT ==
1. Use `verify_entity` on each created entity (confidence=1.0, verified=true)
2. Use `get_ontology_stats` to confirm counts
3. Use `save_agent_memory` to record:
   - Category: "ontology_initialization"
   - Content: "Bootstrap complete: X ecosystems, Y agents, Z relationships"
   - Note any issues encountered

SUCCESS CRITERIA:
- Exactly 3 ecosystem entities
- 3-5 agent entities (no more)
- 3-5 works_for relationships
- 0 concept entities
- Total: 6-13 entities maximum

If you created more than 13 entities, you extracted too much. Review and archive excess.

Time Limit: 5 minutes. This is a focused task, not exhaustive mapping.
    """

    # Create initialization task using TaskService
    task_id = "ontology_initialization_ontologist"
    service = TaskService(db)
    result = service.create_task(
        task_id=task_id,
        task_type="ontology_initialization",
        dedupe_strategy=DedupeStrategy.TASK_ID,
        ecosystem_id=ADMIN_ECOSYSTEM_ID,
        created_by="system",
        created_by_agent_id=ontologist.id,
        provider="system",
        action_type="initialization",
        description=f"Post-Reset Ontology Initialization\n\n{task_description}",
        task_category="system",
        target_agent_id=ontologist.id,
        priority="high",
        status="scheduled",
        # Run 5 minutes after seeding (after verification task)
        scheduled_for=datetime.now(timezone.utc) + timedelta(minutes=5),
        function_name="execute_agent_task",
        function_params={
            "target_agent_id": ontologist.id,
            "target_agent_name": ontologist.name,
            "task_type": "ontology_initialization"
        },
        input_data={
            "agent_id": ontologist.id,
            "initialization_type": "platform_bootstrap",
            "auto_generated": True,
            "triggered_by": "post_reset_seed",
            "seeded_at": datetime.now(timezone.utc).isoformat(),
            "mcp_server": "ontology",
            "expected_entity_count": "6-13",  # Strict: 3 ecosystems + 3-5 agents + relationships
        },
        max_retries=2,
        retry_delay=120,
        execution_timeout=300,  # 5 minutes - focused task
    )

    if result.skipped:
        logger.info(
            "[SEED_ONTOLOGY_INIT] Ontology initialization task already exists: task_id=%s",
            result.task.task_id if result.task else task_id
        )
        return result.task

    if not result.created or not result.task:
        raise ValueError(f"Failed to create ontology initialization task: {result.skip_reason}")

    init_task = result.task
    logger.info(f"Ontology initialization task created: {init_task.task_id}")
    logger.info("The Ontologist will bootstrap knowledge graph 5 minutes after seeding")

    return init_task


def _gather_initialization_context(db: Session) -> str:
    """
    Gather information about what needs to be seeded into the knowledge graph.
    """
    lines = []

    try:
        # Count ecosystems
        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()
        platform_ecosystems = [e for e in ecosystems if e.is_platform]
        lines.append(f"Total Ecosystems: {len(ecosystems)} ({len(platform_ecosystems)} platform ecosystems)")

        for eco in platform_ecosystems:
            primary = db.query(Agent).filter(
                Agent.ecosystem_id == eco.id,
                Agent.is_platform_agent == True
            ).first()
            primary_name = primary.name if primary else "none"
            lines.append(f"  - {eco.name} (slug: {eco.slug}) - primary: {primary_name}")

        # Count system agents
        system_agents = db.query(Agent).filter(
            Agent.is_platform_agent == True,
            Agent.enabled == True
        ).all()
        lines.append(f"\nSystem Agents: {len(system_agents)}")
        for agent in system_agents[:10]:  # Show first 10
            eco = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()
            eco_name = eco.slug if eco else "unknown"
            lines.append(f"  - {agent.name} ({eco_name}/{agent.slug})")

    except Exception as e:
        lines.append(f"Could not gather context: {e}")

    return "\n".join(lines) if lines else "No context available"
