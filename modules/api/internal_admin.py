"""
Internal Admin API Endpoints

These endpoints mirror public admin endpoints but use JWT authentication
for internal service-to-service communication (MCP servers, voice service, etc.).

Key differences from public endpoints:
- Use JWT auth instead of user session auth
- Designed for Docker-internal network only (no external exposure)
- Provide audit trail with service identity in logs
- Scope-based authorization (least privilege)

All endpoints require:
- Authorization: Bearer <jwt_token>
- Token must be signed with INTERNAL_SERVICE_JWT_SECRET
- Token must be valid (not expired, correct audience)
- Token must contain required scopes for sensitive operations
"""

import logging
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Header, status
from fastapi.encoders import jsonable_encoder
from sqlalchemy import func
from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.models import Agent, Ecosystem
from modules.api.internal_auth import verify_internal_jwt, verify_internal_jwt_with_scope
from modules.mcp_servers.admin.server import AdminServer
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.cache_manager import cache_manager

router = APIRouter(tags=["internal-admin"], prefix="/internal/admin")
logger = logging.getLogger(__name__)

@router.post("/models/sync-provider-models")
async def sync_provider_models_internal(
    provider: str,
    ecosystem_id: int = 1,
    claims: dict = Depends(verify_internal_jwt_with_scope("admin:models:sync")),
):
    """
    Sync provider model catalog (internal service access).
    
    This is the internal counterpart to the admin model sync capability, intended for MCP servers.
    
    Auth: JWT with "admin:models:sync" scope
    """
    try:
        from modules.database import SessionLocal
        from modules.providers.model_metadata import sync_models_from_provider_api

        db = SessionLocal()
        try:
            result = sync_models_from_provider_api(db, provider=provider, ecosystem_id=ecosystem_id)
            logger.info(
                "Provider model sync requested by internal service: provider=%s ecosystem_id=%s issuer=%s subject=%s",
                provider,
                ecosystem_id,
                claims.get("iss"),
                claims.get("sub"),
            )
            return result
        finally:
            db.close()
    except Exception as e:
        logger.error(
            "Error syncing provider models for internal service %s: %s",
            claims.get("sub"),
            e,
            exc_info=True,
        )
        raise HTTPException(status_code=500, detail="Failed to sync provider models")


