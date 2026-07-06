"""
System Readiness Check Task Seeder

Creates a comprehensive system readiness check where Admin agent converses with
Bot agent to test various platform capabilities after a reset/seed operation.

This test covers:
- MCP tool execution across multiple servers
- Memory storage and retrieval
- Agent-to-agent conversation
- Workflow execution
- Search and content operations
- Error handling and recovery

Also provides on-demand functional testing through the integrity API.

Created: 2025-02-03
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

from sqlalchemy.orm import Session

from modules.models import Agent, Task
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.services.task_service import TaskService, DedupeStrategy

logger = logging.getLogger(__name__)


@dataclass
class FunctionalTestResult:
    """Result of triggering a functional test."""
    success: bool
    task_id: Optional[str] = None
    task: Optional[Task] = None
    error: Optional[str] = None
    already_running: bool = False
    existing_task_id: Optional[str] = None


def seed_system_readiness_check_task(db: Session) -> Optional[Task]:
    """
    Seed a system readiness check task where Admin converses with Bot
    to thoroughly test platform capabilities.

    The Admin agent will:
    1. Start a conversation with Bot
    2. Guide Bot through a series of capability tests
    3. Verify each subsystem is functioning
    4. Generate a comprehensive readiness report

    Args:
        db: Database session

    Returns:
        Task instance or None if Admin/Bot not found
    """
    logger.info("[READINESS] Starting system readiness check task seeding...")

    # Get Admin agent
    admin_agent = db.query(Agent).filter(
        Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
        Agent.slug == "admin"
    ).first()

    if not admin_agent:
        logger.warning("[READINESS] Admin agent not found - skipping readiness check")
        return None

    # Get Bot agent
    bot_agent = db.query(Agent).filter(
        Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
        Agent.slug == "bot"
    ).first()

    if not bot_agent:
        logger.warning("[READINESS] Bot agent not found - skipping readiness check")
        return None

    logger.info(f"[READINESS] Admin: {admin_agent.name} (ID: {admin_agent.id})")
    logger.info(f"[READINESS] Bot: {bot_agent.name} (ID: {bot_agent.id})")

    task_description = f"""
System Readiness Check - Comprehensive Capability Verification
================================================================

CONTEXT:
The LaborForge platform has just completed a reset/seed operation.
This task conducts a comprehensive end-to-end test of platform capabilities
by having you (Admin) converse with Bot to verify all subsystems are operational.

TARGET AGENT: {bot_agent.name} (ID: {bot_agent.id}, Slug: bot)

OBJECTIVE:
Start a conversation with Bot and guide them through a series of tests.
Each test verifies a different platform capability. Document all results.

================================================================================
TEST SEQUENCE
================================================================================

== TEST 1: CONVERSATION & BASIC RESPONSE ==
Purpose: Verify agent-to-agent conversation works

Instructions:
1. Use `start_agent_conversation` to create a conversation with Bot (agent_id={bot_agent.id})
2. Send a greeting and ask Bot to confirm they can receive messages
3. Verify Bot responds coherently

Success Criteria: Bot responds with acknowledgment

--------------------------------------------------------------------------------

== TEST 2: MEMORY OPERATIONS ==
Purpose: Verify the Memory MCP server is operational

Instructions:
Ask Bot to perform these memory operations:
1. Save a test memory: "System readiness check started at [timestamp]"
   - Tool: `save_agent_memory` with category="system_test"
2. Recall the memory just saved
   - Tool: `recall_agent_memory` with query about the readiness check
3. Report whether save and recall succeeded

Success Criteria: Bot can save and retrieve memories

--------------------------------------------------------------------------------

== TEST 3: SEARCH CAPABILITIES ==
Purpose: Verify the Search MCP server is operational

Instructions:
Ask Bot to:
1. Perform a web search for "LaborForge AI platform" (or similar test query)
   - Tool: `web_search` or `tavily_search`
2. Report the search results (at least that results were returned)

Success Criteria: Search returns results without errors

--------------------------------------------------------------------------------

== TEST 4: CONTENT OPERATIONS ==
Purpose: Verify the Content MCP server is operational

Instructions:
Ask Bot to:
1. List available content in the admin ecosystem
   - Tool: `list_content` or `search_content`
