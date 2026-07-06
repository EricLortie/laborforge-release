"""
Memory Hygiene Trigger Service

Centralized service for triggering memory hygiene audits.
Delegates to the Auditor agent (like SummaryTriggerService delegates to Summarizer).

Usage:
    # Trigger audit for specific agent's memories
    service = MemoryHygieneTriggerService(db)
    service.trigger_memory_audit(
        ecosystem_id=1,
        target_agent_id=123,  # Optional: audit specific agent
    )

    # Async fire-and-forget
    MemoryHygieneTriggerService.trigger_async(ecosystem_id=1)
"""

import logging
from datetime import datetime, timezone
from typing import Optional
import uuid

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class MemoryHygieneTriggerService:
    """
    Centralized service for triggering memory hygiene via the Auditor agent.

    Follows the same pattern as SummaryTriggerService - creates tasks
    for a platform agent to handle.
    """

    def __init__(self, db: Session):
        self.db = db

    def trigger_memory_audit(
        self,
        ecosystem_id: int,
        target_agent_id: Optional[int] = None,
        audit_type: str = "verification",
        user_id: Optional[int] = None,
    ) -> dict:
        """
        Trigger a memory hygiene audit via the Auditor agent.

        Args:
            ecosystem_id: Ecosystem context
            target_agent_id: Optional specific agent to audit (None = ecosystem-wide)
            audit_type: Type of audit - "verification", "cleanup", "full"
            user_id: Optional user who triggered the audit

        Returns:
            dict with status: "queued", "error" and optional task_id/message
        """
        from modules.models import Agent, Task
        from modules.tasks.scheduled_tasks import execute_scheduled_task

        try:
            # Resolve Auditor (admin system agent), falling back to the admin
            # ecosystem's primary agent on solo installs.
            from modules.constants import ADMIN_ECOSYSTEM_ID
            from modules.services.entity_management.agent_service import AgentService

            auditor = AgentService(self.db, ecosystem_id=ADMIN_ECOSYSTEM_ID).resolve_role_agent(
                "auditor", require_enabled=True
            )

            if not auditor:
                return {
                    "status": "error",
                    "message": "Auditor agent not available"
                }

            # Build audit prompt based on type
            if audit_type == "verification":
                task_message = self._build_verification_prompt(target_agent_id)
            elif audit_type == "cleanup":
                task_message = self._build_cleanup_prompt(target_agent_id)
            else:
                task_message = self._build_full_audit_prompt(target_agent_id)

            # Create task
            task_id = f"memory_audit_{audit_type}_{uuid.uuid4().hex[:8]}"

            task = Task(
                task_id=task_id,
                description=f"Memory hygiene audit ({audit_type})" + (
                    f" for agent #{target_agent_id}" if target_agent_id else " ecosystem-wide"
                ),
                ecosystem_id=ecosystem_id,
                created_by=f"user:{user_id}" if user_id else "system:memory_hygiene",
                created_by_user_id=user_id,
                provider="internal",
                action_type="memory_audit",
                task_type="memory_hygiene",
                task_category="audit",
                function_name="memory_verification",
                target_agent_id=auditor.id,
                status="pending",
                scheduled_for=datetime.now(timezone.utc),
                next_run=datetime.now(timezone.utc),
                input_data={
                    "agent_id": auditor.id,
                    "message": task_message,
                    "audit_type": audit_type,
                    "target_agent_id": target_agent_id,
                    "auto_triggered": user_id is None,
                },
            )
            self.db.add(task)
            self.db.commit()

            # Queue the task
            execute_scheduled_task.apply_async(
                args=[task_id, ecosystem_id],
                queue='default'
            )

            logger.info(
                f"Triggered memory hygiene audit {task_id} "
                f"(type={audit_type}, target_agent={target_agent_id})"
            )

            return {
                "status": "queued",
                "task_id": task_id,
                "message": f"Memory audit queued for Auditor"
            }

        except Exception as e:
            logger.error(f"Failed to trigger memory audit: {e}", exc_info=True)
            return {
                "status": "error",
                "message": str(e)
            }

    def _build_verification_prompt(self, target_agent_id: Optional[int]) -> str:
        """Build prompt for memory verification audit."""
        scope = f"agent #{target_agent_id}" if target_agent_id else "all agents in ecosystem"
        return f"""## Memory Verification Audit

Audit memories that require verification for {scope}.

**Step 1: Find memories needing verification**
Query for memories with requires_verification=true or in error/operational categories
that haven't been verified recently.

**Step 2: Verify each memory**
For each stale error/operational memory:
- If it mentions a tool: test if the tool works
- If it mentions a blocker: check if blocker is resolved
- If it mentions an error: verify error still occurs

**Step 3: Take action**
- Resolved issues: delete_agent_memory(memory_id=...)
- Still active: update_agent_memory to refresh timestamp
- Recurring (3+ occurrences): note for escalation

**Step 4: Report findings**
Save a brief summary of what you found and cleaned up.
"""

    def _build_cleanup_prompt(self, target_agent_id: Optional[int]) -> str:
        """Build prompt for memory cleanup audit."""
        scope = f"agent #{target_agent_id}" if target_agent_id else "all agents in ecosystem"
        return f"""## Memory Cleanup Audit

Clean up stale and expired memories for {scope}.

**Step 1: List error/operational memories**
```
list_agent_memories(category="error", limit=50)
list_agent_memories(category="operational", limit=50)
```

**Step 2: Review and clean**
For each memory older than 24 hours:
- Check if the issue is still relevant
- Delete resolved/outdated memories
- Consolidate duplicates

**Step 3: Report**
Save summary of memories cleaned.
"""

    def _build_full_audit_prompt(self, target_agent_id: Optional[int]) -> str:
        """Build prompt for full memory audit."""
        scope = f"agent #{target_agent_id}" if target_agent_id else "all agents in ecosystem"
        return f"""## Full Memory Hygiene Audit

Comprehensive memory audit for {scope}.

**Step 1: Inventory**
List all memories across categories:
- error, operational, blocker categories (verify and clean)
- learning, preferences, facts (check for accuracy)
- research_projects (review status)

**Step 2: Verify error memories**
Test each error/blocker claim. Delete if resolved.

**Step 3: Consolidate duplicates**
Find similar memories and merge/deduplicate.

**Step 4: Quality check**
Review importance scores, flag low-value clutter.

**Step 5: Formal report**
Produce audit report with:
- Memories reviewed
- Issues found and resolved
- Patterns observed
- Recommendations
"""

    @staticmethod
    def trigger_async(
        ecosystem_id: int,
        target_agent_id: Optional[int] = None,
        audit_type: str = "verification",
        user_id: Optional[int] = None,
    ):
        """
        Trigger memory audit asynchronously via Celery.

        Use this for fire-and-forget behavior.
        """
        from modules.tasks.memory_tasks import trigger_memory_hygiene_audit

        trigger_memory_hygiene_audit.apply_async(
            kwargs={
                "ecosystem_id": ecosystem_id,
                "target_agent_id": target_agent_id,
                "audit_type": audit_type,
                "user_id": user_id,
            },
            queue='default'
        )

        logger.info(f"Async memory audit trigger queued for ecosystem {ecosystem_id}")


def get_memory_hygiene_service(db: Session) -> MemoryHygieneTriggerService:
    """Factory function to get a memory hygiene trigger service instance."""
    return MemoryHygieneTriggerService(db)