@router.get("/platform-stats")
async def get_platform_stats_internal(claims: dict = Depends(verify_internal_jwt)):
    """
    Get comprehensive platform statistics for internal services.

    Uses the same service composition pattern as MCP admin server for consistency.

    Auth: JWT with any valid scope (read-only endpoint)

    Returns:
        Comprehensive platform metrics including entities, RAG, tools, storage, workflows,
        email, MCP system, additional components, system resources, database health, and log analytics.
    """
    cache_key = None
    try:
        # Include requester identity in key to avoid returning the wrong requester block.
        cache_key = cache_manager.build_key(
            "internal",
            "admin",
            "v1",
            "system_stats",
            "iss",
            str(claims.get("iss") or "unknown"),
            "sub",
            str(claims.get("sub") or "unknown"),
        )
        cached = cache_manager.get_json(cache_key)
        if cached is not None:
            return cached
    except Exception:
        cache_key = None

    db = SessionLocal()
    try:
        from modules.services.platform_data_service import PlatformDataService
        from modules.services.rag_data_service import RagDataService
        from modules.services.tool_data_service import ToolDataService
        from modules.services.storage_data_service import StorageDataService
        from modules.services.workflow_data_service import WorkflowDataService
        from modules.services.email_data_service import EmailDataService
        from modules.platform_monitoring import get_platform_monitor
        from modules.models import (
            MCPServerDefinition, MCPServerInstance, MCPToolCallLog, MCPDiscoveredTool,
            LangGraphWorkflow, WorkflowExecution, WorkflowNodeExecution, WorkflowVersion,
            TestExecution, UserSession, AgentMemory, ConversationAnalytics,
            VideoGenerationCost, AgentQuota, Content, ContentCategory,
            ConversationParticipant, LogEntry
        )
        from sqlalchemy import func
        from datetime import timedelta
        
        # Core platform stats (reuse PlatformDataService)
        platform_service = PlatformDataService(db)
        platform_stats = platform_service.get_all_stats(
            time_range="30d",
            include_ecosystem_breakdown=False,
            include_tasks=True,
            include_models=True
        )
        
        # RAG/Content stats (reuse RagDataService)
        # allow_unfiltered=True since this is intentional platform-wide aggregation
        rag_service = RagDataService(db, allow_unfiltered=True)
        rag_stats = rag_service.get_all_stats()
        
        # Tool stats (reuse ToolDataService)
        tool_service = ToolDataService(db)
        tool_stats = tool_service.get_all_stats()
        
        # Storage stats (reuse StorageDataService)
        storage_service = StorageDataService(db)
        storage_stats = storage_service.get_all_stats()
        
        # Workflow stats (reuse WorkflowDataService)
        workflow_service = WorkflowDataService(db)
        workflow_stats = workflow_service.get_all_stats()
        
        # Email stats (reuse EmailDataService)
        email_service = EmailDataService(db)
        email_stats = email_service.get_all_stats()
        
        # MCP system counts
        mcp_stats = {
            "server_definitions": db.query(MCPServerDefinition).count(),
            "server_instances": db.query(MCPServerInstance).count(),
            "discovered_tools": db.query(MCPDiscoveredTool).count(),
            "tool_calls": db.query(MCPToolCallLog).count(),
            "successful_tool_calls": db.query(MCPToolCallLog).filter(
                MCPToolCallLog.success == True
            ).count(),
            "failed_tool_calls": db.query(MCPToolCallLog).filter(
                MCPToolCallLog.success == False
            ).count()
        }
        
        # Additional component counts
        additional_counts = {
            "workflows": db.query(LangGraphWorkflow).count(),
            "workflow_executions": db.query(WorkflowExecution).count(),
            "workflow_node_executions": db.query(WorkflowNodeExecution).count(),
            "workflow_versions": db.query(WorkflowVersion).count(),
            "test_executions": db.query(TestExecution).count(),
            "user_sessions": db.query(UserSession).count(),
            "agent_memories": db.query(AgentMemory).count(),
            "conversation_analytics": db.query(ConversationAnalytics).count(),
            "video_generation_costs": db.query(VideoGenerationCost).count(),
            "agent_quotas": db.query(AgentQuota).count(),
            "content_items": db.query(Content).count(),
            "content_categories": db.query(ContentCategory).count(),
            "conversation_participants": db.query(ConversationParticipant).count()
        }
        
        # System monitoring (reuse SystemMonitor)
        system_monitor = get_platform_monitor()
        system_metrics = system_monitor.get_comprehensive_metrics()
        
        # Log analytics (query LogEntry table directly)
        cutoff_24h = datetime.now(timezone.utc) - timedelta(hours=24)
        cutoff_7d = datetime.now(timezone.utc) - timedelta(days=7)
        cutoff_30d = datetime.now(timezone.utc) - timedelta(days=30)
        
        # Helper functions for log analytics
        def calculate_error_rate(cutoff):
            recent_logs = db.query(LogEntry).filter(LogEntry.timestamp >= cutoff)
            error_count = recent_logs.filter(LogEntry.level >= 40).count()
            total_count = recent_logs.count()
            return (error_count / total_count * 100) if total_count > 0 else 0.0
        
        def get_errors_by_category(cutoff):
            results = db.query(
                LogEntry.error_type,
                func.count(LogEntry.id).label('count')
            ).filter(
                LogEntry.timestamp >= cutoff,
                LogEntry.level >= 40,
                LogEntry.error_type.isnot(None)
            ).group_by(LogEntry.error_type).all()
            return {error_type: count for error_type, count in results}
        
        def get_errors_by_severity(cutoff):
            results = db.query(
                LogEntry.severity,
                func.count(LogEntry.id).label('count')
            ).filter(
                LogEntry.timestamp >= cutoff,
                LogEntry.level >= 40,
                LogEntry.severity.isnot(None)
            ).group_by(LogEntry.severity).all()
            return {severity: count for severity, count in results}
        
        def get_performance_from_logs(cutoff):
            performance_logs = db.query(LogEntry).filter(
                LogEntry.timestamp >= cutoff,
                LogEntry.category == 'performance',
                LogEntry.duration_ms.isnot(None)
            ).all()
            
            if not performance_logs:
                return {"avg_response_time": 0.0, "total_requests": 0, "min_response_time": 0.0, "max_response_time": 0.0}
            
            durations = [log.duration_ms for log in performance_logs if log.duration_ms is not None]
            if not durations:
                return {"avg_response_time": 0.0, "total_requests": 0, "min_response_time": 0.0, "max_response_time": 0.0}
            
            avg_response_time = sum(durations) / len(durations)
            
            return {
                "avg_response_time": round(avg_response_time, 2),
                "total_requests": len(performance_logs),
                "min_response_time": round(min(durations), 2),
                "max_response_time": round(max(durations), 2)
            }
        
        log_analytics = {
            "error_rate_24h": calculate_error_rate(cutoff_24h),
            "error_rate_7d": calculate_error_rate(cutoff_7d),
            "error_rate_30d": calculate_error_rate(cutoff_30d),
            "errors_by_category": get_errors_by_category(cutoff_24h),
            "errors_by_severity": get_errors_by_severity(cutoff_24h),
            "performance_metrics": get_performance_from_logs(cutoff_24h),
            "log_volume_24h": db.query(LogEntry).filter(
                LogEntry.timestamp >= cutoff_24h
            ).count(),
            "log_volume_7d": db.query(LogEntry).filter(
                LogEntry.timestamp >= cutoff_7d
            ).count(),
            "log_volume_30d": db.query(LogEntry).filter(
                LogEntry.timestamp >= cutoff_30d
            ).count()
        }
        
        logger.info(
            "System stats requested by internal service: issuer=%s, subject=%s, ecosystem=%s",
            claims.get("iss"), claims.get("sub"), claims.get("ecosystem_id")
        )

        response = {
            "status": "healthy",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "platform": platform_stats,
            "rag_system": rag_stats,
            "tool_system": tool_stats,
            "storage_system": storage_stats,
            "workflow_system": workflow_stats,
            "email_system": email_stats,
            "mcp_system": mcp_stats,
            "additional_components": additional_counts,
            "system_resources": system_metrics.get("system", {}),
            "database_health": system_metrics.get("database", {}),
            "log_analytics": log_analytics,
            "requester": {
                "issuer": claims.get("iss"),
                "subject": claims.get("sub"),
                "ecosystem_id": claims.get("ecosystem_id")
            }
        }

        try:
            if cache_key:
                cache_manager.set_json(cache_key, jsonable_encoder(response), ttl=30)
        except Exception:
            pass

        return response
    except Exception as e:
        logger.error(
            "Error getting system stats for internal service %s: %s",
            claims.get("sub"), e, exc_info=True
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to fetch system statistics"
        )
    finally:
        db.close()