2. Report the count of content items found

Success Criteria: Content query executes successfully

--------------------------------------------------------------------------------

== TEST 5: ANALYTICS ACCESS ==
Purpose: Verify the Analytics MCP server is operational

Instructions:
Ask Bot to:
1. Get current platform metrics
   - Tool: `get_platform_metrics` or similar
2. Report key metrics (agent count, conversation count, etc.)

Success Criteria: Analytics data is accessible

--------------------------------------------------------------------------------

== TEST 6: MULTI-TURN REASONING ==
Purpose: Verify the agent can handle complex multi-step tasks

Instructions:
Give Bot a multi-step task:
"Please do the following in sequence:
 1. Save a memory noting what tests we've completed so far
 2. Recall any memories about this readiness check
 3. Summarize what you remember about our conversation"

Success Criteria: Bot completes all steps in correct order

--------------------------------------------------------------------------------

== TEST 7: ERROR HANDLING ==
Purpose: Verify graceful error handling

Instructions:
Ask Bot to:
1. Try to recall a memory that doesn't exist (e.g., query for "xyzzy_nonexistent_12345")
2. Report how the system handled the empty result

Success Criteria: Bot handles "no results" gracefully without crashing

--------------------------------------------------------------------------------

== FINAL REPORT ==

After completing all tests, use `save_report` to create a readiness report:
- Title: "System Readiness Check Report"
- Report type: "system_readiness"
- Include:
  - Test results summary (pass/fail for each test)
  - Any issues encountered
  - Overall system status (READY / DEGRADED / CRITICAL)
  - Recommendations if any tests failed

Also save a memory summarizing the readiness check results for future reference.

================================================================================
EXECUTION GUIDELINES
================================================================================

1. CONVERSATION FLOW:
   - Start the conversation with Bot
   - Clearly explain each test before asking Bot to perform it
   - Wait for Bot's response before moving to the next test
   - If a test fails, note the failure and continue with remaining tests

2. DOCUMENTATION:
   - Keep track of which tests passed/failed
   - Note any error messages or unexpected behavior
   - The final report should be comprehensive

3. ERROR HANDLING:
   - If Bot is unresponsive, try sending the message again
   - If a tool fails, note the error and try an alternative approach
   - Don't let one failure stop the entire test sequence

4. TIME MANAGEMENT:
   - Complete within 15 minutes
   - If running low on time, prioritize completing the final report

================================================================================
EXPECTED OUTCOME
================================================================================

A conversation with Bot testing all major platform capabilities, resulting in:
1. Documented test results for each capability
2. A comprehensive readiness report saved to the system
3. A memory record of the readiness check
4. Clear indication of overall system readiness status
"""

    # Create the readiness check task
    task_id = "system_readiness_check_admin_bot"
    service = TaskService(db)

    result = service.create_task(
        task_id=task_id,
        task_type="system_readiness_check",
        dedupe_strategy=DedupeStrategy.TASK_ID,
        ecosystem_id=ADMIN_ECOSYSTEM_ID,
        created_by="system",
        created_by_agent_id=admin_agent.id,
        provider="system",
        action_type="readiness_check",
        description=f"System Readiness Check: Admin + Bot\n\n{task_description}",
        task_category="system",
        target_agent_id=admin_agent.id,
        priority="high",
        status="scheduled",
        # Schedule 5 minutes after seed to allow other startup tasks to complete first
        scheduled_for=datetime.now(timezone.utc) + timedelta(minutes=5),
        function_name="execute_agent_task",
        function_params={
            "target_agent_id": admin_agent.id,
            "target_agent_name": admin_agent.name,
            "task_type": "system_readiness_check"
        },
        input_data={
            "agent_id": admin_agent.id,
            "conversation_partner_id": bot_agent.id,
            "conversation_partner_name": bot_agent.name,
            "conversation_partner_slug": "bot",
            "readiness_check": True,
            "auto_generated": True,
            "triggered_by": "post_reset_seed",
            "seeded_at": datetime.now(timezone.utc).isoformat(),
            "test_sequence": [
                "conversation_basic",
                "memory_operations",
                "search_capabilities",
                "content_operations",
                "analytics_access",
                "multi_turn_reasoning",
                "error_handling"
            ]
        },
        max_retries=1,
        retry_delay=300,
        execution_timeout=900,  # 15 minutes
    )

    if result.skipped:
        logger.info(
            "[READINESS] System readiness check task already exists: task_id=%s",
            result.task.task_id if result.task else task_id
        )
        return result.task

    if not result.created or not result.task:
        logger.error(f"[READINESS] Failed to create task: {result.skip_reason}")
        return None

    readiness_task = result.task
    logger.info(f"[READINESS] Task created: {readiness_task.task_id}")
    logger.info(f"[READINESS] Admin will converse with Bot in 5 minutes")

    return readiness_task


def _get_functional_test_description(admin_agent: Agent, bot_agent: Agent, triggered_by: str) -> str:
    """Generate the task description for a functional test."""
    return f"""
