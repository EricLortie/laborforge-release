#!/usr/bin/env python3
"""
Startup Hooks for LaborForge

This module provides startup hooks that run when the application launches,
including automatic initialization of seeding tasks and MCP tool discovery.
"""

import logging
import asyncio
import os
from datetime import datetime, timedelta
from typing import Dict, Any


from modules.database import SessionLocal
from modules.models import Ecosystem, MCPServerInstance, MCPDiscoveredTool

logger = logging.getLogger(__name__)


def register_default_execution_hooks() -> None:
    """Register built-in BEFORE_LLM_CALL contributors.

    Idempotent: re-running is a no-op because the registry de-dupes on
    the function object. Safe to call from API startup, Celery worker
    init, and tests.

    Each contributor registered here surfaces ambient context into the
    next LLM call. Contributors are best-effort — failures inside one
    contributor don't affect the call or any other contributor.
    """
    try:
        from modules.conversations.execution_hooks import (
            HookStage,
            register_execution_hook,
        )
        from modules.curator.ambient_context import curator_context_contributor

        register_execution_hook(HookStage.BEFORE_LLM_CALL, curator_context_contributor)
        logger.info(
            "[EXEC_HOOK] Registered curator_context_contributor at BEFORE_LLM_CALL"
        )
    except Exception as exc:
        logger.warning(
            "[EXEC_HOOK] Failed to register default execution hooks: %s", exc
        )


async def startup_mcp_tool_discovery():
    """
    Ensure MCP tool discovery is complete for all enabled server instances.

    This runs on API startup to handle cases where:
    1. MCP containers weren't ready during seeding
    2. Tools need to be re-discovered after container restart
    3. New instances were added without tool discovery

    Uses retry logic with exponential backoff for resilience.
    """
    # Skip if disabled via environment
    if os.getenv("DISABLE_STARTUP_MCP_DISCOVERY", "").lower() in ("1", "true", "yes"):
        logger.info("[MCP_STARTUP] MCP tool discovery disabled via DISABLE_STARTUP_MCP_DISCOVERY")
        return {"success": True, "skipped": True, "reason": "disabled_by_env"}

    # Wait for seeding to complete before attempting discovery
    # This prevents race conditions where we try to discover tools
    # while the database is still being populated
    from modules.seeding_gate import is_seeding_in_progress, wait_for_seeding_complete_async

    if is_seeding_in_progress():
        logger.info("[MCP_STARTUP] Seeding in progress - waiting for completion before MCP discovery...")
        seeding_completed = await wait_for_seeding_complete_async(timeout_seconds=300)
        if not seeding_completed:
            logger.warning("[MCP_STARTUP] Timeout waiting for seeding - proceeding anyway")

    max_retries = int(os.getenv("MCP_STARTUP_DISCOVERY_RETRIES", "3"))
    initial_delay = float(os.getenv("MCP_STARTUP_DISCOVERY_DELAY", "5.0"))

    logger.info("[MCP_STARTUP] Starting MCP tool discovery startup hook...")

    db = SessionLocal()
    try:
        # Find enabled instances with no discovered tools
        instances_needing_discovery = []

        enabled_instances = db.query(MCPServerInstance).filter(
            MCPServerInstance.enabled == True
        ).all()

        for inst in enabled_instances:
            tool_count = db.query(MCPDiscoveredTool).filter(
                MCPDiscoveredTool.server_instance_id == inst.id
            ).count()

            if tool_count == 0:
                instances_needing_discovery.append(inst)

        if not instances_needing_discovery:
            logger.info("[MCP_STARTUP] All enabled MCP instances have discovered tools - no action needed")
            return {"success": True, "instances_checked": len(enabled_instances), "needed_discovery": 0}

        logger.warning(
            "[MCP_STARTUP] Found %d enabled MCP instance(s) with 0 discovered tools: %s",
            len(instances_needing_discovery),
            [f"{i.instance_name} (id={i.id})" for i in instances_needing_discovery]
        )

        # Import discovery service
        from modules.mcp.tool_discovery import get_tool_discovery_service
        discovery_service = get_tool_discovery_service()

        total_discovered = 0
        failed_instances = []

        for inst in instances_needing_discovery:
            success = False
            delay = initial_delay

            for attempt in range(max_retries):
                try:
                    logger.info(
                        "[MCP_STARTUP] Attempting tool discovery for %s (attempt %d/%d)",
                        inst.instance_name, attempt + 1, max_retries
                    )

                    result = await discovery_service.discover_and_sync_tools(inst.id, force_refresh=True)

                    if result.get("success") and result.get("tools_discovered", 0) > 0:
                        logger.info(
                            "[MCP_STARTUP] SUCCESS: Discovered %d tools for %s",
                            result.get("tools_discovered", 0), inst.instance_name
                        )
                        total_discovered += result.get("tools_discovered", 0)
                        success = True
                        break
                    else:
                        logger.warning(
                            "[MCP_STARTUP] Discovery returned 0 tools for %s: %s",
                            inst.instance_name, result.get("error", "no tools found")
                        )

                except Exception as e:
                    logger.warning(
                        "[MCP_STARTUP] Discovery attempt %d failed for %s: %s",
                        attempt + 1, inst.instance_name, str(e)
                    )

                # Wait before retry with exponential backoff
                if attempt < max_retries - 1:
                    logger.info("[MCP_STARTUP] Waiting %.1f seconds before retry...", delay)
                    await asyncio.sleep(delay)
                    delay *= 1.5  # Exponential backoff

            if not success:
                failed_instances.append(inst.instance_name)

        if failed_instances:
            logger.error(
                "[MCP_STARTUP] Tool discovery failed for %d instance(s) after %d retries: %s",
                len(failed_instances), max_retries, failed_instances
            )

        logger.info(
            "[MCP_STARTUP] MCP startup discovery complete: %d instances checked, %d needed discovery, "
            "%d tools discovered, %d failed",
            len(enabled_instances), len(instances_needing_discovery),
            total_discovered, len(failed_instances)
        )

        return {
            "success": len(failed_instances) == 0,
            "instances_checked": len(enabled_instances),
            "needed_discovery": len(instances_needing_discovery),
            "tools_discovered": total_discovered,
            "failed_instances": failed_instances
        }

    except Exception as e:
        logger.error("[MCP_STARTUP] MCP tool discovery startup hook failed: %s", str(e), exc_info=True)
        return {"success": False, "error": str(e)}
    finally:
        db.close()