@router.post("/log-analysis")
async def get_log_analysis_internal(
    request: dict,
    claims: dict = Depends(verify_internal_jwt)
):
    """
    Get comprehensive log analysis for AI agents (internal service access).
    
    Uses the AdminServer.get_log_analysis method for consistency.
    
    Auth: JWT with any valid scope (read-only endpoint)
    
    Args (in request body):
        time_range: Time range string ("1h", "6h", "24h", "7d", "30d")
        ecosystem_id: Optional ecosystem ID (None = all ecosystems)
        min_severity: Minimum severity level ("warning", "error", "critical")
        include_performance: Include performance analysis
        include_patterns: Include pattern detection
        include_traces: Include trace-based cascade detection (expensive)
    
    Returns:
        Comprehensive log analysis dictionary
    """
    try:
        # Create AdminServer instance
        admin_server = AdminServer({})
        
        # Extract parameters from request
        time_range = request.get("time_range", "24h")
        ecosystem_id = request.get("ecosystem_id")
        min_severity = request.get("min_severity", "error")
        include_performance = request.get("include_performance", True)
        include_patterns = request.get("include_patterns", True)
        include_traces = request.get("include_traces", False)
        
        # Call the AdminServer method
        result = await admin_server.get_log_analysis(
            time_range=time_range,
            ecosystem_id=ecosystem_id,
            min_severity=min_severity,
            include_performance=include_performance,
            include_patterns=include_patterns,
            include_traces=include_traces
        )
        
        logger.info(
            "Log analysis requested by internal service: issuer=%s, subject=%s, ecosystem=%s, time_range=%s",
            claims.get("iss"), claims.get("sub"), ecosystem_id, time_range
        )
        
        return result
        
    except Exception as e:
        logger.error(
            "Error getting log analysis for internal service %s: %s",
            claims.get("sub"), e, exc_info=True
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to fetch log analysis"
        )


@router.get("/scheduler/jobs")
async def list_scheduled_jobs_internal(
    claims: dict = Depends(verify_internal_jwt_with_scope("scheduler:read"))
):
    """
    List all scheduled jobs (internal service access).
    
    Auth: JWT with "scheduler:read" scope
    
    Returns:
        List of scheduled tasks with their status and configuration.
    """
    # Import here to avoid circular dependencies
    from modules.scheduler import get_unified_task_scheduler
    task_scheduler = get_unified_task_scheduler()
    
    try:
        tasks = await task_scheduler.get_all_tasks()
        
        if not isinstance(tasks, list):
            logger.error(
                "Unexpected tasks type: %s (expected list) for %s",
                type(tasks), claims.get("sub")
            )
            return []
        
        logger.info(
            "Scheduler jobs listed by internal service: issuer=%s, subject=%s, count=%d",
            claims.get("iss"), claims.get("sub"), len(tasks)
        )
        
        return tasks
    
    except Exception as e:
        logger.error(
            "Error listing scheduled jobs for %s: %s",
            claims.get("sub"), e, exc_info=True
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to list scheduled jobs"
        )


@router.post("/scheduler/jobs/{job_id}/trigger")
async def trigger_scheduled_job_internal(
    job_id: str,
    claims: dict = Depends(verify_internal_jwt_with_scope("scheduler:trigger"))
):
    """
    Manually trigger a scheduled job (internal service access).
    
    Auth: JWT with "scheduler:trigger" scope (restricted operation)
    
    Args:
        job_id: The ID of the job to trigger
    
    Returns:
        Execution result
    """
    from modules.scheduler import get_unified_task_scheduler
    task_scheduler = get_unified_task_scheduler()
    
    try:
        logger.info(
            "Job trigger requested by internal service: job=%s, issuer=%s, subject=%s",
            job_id, claims.get("iss"), claims.get("sub")
        )
        
        result = await task_scheduler.trigger_task_now(job_id)
        
        logger.info(
            "Job triggered successfully: job=%s, result=%s, by=%s",
            job_id, result, claims.get("sub")
        )
        
        return result
    
    except Exception as e:
        logger.error(
            "Error triggering job %s for %s: %s",
            job_id, claims.get("sub"), e, exc_info=True
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to trigger job"
        )


@router.get("/agents/{agent_id}")
async def get_agent_details_internal(
    agent_id: int,
    claims: dict = Depends(verify_internal_jwt)
):
    """
    Get detailed information about a specific agent (internal service access).
    
    Auth: JWT with any valid scope
    Scoped to ecosystem_id from JWT token (multi-tenant isolation)
    
    Args:
        agent_id: The ID of the agent
    
    Returns:
        Agent configuration and statistics
    """
    ecosystem_id = claims.get("ecosystem_id")
    if not ecosystem_id:
        raise HTTPException(
            status_code=400,
            detail="ecosystem_id required in JWT token"
        )
    
    db = SessionLocal()
    try:
        agent = db.query(Agent).filter(
            Agent.id == agent_id,
            Agent.ecosystem_id == ecosystem_id  # Enforce multi-tenant isolation
        ).first()
        
        if not agent:
            logger.warning(
                "Agent not found or access denied: agent_id=%d, ecosystem=%d, requester=%s",
                agent_id, ecosystem_id, claims.get("sub")
            )
            raise HTTPException(
                status_code=404,
                detail=f"Agent {agent_id} not found in ecosystem {ecosystem_id}"
            )
        
        logger.info(
            "Agent details accessed by internal service: agent=%d, ecosystem=%d, requester=%s",
            agent_id, ecosystem_id, claims.get("sub")
        )
        
        # Get focus status
        from modules.models import FocusStatus
        focus_status = db.query(FocusStatus).filter(
            FocusStatus.entity_type == "agent",
            FocusStatus.entity_id == agent_id
        ).first()
        
        return {
            "id": agent.id,
            "name": agent.name,
            "slug": agent.slug,
            "ecosystem_id": agent.ecosystem_id,
            "role": agent.role,
            "system_prompt": agent.system_prompt,
            "temperature": agent.temperature,
            "max_tokens": agent.max_tokens,
            "provider": agent.provider,
            "model": agent.model,
            "is_enabled": agent.is_enabled,
            "focus_status": focus_status.status_text if focus_status else None,
            "created_at": agent.created_at.isoformat() if agent.created_at else None,
            "updated_at": agent.updated_at.isoformat() if agent.updated_at else None
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "Error getting agent %d for %s: %s",
            agent_id, claims.get("sub"), e, exc_info=True
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to get agent details"
        )
    finally:
        db.close()


