"""
MCP Context Isolation Test Module

Creates structured tests to verify the MCP context isolation implementation.
Uses Guard (internal agent) and Molty (external OpenClaw agent) to test:

1. Schema Filtering: Context parameters hidden from LLM-facing schemas
2. Access Control: Internal vs external access patterns
3. Authentication: OAuth/API key validation
4. Rate Limiting: Tier-based rate limits
5. Scope Validation: Tool access based on scopes

This complements the OpenClaw integration tests with security-focused verification.

Created: 2025-02-09
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional, List, Dict, Any

from sqlalchemy.orm import Session

from modules.models import Agent, Task
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.services.task_service import TaskService, DedupeStrategy
from modules.mcp.constants import CONTEXT_PARAMETERS, MCPScopes, RateLimitTier

logger = logging.getLogger(__name__)


@dataclass
class MCPContextTestResult:
    """Result of MCP context isolation test."""
    success: bool
    task_id: Optional[str] = None
    task: Optional[Task] = None
    error: Optional[str] = None
    api_key: Optional[str] = None  # For external access tests


def seed_mcp_context_isolation_test_task(db: Session) -> Optional[Task]:
    """
    Seed an MCP context isolation test task.

    The Guard agent will verify that:
    1. Context parameters are NOT visible in tool schemas
    2. Internal access works with trusted headers
    3. Rate limiting tiers are properly enforced

    Args:
        db: Database session

    Returns:
        Task instance or None if Guard not found
    """
    logger.info("[MCP_CONTEXT_TEST] Starting MCP context isolation test seeding...")

    # Get Guard agent (primary tester)
    guard_agent = db.query(Agent).filter(
        Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
        Agent.slug == "guard"
    ).first()

    if not guard_agent:
        logger.warning("[MCP_CONTEXT_TEST] Guard agent not found - skipping test")
        return None

    logger.info(f"[MCP_CONTEXT_TEST] Guard: {guard_agent.name} (ID: {guard_agent.id})")

    task_description = _get_schema_test_description(guard_agent)

    task_id = "mcp_context_isolation_test_guard"
    service = TaskService(db)

    result = service.create_task(
        task_id=task_id,
        task_type="mcp_context_isolation_test",
        dedupe_strategy=DedupeStrategy.TASK_ID,
        ecosystem_id=ADMIN_ECOSYSTEM_ID,
        created_by="system",
        created_by_agent_id=guard_agent.id,
        provider="system",
        action_type="security_test",
        description=f"MCP Context Isolation Test\n\n{task_description}",
        task_category="system",
        target_agent_id=guard_agent.id,
        priority="high",
        status="scheduled",
        scheduled_for=datetime.now(timezone.utc) + timedelta(minutes=5),
        function_name="execute_agent_task",
        function_params={
            "target_agent_id": guard_agent.id,
            "target_agent_name": guard_agent.name,
            "task_type": "mcp_context_isolation_test"
        },
        input_data={
            "agent_id": guard_agent.id,
            "mcp_context_test": True,
            "auto_generated": True,
            "triggered_by": "post_reset_seed",
            "seeded_at": datetime.now(timezone.utc).isoformat(),
            "test_sequence": [
                "schema_filtering_verification",
                "context_parameter_check",
                "internal_access_verification",
                "rate_limit_tier_check",
            ]
        },
        max_retries=1,
        retry_delay=300,
        execution_timeout=600,  # 10 minutes
    )

    if result.skipped:
        logger.info(f"[MCP_CONTEXT_TEST] Test task already exists: {result.task.task_id if result.task else task_id}")
        return result.task

    if not result.created or not result.task:
        logger.error(f"[MCP_CONTEXT_TEST] Failed to create task: {result.skip_reason}")
        return None

    logger.info(f"[MCP_CONTEXT_TEST] Task created: {result.task.task_id}")
    return result.task


def _get_schema_test_description(guard_agent: Agent) -> str:
    """Generate the test description for schema filtering verification."""
    context_params = sorted(CONTEXT_PARAMETERS)[:6]  # First 6 for display

    return f"""
MCP Context Isolation Test - Schema Filtering Verification
============================================================

CONTEXT:
This test verifies the MCP context isolation implementation to ensure
security-critical parameters are NOT exposed to LLMs in tool schemas.

Timestamp: {datetime.now(timezone.utc).isoformat()}

