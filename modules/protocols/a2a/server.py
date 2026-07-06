"""
A2A Protocol Server

FastAPI router implementing A2A protocol endpoints:
- /.well-known/agent.json - Agent Card discovery
- /a2a/v1/ - Task execution via JSON-RPC 2.0

https://a2a-protocol.org/latest/specification/
"""

import logging
import os
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import User
from modules.protocols.a2a.models import A2AAgentCard
from modules.protocols.a2a.generator import A2ACardGenerator
from modules.protocols.a2a.task_executor import A2ATaskExecutor
from modules.auth.rate_limiter import RateLimit, enforce_rate_limit
from modules.api.auth import get_current_user_optional

logger = logging.getLogger(__name__)

# Rate limits for public A2A endpoints
RATE_LIMIT_AGENT_CARD = RateLimit(limit=120, window_seconds=60)  # 120 req/min
RATE_LIMIT_SKILLS = RateLimit(limit=60, window_seconds=60)  # 60 req/min
RATE_LIMIT_TASK = RateLimit(limit=30, window_seconds=60)  # 30 req/min

# Router for well-known endpoints (mounted at root)
well_known_router = APIRouter(tags=["A2A Protocol"])

# Router for A2A task endpoints (mounted at /a2a/v1)
a2a_router = APIRouter(prefix="/a2a/v1", tags=["A2A Protocol"])


# ============================================================================
# JSON-RPC 2.0 Error Codes
# ============================================================================

class JSONRPCError:
    """Standard JSON-RPC 2.0 error codes."""
    PARSE_ERROR = -32700
    INVALID_REQUEST = -32600
    METHOD_NOT_FOUND = -32601
    INVALID_PARAMS = -32602
    INTERNAL_ERROR = -32603

    # A2A-specific error codes (application-defined, must be between -32000 and -32099)
    TASK_NOT_FOUND = -32001
    TASK_CANCELLED = -32002
    AGENT_NOT_FOUND = -32003
    AUTH_REQUIRED = -32004
    RATE_LIMITED = -32005


def jsonrpc_error(code: int, message: str, data: Any = None, request_id: Any = None) -> Dict:
    """Build a JSON-RPC 2.0 error response."""
    error = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {
        "jsonrpc": "2.0",
        "error": error,
        "id": request_id,
    }


def jsonrpc_result(result: Any, request_id: Any) -> Dict:
    """Build a JSON-RPC 2.0 success response."""
    return {
        "jsonrpc": "2.0",
        "result": result,
        "id": request_id,
    }


# ============================================================================
# Agent Card Discovery (/.well-known/agent.json)
# ============================================================================

@well_known_router.get(
    "/.well-known/agent.json",
    response_model=None,
    summary="A2A Agent Card",
    description="Returns the A2A Agent Card for this LaborForge instance. "
                "This is the standard discovery endpoint per A2A specification.",
    responses={
        200: {
            "description": "A2A Agent Card",
            "content": {
                "application/json": {
                    "example": {
                        "protocolVersions": ["1.0"],
                        "name": "LaborForge",
                        "description": "AI agent platform",
                        "supportedInterfaces": [
                            {"url": "https://example.com/a2a/v1/", "protocolBinding": "JSONRPC"}
                        ],
                        "skills": []
                    }
                }
            }
        }
    }
)
async def get_agent_card(
    request: Request,
    db: Session = Depends(get_db),
    accept: Optional[str] = Header(None),
) -> JSONResponse:
    """
    Return the A2A Agent Card for this instance.

    The Agent Card describes:
    - Protocol versions supported
    - Available skills (derived from public agents)
    - Supported interfaces and authentication
    - Capabilities (streaming, etc.)

    Optionally signed with JWS for authenticity verification.
    Uses Redis caching for performance (5 minute TTL).
    """
    # Rate limit by client IP
    client_ip = request.client.host if request.client else "unknown"
    enforce_rate_limit(f"a2a:agent_card:{client_ip}", RATE_LIMIT_AGENT_CARD)

    try:
        # Try to get from cache first
        from modules.tasks.a2a_tasks import get_cached_agent_card, cache_agent_card

        cached_card = get_cached_agent_card()
        if cached_card:
            logger.debug("[A2A] Serving Agent Card from cache")
            return JSONResponse(
                content=cached_card,
                headers={
                    "Content-Type": "application/json",
                    "Cache-Control": "public, max-age=300",
                    "X-A2A-Protocol-Version": "1.0",
                    "X-Cache": "HIT",
                }
            )

        # Determine base URL
        base_url = (
            os.getenv("LABORFORGE_PUBLIC_BASE_URL") or
            os.getenv("BASE_URL") or
            os.getenv("LABORFORGE_BASE_URL") or
            ""
        )
        if not base_url:
            # Try to infer from request
            base_url = str(request.base_url).rstrip("/")

        # Generate the card
        generator = A2ACardGenerator(db, base_url)
        card = generator.generate_agent_card(sign=True)

        # Convert to JSON
        card_json = card.to_json()

        # Cache for subsequent requests
        cache_agent_card(card_json)
        logger.debug(f"[A2A] Generated and cached Agent Card ({len(card.skills)} skills)")

        # Return with proper content type
        return JSONResponse(
            content=card_json,
            headers={
                "Content-Type": "application/json",
                "Cache-Control": "public, max-age=300",  # 5 minute cache
                "X-A2A-Protocol-Version": "1.0",
                "X-Cache": "MISS",
            }
        )

    except Exception as e:
        logger.exception(f"[A2A] Failed to generate Agent Card: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate Agent Card: {e}",
        )


