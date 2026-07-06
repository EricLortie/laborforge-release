"""
System Bootstrap Task Seeder

This module creates a dynamic bootstrap task for the Admin agent that uses
self-analysis to populate the task description with real system metadata.

The Admin agent will:
1. Read the task description (contains real system data)
2. Use tools to discover agents
3. Generate personalized onboarding messages using its LLM
4. Create conversations with each agent

NOTE: System analysis functions are now implemented inline since the legacy
system_analysis.py tools have been migrated to MCP Admin Server.

Created: 2025-10-19
"""

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, List

from sqlalchemy.orm import Session
from modules.models import (
    Agent, Task, Ecosystem,
    EcosystemAPIKey, EcosystemVectorProvider,
    FileStorageProvider, EmailProvider,
    MCPDiscoveredTool, MCPServerInstance
)
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.services.task_service import TaskService, DedupeStrategy

logger = logging.getLogger(__name__)


def seed_system_bootstrap_task(db: Session) -> Task:
    """
    Seed a system bootstrap task for Admin agent.
    Task description is dynamically generated using self-analysis tools.
    
    The Admin agent will:
    1. Read task description (contains real system metadata)
    2. Use tools to discover agents
    3. Generate personalized onboarding messages using its LLM
    4. Create conversations with each agent
    
    Args:
        db: Database session
    
    Returns:
        Task instance
    
    Raises:
        ValueError: If Admin agent not found
    """
    logger.info("Starting system bootstrap task seeding...")
    
    # Get Admin agent
    admin_agent = db.query(Agent).filter(
        Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
        Agent.slug == "admin"
    ).first()
    
    if not admin_agent:
        raise ValueError("Admin agent not found in ecosystem 1 (looking for slug 'admin')")
    
    logger.info(f"Admin agent found: {admin_agent.name} (ID: {admin_agent.id})")
    
    # Build task context using direct database queries
    # (Legacy tools have been migrated to MCP Admin Server)
    logger.info("Gathering system metadata...")
    
    # Get architecture info (static, hardcoded for now)
    architecture = {
        "backend": {"framework": "FastAPI", "version": "0.110.0", "python_version": "3.11"},
        "frontend": {"framework": "React", "version": "18.x", "build_tool": "Vite"},
        "database": {"type": "PostgreSQL", "version": "15", "orm": "SQLAlchemy 2.0"},
        "vector_db": {"type": "ChromaDB", "version": "0.4.24"},
        "agent_runtime": {"framework": "LangGraph", "llm_router": "LiteLLM"}
    }
    
    # Get providers from database
    # LLM keys: unified secret store is canonical (YAML import); legacy ecosystem_api_keys is optional merge
    providers = []
    try:
        from modules.services.credential_service import UnifiedCredentialService

        cred_svc = UnifiedCredentialService(db, ADMIN_ECOSYSTEM_ID)
        seen_llm: set = set()
        for item in cred_svc.list_configured_providers(include_cascaded=True):
            pname = item.get("provider")
            if not pname or pname in seen_llm:
                continue
            seen_llm.add(pname)
            providers.append(
                {
                    "provider_type": "llm_api_key",
                    "provider_name": pname,
                    "is_active": True,
                    "is_default": False,
                }
            )
        for key in (
            db.query(EcosystemAPIKey)
            .filter(
                EcosystemAPIKey.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                EcosystemAPIKey.is_active == True,  # noqa: E712
            )
            .all()
        ):
            if key.provider in seen_llm:
                continue
            seen_llm.add(key.provider)
            providers.append(
                {
                    "provider_type": "llm_api_key",
                    "provider_name": key.provider,
                    "is_active": key.is_active,
                    "is_default": False,
                }
            )

        vector_providers = db.query(EcosystemVectorProvider).all()
        for vp in vector_providers:
            providers.append({
                "provider_type": "vector_storage",
                "provider_name": vp.provider_name,
                "is_active": vp.is_active,
                "is_default": vp.is_default
            })
        
        file_providers = db.query(FileStorageProvider).all()
        for fp in file_providers:
            providers.append({
                "provider_type": "file_storage",
                "provider_name": fp.provider_name,
                "is_active": fp.is_active,
                "is_default": fp.is_default
            })
        
        email_providers = db.query(EmailProvider).all()
        for ep in email_providers:
            providers.append({
                "provider_type": "email",
                "provider_name": ep.provider_name,
                "is_active": ep.is_active,
                "is_default": ep.is_default
            })
    except Exception as e:
        logger.warning(f"Could not get providers: {e}")
    
    # Get system agents from database
    system_agents = []
    try:
        agents = db.query(Agent).filter(Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID).all()
        system_agents = [
            {
                "id": a.id,
                "name": a.name,
                "slug": a.slug,
                "role": getattr(a, 'role', 'agent'),
                "capabilities": a.capabilities if hasattr(a, 'capabilities') else [],
                "tools": a.tools if hasattr(a, 'tools') else []
            }
            for a in agents
        ]
    except Exception as e:
        logger.warning(f"Could not get system agents: {e}")
    
    # Get capabilities from database
    capabilities = {"agent_tools": []}
    try:
        # MCP migration: ToolRegistry no longer exists. Tools are discovered from MCP servers.
        tools = (
            db.query(MCPDiscoveredTool)
            .join(MCPServerInstance, MCPDiscoveredTool.server_instance_id == MCPServerInstance.id)
            .filter(MCPDiscoveredTool.enabled == True)
            .filter(MCPServerInstance.enabled == True)
            .filter((MCPServerInstance.ecosystem_id == ADMIN_ECOSYSTEM_ID) | (MCPServerInstance.ecosystem_id.is_(None)))
            .all()
        )
        capabilities["agent_tools"] = [
            {"name": t.tool_name, "category": "mcp", "description": t.description or ""}
            for t in tools
        ]
    except Exception as e:
        logger.warning(f"Could not get system capabilities: {e}")
    
    # Get deployment info
    deployment = {
        "type": "Docker Compose",
        "environment": os.getenv("ENVIRONMENT", "development")
    }
    
    # Format system metadata for task description
    provider_summary = _format_provider_summary(providers)
    agent_summary = _format_agent_summary(system_agents)
    tool_summary = _format_tool_summary(capabilities.get("agent_tools", []))
    
    # Build dynamic task description
    task_description = f"""
System Initialization Task - Critical Priority

SYSTEM CONTEXT (Auto-Generated from Self-Analysis):

=== ARCHITECTURE ===
Backend: {architecture.get('backend', {}).get('framework', 'N/A')} {architecture.get('backend', {}).get('version', 'N/A')} (Python {architecture.get('backend', {}).get('python_version', 'N/A')})
Frontend: {architecture.get('frontend', {}).get('framework', 'N/A')} {architecture.get('frontend', {}).get('version', 'N/A')} (Build: {architecture.get('frontend', {}).get('build_tool', 'N/A')})
Database: {architecture.get('database', {}).get('type', 'N/A')} {architecture.get('database', {}).get('version', 'N/A')} (ORM: {architecture.get('database', {}).get('orm', 'N/A')})
Vector DB: {architecture.get('vector_db', {}).get('type', 'N/A')} {architecture.get('vector_db', {}).get('version', 'N/A')}
Agent Runtime: {architecture.get('agent_runtime', {}).get('framework', 'N/A')} (LLM Router: {architecture.get('agent_runtime', {}).get('llm_router', 'N/A')})
Deployment: {deployment.get('type', 'N/A')} ({deployment.get('environment', 'N/A')})

=== CONFIGURED PROVIDERS ===
{provider_summary}

=== SYSTEM AGENTS DISCOVERED ===
{agent_summary}

=== AVAILABLE TOOLS ===
{tool_summary}

=== YOUR TASK ===

The LaborForge system has just completed initial database seeding and is now online.

Your responsibility: Onboard each system agent listed above (except yourself).

For each agent:
1. Review their role, capabilities, and typical responsibilities
2. Use start_agent_conversation() to create a 1-on-1 onboarding conversation
3. Write a personalized message that:
   - Welcomes them to the system
   - Explains their specific role and how it fits into the broader system
   - Describes the current system state using the architecture context above
   - Highlights relevant tools they have access to
   - Encourages them to save their purpose using save_memory()
   - Offers to answer any questions

Guidelines:
- Tailor each message to the agent's specific role (e.g., Data Retriever gets different content than Summarizer)
- Use actual system metadata from the context above
- Be warm, informative, and specific
- Help each agent understand their purpose and value

Tools Available During Execution:
- get_system_health(): Check current system status
- get_all_agents(): Refresh agent list if needed
- start_agent_conversation(): Create onboarding conversation
- save_memory(): Document your bootstrap process

Time Limit: Complete within 30 minutes of system startup.

Expected Outcome: Each system agent has an active onboarding conversation and understands their role.
    """
    
    # Create the bootstrap task using TaskService with deterministic ID
    task_id = "system_bootstrap_admin"
    service = TaskService(db)
    result = service.create_task(
        task_id=task_id,
        task_type="system_bootstrap",
        dedupe_strategy=DedupeStrategy.TASK_ID,
        ecosystem_id=ADMIN_ECOSYSTEM_ID,
        created_by="system",
        created_by_agent_id=admin_agent.id,
        provider="system",
        action_type="bootstrap",
        description=f"System Agent Onboarding\n\n{task_description}",
        task_category="system",
        target_agent_id=admin_agent.id,
        priority="critical",
        status="scheduled",
        scheduled_for=datetime.now(timezone.utc) + timedelta(minutes=1),
        function_name="execute_agent_task",
        function_params={
            "target_agent_id": admin_agent.id,
            "target_agent_name": admin_agent.name,
            "task_type": "bootstrap"
        },
        input_data={
            "agent_id": admin_agent.id,
            "bootstrap": True,
            "auto_generated": True,
            "system_snapshot": {
                "architecture": architecture,
                "provider_count": len(providers) if isinstance(providers, list) else 0,
                "agent_count": len(system_agents) if isinstance(system_agents, list) else 0,
                "seeded_at": datetime.now(timezone.utc).isoformat()
            }
        },
        max_retries=1,
        retry_delay=300,
        execution_timeout=1800,
    )

    if result.skipped:
        logger.info("[SEED_BOOTSTRAP] Bootstrap task already exists: task_id=%s",
                   result.task.task_id if result.task else task_id)
        return result.task

    if not result.created or not result.task:
        raise ValueError(f"Failed to create bootstrap task: {result.skip_reason}")

    bootstrap_task = result.task
    logger.info(f"System bootstrap task created: {bootstrap_task.task_id}")
    logger.info(f"Admin will execute in 1 minute via task executor")
    logger.info(f"Task contains {len(system_agents) if isinstance(system_agents, list) else 0} agents to onboard")

    return bootstrap_task