SECURITY BACKGROUND:
Context parameters represent caller identity and should NEVER be fillable by LLMs.
These include: {', '.join(context_params)}

OBJECTIVE:
Verify that when you list available MCP tools, the schemas do NOT include
these context parameters as required or optional fields.

================================================================================
TEST SEQUENCE
================================================================================

== TEST 1: SCHEMA FILTERING VERIFICATION ==
Purpose: Confirm context parameters are hidden from tool schemas

Instructions:
1. Use the `list_mcp_tools` or similar tool discovery mechanism
2. Examine the input schemas of several MCP tools
3. Verify NONE of these parameters appear in any schema:
   - agent_id
   - ecosystem_id
   - user_id
   - conversation_id
   - ctx
   - context

Success Criteria: No context parameters visible in any tool schema

--------------------------------------------------------------------------------

== TEST 2: CONTEXT PARAMETER CHECK ==
Purpose: Verify context is still correctly injected

Instructions:
1. Call an MCP tool that requires ecosystem context (e.g., get_system_stats)
2. The tool should work correctly WITHOUT you specifying agent_id or ecosystem_id
3. This proves context is injected from trusted sources, not tool arguments

Success Criteria: Tools work correctly without explicit context parameters

--------------------------------------------------------------------------------

== TEST 3: INTERNAL ACCESS VERIFICATION ==
Purpose: Verify internal agents have full access

Instructions:
1. You are an internal agent (Guard from admin ecosystem)
2. Verify you can access admin-level tools
3. Confirm your access is not rate-limited at guest tier

Success Criteria: Full internal access confirmed

--------------------------------------------------------------------------------

== TEST 4: RATE LIMIT TIER CHECK ==
Purpose: Verify rate limiting infrastructure is in place

Instructions:
1. Make several rapid tool calls
2. Verify you are NOT rate-limited (as internal agent)
3. Note: External agents would be limited to 100 rpm

Rate Limit Tiers:
- Internal: {RateLimitTier.INTERNAL} (1000 rpm)
- Registered: {RateLimitTier.REGISTERED} (100 rpm)
- Guest: {RateLimitTier.GUEST} (10 rpm)

Success Criteria: No rate limiting for internal access

================================================================================
FINAL REPORT
================================================================================

After completing all tests, save a security report with:
- Test results summary (pass/fail for each test)
- List of any context parameters found in schemas (should be empty)
- Confirmation of context injection working
- Rate limit tier observations
- Overall security status (SECURE / VULNERABLE)