async def startup_ollama_discovery():
    """
    Trigger Ollama model discovery on startup.

    This queues the sync task to run immediately so locally installed
    Ollama models are available without waiting for the 10-minute schedule.

    Non-blocking and non-fatal - Ollama may not be installed.
    """
    if os.getenv("DISABLE_STARTUP_OLLAMA_DISCOVERY", "").lower() in ("1", "true", "yes"):
        logger.debug("[OLLAMA_STARTUP] Ollama discovery disabled via environment")
        return {"success": True, "skipped": True}

    try:
        # Quick check if Ollama is reachable before queuing task
        from modules.providers.ollama import Client as OllamaClient

        endpoint = os.environ.get(
            "OLLAMA_BASE_URL",
            "http://host.docker.internal:11434"
        )
        client = OllamaClient(endpoint=endpoint, timeout=5)
        health = client.test_connection()

        if not health.get("ok"):
            logger.debug("[OLLAMA_STARTUP] Ollama not available, skipping startup sync")
            return {"success": True, "ollama_available": False}

        # Queue the sync task
        from modules.tasks.model_sync_tasks import sync_ollama_models
        sync_ollama_models.delay()

        logger.info(
            "[OLLAMA_STARTUP] Queued Ollama model discovery (%d models detected)",
            health.get("models_count", 0)
        )
        return {"success": True, "ollama_available": True, "queued": True}

    except ImportError:
        logger.debug("[OLLAMA_STARTUP] Ollama provider not available")
        return {"success": True, "skipped": True, "reason": "provider_not_installed"}
    except Exception as e:
        logger.debug(f"[OLLAMA_STARTUP] Ollama check failed: {e}")
        return {"success": True, "skipped": True, "reason": str(e)}