def _format_provider_summary(providers: List[Dict]) -> str:
    """Format provider list for task description."""
    if not providers or not isinstance(providers, list):
        return "No providers configured"
    
    by_type = {}
    for p in providers:
        ptype = p.get('provider_type', 'unknown')
        if ptype not in by_type:
            by_type[ptype] = []
        
        status = 'default' if p.get('is_default') else 'available'
        by_type[ptype].append(f"  - {p.get('provider_name', 'unknown')} ({status})")
    
    lines = []
    for ptype, items in by_type.items():
        lines.append(f"{ptype.upper()}:")
        lines.extend(items)
    
    return "\n".join(lines) if lines else "No providers configured"


def _format_agent_summary(agents: List[Dict]) -> str:
    """Format agent list for task description."""
    if not agents or not isinstance(agents, list):
        return "No agents found"
    
    lines = []
    for agent in agents:
        if agent.get('slug') == 'admin-agent':
            continue  # Don't list self
        
        name = agent.get('name', 'Unknown')
        agent_id = agent.get('id', '?')
        role = agent.get('role', 'Unknown')
        capabilities = agent.get('capabilities', [])
        tools = agent.get('tools', [])
        
        lines.append(f"- {name} (ID: {agent_id}, Role: {role})")
        
        if capabilities:
            cap_preview = ', '.join(capabilities[:3])
            if len(capabilities) > 3:
                cap_preview += f"... ({len(capabilities)} total)"
            lines.append(f"  Capabilities: {cap_preview}")
        
        if tools:
            lines.append(f"  Tools: {len(tools)} tools available")
        
        lines.append("")
    
    return "\n".join(lines) if lines else "No agents to onboard"