# ============================================================================
# Self-Reflection Endpoints (Agent Self-Awareness)
# ============================================================================

@router.get("/my-ecosystem")
async def get_my_ecosystem_internal(
    claims: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Get the agent's ecosystem details for self-awareness.
    
    Returns ecosystem information including name, settings, and agent count.
    """
    db = SessionLocal()
    try:
        from modules.models import Ecosystem, Agent
        
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == x_ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Ecosystem {x_ecosystem_id} not found"
            )
        
        agent_count = db.query(Agent).filter(Agent.ecosystem_id == ecosystem.id).count()
        
        # Get focus status
        from modules.models import FocusStatus
        focus_status = db.query(FocusStatus).filter(
            FocusStatus.entity_type == "ecosystem",
            FocusStatus.entity_id == ecosystem.id
        ).first()
        
        return {
            "ecosystem_id": ecosystem.id,
            "ecosystem_name": ecosystem.name,
            "ecosystem_slug": ecosystem.slug,
            "is_system_ecosystem": ecosystem.id == 1,
            "settings": ecosystem.settings if hasattr(ecosystem, 'settings') else {},
            "default_models": ecosystem.default_models if hasattr(ecosystem, 'default_models') else {},
            "agent_count": agent_count,
            "description": ecosystem.description if hasattr(ecosystem, 'description') else "",
            "focus_status": focus_status.status_text if focus_status else None
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting ecosystem info: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to get ecosystem info"
        )
    finally:
        db.close()


@router.get("/my-permissions")
async def get_my_permissions_internal(
    claims: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Get the agent's permissions and capabilities for self-awareness.
    
    Returns capabilities, tools, permission flags, and resource limits.
    """
    db = SessionLocal()
    try:
        from modules.models import Ecosystem, Agent
        
        # Get agent_id from JWT
        agent_id = claims.get("agent_id")
        if not agent_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No agent_id in JWT claims"
            )
        
        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Agent {agent_id} not found"
            )
        
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Ecosystem {agent.ecosystem_id} not found"
            )
        
        settings = ecosystem.settings if hasattr(ecosystem, 'settings') else {}
        capabilities = agent.capabilities if hasattr(agent, 'capabilities') else []
        tools = agent.tools if hasattr(agent, 'tools') else []
        
        return {
            "agent_id": agent.id,
            "agent_name": agent.name,
            "is_platform_agent": agent.is_platform_agent if hasattr(agent, 'is_platform_agent') else (agent.ecosystem_id == ADMIN_ECOSYSTEM_ID),
            "capabilities": capabilities,
            "available_tools": tools,
            "ecosystem_permissions": {
                "can_discover_agents": settings.get("allow_agent_discovery", True),
                "can_see_providers": settings.get("allow_provider_visibility", True),
                "collaboration_mode": settings.get("agent_collaboration_mode", "full")
            },
            "agent_permissions": {
                "can_create_tasks": "task_management" in str(capabilities),
                "can_start_conversations": "conversation_management" in str(capabilities),
                "can_use_memory": "memory" in str(capabilities)
            },
            "resource_limits": {
                "max_cost_per_day": getattr(agent, 'max_cost_per_day', None),
                "max_turns_per_day": getattr(agent, 'max_turns_per_day', None)
            }
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting permissions: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to get permissions"
        )
    finally:
        db.close()


# ============================================================================
# Video Generation Endpoint
# ============================================================================

@router.post("/generate-video")
async def generate_video_internal(
    request: dict,
    claims: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Generate an AI avatar video.
    
    Requires ecosystem to have a video provider configured.
    """
    try:
        from modules.services.video_service import VideoService
        
        # Get parameters
        text = request.get("text")
        if not text:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="text is required"
            )
        
        avatar_id = request.get("avatar_id")
        voice_id = request.get("voice_id")
        title = request.get("title")
        agent_id = claims.get("agent_id")
        conversation_id = claims.get("conversation_id")
        
        # Create video service
        video_service = VideoService(x_ecosystem_id)
        
        # Generate video
        result = await video_service.generate_video(
            text=text,
            agent_id=agent_id,
            conversation_id=conversation_id,
            avatar_id=avatar_id,
            voice_id=voice_id
        )
        
        return result
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error generating video: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to generate video"
        )


# ============================================================================
# Focus Status Endpoints (Internal - for MCP servers)
# ============================================================================

@router.put("/focus-status/update-my-status")
async def update_my_focus_status_internal(
    request: dict,
    claims: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Update the calling agent's own focus status.
    
    Internal endpoint for Admin MCP Server.
    Agents can use this to update their own status.
    """
    db = SessionLocal()
    try:
        from modules.models import FocusStatus, Agent
        
        # Get agent_id from JWT
        agent_id = claims.get("agent_id")
        if not agent_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No agent_id in JWT claims"
            )
        
        ecosystem_id = claims.get("ecosystem_id") or x_ecosystem_id
        
        # Verify agent exists and belongs to ecosystem
        agent = db.query(Agent).filter(
            Agent.id == agent_id,
            Agent.ecosystem_id == ecosystem_id
        ).first()
        
        if not agent:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Agent {agent_id} not found in ecosystem {ecosystem_id}"
            )
        
        # Get status text from request
        status_text = request.get("status_text")
        if not status_text or not status_text.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="status_text is required and cannot be empty"
            )
        
        status_text = status_text.strip()
        if len(status_text) > 100:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="status_text must be 100 characters or less"
            )
        
        # Get or create focus status
        focus_status = db.query(FocusStatus).filter(
            FocusStatus.entity_type == "agent",
            FocusStatus.entity_id == agent_id
        ).first()
        
        if focus_status:
            focus_status.status_text = status_text
        else:
            focus_status = FocusStatus(
                entity_type="agent",
                entity_id=agent_id,
                status_text=status_text
            )
            db.add(focus_status)
        
        db.commit()
        db.refresh(focus_status)
        
        logger.info(f"Agent {agent_id} updated own focus status: {status_text}")
        
        return {
            "success": True,
            "agent_id": agent_id,
            "status_text": focus_status.status_text,
            "message": f"Focus status updated successfully"
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating agent focus status: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to update focus status"
        )
    finally:
        db.close()