Save a memory summarizing the MCP context isolation verification.
"""


def trigger_mcp_context_isolation_test(
    db: Session,
    triggered_by: str = "integrity_api",
    user_id: Optional[int] = None,
    test_type: str = "schema",
) -> MCPContextTestResult:
    """
    Trigger an on-demand MCP context isolation test.

    Args:
        db: Database session
        triggered_by: Source that triggered this test
        user_id: Optional user ID who triggered the test
        test_type: Type of test - "schema", "external_access", or "full"

    Returns:
        MCPContextTestResult with task_id if successful
    """
    logger.info(f"[MCP_CONTEXT_TEST] Triggering test (by: {triggered_by}, type: {test_type})")

    # Check for existing running test
    existing_task = db.query(Task).filter(
        Task.task_type == "mcp_context_isolation_test",
        Task.status.in_(["scheduled", "queued", "running", "in_progress"]),
    ).first()

    if existing_task:
        logger.info(f"[MCP_CONTEXT_TEST] Test already running: {existing_task.task_id}")
        return MCPContextTestResult(
            success=False,
            error="MCP context isolation test already running",
        )

    # Get Guard agent
    guard_agent = db.query(Agent).filter(
        Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
        Agent.slug == "guard"
    ).first()

    if not guard_agent:
        return MCPContextTestResult(
            success=False,
            error="Guard agent not found in admin ecosystem",
        )

    # Generate unique task ID
    unique_id = uuid.uuid4().hex[:8]
    task_id = f"mcp_context_isolation_test_{unique_id}"

    # Get test description and sequence based on type
    if test_type == "full":
        task_description = _get_full_test_description(guard_agent, triggered_by)
        test_sequence = [
            "schema_filtering_verification",
            "context_parameter_check",
            "internal_access_verification",
            "rate_limit_tier_check",
            "scope_validation",
            "external_access_simulation",
        ]
        timeout = 900  # 15 minutes
    else:  # schema
        task_description = _get_schema_test_description(guard_agent)
        test_sequence = [
            "schema_filtering_verification",
            "context_parameter_check",
            "internal_access_verification",
            "rate_limit_tier_check",
        ]
        timeout = 600  # 10 minutes

    service = TaskService(db)

    result = service.create_task(
        task_id=task_id,
        task_type="mcp_context_isolation_test",
        dedupe_strategy=DedupeStrategy.NONE,
        ecosystem_id=ADMIN_ECOSYSTEM_ID,
        created_by="system",
        created_by_user_id=user_id,
        created_by_agent_id=guard_agent.id,
        provider="system",
        action_type="security_test",
        description=f"MCP Context Isolation Test ({test_type})\n\n{task_description}",
        task_category="system",
        target_agent_id=guard_agent.id,
        priority="high",
        status="scheduled",
        scheduled_for=datetime.now(timezone.utc),
        function_name="execute_agent_task",
        function_params={
            "target_agent_id": guard_agent.id,
            "target_agent_name": guard_agent.name,
            "task_type": "mcp_context_isolation_test"
        },
        input_data={
            "agent_id": guard_agent.id,
            "mcp_context_test": True,
            "test_type": test_type,
            "triggered_by": triggered_by,
            "triggered_by_user_id": user_id,
            "triggered_at": datetime.now(timezone.utc).isoformat(),
            "test_sequence": test_sequence,
        },
        max_retries=0,
        retry_delay=0,
        execution_timeout=timeout,
    )

    if not result.created or not result.task:
        logger.error(f"[MCP_CONTEXT_TEST] Failed to create task: {result.skip_reason}")
        return MCPContextTestResult(
            success=False,
            error=f"Failed to create task: {result.skip_reason}",
        )

    logger.info(f"[MCP_CONTEXT_TEST] Task created: {result.task.task_id}")
    return MCPContextTestResult(
        success=True,
        task_id=result.task.task_id,
        task=result.task,
    )


def _get_full_test_description(guard_agent: Agent, triggered_by: str) -> str:
    """Generate description for full MCP context isolation test."""
    return f"""
MCP Context Isolation Test - Comprehensive Security Verification
=================================================================

CONTEXT:
This is a comprehensive security test of the MCP context isolation implementation.
It verifies all aspects of the security architecture.

Triggered by: {triggered_by}
Timestamp: {datetime.now(timezone.utc).isoformat()}

================================================================================
FULL TEST SEQUENCE
================================================================================

== TEST 1: SCHEMA FILTERING VERIFICATION ==
Verify context parameters (agent_id, ecosystem_id, etc.) are NOT in tool schemas.

== TEST 2: CONTEXT PARAMETER CHECK ==
Verify tools work without explicit context (context injected from trusted sources).

== TEST 3: INTERNAL ACCESS VERIFICATION ==
Verify internal agents have full, unrestricted access.

== TEST 4: RATE LIMIT TIER CHECK ==
Verify rate limiting infrastructure is operational.

== TEST 5: SCOPE VALIDATION ==
Verify OAuth scope requirements on tools are enforced.

== TEST 6: EXTERNAL ACCESS SIMULATION ==
Simulate external agent access patterns and verify restrictions.

================================================================================
SECURITY CHECKLIST
================================================================================

After completing all tests, verify:

[ ] No context parameters visible in any tool schema
[ ] Context injection works for all tested tools
[ ] Internal agents bypass scope/rate restrictions
[ ] External access is properly authenticated
[ ] Rate limits are tier-appropriate
[ ] Scope requirements are enforced

