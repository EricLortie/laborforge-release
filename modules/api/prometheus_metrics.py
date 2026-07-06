"""
Prometheus Metrics API Endpoints

Provides JSON API for querying Prometheus metrics collected by the platform.
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from typing import Optional, Dict, Any, List
from datetime import datetime, timezone
from prometheus_client import REGISTRY
from sqlalchemy.orm import Session

from modules.api.auth import current_active_user, get_current_superuser
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.database import get_db
from modules.models import Ecosystem, User
from modules.log_handlers_utils import get_logger

router = APIRouter(prefix="/metrics", tags=["metrics"])
logger = get_logger("prometheus_metrics_api")


def parse_prometheus_metrics() -> Dict[str, Any]:
    """
    Parse Prometheus metrics from REGISTRY and convert to JSON format.
    
    Returns:
        Dictionary with metrics organized by type (counters, histograms, summaries)
    """
    metrics = {
        "counters": [],
        "histograms": [],
        "summaries": [],
        "timestamp": datetime.now(timezone.utc).isoformat()
    }
    
    try:
        # Get metrics families from registry
        for family in REGISTRY.collect():
            metric_type = family.type
            metric_name = family.name
            metric_help = family.documentation
            
            # Process samples
            for sample in family.samples:
                sample_name = sample.name
                labels = sample.labels or {}
                value = sample.value
                
                metric_data = {
                    "name": metric_name,
                    "full_name": sample_name,
                    "help": metric_help,
                    "labels": labels,
                    "value": value
                }
                
                # Categorize by type
                if metric_type == "counter":
                    metrics["counters"].append(metric_data)
                elif metric_type == "histogram":
                    metrics["histograms"].append(metric_data)
                elif metric_type == "summary":
                    metrics["summaries"].append(metric_data)
    
    except Exception as e:
        logger.error(f"Error parsing Prometheus metrics: {e}", exc_info=True)
    
    return metrics


def aggregate_llm_metrics(metrics: Dict[str, Any]) -> Dict[str, Any]:
    """Aggregate LLM-related metrics."""
    llm_requests = {}
    llm_latency = {}
    
    for metric in metrics["counters"]:
        if metric["name"] == "lf_llm_requests_total":
            ecosystem_id = metric["labels"].get("ecosystem_id", "unknown")
            provider = metric["labels"].get("provider", "unknown")
            model = metric["labels"].get("model", "unknown")
            status = metric["labels"].get("status", "unknown")
            
            key = f"{ecosystem_id}:{provider}:{model}"
            if key not in llm_requests:
                llm_requests[key] = {
                    "ecosystem_id": ecosystem_id,
                    "provider": provider,
                    "model": model,
                    "total": 0,
                    "ok": 0,
                    "error": 0
                }
            
            llm_requests[key]["total"] += metric["value"]
            if status == "ok":
                llm_requests[key]["ok"] += metric["value"]
            elif status == "error":
                llm_requests[key]["error"] += metric["value"]
    
    for metric in metrics["histograms"]:
        if metric["name"] == "lf_llm_latency_seconds":
            if "_sum" in metric["full_name"]:
                ecosystem_id = metric["labels"].get("ecosystem_id", "unknown")
                provider = metric["labels"].get("provider", "unknown")
                model = metric["labels"].get("model", "unknown")
                
                key = f"{ecosystem_id}:{provider}:{model}"
                if key not in llm_latency:
                    llm_latency[key] = {
                        "ecosystem_id": ecosystem_id,
                        "provider": provider,
                        "model": model,
                        "total_seconds": 0,
                        "count": 0,
                        "avg_latency_ms": 0
                    }
                
                llm_latency[key]["total_seconds"] = metric["value"]
            
            elif "_count" in metric["full_name"]:
                ecosystem_id = metric["labels"].get("ecosystem_id", "unknown")
                provider = metric["labels"].get("provider", "unknown")
                model = metric["labels"].get("model", "unknown")
                
                key = f"{ecosystem_id}:{provider}:{model}"
                if key in llm_latency:
                    llm_latency[key]["count"] = metric["value"]
                    if metric["value"] > 0:
                        llm_latency[key]["avg_latency_ms"] = (
                            llm_latency[key]["total_seconds"] / metric["value"] * 1000
                        )
    
    return {
        "requests": list(llm_requests.values()),
        "latency": list(llm_latency.values())
    }


def aggregate_tool_metrics(metrics: Dict[str, Any]) -> Dict[str, Any]:
    """Aggregate tool-related metrics."""
    tool_calls = {}
    tool_latency = {}
    
    for metric in metrics["counters"]:
        if metric["name"] == "lf_tool_calls_total":
            ecosystem_id = metric["labels"].get("ecosystem_id", "unknown")
            tool_name = metric["labels"].get("tool_name", "unknown")
            status = metric["labels"].get("status", "unknown")
            
            key = f"{ecosystem_id}:{tool_name}"
            if key not in tool_calls:
                tool_calls[key] = {
                    "ecosystem_id": ecosystem_id,
                    "tool_name": tool_name,
                    "total": 0,
                    "ok": 0,
                    "error": 0
                }
            
            tool_calls[key]["total"] += metric["value"]
            if status == "ok":
                tool_calls[key]["ok"] += metric["value"]
            elif status == "error":
                tool_calls[key]["error"] += metric["value"]
    
    for metric in metrics["histograms"]:
        if metric["name"] == "lf_tool_latency_seconds":
            if "_sum" in metric["full_name"]:
                ecosystem_id = metric["labels"].get("ecosystem_id", "unknown")
                tool_name = metric["labels"].get("tool_name", "unknown")
                
                key = f"{ecosystem_id}:{tool_name}"
                if key not in tool_latency:
                    tool_latency[key] = {
                        "ecosystem_id": ecosystem_id,
                        "tool_name": tool_name,
                        "total_seconds": 0,
                        "count": 0,
                        "avg_latency_ms": 0
                    }
                
                tool_latency[key]["total_seconds"] = metric["value"]
            
            elif "_count" in metric["full_name"]:
                ecosystem_id = metric["labels"].get("ecosystem_id", "unknown")
                tool_name = metric["labels"].get("tool_name", "unknown")
                
                key = f"{ecosystem_id}:{tool_name}"
                if key in tool_latency:
                    tool_latency[key]["count"] = metric["value"]
                    if metric["value"] > 0:
                        tool_latency[key]["avg_latency_ms"] = (
                            tool_latency[key]["total_seconds"] / metric["value"] * 1000
                        )
    
    return {
        "calls": list(tool_calls.values()),
        "latency": list(tool_latency.values())
    }


def aggregate_agent_metrics(metrics: Dict[str, Any]) -> Dict[str, Any]:
    """Aggregate agent-related metrics."""
    agent_runs = {}
    agent_latency = {}
    
    for metric in metrics["counters"]:
        if metric["name"] == "lf_agent_runs_total":
            ecosystem_id = metric["labels"].get("ecosystem_id", "unknown")
            status = metric["labels"].get("status", "unknown")
            
            if ecosystem_id not in agent_runs:
                agent_runs[ecosystem_id] = {
                    "ecosystem_id": ecosystem_id,
                    "total": 0,
                    "ok": 0,
                    "error": 0
                }
            
            agent_runs[ecosystem_id]["total"] += metric["value"]
            if status == "ok":
                agent_runs[ecosystem_id]["ok"] += metric["value"]
            elif status == "error":
                agent_runs[ecosystem_id]["error"] += metric["value"]
    
    for metric in metrics["histograms"]:
        if metric["name"] == "lf_agent_latency_seconds":
            if "_sum" in metric["full_name"]:
                ecosystem_id = metric["labels"].get("ecosystem_id", "unknown")
                
                if ecosystem_id not in agent_latency:
                    agent_latency[ecosystem_id] = {
                        "ecosystem_id": ecosystem_id,
                        "total_seconds": 0,
                        "count": 0,
                        "avg_latency_ms": 0
                    }
                
                agent_latency[ecosystem_id]["total_seconds"] = metric["value"]
            
            elif "_count" in metric["full_name"]:
                ecosystem_id = metric["labels"].get("ecosystem_id", "unknown")
                
                if ecosystem_id in agent_latency:
                    agent_latency[ecosystem_id]["count"] = metric["value"]
                    if metric["value"] > 0:
                        agent_latency[ecosystem_id]["avg_latency_ms"] = (
                            agent_latency[ecosystem_id]["total_seconds"] / metric["value"] * 1000
                        )
    
    return {
        "runs": list(agent_runs.values()),
        "latency": list(agent_latency.values())
    }


@router.get("/summary")
async def get_metrics_summary(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Get summary of Prometheus metrics.
    
    Returns aggregated metrics for LLM, tools, and agents.
    """
    try:
        if ecosystem_id is not None:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                raise HTTPException(status_code=404, detail="Ecosystem not found")
            require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

        # Parse raw metrics
        raw_metrics = parse_prometheus_metrics()
        
        # Aggregate by category
        llm_metrics = aggregate_llm_metrics(raw_metrics)
        tool_metrics = aggregate_tool_metrics(raw_metrics)
        agent_metrics = aggregate_agent_metrics(raw_metrics)
        
        # Filter by ecosystem if requested
        if ecosystem_id is not None:
            ecosystem_str = str(ecosystem_id)
            
            llm_metrics["requests"] = [m for m in llm_metrics["requests"] if m["ecosystem_id"] == ecosystem_str]
            llm_metrics["latency"] = [m for m in llm_metrics["latency"] if m["ecosystem_id"] == ecosystem_str]
            
            tool_metrics["calls"] = [m for m in tool_metrics["calls"] if m["ecosystem_id"] == ecosystem_str]
            tool_metrics["latency"] = [m for m in tool_metrics["latency"] if m["ecosystem_id"] == ecosystem_str]
            
            agent_metrics["runs"] = [m for m in agent_metrics["runs"] if m["ecosystem_id"] == ecosystem_str]
            agent_metrics["latency"] = [m for m in agent_metrics["latency"] if m["ecosystem_id"] == ecosystem_str]
        
        return {
            "success": True,
            "data": {
                "llm": llm_metrics,
                "tools": tool_metrics,
                "agents": agent_metrics
            },
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
    except Exception as e:
        logger.error(f"Error getting metrics summary: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "timestamp": datetime.now(timezone.utc).isoformat()
        }


@router.get("/raw")
async def get_raw_metrics(
    user: User = Depends(get_current_superuser)
):
    """
    Get raw Prometheus metrics.
    
    Returns all metrics in JSON format. Superuser only.
    """
    try:
        metrics = parse_prometheus_metrics()
        
        return {
            "success": True,
            "data": metrics,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
    except Exception as e:
        logger.error(f"Error getting raw metrics: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "timestamp": datetime.now(timezone.utc).isoformat()
        }


@router.get("/llm-priority-stats")
async def get_llm_priority_stats(
    user: User = Depends(current_active_user)
):
    """
    Get LLM priority queue statistics.
    
    Returns real-time metrics for the priority-based LLM concurrency system:
    - Queue depths by priority level (CRITICAL, HIGH, NORMAL, LOW, DEFERRED)
    - Active/completed request counts
    - Wait time statistics
    - Slot allocation and availability
    
    This endpoint helps diagnose performance issues and understand how
    interactive chat (CRITICAL) competes with background tasks (LOW).
    
    Returns:
        Dict with queue stats, slot allocation, and wait times
    """
    try:
        from modules.providers.priority_llm_manager import get_priority_llm_metrics
        
        metrics = get_priority_llm_metrics()
        
        return {
            "success": True,
            "data": metrics,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "description": {
                "queues": "Per-priority statistics (queued, active, completed, wait times)",
                "slots": "Total slot allocation and availability",
                "config": "Current priority configuration (percentages, preemption)",
                "priority_levels": {
                    "critical": "Interactive chat (users waiting) - highest priority",
                    "high": "Time-sensitive automation (email responses)",
                    "normal": "Scheduled tasks, agent check-ins",
                    "low": "Background processing (RAG, memory extraction)",
                    "deferred": "Analytics, can wait indefinitely"
                }
            }
        }
        
    except Exception as e:
        logger.error(f"Error getting LLM priority stats: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "timestamp": datetime.now(timezone.utc).isoformat()
        }


@router.get("/concurrency-config")
async def get_concurrency_config_info(
    user: User = Depends(current_active_user)
):
    """
    Get current concurrency configuration.

    Returns the active concurrency profile and limits for all subsystems:
    - LLM semaphore limit
    - LangGraph max concurrency
    - Conversation max concurrent
    - Embedding max concurrent
    - Scheduler max concurrent jobs

    Returns:
        Dict with concurrency configuration
    """
    try:
        from modules.concurrency_config import get_concurrency_config

        config = get_concurrency_config()

        return {
            "success": True,
            "data": {
                "profile_name": config.profile_name,
                "llm_semaphore_limit": config.llm_semaphore_limit,
                "langgraph_max_concurrency": config.langgraph_max_concurrency,
                "conversation_max_concurrent": config.conversation_max_concurrent,
                "embedding_max_concurrent": config.embedding_max_concurrent,
                "scheduler_max_concurrent_jobs": config.scheduler_max_concurrent_jobs,
            },
            "profiles": {
                "conservative": "For local Ollama with large models (30B+). Very limited concurrency.",
                "balanced": "For local Ollama with medium models (7B-14B).",
                "aggressive": "For local Ollama with small models (1B-3B). Higher concurrency.",
                "cloud": "For cloud LLM providers. High concurrency."
            },
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

    except Exception as e:
        logger.error(f"Error getting concurrency config: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "timestamp": datetime.now(timezone.utc).isoformat()
        }


@router.get("/genai-observability")
async def get_genai_observability(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem ID"),
    time_range: str = Query("7d", description="Time range (7d, 30d, 90d)"),
    auth_db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Get GenAI observability metrics following OpenTelemetry semantic conventions.

    Returns comprehensive AI/LLM observability data including:
    - Token usage by provider and model (gen_ai.usage.*)
    - Cost attribution by agent (laborforge.*)
    - Request latency statistics
    - Error rates and types

    This endpoint aligns with OpenTelemetry GenAI semantic conventions:
    https://opentelemetry.io/docs/specs/semconv/gen-ai/

    Returns:
        Dict with observability metrics following GenAI conventions
    """
    if ecosystem_id is not None:
        ecosystem = auth_db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")
        require_ecosystem_membership_or_superuser(auth_db, user, ecosystem_id)

    try:
        from modules.database import SessionLocal
        from modules.services.dashboard_costs_service import DashboardCostsService
        from modules.models import Message, Conversation, Agent
        from sqlalchemy import func, Float, cast
        from datetime import timedelta, timezone

        # Parse time range
        range_mapping = {"7d": 7, "30d": 30, "90d": 90}
        days = range_mapping.get(time_range, 7)

        db = SessionLocal()
        try:
            start_time = datetime.now(timezone.utc) - timedelta(days=days)

            # Determine scope
            scope = "ecosystem" if ecosystem_id else "platform"

            # Get cost data via existing service
            cost_service = DashboardCostsService(db)
            costs = cost_service.get_costs(
                scope=scope,
                ecosystem_id=ecosystem_id,
                time_range=time_range,
            )

            # Query token usage by provider/model
            token_query = (
                db.query(
                    func.coalesce(Message.provider_used, "unknown").label("provider"),
                    func.coalesce(Message.model_used, "unknown").label("model"),
                    func.sum(func.coalesce(Message.input_tokens, cast(Message.tokens_used * 0.7, Float))).label("input_tokens"),
                    func.sum(func.coalesce(Message.output_tokens, cast(Message.tokens_used * 0.3, Float))).label("output_tokens"),
                    func.count(Message.id).label("request_count"),
                    func.avg(Message.response_time_ms).label("avg_latency_ms"),
                )
                .join(Conversation, Message.conversation_id == Conversation.id)
                .filter(
                    Message.created_at >= start_time,
                    Message.tokens_used.isnot(None),
                    Message.tokens_used > 0,
                )
            )

            if ecosystem_id:
                token_query = token_query.filter(Conversation.ecosystem_id == ecosystem_id)

            token_results = token_query.group_by(Message.provider_used, Message.model_used).all()

            # Format token data with GenAI semantic convention naming
            models_usage = []
            for row in token_results:
                input_tokens = int(row.input_tokens or 0)
                output_tokens = int(row.output_tokens or 0)
                models_usage.append({
                    "gen_ai.system": row.provider,
                    "gen_ai.request.model": row.model,
                    "gen_ai.usage.input_tokens": input_tokens,
                    "gen_ai.usage.output_tokens": output_tokens,
                    "gen_ai.usage.total_tokens": input_tokens + output_tokens,
                    "laborforge.request_count": int(row.request_count or 0),
                    "laborforge.avg_latency_ms": round(float(row.avg_latency_ms or 0), 2),
                })

            # Query agent-level token usage
            agent_query = (
                db.query(
                    Agent.slug.label("agent_slug"),
                    Agent.name.label("agent_name"),
                    func.sum(func.coalesce(Message.input_tokens, cast(Message.tokens_used * 0.7, Float))).label("input_tokens"),
                    func.sum(func.coalesce(Message.output_tokens, cast(Message.tokens_used * 0.3, Float))).label("output_tokens"),
                    func.count(Message.id).label("message_count"),
                    func.count(func.distinct(Conversation.id)).label("conversation_count"),
                )
                .join(Conversation, Message.conversation_id == Conversation.id)
                .join(Agent, Conversation.agent_id == Agent.id)
                .filter(
                    Message.created_at >= start_time,
                    Message.tokens_used.isnot(None),
                    Message.tokens_used > 0,
                    Conversation.agent_id.isnot(None),
                )
            )

            if ecosystem_id:
                agent_query = agent_query.filter(Conversation.ecosystem_id == ecosystem_id)

            agent_results = agent_query.group_by(Agent.slug, Agent.name).all()

            # Format agent data
            agents_usage = []
            for row in agent_results:
                input_tokens = int(row.input_tokens or 0)
                output_tokens = int(row.output_tokens or 0)
                agent_cost = costs.get("cost_by_agent", {}).get(row.agent_slug, 0.0)
                agents_usage.append({
                    "laborforge.agent_slug": row.agent_slug,
                    "laborforge.agent_name": row.agent_name,
                    "gen_ai.usage.input_tokens": input_tokens,
                    "gen_ai.usage.output_tokens": output_tokens,
                    "gen_ai.usage.total_tokens": input_tokens + output_tokens,
                    "laborforge.message_count": int(row.message_count or 0),
                    "laborforge.conversation_count": int(row.conversation_count or 0),
                    "laborforge.cost_usd": round(agent_cost, 4),
                })

            return {
                "success": True,
                "data": {
                    # Summary metrics
                    "summary": {
                        "gen_ai.usage.total_cost_usd": costs.get("known_cost_usd", 0),
                        "laborforge.unknown_cost_count": costs.get("unknown_cost_count", 0),
                        "laborforge.time_range": time_range,
                        "laborforge.scope": scope,
                    },
                    # By provider (GenAI semantic convention format)
                    "by_provider": {
                        provider: {
                            "gen_ai.system": provider,
                            "laborforge.cost_usd": cost,
                        }
                        for provider, cost in costs.get("cost_by_provider", {}).items()
                    },
                    # By model with token details
                    "by_model": models_usage,
                    # By agent with attribution
                    "by_agent": agents_usage,
                },
                "semantic_conventions": {
                    "gen_ai.system": "LLM provider name (openai, anthropic, google, etc.)",
                    "gen_ai.request.model": "Model identifier requested",
                    "gen_ai.usage.input_tokens": "Tokens in the prompt",
                    "gen_ai.usage.output_tokens": "Tokens in the response",
                    "gen_ai.usage.total_tokens": "Total tokens used",
                    "laborforge.agent_slug": "LaborForge agent identifier",
                    "laborforge.cost_usd": "Calculated cost in USD",
                },
                "timestamp": datetime.now(timezone.utc).isoformat()
            }

        finally:
            db.close()

    except Exception as e:
        logger.error(f"Error getting GenAI observability metrics: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