def _format_tool_summary(tools: List[Dict]) -> str:
    """Format tool list for task description."""
    if not tools or not isinstance(tools, list):
        return "No tools available"

    by_category = {}
    for tool in tools[:20]:  # Limit to first 20
        category = tool.get('category', 'general')
        tool_name = tool.get('name', 'unknown')

        if category not in by_category:
            by_category[category] = []
        by_category[category].append(tool_name)

    lines = []
    for category, tool_names in by_category.items():
        lines.append(f"{category}: {', '.join(tool_names)}")

    if len(tools) > 20:
        lines.append(f"... and {len(tools) - 20} more tools")

    return "\n".join(lines) if lines else "No tools available"


def seed_admin_startup_health_check_task(db: Session) -> Task:
    """
    Seed a post-reset system health check task for the Admin agent.

    This task runs shortly after system startup/reset to:
    1. Verify all services are healthy
    2. Sync model catalogs from providers
    3. Run integrity checks
    4. Generate an initial health report

    Args:
        db: Database session

    Returns:
        Task instance

    Raises:
        ValueError: If Admin agent not found
    """
    logger.info("Seeding admin startup health check task...")

    # Get Admin agent
    admin_agent = db.query(Agent).filter(
        Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
        Agent.slug == "admin"
    ).first()

    if not admin_agent:
        raise ValueError("Admin agent not found in ecosystem 1 (looking for slug 'admin')")

    task_description = """
Post-Reset System Health Check - High Priority

CONTEXT:
The LaborForge system has just completed a reset/seed operation and is now online.
This is your first task after startup - verify the system is healthy and operational.

YOUR RESPONSIBILITIES:

== PHASE 1: SERVICE HEALTH VERIFICATION ==
1. Use `get_system_health` to check overall system status
2. Use `health_check` for detailed service health (DB, Redis, Celery, API)
3. Verify all critical services are responding

== PHASE 2: MODEL CATALOG SYNCHRONIZATION ==
1. Use `sync_models_from_provider(provider="openrouter", ecosystem_id=1)` to populate/update the model catalog
2. Note any new models discovered or errors encountered
3. This ensures agents have access to the latest LLM models

== PHASE 3: INTEGRITY VERIFICATION ==
1. Use `get_system_stats` to gather platform metrics
2. Review the recent integrity check status
3. Identify any warnings or failures that need attention

== PHASE 4: STARTUP REPORT ==
After completing the checks, use `save_report` to create a startup health report with:
- Title: "Post-Reset System Health Report"
- Report type: "startup_health"
- Sections:
  - System Status Summary (all services healthy?)
  - Model Catalog Status (sync results, model count)
  - Platform Metrics (agents, ecosystems, conversations)
  - Any Issues Detected (warnings, errors, recommendations)
  - Next Steps (if any action needed)

GUIDELINES:
- Be thorough but concise
- Flag any issues that need immediate attention
- This report will be the first record of system state after reset
- If critical issues are found, use `create_ecosystem_notice` to alert administrators

Time Limit: Complete within 10 minutes of system startup.

Expected Outcome: System health verified, model catalog synced, startup report generated.
    """

    # Create health check task using TaskService with deterministic ID
    task_id = "startup_health_check_admin"
    service = TaskService(db)
    result = service.create_task(
        task_id=task_id,
        task_type="startup_health_check",
        dedupe_strategy=DedupeStrategy.TASK_ID,
        ecosystem_id=ADMIN_ECOSYSTEM_ID,
        created_by="system",
        created_by_agent_id=admin_agent.id,
        provider="system",
        action_type="health_check",
        description=f"Post-Reset System Health Check\n\n{task_description}",
        task_category="system",
        target_agent_id=admin_agent.id,
        priority="high",
        status="scheduled",
        scheduled_for=datetime.now(timezone.utc) + timedelta(minutes=2),
        function_name="execute_agent_task",
        function_params={
            "target_agent_id": admin_agent.id,
            "target_agent_name": admin_agent.name,
            "task_type": "startup_health_check"
        },
        input_data={
            "agent_id": admin_agent.id,
            "startup_check": True,
            "auto_generated": True,
            "triggered_by": "post_reset_seed",
            "seeded_at": datetime.now(timezone.utc).isoformat()
        },
        max_retries=2,
        retry_delay=120,
        execution_timeout=600,
    )

    if result.skipped:
        logger.info("[SEED_HEALTH_CHECK] Startup health check task already exists: task_id=%s",
                   result.task.task_id if result.task else task_id)
        return result.task

    if not result.created or not result.task:
        raise ValueError(f"Failed to create health check task: {result.skip_reason}")

    health_check_task = result.task
    logger.info(f"Admin startup health check task created: {health_check_task.task_id}")
    logger.info(f"Admin will execute health check 2 minutes after seeding")

    return health_check_task