System Functional Test - On-Demand Capability Verification
============================================================

CONTEXT:
This is an on-demand functional test triggered via the integrity API.
You (Admin) will converse with Bot to verify all subsystems are operational.

Triggered by: {triggered_by}
Timestamp: {datetime.now(timezone.utc).isoformat()}

TARGET AGENT: {bot_agent.name} (ID: {bot_agent.id}, Slug: bot)

OBJECTIVE:
Start a conversation with Bot and guide them through a series of tests.
Each test verifies a different platform capability. Document all results.

================================================================================
TEST SEQUENCE (Abbreviated for on-demand testing)
================================================================================

== TEST 1: CONVERSATION & BASIC RESPONSE ==
Purpose: Verify agent-to-agent conversation works
- Use `start_agent_conversation` to create a conversation with Bot (agent_id={bot_agent.id})
- Send a greeting and confirm Bot can respond

== TEST 2: MEMORY OPERATIONS ==
Purpose: Verify the Memory MCP server is operational
- Ask Bot to save a test memory with category="functional_test"
- Ask Bot to recall that memory
- Report pass/fail

== TEST 3: MCP TOOL EXECUTION ==
Purpose: Verify MCP tools can be called
- Ask Bot to list their available tools
- Ask Bot to call a simple tool (e.g., get_platform_metrics)
- Report pass/fail

== TEST 4: CONTENT/RAG OPERATIONS ==
Purpose: Verify content operations work
- Ask Bot to search content or list available content
- Report pass/fail

== FINAL REPORT ==
After completing tests, use `save_report` to create a functional test report:
- Title: "Functional Test Report"
- Report type: "functional_test"
- Include pass/fail for each test
- Overall status: READY / DEGRADED / CRITICAL

================================================================================
EXECUTION GUIDELINES
================================================================================