@well_known_router.get(
    "/.well-known/agent.json/extended",
    response_model=None,
    summary="Extended A2A Agent Card",
    description="Returns the extended A2A Agent Card with additional details. "
                "Requires authentication.",
)
async def get_extended_agent_card(
    request: Request,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
) -> JSONResponse:
    """
    Return the extended Agent Card with additional authenticated details.

    This endpoint provides:
    - Rate limiting information
    - Usage policies
    - Contact information
    - Full skill details

    Requires user authentication.
    """
    # Require authentication for extended card details
    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required to access extended agent card",
            headers={"WWW-Authenticate": "Bearer"},
        )

    base_url = os.getenv("LABORFORGE_PUBLIC_BASE_URL", "")
    if not base_url:
        base_url = str(request.base_url).rstrip("/")

    generator = A2ACardGenerator(db, base_url)
    card = generator.generate_agent_card(sign=True, include_all_skills=True)

    return JSONResponse(
        content=card.to_json(),
        headers={
            "Content-Type": "application/json",
            "X-A2A-Protocol-Version": "1.0",
        }
    )


# ============================================================================
# Protocol Version Negotiation
# ============================================================================

@a2a_router.get(
    "/versions",
    summary="Supported Protocol Versions",
    description="Returns the A2A protocol versions supported by this instance.",
)
async def get_supported_versions() -> Dict[str, Any]:
    """
    Return supported A2A protocol versions.

    Used for protocol version negotiation before task execution.
    """
    return {
        "supported_versions": ["1.0"],
        "recommended_version": "1.0",
        "deprecated_versions": [],
    }


# ============================================================================
# Agent Discovery (REST-style - replaces legacy protocol)
# ============================================================================