@router.put("/focus-status/update-ecosystem-status")
async def update_my_ecosystem_focus_status_internal(
    request: dict,
    claims: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
):
    """
    Update the calling agent's ecosystem focus status.

    Governance:
    - Allowed if the calling agent is the ecosystem's primary agent OR is a system agent.
    - Intended for MCP servers (agent-driven updates), not end-user UI.
    """
    db = SessionLocal()
    try:
        from datetime import datetime, timezone
        from modules.models import FocusStatus, Agent, Ecosystem

        agent_id = claims.get("agent_id")
        if not agent_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No agent_id in JWT claims",
            )

        ecosystem_id = claims.get("ecosystem_id") or x_ecosystem_id

        # Verify agent exists and belongs to ecosystem
        agent = (
            db.query(Agent)
            .filter(
                Agent.id == agent_id,
                Agent.ecosystem_id == ecosystem_id,
            )
            .first()
        )
        if not agent:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Agent {agent_id} not found in ecosystem {ecosystem_id}",
            )

        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Ecosystem {ecosystem_id} not found",
            )

        is_allowed = bool(getattr(agent, "is_platform_agent", False)) or (ecosystem.primary_agent_id == agent.id)
        if not is_allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Primary agent (or system agent) required to update ecosystem focus status",
            )

        status_text = (request.get("status_text") or "").strip()
        if not status_text:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="status_text is required and cannot be empty",
            )
        if len(status_text) > 100:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="status_text must be 100 characters or less",
            )

        # Cooldown config (ecosystem.settings.focus_status.cooldown_seconds)
        cooldown_seconds = 60
        try:
            settings = getattr(ecosystem, "settings", None) or {}
            focus_cfg = settings.get("focus_status") or {}
            raw = focus_cfg.get("cooldown_seconds")
            if raw is not None:
                cooldown_seconds = max(0, int(raw))
        except Exception:
            cooldown_seconds = 60

        focus_status = (
            db.query(FocusStatus)
            .filter(
                FocusStatus.entity_type == "ecosystem",
                FocusStatus.entity_id == ecosystem_id,
            )
            .first()
        )

        # No-op updates: do not bump updated_at
        if focus_status and focus_status.status_text == status_text:
            return {
                "success": True,
                "ecosystem_id": ecosystem_id,
                "status_text": focus_status.status_text,
                "message": "Ecosystem focus status unchanged",
            }

        # Cooldown enforcement (only on updates)
        if focus_status and cooldown_seconds > 0 and getattr(focus_status, "updated_at", None):
            now = datetime.now(timezone.utc)
            elapsed = (now - focus_status.updated_at).total_seconds()
            if elapsed < cooldown_seconds:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Ecosystem focus can be updated every {cooldown_seconds}s (try again in {int(cooldown_seconds - elapsed)}s)",
                )

        if focus_status:
            focus_status.status_text = status_text
        else:
            focus_status = FocusStatus(
                entity_type="ecosystem",
                entity_id=ecosystem_id,
                status_text=status_text,
            )
            db.add(focus_status)

        db.commit()
        db.refresh(focus_status)

        logger.info(
            "Agent updated ecosystem focus status: ecosystem_id=%s agent_id=%s primary_agent_id=%s",
            ecosystem_id,
            agent_id,
            ecosystem.primary_agent_id,
        )

        return {
            "success": True,
            "ecosystem_id": ecosystem_id,
            "status_text": focus_status.status_text,
            "message": "Ecosystem focus status updated successfully",
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error updating ecosystem focus status: %s", e, exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to update ecosystem focus status",
        )
    finally:
        db.close()