1. Complete tests as quickly as possible (target: 5-10 minutes)
2. Document each test result clearly
3. If a test fails, note the failure and continue
4. The final report should include all test results
5. Save a memory summarizing the test for future reference
"""


def trigger_functional_test(
    db: Session,
    triggered_by: str = "integrity_api",
    user_id: Optional[int] = None,
) -> FunctionalTestResult:
    """
    Trigger an on-demand functional test where Admin converses with Bot.

    This creates an immediate task (not scheduled for later) that tests
    platform capabilities through actual agent interactions.

    Args:
        db: Database session
        triggered_by: Source that triggered this test (e.g., "integrity_api", "manual")
        user_id: Optional user ID who triggered the test

    Returns:
        FunctionalTestResult with task_id if successful
    """
    logger.info(f"[FUNCTIONAL_TEST] Triggering on-demand functional test (by: {triggered_by})")

    # Check for existing running functional test
    existing_task = db.query(Task).filter(
        Task.task_type == "functional_test",
        Task.status.in_(["scheduled", "queued", "running", "in_progress"]),
    ).first()

    if existing_task:
        logger.info(f"[FUNCTIONAL_TEST] Test already running: {existing_task.task_id}")
        return FunctionalTestResult(
            success=False,
            error="Functional test already running",
            already_running=True,
            existing_task_id=existing_task.task_id,
        )

    # Get Admin agent
    admin_agent = db.query(Agent).filter(
        Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
        Agent.slug == "admin"
    ).first()

    if not admin_agent:
        logger.error("[FUNCTIONAL_TEST] Admin agent not found")
        return FunctionalTestResult(
            success=False,
            error="Admin agent not found in admin ecosystem",
        )

    # Get Bot agent
    bot_agent = db.query(Agent).filter(
        Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
        Agent.slug == "bot"
    ).first()

    if not bot_agent:
        logger.error("[FUNCTIONAL_TEST] Bot agent not found")
        return FunctionalTestResult(
            success=False,
            error="Bot agent not found in admin ecosystem",
        )

    # Generate unique task ID
    unique_id = uuid.uuid4().hex[:8]
    task_id = f"functional_test_{unique_id}"

    task_description = _get_functional_test_description(admin_agent, bot_agent, triggered_by)

    service = TaskService(db)

    result = service.create_task(
        task_id=task_id,
        task_type="functional_test",
        dedupe_strategy=DedupeStrategy.NONE,  # Allow multiple runs
        ecosystem_id=ADMIN_ECOSYSTEM_ID,
        created_by="system",
        created_by_user_id=user_id,
        created_by_agent_id=admin_agent.id,
        provider="system",
        action_type="functional_test",
        description=f"Functional Test: Admin + Bot\n\n{task_description}",
        task_category="system",
        target_agent_id=admin_agent.id,
        priority="high",
        status="scheduled",
        # Schedule immediately
        scheduled_for=datetime.now(timezone.utc),
        function_name="execute_agent_task",
        function_params={
            "target_agent_id": admin_agent.id,
            "target_agent_name": admin_agent.name,
            "task_type": "functional_test"
        },
        input_data={
            "agent_id": admin_agent.id,
            "conversation_partner_id": bot_agent.id,
            "conversation_partner_name": bot_agent.name,
            "conversation_partner_slug": "bot",
            "functional_test": True,
            "triggered_by": triggered_by,
            "triggered_by_user_id": user_id,
            "triggered_at": datetime.now(timezone.utc).isoformat(),
            "test_sequence": [
                "conversation_basic",
                "memory_operations",
                "mcp_tool_execution",
                "content_operations"
            ]
        },
        max_retries=0,  # No retries for on-demand tests
        retry_delay=0,
        execution_timeout=600,  # 10 minutes
    )

    if not result.created or not result.task:
        logger.error(f"[FUNCTIONAL_TEST] Failed to create task: {result.skip_reason}")
        return FunctionalTestResult(
            success=False,
            error=f"Failed to create task: {result.skip_reason}",
        )

    logger.info(f"[FUNCTIONAL_TEST] Task created: {result.task.task_id}")
    return FunctionalTestResult(
        success=True,
        task_id=result.task.task_id,
        task=result.task,
    )


def get_functional_test_status(db: Session, task_id: str) -> Optional[dict]:
    """
    Get the status of a functional test task.

    Args:
        db: Database session
        task_id: The task ID to check

    Returns:
        Dict with task status and results, or None if not found
    """
    task = db.query(Task).filter(Task.task_id == task_id).first()
    if not task:
        return None

    return {
        "task_id": task.task_id,
        "status": task.status,
        "task_type": task.task_type,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "updated_at": task.updated_at.isoformat() if task.updated_at else None,
        "scheduled_for": task.scheduled_for.isoformat() if task.scheduled_for else None,
        "last_run": task.last_run.isoformat() if task.last_run else None,
        "error": task.error,
        "last_error": task.last_error,
        "result": task.result,
        "tool_results": task.tool_results,
        "input_data": task.input_data,
    }


def get_recent_functional_tests(
    db: Session,
    limit: int = 10,
) -> list:
    """
    Get recent functional test tasks.

    Args:
        db: Database session
        limit: Maximum number of results

    Returns:
        List of task status dicts
    """
    tasks = (
        db.query(Task)
        .filter(Task.task_type == "functional_test")
        .order_by(Task.created_at.desc())
        .limit(limit)
        .all()
    )

    return [
        {
            "task_id": task.task_id,
            "status": task.status,
            "created_at": task.created_at.isoformat() if task.created_at else None,
            "last_run": task.last_run.isoformat() if task.last_run else None,
            "error": task.error,
            "triggered_by": (task.input_data or {}).get("triggered_by"),
        }
        for task in tasks
    ]