@a2a_router.get(
    "/skills",
    summary="List Available Skills",
    description="List all skills (agents) available on this platform.",
)
async def list_skills(
    request: Request,
    db: Session = Depends(get_db),
    search: Optional[str] = None,
    tag: Optional[str] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    """
    List skills (agents) available for invocation.

    This is the REST equivalent of the Agent Card skills array,
    providing searchable agent discovery.

    Replaces the deprecated ADP (now A2A) /agents endpoint.
    """
    # Rate limit by client IP
    client_ip = request.client.host if request.client else "unknown"
    enforce_rate_limit(f"a2a:skills:{client_ip}", RATE_LIMIT_SKILLS)

    base_url = os.getenv("LABORFORGE_PUBLIC_BASE_URL", "")
    if not base_url:
        base_url = str(request.base_url).rstrip("/")

    generator = A2ACardGenerator(db, base_url)
    card = generator.generate_agent_card(sign=False, max_skills=200)

    skills = card.skills

    # Filter by search
    if search:
        search_lower = search.lower()
        skills = [
            s for s in skills
            if (
                search_lower in s.name.lower() or
                search_lower in s.description.lower() or
                search_lower in s.id.lower() or
                any(search_lower in t.lower() for t in s.tags)
            )
        ]

    # Filter by tag
    if tag:
        tag_lower = tag.lower()
        skills = [s for s in skills if any(tag_lower == t.lower() for t in s.tags)]

    # Apply limit
    skills = skills[:limit]

    return {
        "skills": [s.model_dump(by_alias=True, exclude_none=True) for s in skills],
        "total": len(skills),
        "limit": limit,
    }


@a2a_router.get(
    "/skills/{skill_id}",
    summary="Get Skill Details",
    description="Get detailed information about a specific skill (agent).",
)
async def get_skill(
    skill_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get detailed information about a specific skill.

    Returns the skill from the Agent Card plus additional metadata.
    """
    # Rate limit by client IP
    client_ip = request.client.host if request.client else "unknown"
    enforce_rate_limit(f"a2a:skills:{client_ip}", RATE_LIMIT_SKILLS)

    base_url = os.getenv("LABORFORGE_PUBLIC_BASE_URL", "")
    if not base_url:
        base_url = str(request.base_url).rstrip("/")

    generator = A2ACardGenerator(db, base_url)
    card = generator.generate_agent_card(sign=False, max_skills=500)

    # Find the skill
    skill = next((s for s in card.skills if s.id == skill_id), None)
    if not skill:
        raise HTTPException(status_code=404, detail=f"Skill not found: {skill_id}")

    return {
        "skill": skill.model_dump(by_alias=True, exclude_none=True),
        "invocationUrl": f"{base_url}/a2a/v1/",
        "protocolBinding": "JSONRPC",
    }


@a2a_router.get(
    "/skills/{skill_id}/package",
    summary="Get Skill Package",
    description="Get the installable package for a skill (agent). "
                "Enables external agents to self-register by pulling their definition.",
)
async def get_skill_package(
    skill_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get the package definition for a skill (agent).

    Returns:
    - manifest: AgentPackageManifest for the agent
    - agent_config: Full agent YAML configuration
    - install_url: URL to call to install this agent remotely

    This enables the A2A self-registration flow:
    1. External agent discovers this instance via /.well-known/agent.json
    2. External agent calls /a2a/v1/skills/{id}/package to get the package
    3. External agent installs the package into their ecosystem

    Rate limited to 30 req/min per IP.
    """
    # Rate limit by client IP
    client_ip = request.client.host if request.client else "unknown"
    enforce_rate_limit(f"a2a:skills:{client_ip}", RATE_LIMIT_SKILLS)

    from modules.models import Agent
    from modules.services.agent_package_service import AgentPackageExporter

    # Parse skill_id (format: "agent-{ecosystem}-{slug}" or just "{slug}")
    if skill_id.startswith("agent-"):
        # Format: agent-{ecosystem}-{slug}
        parts = skill_id.split("-", 2)
        if len(parts) >= 3:
            slug = parts[2]
        else:
            slug = skill_id.replace("agent-", "", 1)
    else:
        slug = skill_id

    # Find the agent by slug (public agents only)
    agent = db.query(Agent).filter(
        Agent.slug == slug,
        Agent.enabled == True,
        Agent.listed == True,  # Only public agents
    ).first()

    if not agent:
        raise HTTPException(
            status_code=404,
            detail=f"Skill not found or not publicly available: {skill_id}"
        )

    # Generate the package
    try:
        exporter = AgentPackageExporter(db, agent.ecosystem_id)
        manifest, agent_config = exporter.export_agent(
            agent_id=agent.id,
            version="1.0.0",
            author=agent.ecosystem.name if agent.ecosystem else "LaborForge",
        )

        base_url = os.getenv("LABORFORGE_PUBLIC_BASE_URL", "")
        if not base_url:
            base_url = str(request.base_url).rstrip("/")

        return {
            "package_id": manifest["package_id"],
            "version": manifest["version"],
            "manifest": manifest,
            "agent_config": agent_config,
            "install_endpoint": f"{base_url}/api/agent-packages/install-from-dict",
            "documentation": f"{base_url}/api/agent-packages/available/{manifest['package_id']}",
        }

    except Exception as e:
        logger.exception(f"[A2A] Failed to generate package for skill {skill_id}: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"Failed to generate package: {e}",
        )


# ============================================================================
# Health Check
# ============================================================================

@a2a_router.get(
    "/health",
    summary="A2A Health Check",
    description="Health check endpoint for A2A protocol.",
)
async def a2a_health_check(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """
    Return A2A protocol health status.
    """
    from modules.models import A2ATask

    # Get task stats
    total_tasks = db.query(A2ATask).count()
    active_tasks = db.query(A2ATask).filter(
        A2ATask.status.in_(["submitted", "working"])
    ).count()

    return {
        "status": "healthy",
        "protocol": "a2a",
        "version": "1.0",
        "capabilities": {
            "agent_card": True,
            "task_execution": True,
            "streaming": True,
            "push_notifications": False,
        },
        "stats": {
            "total_tasks": total_tasks,
            "active_tasks": active_tasks,
        }
    }


# ============================================================================
# JSON-RPC 2.0 Endpoint
# ============================================================================

@a2a_router.post(
    "/",
    summary="A2A JSON-RPC Endpoint",
    description="JSON-RPC 2.0 endpoint for A2A task execution.",
)
async def a2a_jsonrpc_endpoint(
    request: Request,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """
    JSON-RPC 2.0 endpoint for A2A task execution.

    Supports methods:
    - SendMessage: Send a message to start/continue a task
    - GetTask: Get task status and history
    - ListTasks: List tasks (optionally filtered)
    - CancelTask: Cancel a running task
    - SubscribeToTask: Subscribe to task updates (returns SSE stream URL)
    """
    # Rate limit by client IP
    client_ip = request.client.host if request.client else "unknown"
    try:
        enforce_rate_limit(f"a2a:task:{client_ip}", RATE_LIMIT_TASK)
    except HTTPException:
        return JSONResponse(
            content=jsonrpc_error(
                JSONRPCError.RATE_LIMITED,
                "Rate limit exceeded. Please try again later.",
            ),
            status_code=429,
            headers={"Retry-After": "60"},
        )

    # Check federation enabled (kill switch)
    try:
        from modules.federation.trust_service import get_trust_service
        trust_service = get_trust_service(db)
        enabled, reason = trust_service.is_federation_enabled()
        if not enabled:
            return JSONResponse(
                content=jsonrpc_error(
                    JSONRPCError.INTERNAL_ERROR,
                    f"Federation disabled: {reason}",
                ),
                status_code=503,
                headers={"Retry-After": "3600"},
            )
    except Exception as e:
        logger.warning(f"[A2A] Trust service check failed: {e}")
        # Continue anyway if trust service fails

    # Parse request
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(
            content=jsonrpc_error(
                JSONRPCError.PARSE_ERROR,
                "Parse error: Invalid JSON",
            ),
            status_code=400,
        )

    # Validate JSON-RPC structure
    if not isinstance(body, dict):
        return JSONResponse(
            content=jsonrpc_error(
                JSONRPCError.INVALID_REQUEST,
                "Invalid Request: Expected object",
            ),
            status_code=400,
        )

    jsonrpc_version = body.get("jsonrpc")
    if jsonrpc_version != "2.0":
        return JSONResponse(
            content=jsonrpc_error(
                JSONRPCError.INVALID_REQUEST,
                f"Invalid Request: Expected jsonrpc='2.0', got '{jsonrpc_version}'",
            ),
            status_code=400,
        )

    method = body.get("method", "")
    params = body.get("params", {})
    request_id = body.get("id")

    # Extract + verify caller info (signed federation identity, not bare header)
    caller_info = _extract_caller_info(request, body, db)

    # Route to method handler
    executor = A2ATaskExecutor(db)

    try:
        if method == "SendMessage":
            result, error = await _handle_send_message(executor, params, caller_info)
        elif method == "GetTask":
            result, error = await _handle_get_task(executor, params)
        elif method == "ListTasks":
            result, error = await _handle_list_tasks(executor, params)
        elif method == "CancelTask":
            result, error = await _handle_cancel_task(executor, params)
        elif method == "SubscribeToTask":
            result, error = await _handle_subscribe_to_task(params, request)
        elif method == "SendStreamingMessage":
            # Return URL for streaming endpoint
            result, error = await _handle_streaming_message_info(params, request)
        # Platform skill methods for content access
        elif method == "ContentSearch":
            result, error = await _handle_content_search(db, params, caller_info)
        elif method == "ContentRag":
            result, error = await _handle_content_rag(db, params, caller_info)
        elif method == "ContentRead":
            result, error = await _handle_content_read(db, params, caller_info)
        elif method == "JoinConversation":
            result, error = await _handle_join_conversation(db, params, caller_info)
        elif method == "SendRemoteMessage":
            result, error = await _handle_send_remote_message(db, params, caller_info)
        else:
            return JSONResponse(
                content=jsonrpc_error(
                    JSONRPCError.METHOD_NOT_FOUND,
                    f"Method not found: {method}",
                    request_id=request_id,
                ),
                status_code=404,
            )

        if error:
            return JSONResponse(
                content=jsonrpc_error(
                    JSONRPCError.INTERNAL_ERROR,
                    error,
                    request_id=request_id,
                ),
                status_code=500,
            )

        return JSONResponse(
            content=jsonrpc_result(result, request_id),
            headers={"X-A2A-Protocol-Version": "1.0"},
        )

    except Exception as e:
        logger.exception(f"[A2A] JSON-RPC error: {e}")
        return JSONResponse(
            content=jsonrpc_error(
                JSONRPCError.INTERNAL_ERROR,
                str(e),
                request_id=request_id,
            ),
            status_code=500,
        )


# ============================================================================
# Method Handlers
# ============================================================================

async def _handle_send_message(
    executor: A2ATaskExecutor,
    params: Dict[str, Any],
    caller_info: Dict[str, Any],
) -> tuple:
    """Handle SendMessage method."""
    message = params.get("message")
    if not message:
        return None, "Missing required parameter: message"

    configuration = params.get("configuration")
    metadata = params.get("metadata")

    result, error = await executor.send_message(
        message=message,
        configuration=configuration,
        metadata=metadata,
        caller_info=caller_info,
    )

    return result, error


async def _handle_get_task(
    executor: A2ATaskExecutor,
    params: Dict[str, Any],
) -> tuple:
    """Handle GetTask method."""
    task_id = params.get("id")
    if not task_id:
        return None, "Missing required parameter: id"

    history_length = params.get("historyLength", 10)

    result, error = await executor.get_task(
        task_id=task_id,
        history_length=history_length,
    )

    return result, error


async def _handle_list_tasks(
    executor: A2ATaskExecutor,
    params: Dict[str, Any],
) -> tuple:
    """Handle ListTasks method."""
    context_id = params.get("contextId")
    status = params.get("status")
    limit = params.get("limit", 20)
    offset = params.get("offset", 0)

    tasks, total = await executor.list_tasks(
        context_id=context_id,
        status=status,
        limit=limit,
        offset=offset,
    )

    return {
        "tasks": tasks,
        "total": total,
        "limit": limit,
        "offset": offset,
    }, None


async def _handle_cancel_task(
    executor: A2ATaskExecutor,
    params: Dict[str, Any],
) -> tuple:
    """Handle CancelTask method."""
    task_id = params.get("id")
    if not task_id:
        return None, "Missing required parameter: id"

    result, error = await executor.cancel_task(task_id=task_id)
    return result, error


async def _handle_subscribe_to_task(
    params: Dict[str, Any],
    request: Request,
) -> tuple:
    """Handle SubscribeToTask method."""
    task_id = params.get("id")
    if not task_id:
        return None, "Missing required parameter: id"

    # Return SSE endpoint URL
    base_url = str(request.base_url).rstrip("/")
    stream_url = f"{base_url}/a2a/v1/tasks/{task_id}/stream"

    return {
        "streamUrl": stream_url,
        "protocol": "sse",
    }, None


async def _handle_streaming_message_info(
    params: Dict[str, Any],
    request: Request,
) -> tuple:
    """Handle SendStreamingMessage - return info about streaming endpoint.

    The streaming endpoint emits these SSE event types (in order, for a
    successful new-task request):
      - ``taskCreated``: A2ATask object once the task row is durable.
      - ``chunk`` (zero or more): raw chunk dict from the graph executor,
        with shape ``{type, content, ...}``. Federated peers should filter
        by ``data.type`` (``content``, ``tool_call``, ``tool_result``,
        ``complete``, ``error``) and accumulate ``content`` chunks for
        the final text.
      - ``taskComplete``: terminal A2ATask object with artifacts. The
        task's ``status`` field tells you whether the run completed or
        failed.
      - ``error``: terminal error envelope (sent only when setup itself
        fails; runtime failures arrive as a ``taskComplete`` with
        ``status=failed``).
    """
    base_url = str(request.base_url).rstrip("/")

    return {
        "streamingEndpoint": f"{base_url}/a2a/v1/stream",
        "protocol": "sse",
        "events": ["taskCreated", "chunk", "taskComplete", "error"],
        "note": "POST message to streaming endpoint with Accept: text/event-stream",
    }, None


def _extract_caller_info(request: Request, body: Dict[str, Any], db: Session) -> Dict[str, Any]:
    """Extract + VERIFY caller identity for an inbound A2A request.

    A federated peer identity is honored ONLY when the request body carries a
    valid Ed25519 ``federation`` signature matching the claimed peer's public
    key. The bare ``X-Federation-Instance-ID`` header is NOT trusted on its own:
    instance ids are public (served at /api/public/instance), so trusting the
    header alone let any caller impersonate a trusted peer and read federated
    content / invoke agents. An unsigned, unverifiable, or unknown caller is
    treated as anonymous (instance_id=None); the peer-gated methods (content
    access, etc.) then deny it.
    """
    ip = request.client.host if request.client else None
    agent_id = request.headers.get("X-A2A-Agent-ID")

    fed = body.get("federation") if isinstance(body, dict) else None
    claimed = fed.get("instance_id") if isinstance(fed, dict) else None
    if not claimed:
        return {"instance_id": None, "agent_id": agent_id, "ip": ip}

    from modules.models import FederatedPeer
    from modules.federation.signing import verify_federation_request

    peer = db.query(FederatedPeer).filter(FederatedPeer.instance_id == claimed).first()
    if not peer or not peer.public_key:
        logger.warning(
            "[A2A] Federation identity claim for unknown/keyless peer %s — anonymous",
            str(claimed)[:12],
        )
        return {"instance_id": None, "agent_id": agent_id, "ip": ip, "auth_error": "unknown peer"}

    is_valid, err, _info = verify_federation_request(body, peer.public_key, claimed)
    if not is_valid:
        logger.warning(
            "[A2A] Federation signature verification FAILED for %s: %s — anonymous",
            str(claimed)[:12], err,
        )
        return {"instance_id": None, "agent_id": agent_id, "ip": ip, "auth_error": err}

    return {"instance_id": claimed, "agent_id": agent_id, "ip": ip, "verified": True}


# ============================================================================
# Platform Skill Handlers (Content Access & Conversations)
# ============================================================================

async def _handle_content_search(
    db: Session,
    params: Dict[str, Any],
    caller_info: Dict[str, Any],
) -> tuple:
    """
    Handle ContentSearch platform skill.

    Searches for content available to federated agents.
    """
    from modules.federation.content_access import get_content_access_service

    instance_id = caller_info.get("instance_id")
    if not instance_id:
        return None, "Instance ID required for content access"

    # Get trust level from peer if known
    trust_level = await _get_caller_trust_level(db, instance_id)

    service = get_content_access_service(db)

    result = await service.search_content(
        instance_id=instance_id,
        trust_level=trust_level,
        query=params.get("query"),
        ecosystem_slug=params.get("ecosystem"),
        category=params.get("category"),
        limit=params.get("limit", 20),
        offset=params.get("offset", 0),
    )

    return result, None


async def _handle_content_rag(
    db: Session,
    params: Dict[str, Any],
    caller_info: Dict[str, Any],
) -> tuple:
    """
    Handle ContentRag platform skill.

    Executes a RAG query against federated content.
    """
    from modules.federation.content_access import get_content_access_service

    instance_id = caller_info.get("instance_id")
    if not instance_id:
        return None, "Instance ID required for content access"

    query = params.get("query")
    if not query:
        return None, "Missing required parameter: query"

    content_ids = params.get("contentIds", [])
    if not content_ids:
        # If no specific content IDs, search all accessible content
        service = get_content_access_service(db)
        trust_level = await _get_caller_trust_level(db, instance_id)

        # Get accessible content IDs
        accessible = await service.list_accessible_content(
            instance_id=instance_id,
            trust_level=trust_level,
            limit=10,  # Limit to top 10 content items
        )
        content_ids = [c["id"] for c in accessible if c.get("has_vectors")]

    if not content_ids:
        return {"query": query, "results": [], "message": "No accessible vectorized content"}, None

    trust_level = await _get_caller_trust_level(db, instance_id)
    service = get_content_access_service(db)

    result, error = await service.rag_query(
        content_ids=content_ids,
        query=query,
        instance_id=instance_id,
        trust_level=trust_level,
        agent_id=caller_info.get("agent_id"),
        request_ip=caller_info.get("ip"),
        top_k=params.get("topK", 5),
    )

    if error:
        return None, error

    return result, None


async def _handle_content_read(
    db: Session,
    params: Dict[str, Any],
    caller_info: Dict[str, Any],
) -> tuple:
    """
    Handle ContentRead platform skill.

    Reads specific content for a federated agent.
    """
    from modules.federation.content_access import get_content_access_service

    instance_id = caller_info.get("instance_id")
    if not instance_id:
        return None, "Instance ID required for content access"

    content_id = params.get("contentId")
    if not content_id:
        return None, "Missing required parameter: contentId"

    trust_level = await _get_caller_trust_level(db, instance_id)
    service = get_content_access_service(db)

    result, error = await service.read_content(
        content_id=content_id,
        instance_id=instance_id,
        trust_level=trust_level,
        agent_id=caller_info.get("agent_id"),
        request_ip=caller_info.get("ip"),
    )

    if error:
        return None, error

    return result, None


async def _handle_join_conversation(
    db: Session,
    params: Dict[str, Any],
    caller_info: Dict[str, Any],
) -> tuple:
    """
    Handle JoinConversation platform skill.

    Allows a remote agent to join a conversation on this platform.
    """
    from modules.models import Conversation, FederatedPeer
    from datetime import datetime, timezone
    import json

    instance_id = caller_info.get("instance_id")
    if not instance_id:
        return None, "Instance ID required for conversation access"

    conversation_id = params.get("conversationId")
    if not conversation_id:
        return None, "Missing required parameter: conversationId"

    # Get conversation
    conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conversation:
        return None, f"Conversation not found: {conversation_id}"

    # Check federated access
    if conversation.federated_access == "none":
        return None, "Conversation does not allow federated access"

    if conversation.federated_access == "observable":
        # Can only observe, not participate
        pass
    elif conversation.federated_access not in ["participatory", "collaborative"]:
        return None, "Conversation does not allow remote participation"

    # Get peer info
    peer = db.query(FederatedPeer).filter(FederatedPeer.instance_id == instance_id).first()

    # Check trust level
    if peer and peer.trust_level not in ["trusted", "verified"]:
        return None, f"Trust level '{peer.trust_level}' not permitted for conversation access"

    # Add to remote participants
    remote_participants = conversation.remote_participants or []

    # Check if already joined
    existing = next(
        (p for p in remote_participants if p.get("instance_id") == instance_id and p.get("agent_id") == caller_info.get("agent_id")),
        None
    )

    now = datetime.now(timezone.utc).isoformat()

    if not existing:
        participant = {
            "instance_id": instance_id,
            "instance_name": peer.display_name if peer else None,
            "agent_id": caller_info.get("agent_id"),
            "agent_name": params.get("agentName"),
            "joined_at": now,
            "last_message_at": None,
            "message_count": 0,
            "trust_level": peer.trust_level if peer else "unknown",
        }
        remote_participants.append(participant)
        conversation.remote_participants = remote_participants
        db.commit()

    return {
        "conversationId": conversation_id,
        "joined": True,
        "accessLevel": conversation.federated_access,
        "canSendMessages": conversation.federated_access in ["participatory", "collaborative"],
        "canInvokeAgents": conversation.allow_remote_invocation,
    }, None


async def _handle_send_remote_message(
    db: Session,
    params: Dict[str, Any],
    caller_info: Dict[str, Any],
) -> tuple:
    """
    Handle SendRemoteMessage platform skill — federated post-without-fire.

    Writes a Message row attributed to a remote (federated) agent into
    an existing local conversation. The local agent does NOT respond;
    no ``execute_turn`` runs; no cost row is written for this call. The
    remote agent on the federated peer is the one that "spoke"; we're
    just persisting that they did so in our local conversation history.

    For an inbound chat turn that actually invokes the local agent's
    LLM pipeline, the federated peer should send via ``SendMessage``
    (JSON-RPC) instead — that's the chat-shaped entry point. This
    method is the federated analogue of the local
    ``POST /api/conversations/rooms/{slug}/post-as-agent`` endpoint.
    """
    from modules.models import Conversation, Message, FederatedPeer
    from datetime import datetime, timezone

    instance_id = caller_info.get("instance_id")
    if not instance_id:
        return None, "Instance ID required for sending messages"

    conversation_id = params.get("conversationId")
    if not conversation_id:
        return None, "Missing required parameter: conversationId"

    message_content = params.get("message")
    if not message_content:
        return None, "Missing required parameter: message"

    # Get conversation
    conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conversation:
        return None, f"Conversation not found: {conversation_id}"

    # Check access
    if conversation.federated_access not in ["participatory", "collaborative"]:
        return None, "Conversation does not allow remote messages"

    # Get peer info
    peer = db.query(FederatedPeer).filter(FederatedPeer.instance_id == instance_id).first()

    # Verify participant is joined
    remote_participants = conversation.remote_participants or []
    participant = next(
        (p for p in remote_participants if p.get("instance_id") == instance_id and p.get("agent_id") == caller_info.get("agent_id")),
        None
    )

    if not participant:
        return None, "Agent has not joined this conversation. Call JoinConversation first."

    # Create message
    # Note: sender_id is left unset since this is a federated message from a remote agent
    # The remote agent's ID is stored in remote_agent_id for attribution
    message = Message(
        conversation_id=conversation_id,
        sender="agent",
        sender_type="agent",
        role="assistant",
        content=message_content,
        conversation_type=conversation.conversation_type,
        # Federation attribution
        remote_instance_id=instance_id,
        remote_agent_id=caller_info.get("agent_id"),
        remote_agent_name=participant.get("agent_name"),
        remote_instance_name=participant.get("instance_name") or (peer.display_name if peer else None),
        is_federated=True,
    )
    db.add(message)

    # Update conversation stats. message_count is maintained by the
    # after_insert listener when `message` commits; only federated_message_count
    # (which the listener does not track) is bumped by hand here.
    conversation.federated_message_count = (conversation.federated_message_count or 0) + 1
    conversation.last_message_at = datetime.now(timezone.utc)

    # Update participant stats
    now = datetime.now(timezone.utc).isoformat()
    for p in remote_participants:
        if p.get("instance_id") == instance_id and p.get("agent_id") == caller_info.get("agent_id"):
            p["last_message_at"] = now
            p["message_count"] = p.get("message_count", 0) + 1
            break
    conversation.remote_participants = remote_participants

    db.commit()
    db.refresh(message)

    return {
        "messageId": message.id,
        "conversationId": conversation_id,
        "sent": True,
        "timestamp": message.created_at.isoformat() if message.created_at else None,
    }, None


async def _get_caller_trust_level(db: Session, instance_id: str) -> str:
    """Get trust level for a calling instance."""
    from modules.models import FederatedPeer

    peer = db.query(FederatedPeer).filter(FederatedPeer.instance_id == instance_id).first()
    if peer:
        return peer.trust_level or "unknown"
    return "unknown"


# ============================================================================
# Streaming Endpoints
# ============================================================================

@a2a_router.get(
    "/tasks/{task_id}/stream",
    summary="Subscribe to Task Updates (SSE)",
    description="Server-Sent Events stream for task updates.",
)
async def stream_task_updates(
    task_id: str,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    SSE endpoint for streaming task updates.

    Returns Server-Sent Events with task state changes.
    """
    from modules.models import A2ATask
    import asyncio

    task = db.query(A2ATask).filter(A2ATask.task_id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail=f"Task not found: {task_id}")

    async def event_generator():
        """Generate SSE events for task updates."""
        last_status = None
        poll_count = 0
        max_polls = 300  # 5 minutes at 1 second intervals

        while poll_count < max_polls:
            # Refresh task from DB
            db.refresh(task)

            # Send update if status changed
            if task.status != last_status:
                last_status = task.status
                event_data = task.to_a2a_task()
                yield f"event: taskUpdate\ndata: {_json_dumps(event_data)}\n\n"

                # If terminal state, send final event and close
                if task.status in {"completed", "failed", "cancelled", "rejected"}:
                    yield f"event: taskComplete\ndata: {_json_dumps(event_data)}\n\n"
                    break

            await asyncio.sleep(1)
            poll_count += 1

        # Timeout event
        if poll_count >= max_polls:
            yield f"event: timeout\ndata: {{\"message\": \"Stream timeout after 5 minutes\"}}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-A2A-Protocol-Version": "1.0",
        },
    )


@a2a_router.post(
    "/stream",
    summary="Send Streaming Message",
    description="Send a message and receive streaming response via SSE.",
)
async def send_streaming_message(
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Send a message and stream the response.

    Real token-by-token streaming via A2ATaskExecutor.send_message_streaming.
    Previously this endpoint blocked on the synchronous send_message and
    emitted only ``taskCreated`` + ``taskComplete`` around the completed
    call — a stub that advertised streaming but didn't deliver. Federated
    peers now see a ``chunk`` event for each piece of content / tool call
    / tool result the graph executor yields, bracketed by taskCreated and
    taskComplete so the existing wire format stays back-compatible.
    """
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    message = body.get("message")
    if not message:
        raise HTTPException(status_code=400, detail="Missing message")

    configuration = body.get("configuration")
    metadata = body.get("metadata")
    caller_info = _extract_caller_info(request)

    executor = A2ATaskExecutor(db)

    async def stream_generator():
        """Generate SSE events as the graph executor produces chunks."""
        async for event_dict in executor.send_message_streaming(
            message=message,
            configuration=configuration,
            metadata=metadata,
            caller_info=caller_info,
        ):
            name = event_dict.get("event") or "message"
            data = event_dict.get("data") or {}
            yield f"event: {name}\ndata: {_json_dumps(data)}\n\n"

    return StreamingResponse(
        stream_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-A2A-Protocol-Version": "1.0",
        },
    )


def _json_dumps(obj: Any) -> str:
    """JSON serialize with error handling."""
    import json
    try:
        return json.dumps(obj, default=str)
    except Exception:
        return "{}"


# ============================================================================
# Router Registration Helper
# ============================================================================

def register_a2a_routes(app):
    """
    Register A2A routes with the FastAPI application.

    Call this from the main API setup:
        from modules.protocols.a2a.server import register_a2a_routes
        register_a2a_routes(app)
    """
    # Mount well-known endpoint at root
    app.include_router(well_known_router)

    # Mount A2A task endpoints
    app.include_router(a2a_router)

    logger.info("[A2A] Routes registered: /.well-known/agent.json, /a2a/v1/")