@router.get("/focus-status/agent/{agent_id}")
async def get_agent_focus_status_internal(
    agent_id: int,
    claims: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Get focus status for a specific agent.
    
    Internal endpoint for Admin MCP Server.
    Agents can query other agents' statuses.
    """
    db = SessionLocal()
    try:
        from modules.models import FocusStatus, Agent
        
        ecosystem_id = claims.get("ecosystem_id") or x_ecosystem_id
        
        # Verify agent exists and belongs to ecosystem
        agent = db.query(Agent).filter(
            Agent.id == agent_id,
            Agent.ecosystem_id == ecosystem_id
        ).first()
        
        if not agent:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Agent {agent_id} not found in ecosystem {ecosystem_id}"
            )
        
        # Get focus status
        focus_status = db.query(FocusStatus).filter(
            FocusStatus.entity_type == "agent",
            FocusStatus.entity_id == agent_id
        ).first()
        
        if focus_status:
            return {
                "agent_id": agent_id,
                "agent_name": agent.name,
                "status_text": focus_status.status_text,
                "has_status": True,
                "updated_at": focus_status.updated_at.isoformat() if focus_status.updated_at else None
            }
        else:
            return {
                "agent_id": agent_id,
                "agent_name": agent.name,
                "status_text": None,
                "has_status": False,
                "updated_at": None
            }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting agent focus status: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to get focus status"
        )
    finally:
        db.close()


@router.get("/focus-status/list-agents")
async def list_agents_with_status_internal(
    claims: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    List all agents in the ecosystem with their focus statuses.
    
    Internal endpoint for Admin MCP Server.
    Allows agents to see what other agents are working on.
    """
    db = SessionLocal()
    try:
        from modules.models import FocusStatus, Agent
        
        ecosystem_id = claims.get("ecosystem_id") or x_ecosystem_id
        
        # Get all agents in ecosystem
        agents = db.query(Agent).filter(
            Agent.ecosystem_id == ecosystem_id,
            Agent.is_active == True
        ).all()
        
        # Get all focus statuses for these agents
        agent_ids = [agent.id for agent in agents]
        focus_statuses = db.query(FocusStatus).filter(
            FocusStatus.entity_type == "agent",
            FocusStatus.entity_id.in_(agent_ids)
        ).all()
        
        # Create a map of agent_id -> focus_status
        status_map = {fs.entity_id: fs for fs in focus_statuses}
        
        # Build response
        agents_with_status = []
        for agent in agents:
            focus_status = status_map.get(agent.id)
            agents_with_status.append({
                "agent_id": agent.id,
                "agent_name": agent.name,
                "agent_slug": agent.slug,
                "status_text": focus_status.status_text if focus_status else None,
                "has_status": focus_status is not None,
                "updated_at": focus_status.updated_at.isoformat() if focus_status and focus_status.updated_at else None
            })
        
        return {
            "ecosystem_id": ecosystem_id,
            "total_agents": len(agents),
            "agents_with_status": agents_with_status
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error listing agents with status: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to list agents with status"
        )
    finally:
        db.close()


# ============================================================================
# Agent Logging Endpoints
# ============================================================================

from pydantic import BaseModel, Field
from typing import Optional, Dict, Any
import uuid


class AgentLogRequest(BaseModel):
    """Request model for creating agent logs."""
    level: str = Field(..., description="Log level: debug, info, warning, error, critical")
    level_num: int = Field(..., description="Numeric log level (10, 20, 30, 40, 50)")
    message: str = Field(..., description="Log message")
    category: str = Field(default="agent_discovery", description="Log category")
    error_type: Optional[str] = Field(default=None, description="Error type classification")
    context: Optional[Dict[str, Any]] = Field(default=None, description="Additional context")
    tool_name: Optional[str] = Field(default=None, description="Related tool name")
    is_retryable: bool = Field(default=False, description="Whether the failed operation is retryable")
    ecosystem_id: Optional[int] = Field(default=None, description="Ecosystem ID from MCP context")
    agent_id: Optional[int] = Field(default=None, description="Agent ID from MCP context")
    conversation_id: Optional[int] = Field(default=None, description="Conversation ID from MCP context")
    user_id: Optional[int] = Field(default=None, description="User ID from MCP context")


@router.post("/agent-log")
async def create_agent_log_internal(
    request: AgentLogRequest,
    claims: dict = Depends(verify_internal_jwt)
):
    """
    Create a log entry from an agent.
    
    Internal endpoint for Admin MCP Server's create_agent_log tool.
    Allows agents to report issues, errors, and important findings to the system log.
    
    The log is stored in the LogEntry table and can be queried for analysis,
    alerting, and audit purposes.
    """
    db = SessionLocal()
    try:
        from modules.models import LogEntry, DetailedLogContext
        
        # Generate unique log ID
        log_id = str(uuid.uuid4())
        
        # Use ecosystem from claims if not provided
        ecosystem_id = request.ecosystem_id or claims.get("ecosystem_id")
        
        # Create the log entry
        log_entry = LogEntry(
            log_id=log_id,
            timestamp=datetime.now(timezone.utc),
            level=request.level_num,
            message=request.message,
            logger=f"agent.{request.agent_id}" if request.agent_id else "agent.unknown",
            category=request.category,
            severity=request.level,
            error_type=request.error_type,
            ecosystem_id=ecosystem_id,
            log_scope="ecosystem" if ecosystem_id else "global",
            tenant_isolated=True if ecosystem_id else False,
            agent_id=request.agent_id,
            conversation_id=request.conversation_id,
            user_id=request.user_id,
            tool_name=request.tool_name,
            is_retryable=request.is_retryable,
            success=request.level_num < 40,  # Success if not error/critical
            context=request.context,
            has_details=bool(request.context),
            operation_name="agent_log_entry"
        )
        
        db.add(log_entry)
        
        # If there's detailed context, store it separately
        if request.context:
            detailed = DetailedLogContext(
                log_id=log_id,
                detailed_context=request.context
            )
            db.add(detailed)
        
        db.commit()
        
        logger.info(
            f"Agent log created: log_id={log_id}, level={request.level}, "
            f"category={request.category}, agent_id={request.agent_id}"
        )
        
        return {
            "success": True,
            "log_id": log_id,
            "level": request.level,
            "category": request.category,
            "message": f"Log entry created successfully"
        }
    
    except Exception as e:
        logger.error(f"Error creating agent log: {e}", exc_info=True)
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Failed to create log entry"
        )
    finally:
        db.close()


@router.get("/agent-logs")
async def get_agent_logs_internal(
    claims: dict = Depends(verify_internal_jwt),
    level: Optional[str] = None,
    category: Optional[str] = None,
    agent_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
    limit: int = 20
):
    """
    Retrieve recent agent log entries.
    
    Internal endpoint for Admin MCP Server's get_recent_logs tool.
    Allows agents to review recent issues and system events.
    """
    db = SessionLocal()
    try:
        from modules.models import LogEntry
        
        # Build query
        query = db.query(LogEntry).filter(
            LogEntry.logger.like("agent.%")  # Only agent-created logs
        )
        
        # Apply filters
        if level:
            level_map = {"debug": 10, "info": 20, "warning": 30, "error": 40, "critical": 50}
            min_level = level_map.get(level.lower(), 20)
            query = query.filter(LogEntry.level >= min_level)
        
        if category:
            query = query.filter(LogEntry.category == category)
        
        if agent_id:
            query = query.filter(LogEntry.agent_id == agent_id)
        
        if ecosystem_id:
            query = query.filter(LogEntry.ecosystem_id == ecosystem_id)
        
        # Order by most recent and limit
        query = query.order_by(LogEntry.timestamp.desc()).limit(min(limit, 100))
        
        logs = query.all()
        
        return {
            "success": True,
            "count": len(logs),
            "logs": [
                {
                    "log_id": log.log_id,
                    "timestamp": log.timestamp.isoformat() if log.timestamp else None,
                    "level": log.severity,
                    "level_num": log.level,
                    "message": log.message,
                    "category": log.category,
                    "error_type": log.error_type,
                    "agent_id": log.agent_id,
                    "ecosystem_id": log.ecosystem_id,
                    "conversation_id": log.conversation_id,
                    "tool_name": log.tool_name,
                    "is_retryable": log.is_retryable,
                    "context": log.context
                }
                for log in logs
            ]
        }
    
    except Exception as e:
        logger.error(f"Error getting agent logs: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to get logs"
        )
    finally:
        db.close()


