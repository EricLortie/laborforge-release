"""
Internal Conversations Diagnostics API Endpoints

Admin-only internal endpoints for conversation review and tool diagnostics.
Called by Admin MCP Server for platform self-healing workflows.

Auth:
- Internal JWT required
- Scope required: admin:read
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.orm import Session

from modules.api.internal_auth import verify_internal_jwt_with_scope
from modules.database import get_db
from modules.models import Agent, Conversation, Ecosystem, Message, Summary
from modules.conversations.diagnostics_export import (
    build_conversation_export,
    fetch_diagnostic_logs,
    fetch_mcp_tool_call_logs,
)


router = APIRouter(prefix="/internal/conversations", tags=["internal-conversations"])


def _get_effective_ecosystem_id(
    *,
    requested_ecosystem_id: Optional[int],
    jwt_payload: Dict[str, Any],
    header_ecosystem_id: int,
) -> int:
    """
    Determine the effective ecosystem id for internal calls.

    Admin-only semantics: the caller is authorized via internal JWT + scope; ecosystem_id can be
    explicitly requested (for cross-ecosystem diagnostics), otherwise defaults to JWT or header.
    """
    if requested_ecosystem_id is not None:
        return int(requested_ecosystem_id)
    if jwt_payload.get("ecosystem_id") is not None:
        return int(jwt_payload["ecosystem_id"])
    return int(header_ecosystem_id)


def _conversation_export_common(
    *,
    db: Session,
    conv: Conversation,
    include_messages: bool,
    include_message_debug_fields: bool,
    include_mcp_tool_call_logs: bool,
    include_diagnostic_logs: bool,
    diagnostic_log_limit: int,
) -> Dict[str, Any]:
    agent = db.query(Agent).filter(Agent.id == conv.agent_id).first()

    # Always get the actual message count for accurate metadata
    actual_message_count = db.query(Message).filter(
        Message.conversation_id == conv.id
    ).count()

    messages: List[Message] = []
    if include_messages:
        messages = (
            db.query(Message)
            .filter(Message.conversation_id == conv.id)
            .order_by(Message.created_at.asc())
            .all()
        )

    summary = (
        db.query(Summary)
        .filter(Summary.subject_type == "conversation", Summary.subject_id == conv.id)
        .first()
    )

    mcp_logs: Optional[List[Dict[str, Any]]] = None
    if include_mcp_tool_call_logs:
        mcp_logs = fetch_mcp_tool_call_logs(db=db, conversation_id=conv.id)

    diag_logs: Optional[List[Dict[str, Any]]] = None
    if include_diagnostic_logs and diagnostic_log_limit > 0:
        diag_logs = fetch_diagnostic_logs(db=db, conversation_id=conv.id, diagnostic_log_limit=diagnostic_log_limit)

    return build_conversation_export(
        conv=conv,
        agent=agent,
        messages=messages if include_messages else [],
        summary=summary,
        include_mcp_tool_call_logs=include_mcp_tool_call_logs,
        include_message_debug_fields=include_message_debug_fields,
        include_diagnostic_logs=include_diagnostic_logs,
        diagnostic_log_limit=diagnostic_log_limit,
        mcp_tool_call_logs=mcp_logs,
        diagnostic_logs=diag_logs,
        actual_message_count=actual_message_count,
    )


@router.get("/recent")
def list_recent_conversations_internal(
    limit: int = Query(default=25, ge=1, le=200),
    ecosystem_id: Optional[int] = Query(default=None, description="Optional ecosystem filter"),
    include_messages: bool = Query(default=False),
    include_debug: bool = Query(default=False),
    include_mcp_tool_call_logs: bool = Query(default=True),
    include_diagnostic_logs: bool = Query(default=True),
    diagnostic_log_limit: int = Query(default=200, ge=0, le=1000),
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt_with_scope("admin:read")),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
) -> Dict[str, Any]:
    effective_ecosystem_id = _get_effective_ecosystem_id(
        requested_ecosystem_id=ecosystem_id,
        jwt_payload=jwt_payload,
        header_ecosystem_id=x_ecosystem_id,
    )

    query = db.query(Conversation)
    if ecosystem_id is not None:
        query = query.filter(Conversation.ecosystem_id == effective_ecosystem_id)

    convs = query.order_by(Conversation.updated_at.desc()).limit(limit).all()

    ecosystem_slug = None
    if ecosystem_id is not None:
        eco = db.query(Ecosystem).filter(Ecosystem.id == effective_ecosystem_id).first()
        ecosystem_slug = eco.slug if eco else None

    items = [
        _conversation_export_common(
            db=db,
            conv=c,
            include_messages=include_messages,
            include_message_debug_fields=include_debug,
            include_mcp_tool_call_logs=include_mcp_tool_call_logs,
            include_diagnostic_logs=include_diagnostic_logs,
            diagnostic_log_limit=diagnostic_log_limit,
        )
        for c in convs
    ]

    return {
        "success": True,
        "ecosystem_id": effective_ecosystem_id if ecosystem_id is not None else None,
        "ecosystem_slug": ecosystem_slug,
        "count": len(items),
        "items": items,
    }


@router.get("/recent-per-ecosystem")
def list_recent_per_ecosystem_internal(
    per_ecosystem_limit: int = Query(default=3, ge=1, le=25),
    include_messages: bool = Query(default=False),
    include_debug: bool = Query(default=False),
    include_mcp_tool_call_logs: bool = Query(default=True),
    include_diagnostic_logs: bool = Query(default=True),
    diagnostic_log_limit: int = Query(default=200, ge=0, le=1000),
    db: Session = Depends(get_db),
    _jwt_payload: dict = Depends(verify_internal_jwt_with_scope("admin:read")),
    _x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
) -> Dict[str, Any]:
    # Admin-only: iterate ecosystems and fetch recent conversations per ecosystem.
    # Keep it bounded: per_ecosystem_limit max 25 and no global limit explosion.
    ecosystems = db.query(Ecosystem).order_by(Ecosystem.id.asc()).all()

    result: List[Dict[str, Any]] = []
    for eco in ecosystems:
        convs = (
            db.query(Conversation)
            .filter(Conversation.ecosystem_id == eco.id)
            .order_by(Conversation.updated_at.desc())
            .limit(per_ecosystem_limit)
            .all()
        )

        items = [
            _conversation_export_common(
                db=db,
                conv=c,
                include_messages=include_messages,
                include_message_debug_fields=include_debug,
                include_mcp_tool_call_logs=include_mcp_tool_call_logs,
                include_diagnostic_logs=include_diagnostic_logs,
                diagnostic_log_limit=diagnostic_log_limit,
            )
            for c in convs
        ]
        result.append(
            {
                "ecosystem_id": eco.id,
                "ecosystem_slug": eco.slug,
                "count": len(items),
                "items": items,
            }
        )

    return {"success": True, "ecosystems": result}


@router.get("/{conversation_id}")
def get_conversation_internal(
    conversation_id: int,
    include_messages: bool = Query(default=True),
    include_debug: bool = Query(default=True),
    include_mcp_tool_call_logs: bool = Query(default=True),
    include_diagnostic_logs: bool = Query(default=True),
    diagnostic_log_limit: int = Query(default=500, ge=0, le=2000),
    db: Session = Depends(get_db),
    _jwt_payload: dict = Depends(verify_internal_jwt_with_scope("admin:read")),
    _x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
) -> Dict[str, Any]:
    conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    item = _conversation_export_common(
        db=db,
        conv=conv,
        include_messages=include_messages,
        include_message_debug_fields=include_debug,
        include_mcp_tool_call_logs=include_mcp_tool_call_logs,
        include_diagnostic_logs=include_diagnostic_logs,
        diagnostic_log_limit=diagnostic_log_limit,
    )
    return {"success": True, "item": item}