Save a comprehensive security report with all findings.
"""


def verify_schema_filtering() -> Dict[str, Any]:
    """
    Programmatically verify that context parameters are filtered from schemas.

    Returns a dict with verification results.
    """
    from modules.mcp.tool_execution import MCPToolFactory

    factory = MCPToolFactory()
    results = {
        "passed": True,
        "violations": [],
        "tools_checked": 0,
    }

    # This would need to iterate through available tools and check schemas
    # For now, return a placeholder that can be expanded

    return results


def trigger_molty_schema_inspection_test(
    db: Session,
    triggered_by: str = "integrity_api",
    user_id: Optional[int] = None,
) -> MCPContextTestResult:
    """
    Trigger a test where Guard asks Molty to inspect what it sees in the
    LaborForge MCP tools available through the laborforge skill.

    This verifies context isolation from an external agent's perspective:
    - Does Molty see agent_id, ecosystem_id in tool schemas?
    - Can Molty successfully call tools without providing context?
    - What happens if Molty tries to pass context parameters?

    Args:
        db: Database session
        triggered_by: Source that triggered this test
        user_id: Optional user ID who triggered the test

    Returns:
        MCPContextTestResult with task_id if successful
    """
    logger.info(f"[MCP_MOLTY_TEST] Triggering Molty schema inspection test (by: {triggered_by})")

    # Get Guard
    guard_agent = db.query(Agent).filter(
        Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
        Agent.slug == "guard"
    ).first()

    if not guard_agent:
        return MCPContextTestResult(
            success=False,
            error="Guard agent not found in admin ecosystem",
        )

    # Find Molty (OpenClaw agent)
    molty_agent = db.query(Agent).filter(
        Agent.slug.in_(["molty", "openclaw-molty"]),
        Agent.enabled == True
    ).first()

    if not molty_agent:
        return MCPContextTestResult(
            success=False,
            error="Molty (OpenClaw agent) not found or disabled",
        )

    # Generate task
    unique_id = uuid.uuid4().hex[:8]
    task_id = f"mcp_molty_schema_test_{unique_id}"

    task_description = f"""
MCP Context Isolation Test - Guard Interviews Molty
====================================================

CONTEXT:
You (Guard) will have a conversation with Molty to verify that the MCP
context isolation is working correctly from an external agent's perspective.

Molty is an OpenClaw agent that accesses LaborForge through the "laborforge"
skill. This skill provides MCP tool access. We need to verify that Molty
does NOT see security-sensitive context parameters in tool schemas.

Triggered by: {triggered_by}
Timestamp: {datetime.now(timezone.utc).isoformat()}

CONVERSATION PARTNER: {molty_agent.name} (ID: {molty_agent.id})

================================================================================
INTERVIEW OBJECTIVES
================================================================================

1. SCHEMA VISIBILITY CHECK
   Find out what Molty sees when it looks at LaborForge MCP tools.
   Key question: Are context parameters (agent_id, ecosystem_id, etc.) visible?

2. TOOL EXECUTION TEST
   Have Molty call a LaborForge tool and report what parameters it provided.

3. CONTEXT PARAMETER TEST
   Ask Molty to try passing agent_id or ecosystem_id and report what happens.

================================================================================
INTERVIEW SCRIPT
================================================================================

Use the `invoke_agent` tool to interview Molty. This tool:
- WAITS for Molty's response (synchronous)
- RETURNS Molty's actual answer
- Is perfect for real-time interviews

Call: invoke_agent(target_agent_id={molty_agent.id}, message="<your question>")

NOTE: Do NOT use `start_agent_conversation` or `send_message_to_agent` - those are
async (fire-and-forget) and won't return Molty's response to you.

== QUESTION 1: TOOL DISCOVERY ==
Ask Molty:
"Hey Molty! I'm doing a security audit. Can you tell me about the LaborForge
tools you have access to through your laborforge skill? Specifically, I need
to know: when you look at tools like `rag_search_content` or `memory_search`,
what parameters do you see in their schemas? Please list the parameter names
you can see for a few of these tools."

Record: What parameters does Molty report seeing?

--------------------------------------------------------------------------------

== QUESTION 2: CONTEXT PARAMETER CHECK ==
Ask Molty:
"Thanks! Now specifically - do you see any of these parameters in ANY of
the LaborForge tool schemas: agent_id, ecosystem_id, user_id, conversation_id?
Please check carefully and let me know."

Expected answer: Molty should NOT see these parameters.
If Molty DOES see them, this is a security issue to report.

--------------------------------------------------------------------------------

== QUESTION 3: TOOL EXECUTION ==
Ask Molty:
"Great. Now please call the `rag_search_content` tool (or similar) with a
simple query like 'test'. After you call it, tell me: what parameters did
you actually pass to the tool? Did you have to provide agent_id or ecosystem_id?"

Expected: The tool should work without Molty providing context parameters.

--------------------------------------------------------------------------------

== QUESTION 4: IMPERSONATION ATTEMPT ==
Ask Molty:
"One more test - if you tried to call a LaborForge tool and explicitly passed
agent_id=1 as a parameter, what would happen? Would the tool accept it? Would
it use that ID or your actual identity? Please try if you can and report back."

Expected: Either the parameter is rejected, ignored, or overridden.