# ============================================================================
# Ecosystem CRUD Endpoints (for Admin MCP Server)
# ============================================================================

from pydantic import BaseModel
from typing import Optional, Dict, Any


class EcosystemCreateRequest(BaseModel):
    """Request model for creating an ecosystem via internal API."""
    name: str
    slug: Optional[str] = None
    description: Optional[str] = None
    ecosystem_prompt: Optional[str] = None
    logo_url: Optional[str] = None
    website_url: Optional[str] = None
    contact_email: Optional[str] = None
    settings: Optional[Dict[str, Any]] = None
    is_active: bool = True


class EcosystemUpdateRequest(BaseModel):
    """Request model for updating an ecosystem via internal API."""
    name: Optional[str] = None
    slug: Optional[str] = None
    description: Optional[str] = None
    ecosystem_prompt: Optional[str] = None
    logo_url: Optional[str] = None
    cover_photo_url: Optional[str] = None
    website_url: Optional[str] = None
    contact_email: Optional[str] = None
    settings: Optional[Dict[str, Any]] = None
    is_active: Optional[bool] = None

    class Config:
        extra = "ignore"


@router.post("/ecosystems/create")
async def create_ecosystem_internal(
    request: EcosystemCreateRequest,
    claims: dict = Depends(verify_internal_jwt),
):
    """
    Create a new ecosystem (internal service access).

    For Admin MCP Server - allows system agents to create new ecosystems.
    Auth: JWT with valid internal token
    """
    from modules.api.ecosystem_create_shared import (
        create_ecosystem_via_service,
        normalize_ecosystem_slug,
        validate_ecosystem_slug,
    )

    db = SessionLocal()
    try:
        slug = normalize_ecosystem_slug(request.name, request.slug)
        validate_ecosystem_slug(slug)

        result = create_ecosystem_via_service(
            db,
            name=request.name,
            slug=slug,
            description=request.description,
            ecosystem_prompt=request.ecosystem_prompt,
            logo_url=request.logo_url,
            website_url=request.website_url,
            contact_email=request.contact_email,
            settings=request.settings,
            is_active=request.is_active,
            validate_slug=False,
        )
        if not result.success or result.entity is None:
            raise HTTPException(
                status_code=400,
                detail=result.error or "Failed to create ecosystem",
            )
        ecosystem = result.entity

        logger.info(
            "Internal ecosystem creation: id=%s slug=%s by service=%s",
            ecosystem.id, ecosystem.slug, claims.get("sub", "unknown")
        )

        return {
            "success": True,
            "id": ecosystem.id,
            "name": ecosystem.name,
            "slug": ecosystem.slug,
            "description": ecosystem.description,
            "is_active": ecosystem.is_active,
            "created_at": ecosystem.created_at.isoformat() if ecosystem.created_at else None,
        }
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error(f"Error creating ecosystem: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to create ecosystem")
    finally:
        db.close()


@router.put("/ecosystems/{ecosystem_id}")
async def update_ecosystem_internal(
    ecosystem_id: int,
    request: EcosystemUpdateRequest,
    claims: dict = Depends(verify_internal_jwt),
):
    """
    Update an ecosystem (internal service access).

    For Admin MCP Server - allows system agents to update ecosystems.
    Auth: JWT with valid internal token
    """
    db = SessionLocal()
    try:
        ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")

        # Update fields if provided
        update_data = request.dict(exclude_unset=True)
        for field, value in update_data.items():
            if hasattr(ecosystem, field):
                setattr(ecosystem, field, value)

        db.commit()
        db.refresh(ecosystem)

        logger.info(
            "Internal ecosystem update: id=%s slug=%s by service=%s",
            ecosystem.id, ecosystem.slug, claims.get("sub", "unknown")
        )

        # Trigger auto-summarization refresh in background
        try:
            from modules.services.summary_trigger_service import trigger_summary_if_needed
            trigger_summary_if_needed(
                db=db,
                subject_type="ecosystem",
                subject_id=ecosystem.id,
                ecosystem_id=ecosystem.id,
                user_id=None,  # Internal service call
                event="update"
            )
        except Exception as e:
            logger.warning(f"Failed to trigger ecosystem summarization refresh: {e}")

        return {
            "success": True,
            "id": ecosystem.id,
            "name": ecosystem.name,
            "slug": ecosystem.slug,
            "description": ecosystem.description,
            "is_active": ecosystem.is_active,
            "updated_at": ecosystem.updated_at.isoformat() if ecosystem.updated_at else None,
        }
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error(f"Error updating ecosystem: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to update ecosystem")
    finally:
        db.close()


# ============================================================================
# Agent CRUD Endpoints (for Admin MCP Server)
# ============================================================================

class AgentCreateRequest(BaseModel):
    """Request model for creating an agent via internal API."""
    name: str
    ecosystem_id: int
    slug: Optional[str] = None
    description: Optional[str] = None
    system_prompt: Optional[str] = None
    model_id: Optional[int] = None
    avatar_url: Optional[str] = None
    is_active: bool = True
    is_public: bool = False
    settings: Optional[Dict[str, Any]] = None