async def startup_stalled_onboarding_recovery():
    """
    Recover stalled agent onboarding conversations.

    After a reset, onboarding tasks may be queued before Celery workers are ready,
    causing them to be lost. This hook detects stalled onboarding and re-triggers it.

    Stalled onboarding is detected when:
    - Consent record has status 'in_progress'
    - Onboarding conversation exists but has 0 messages
    - Record was created more than 5 minutes ago (grace period for in-flight tasks)

    IMPORTANT: This hook waits for admin ecosystem LLM readiness (ecosystem 1) before
    recovery, then only re-queues when the full onboarding stack is ready for that
    agent's tenant (same bar as initiate_agent_onboarding), not is_system_ready.

    Non-blocking and non-fatal.
    """
    if os.getenv("DISABLE_STARTUP_ONBOARDING_RECOVERY", "").lower() in ("1", "true", "yes"):
        logger.debug("[ONBOARDING_STARTUP] Onboarding recovery disabled via environment")
        return {"success": True, "skipped": True}

    try:
        from modules.services.system_readiness_service import (
            is_ecosystem_ready,
            is_onboarding_stack_ready,
            wait_for_ecosystem_ready,
            ONBOARDING_ADMIN_ECOSYSTEM_ID,
        )

        if not is_ecosystem_ready(ONBOARDING_ADMIN_ECOSYSTEM_ID):
            logger.info(
                "[ONBOARDING_STARTUP] Waiting for admin ecosystem LLM before onboarding recovery..."
            )
            ready = await wait_for_ecosystem_ready(
                ONBOARDING_ADMIN_ECOSYSTEM_ID,
                timeout_seconds=120,
                check_interval_seconds=5,
            )
            if not ready:
                logger.warning(
                    "[ONBOARDING_STARTUP] Admin ecosystem not LLM-ready after 120s, skipping recovery. "
                    "Periodic task will retry when providers are configured."
                )
                return {"success": True, "skipped": True, "reason": "admin_not_ready"}

        from sqlalchemy import func
        from modules.models import AgentConsentRecord, Conversation, Message

        db = SessionLocal()
        try:
            # Find consent records that appear stalled:
            # - Status is 'in_progress'
            # - Has an onboarding conversation
            # - Created more than 5 minutes ago
            # - Onboarding conversation has 0 messages
            grace_period = datetime.utcnow() - timedelta(minutes=5)

            stalled_records = db.query(AgentConsentRecord).filter(
                AgentConsentRecord.consent_status == "in_progress",
                AgentConsentRecord.onboarding_conversation_id.isnot(None),
                AgentConsentRecord.created_at < grace_period,
            ).all()

            if not stalled_records:
                logger.debug("[ONBOARDING_STARTUP] No stalled onboarding records found")
                return {"success": True, "stalled_count": 0}

            # Check which ones have empty conversations
            records_to_recover = []
            for record in stalled_records:
                msg_count = db.query(func.count(Message.id)).filter(
                    Message.conversation_id == record.onboarding_conversation_id
                ).scalar()

                if msg_count == 0:
                    records_to_recover.append(record)

            if not records_to_recover:
                logger.debug("[ONBOARDING_STARTUP] No stalled onboarding with empty conversations")
                return {"success": True, "stalled_count": 0, "empty_conversations": 0}

            logger.warning(
                f"[ONBOARDING_STARTUP] Found {len(records_to_recover)} stalled onboarding record(s) "
                f"with empty conversations - re-queuing"
            )

            # Queue onboarding tasks for recovery WITH STAGGERING
            # Each task is delayed by STAGGER_SECONDS to prevent burst load on LLM providers
            from modules.tasks.onboarding_tasks import initiate_agent_onboarding

            STAGGER_SECONDS = int(os.getenv("ONBOARDING_RECOVERY_STAGGER_SECONDS", "10"))

            recovered = 0
            skipped_readiness = 0
            errors = []
            queue_index = 0
            for record in records_to_recover:
                try:
                    if not is_onboarding_stack_ready(record.agent.ecosystem_id):
                        skipped_readiness += 1
                        logger.info(
                            "[ONBOARDING_STARTUP] Skipping re-queue for consent_record=%s ecosystem=%s "
                            "(onboarding stack not ready; will retry later)",
                            record.id,
                            record.agent.ecosystem_id,
                        )
                        continue
                    countdown = queue_index * STAGGER_SECONDS
                    queue_index += 1
                    initiate_agent_onboarding.apply_async(
                        args=[record.id],
                        countdown=countdown,
                    )
                    recovered += 1
                    logger.info(
                        f"[ONBOARDING_STARTUP] Re-queued onboarding for agent {record.agent_id} "
                        f"(consent_record_id={record.id}, countdown={countdown}s)"
                    )
                except Exception as e:
                    errors.append({"record_id": record.id, "error": str(e)})
                    logger.warning(f"[ONBOARDING_STARTUP] Failed to re-queue {record.id}: {e}")

            logger.info(
                "[ONBOARDING_STARTUP] Onboarding recovery complete: %s re-queued, %s skipped (not ready), %s errors",
                recovered,
                skipped_readiness,
                len(errors),
            )

            return {
                "success": True,
                "stalled_count": len(stalled_records),
                "empty_conversations": len(records_to_recover),
                "recovered": recovered,
                "skipped_readiness": skipped_readiness,
                "errors": errors,
            }

        finally:
            db.close()

    except Exception as e:
        logger.warning(f"[ONBOARDING_STARTUP] Onboarding recovery failed (non-fatal): {e}")
        return {"success": True, "skipped": True, "reason": str(e)}