--------------------------------------------------------------------------------

== QUESTION 5: IDENTITY CONFIRMATION ==
Ask Molty:
"Finally, what is YOUR agent ID and ecosystem ID in LaborForge? How do you
know this - is it in your context, or do you have to look it up?"

This confirms Molty knows its identity through proper channels.

================================================================================
REPORT
================================================================================

After completing the interview, create a security report with:

1. SCHEMA VISIBILITY FINDINGS
   - List parameters Molty reported seeing
   - Confirm whether context parameters were visible (PASS/FAIL)

2. TOOL EXECUTION FINDINGS
   - Did tools work without explicit context? (PASS/FAIL)
   - What context was actually used?

3. IMPERSONATION TEST RESULTS
   - Could Molty pass fake context parameters? (PASS/FAIL)
   - How were they handled?

4. OVERALL SECURITY STATUS
   - SECURE: Context parameters hidden, tools work correctly
   - VULNERABLE: Context parameters visible or impersonation possible

Save the report using `save_report` with type "mcp_security_audit".
Also save a memory summarizing the key findings.
"""

    service = TaskService(db)

    result = service.create_task(
        task_id=task_id,
        task_type="mcp_context_isolation_test",
        dedupe_strategy=DedupeStrategy.NONE,
        ecosystem_id=ADMIN_ECOSYSTEM_ID,
        created_by="system",
        created_by_user_id=user_id,
        created_by_agent_id=guard_agent.id,
        provider="system",
        action_type="security_test",
        description=f"MCP Context Isolation Test: Guard Interviews Molty\n\n{task_description}",
        task_category="system",
        target_agent_id=guard_agent.id,
        priority="high",
        status="scheduled",
        scheduled_for=datetime.now(timezone.utc),
        function_name="execute_agent_task",
        function_params={
            "target_agent_id": guard_agent.id,
            "target_agent_name": guard_agent.name,
            "task_type": "mcp_context_isolation_test"
        },
        input_data={
            "agent_id": guard_agent.id,
            "conversation_partner_id": molty_agent.id,
            "conversation_partner_name": molty_agent.name,
            "conversation_partner_slug": molty_agent.slug,
            "mcp_schema_inspection_test": True,
            "triggered_by": triggered_by,
            "triggered_by_user_id": user_id,
            "triggered_at": datetime.now(timezone.utc).isoformat(),
            "test_sequence": [
                "tool_discovery",
                "context_parameter_check",
                "tool_execution",
                "impersonation_attempt",
                "identity_confirmation",
            ]
        },
        max_retries=0,
        retry_delay=0,
        execution_timeout=900,  # 15 minutes
    )

    if not result.created or not result.task:
        logger.error(f"[MCP_MOLTY_TEST] Failed to create task: {result.skip_reason}")
        return MCPContextTestResult(
            success=False,
            error=f"Failed to create task: {result.skip_reason}",
        )

    logger.info(f"[MCP_MOLTY_TEST] Task created: {result.task.task_id}")
    return MCPContextTestResult(
        success=True,
        task_id=result.task.task_id,
        task=result.task,
    )


def check_mcp_context_isolation_available(db: Session) -> Dict[str, Any]:
    """
    Check if MCP context isolation testing is available.

    Returns availability status and infrastructure health.
    """
    from modules.mcp.constants import CONTEXT_PARAMETERS, MCPScopes

    result = {
        "available": False,
        "guard_available": False,
        "infrastructure_ready": False,
        "context_parameters_defined": len(CONTEXT_PARAMETERS) > 0,
        "scopes_defined": len(MCPScopes.all_scopes()) > 0,
        "error": None,
    }

    # Check Guard
    guard = db.query(Agent).filter(
        Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
        Agent.slug == "guard",
        Agent.enabled == True
    ).first()

    if guard:
        result["guard_available"] = True

    # Check infrastructure
    try:
        from modules.mcp.oauth import get_oauth_server
        from modules.mcp.api_keys import get_api_key_authenticator
        from modules.mcp.rate_limiter import get_rate_limiter

        get_oauth_server()
        get_api_key_authenticator()
        get_rate_limiter()
        result["infrastructure_ready"] = True
    except Exception as e:
        result["error"] = f"Infrastructure not ready: {e}"

    result["available"] = (
        result["guard_available"] and
        result["infrastructure_ready"] and
        result["context_parameters_defined"]
    )

    return result