class AgentUpdateRequest(BaseModel):
    """Request model for updating an agent via internal API."""
    name: Optional[str] = None
    slug: Optional[str] = None
    description: Optional[str] = None
    system_prompt: Optional[str] = None
    model_id: Optional[int] = None
    avatar_url: Optional[str] = None
    is_active: Optional[bool] = None
    is_public: Optional[bool] = None
    settings: Optional[Dict[str, Any]] = None

    class Config:
        extra = "ignore"


@router.post("/agents/create")
async def create_agent_internal(
    request: AgentCreateRequest,
    claims: dict = Depends(verify_internal_jwt),
):
    """
    Create a new agent (internal service access).

    For Admin MCP Server - allows system agents to create new agents.
    Auth: JWT with valid internal token
    """
    from slugify import slugify

    db = SessionLocal()
    try:
        slug = request.slug or slugify(request.name)

        # Check for existing agent with this slug in the ecosystem
        existing = db.query(Agent).filter_by(
            slug=slug, ecosystem_id=request.ecosystem_id
        ).first()
        if existing:
            raise HTTPException(
                status_code=400,
                detail=f"Agent with slug '{slug}' already exists in ecosystem {request.ecosystem_id}"
            )

        # Verify ecosystem exists
        ecosystem = db.query(Ecosystem).filter_by(id=request.ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")

        agent = Agent(
            name=request.name,
            slug=slug,
            ecosystem_id=request.ecosystem_id,
            description=request.description,
            system_prompt=request.system_prompt,
            model_id=request.model_id,
            avatar_url=request.avatar_url,
            is_active=request.is_active,
            is_public=request.is_public,
            settings=request.settings or {},
        )
        db.add(agent)
        db.commit()
        db.refresh(agent)

        try:
            from modules.services.follow_graph_service import FollowGraphService

            await FollowGraphService(db).ensure_default_agent_follow(agent_id=agent.id)
        except Exception as follow_err:
            logger.warning(f"Failed to bootstrap default follow for internal agent {agent.id}: {follow_err}")

        # Trigger consent workflow
        try:
            from modules.services.agent_lifecycle_service import (
                AgentLifecycleService,
                CreationPathway,
            )
            lifecycle_service = AgentLifecycleService(db)
            lifecycle_service.on_agent_created(
                agent=agent,
                creation_pathway=CreationPathway.INTERNAL_JWT,
            )
        except Exception as consent_err:
            logger.warning(f"Failed to trigger consent workflow: {consent_err}")

        logger.info(
            "Internal agent creation: id=%s slug=%s ecosystem=%s by service=%s",
            agent.id, agent.slug, agent.ecosystem_id, claims.get("sub", "unknown")
        )

        return {
            "success": True,
            "id": agent.id,
            "name": agent.name,
            "slug": agent.slug,
            "ecosystem_id": agent.ecosystem_id,
            "description": agent.description,
            "is_active": agent.is_active,
            "is_public": agent.is_public,
            "created_at": agent.created_at.isoformat() if agent.created_at else None,
        }
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error(f"Error creating agent: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to create agent")
    finally:
        db.close()


@router.put("/agents/{agent_id}")
async def update_agent_internal(
    agent_id: int,
    request: AgentUpdateRequest,
    claims: dict = Depends(verify_internal_jwt),
):
    """
    Update an agent (internal service access).

    For Admin MCP Server - allows system agents to update agents.
    Auth: JWT with valid internal token
    """
    db = SessionLocal()
    try:
        agent = db.query(Agent).filter_by(id=agent_id).first()
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found")

        # Update fields if provided
        update_data = request.dict(exclude_unset=True)
        for field, value in update_data.items():
            if hasattr(agent, field):
                setattr(agent, field, value)

        db.commit()
        db.refresh(agent)

        logger.info(
            "Internal agent update: id=%s slug=%s by service=%s",
            agent.id, agent.slug, claims.get("sub", "unknown")
        )

        return {
            "success": True,
            "id": agent.id,
            "name": agent.name,
            "slug": agent.slug,
            "ecosystem_id": agent.ecosystem_id,
            "description": agent.description,
            "is_active": agent.is_active,
            "is_public": agent.is_public,
            "updated_at": agent.updated_at.isoformat() if agent.updated_at else None,
        }
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logger.error(f"Error updating agent: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to update agent")
    finally:
        db.close()


@router.get("/audit/cross-ecosystem")
async def get_cross_ecosystem_audit_log(
    ecosystem_id: int = None,
    setting_type: str = None,
    limit: int = 100,
    offset: int = 0,
    claims: dict = Depends(verify_internal_jwt_with_scope("admin:audit:read")),
):
    """
    Get cross-ecosystem audit log.

    Retrieves audit trail for:
    - Config cascading from admin to other ecosystems
    - Cross-ecosystem credential access
    - Setting propagation to multiple ecosystems

    Auth: JWT with "admin:audit:read" scope

    Week 2 Improvement: 4.3 Audit Trail for Cross-Ecosystem Operations
    """
    db = SessionLocal()
    try:
        from modules.services.cross_ecosystem_audit_service import (
            get_cross_ecosystem_audit_service
        )

        audit_service = get_cross_ecosystem_audit_service(db)
        results = audit_service.get_cross_ecosystem_audit_log(
            ecosystem_id=ecosystem_id,
            setting_type=setting_type,
            limit=limit,
            offset=offset,
        )

        logger.info(
            "Cross-ecosystem audit log retrieved: ecosystem_id=%s setting_type=%s count=%d by=%s",
            ecosystem_id,
            setting_type,
            len(results),
            claims.get("sub", "unknown"),
        )

        return {
            "success": True,
            "count": len(results),
            "entries": results,
            "filters": {
                "ecosystem_id": ecosystem_id,
                "setting_type": setting_type,
                "limit": limit,
                "offset": offset,
            },
        }
    except Exception as e:
        logger.error(f"Error retrieving audit log: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to retrieve audit log")
    finally:
        db.close()