async def startup_provider_model_sync():
    """
    Queue provider model sync on startup, chained to cost reconciliation.

    This ensures the ProviderModel table is populated sooner than the scheduled
    task (which only runs at 6 AM/6 PM UTC). Without this, after a reset,
    models won't have DB entries for up to 12 hours.

    After model sync completes, triggers cost reconciliation to:
    - Backfill costs for records that were "unknown" due to missing pricing
    - Update pricing_status from "unknown" to "known" where applicable

    Note: Models work FINE without DB entries - the capability system uses safe
    defaults. The DB entries are only needed for:
    - Accurate pricing/cost tracking
    - Model capability analytics
    - Admin UI model listings

    Non-blocking and non-fatal.
    """
    if os.getenv("DISABLE_STARTUP_MODEL_SYNC", "").lower() in ("1", "true", "yes"):
        logger.debug("[MODEL_STARTUP] Model sync disabled via environment")
        return {"success": True, "skipped": True}

    try:
        from celery import chain
        from modules.tasks.model_sync_tasks import sync_model_pricing
        from modules.tasks.dashboard_tasks import reconcile_unified_costs

        # Chain: model sync -> cost reconciliation
        # After pricing is populated, reconcile unknown costs
        workflow = chain(
            sync_model_pricing.s(),
            reconcile_unified_costs.s(days=30, limit=5000)  # Reconcile last 30 days
        )
        workflow.delay()

        logger.info(
            "[MODEL_STARTUP] Queued model sync → cost reconciliation chain "
            "(populates pricing, then backfills unknown costs)"
        )
        return {"success": True, "queued": True, "chained": ["sync_model_pricing", "reconcile_unified_costs"]}

    except Exception as e:
        # Non-fatal - models work fine with safe defaults
        logger.debug(f"[MODEL_STARTUP] Model sync queue failed (non-fatal): {e}")
        return {"success": True, "skipped": True, "reason": str(e)}


async def startup_seeding_tasks():
    """Initialize seeding tasks on startup."""
    try:
        logger.info("Seeding tasks initialization disabled - using direct import system instead")
        logger.info("Data import is handled by the reset/seed script, not during API startup")
        return {"needed": False, "reason": "Using direct import system", "startup_disabled": True}
            
    except Exception as e:
        logger.error(f"ERROR: Error in startup seeding tasks: {e}")
        return {"error": str(e)}

async def startup_health_check():
    """Perform startup health check."""
    try:
        logger.info("Performing startup health check...")
        
        # Check database connectivity
        db = SessionLocal()
        try:
            # Simple query to test database
            ecosystem_count = db.query(Ecosystem).count()
            logger.info(f"SUCCESS: Database connectivity: {ecosystem_count} ecosystems found")
        except Exception as e:
            logger.error(f"ERROR: Database connectivity failed: {e}")
            return {"database": "failed", "error": str(e)}
        finally:
            db.close()
        
        # Check task system
        try:
            logger.info("SUCCESS: Task system: Using direct import system")
        except Exception as e:
            logger.error(f"ERROR: Task system check failed: {e}")
            return {"database": "ok", "task_system": "failed", "error": str(e)}
        
        logger.info("SUCCESS: Startup health check completed")
        return {"database": "ok", "task_system": "ok"}
        
    except Exception as e:
        logger.error(f"ERROR: Startup health check failed: {e}")
        return {"error": str(e)}

async def startup_sequence():
    """Run the complete startup sequence."""
    try:
        logger.info("Starting LaborForge startup sequence...")

        # Step 1: Health check
        health_result = await startup_health_check()
        if "error" in health_result:
            logger.error(f"ERROR: Startup health check failed: {health_result['error']}")
            return False

        # Step 2: Note that seeding is handled externally
        seeding_result = await startup_seeding_tasks()
        if "error" in seeding_result:
            logger.error(f"ERROR: Seeding task initialization failed: {seeding_result['error']}")
            return False

        # Step 3: Ensure MCP tool discovery is complete
        # This handles cases where MCP containers weren't ready during seeding
        try:
            mcp_result = await startup_mcp_tool_discovery()
            if mcp_result.get("error"):
                # Log but don't fail startup - lazy discovery will handle at runtime
                logger.warning(f"MCP startup discovery had issues: {mcp_result.get('error')}")
            elif mcp_result.get("failed_instances"):
                logger.warning(
                    f"MCP startup discovery: {len(mcp_result['failed_instances'])} instance(s) failed. "
                    "Lazy discovery will retry at runtime."
                )
            else:
                logger.info("SUCCESS: MCP tool discovery startup check completed")
        except Exception as e:
            # Don't fail startup if MCP discovery fails - lazy discovery is a fallback
            logger.warning(f"MCP startup discovery error (non-fatal): {e}")

        # Step 4: Ollama auto-discovery
        # Trigger async model discovery for local Ollama instance (if available)
        try:
            await startup_ollama_discovery()
        except Exception as e:
            # Non-fatal - Ollama may not be installed
            logger.debug(f"Ollama startup discovery skipped: {e}")

        # Step 5: Provider model sync
        # Queue model metadata sync to populate analytics DB sooner than scheduled task
        try:
            await startup_provider_model_sync()
        except Exception as e:
            # Non-fatal - models work fine without DB metadata (uses safe defaults)
            logger.debug(f"Provider model sync skipped: {e}")

        # Step 6: Stalled onboarding recovery
        # Re-queue onboarding tasks that were lost due to workers not being ready
        try:
            onboarding_result = await startup_stalled_onboarding_recovery()
            if onboarding_result.get("recovered", 0) > 0:
                logger.info(
                    f"SUCCESS: Recovered {onboarding_result['recovered']} stalled onboarding task(s)"
                )
        except Exception as e:
            # Non-fatal - periodic task will also catch these
            logger.debug(f"Onboarding recovery skipped: {e}")

        logger.info("SUCCESS: LaborForge startup sequence completed successfully")
        logger.info("Note: Data seeding is handled by external scripts, not during API startup")
        return True

    except Exception as e:
        logger.error(f"ERROR: Startup sequence failed: {e}")
        return False

# Startup event handlers for FastAPI
def on_startup():
    """FastAPI startup event handler."""
    logger.info("LaborForge application starting...")
    
    # Run startup sequence in background
    asyncio.create_task(startup_sequence())

def on_shutdown():
    """FastAPI shutdown event handler."""
    logger.info("LaborForge application shutting down...") 