# modules/api/memories.py

"""
AgentMemory API Routes

Provides endpoints for managing long-term semantic memories for agents.
"""

from typing import List, Optional, Dict, Any
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status, Request, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_, func

from modules.database import get_db
from modules.models import AgentMemory, User, UserEcosystemMembership, Conversation, Agent, Ecosystem
from modules.api.auth import current_active_user, get_current_superuser
from modules.api.access import require_ecosystem_membership_or_superuser, require_ecosystem_membership
from modules.api.dependencies import get_ecosystem_id_from_header
from modules.conversations.memory_store import get_memory_store
from modules.conversations.memory_management import get_memory_manager
from modules.conversations.memory_extractor import get_memory_extractor
from modules.utils.resource_reference import create_resource_reference, get_resource_display_name

router = APIRouter(
    prefix="/memories",
    tags=["memories"],
)


# --- Helper Functions ---

def _resolve_entity_name(entity_type: str, entity_id: int, db: Session) -> Optional[str]:
    """
    Resolve the display name for an entity (agent/user/ecosystem).
    
    Args:
        entity_type: Type of entity ('agent', 'user', or 'ecosystem')
        entity_id: ID of the entity
        db: Database session
    
    Returns:
        Entity name or None if not found
    """
    try:
        if entity_type == 'agent':
            agent = db.query(Agent).filter(Agent.id == entity_id).first()
            return agent.name if agent else None
        elif entity_type == 'user':
            user = db.query(User).filter(User.id == entity_id).first()
            if user:
                # Return full name if available, otherwise username
                if user.first_name or user.last_name:
                    parts = [p for p in [user.first_name, user.last_name] if p]
                    return " ".join(parts)
                return user.username
            return None
        elif entity_type == 'ecosystem':
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == entity_id).first()
            return ecosystem.name if ecosystem else None
        else:
            return None
    except Exception:
        return None


def _enrich_memory_with_entity_name(memory: AgentMemory, db: Session) -> Dict[str, Any]:
    """
    Convert AgentMemory ORM object to dict and add entity_name.
    
    Args:
        memory: AgentMemory ORM object
        db: Database session
    
    Returns:
        Dictionary with memory data including entity_name
    """
    # Convert ORM object to dict
    memory_dict = {
        "id": memory.id,
        "memory_id": memory.memory_id,
        "ecosystem_id": memory.ecosystem_id,
        "entity_type": memory.entity_type,
        "entity_id": memory.entity_id,
        "entity_name": _resolve_entity_name(memory.entity_type, memory.entity_id, db),
        "category": memory.memory_category,
        "content": memory.content,
        "structured_data": memory.structured_data,
        "importance_score": memory.importance_score,
        "accessed_count": memory.accessed_count,
        "last_accessed_at": memory.last_accessed_at,
        "created_at": memory.created_at,
        "updated_at": memory.updated_at,
        "source_conversation_id": memory.source_conversation_id,
        "source_message_id": memory.source_message_id
    }
    return memory_dict

def _enrich_memory_response(memory: AgentMemory, db: Session, ecosystem_slug: Optional[str] = None) -> Dict[str, Any]:
    """
    Enrich memory response with resource references.
    
    Args:
        memory: AgentMemory model instance
        db: Database session
        ecosystem_slug: Ecosystem slug (will be fetched if not provided)
        
    Returns:
        Dictionary with resource_refs and display_name
    """
    # Get ecosystem slug if not provided
    if not ecosystem_slug and memory.ecosystem_id:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == memory.ecosystem_id).first()
        if ecosystem:
            ecosystem_slug = ecosystem.slug
    
    # Create resource references
    memory_ref = create_resource_reference(
        "memory",
        memory.memory_id,  # Use UUID string
        db,
        ecosystem_slug=ecosystem_slug,
        display_name=memory.memory_category or f"Memory #{memory.memory_id[:8]}",
        summary=memory.content[:200] + "..." if len(memory.content) > 200 else memory.content
    )
    
    agent_ref = None
    if memory.entity_type == "agent":
        agent_ref = create_resource_reference(
            "agent",
            memory.entity_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
    
    conversation_ref = None
    if memory.source_conversation_id:
        conversation_ref = create_resource_reference(
            "conversation",
            memory.source_conversation_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
    
    ecosystem_ref = None
    if memory.ecosystem_id:
        ecosystem_ref = create_resource_reference(
            "ecosystem",
            memory.ecosystem_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
    
    # Build resource_refs dict
    resource_refs = {}
    if memory_ref:
        resource_refs["memory"] = memory_ref.to_dict()
    if agent_ref:
        resource_refs["agent"] = agent_ref.to_dict()
    if conversation_ref:
        resource_refs["conversation"] = conversation_ref.to_dict()
    if ecosystem_ref:
        resource_refs["ecosystem"] = ecosystem_ref.to_dict()
    
    # Get display name
    if memory.memory_category:
        display_name = f"Memory: {memory.memory_category}"
    elif memory.content:
        display_name = memory.content[:50] + "..." if len(memory.content) > 50 else memory.content
    else:
        display_name = f"Memory #{memory.memory_id[:8]}"
    
    return {
        "resource_refs": resource_refs,
        "display_name": display_name
    }


# --- Request/Response Models ---

class MemoryCreate(BaseModel):
    """Request model for creating a memory"""
    entity_type: str = Field(..., description="Entity type: 'user', 'agent', or 'ecosystem'")
    entity_id: int = Field(..., description="Entity ID (user_id, agent_id, or ecosystem_id)")
    category: str = Field(..., description="Memory category: 'preferences', 'facts', 'context', or 'goals'")
    content: str = Field(..., min_length=5, max_length=500, description="Memory content (5-500 chars)")
    importance: float = Field(0.5, ge=0.0, le=1.0, description="Importance score (0.0-1.0)")
    source_conversation_id: Optional[int] = Field(None, description="Source conversation ID (optional)")


class MemoryUpdate(BaseModel):
    """Request model for updating a memory"""
    content: Optional[str] = Field(None, min_length=5, max_length=500)
    importance: Optional[float] = Field(None, ge=0.0, le=1.0)
    category: Optional[str] = None


class MemoryRead(BaseModel):
    """Response model for memory detail"""
    id: int
    memory_id: str
    ecosystem_id: int
    entity_type: str
    entity_id: int
    entity_name: Optional[str] = Field(None, description="Resolved name of the entity (agent/user/ecosystem name)")
    category: str = Field(alias="memory_category")  # Map from DB column name
    content: str
    structured_data: Optional[Dict[str, Any]]
    importance_score: float
    accessed_count: int
    last_accessed_at: Optional[datetime]
    created_at: datetime
    updated_at: Optional[datetime]
    source_conversation_id: Optional[int]
    source_message_id: Optional[int]
    # Resource references
    resource_refs: Optional[Dict[str, Any]] = Field(default_factory=dict)
    display_name: str  # Always present (aliased from category/content)

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


class MemoryStats(BaseModel):
    """Response model for memory statistics"""
    total_memories: int
    by_category: Dict[str, int]
    average_importance: float
    total_accesses: int
    old_memories_180d: int
    low_importance_count: int
    ecosystem_id: Optional[int] = None


class EcosystemMemoryStats(BaseModel):
    """Per-ecosystem memory stats row in the platform-wide aggregator."""
    ecosystem_id: int
    ecosystem_slug: str
    ecosystem_name: str
    total_memories: int
    by_category: Dict[str, int]
    average_importance: float
    total_accesses: int
    old_memories_180d: int
    low_importance_count: int


class PlatformMemoryStatsResponse(BaseModel):
    """Cross-tenant memory aggregate. Mirrors the shape of
    ``PlatformOntologyStatsResponse`` and ``PlatformGlossaryStatsResponse``
    so a unified knowledge report can stitch all three uniformly.
    """
    ecosystems: List[EcosystemMemoryStats]
    total_ecosystems_with_memories: int
    total_memories_platform: int
    total_accesses_platform: int
    by_category_platform: Dict[str, int]


class MemorySearchRequest(BaseModel):
    """Request model for semantic search"""
    query: str = Field(..., min_length=3, description="Search query")
    entity_type: Optional[str] = Field(None, description="Filter by entity type")
    entity_id: Optional[int] = Field(None, description="Filter by entity ID")
    category: Optional[str] = Field(None, description="Filter by category")
    limit: int = Field(5, ge=1, le=50, description="Maximum results")


class MemorySearchResult(BaseModel):
    """Response model for search result"""
    id: str
    text: str
    data: Optional[Dict[str, Any]]
    score: float
    importance: float
    created_at: str
    accessed_count: int
    source_conversation_id: Optional[int] = Field(None, description="Source conversation ID (if extracted from conversation)")
    source_message_id: Optional[int] = Field(None, description="Source message ID (if extracted from conversation)")
    category: Optional[str] = Field(None, description="Memory category")


# --- Endpoints ---

@router.get("", response_model=List[MemoryRead])
def list_memories(
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    entity_type: Optional[str] = Query(None, description="Filter by entity type"),
    entity_id: Optional[int] = Query(None, description="Filter by entity ID"),
    category: Optional[str] = Query(None, description="Filter by category"),
    min_importance: Optional[float] = Query(None, ge=0.0, le=1.0, description="Minimum importance"),
    source_conversation_id: Optional[int] = Query(None, description="Filter by source conversation ID"),
    flagged_for_review: bool = Query(
        False,
        description=(
            "When true, returns only memories that the platform's review "
            "criteria flag for operator attention. The criteria are "
            "composed from the cascading memory config's ``review`` block "
            "(importance >= operator_review_threshold OR memory_category "
            "in operator_review_categories). Implements the "
            "endangered_persons_protocol step 2 surface."
        ),
    ),
    limit: int = Query(50, ge=1, le=200, description="Results limit"),
    offset: int = Query(0, ge=0, description="Results offset"),
    sort: str = Query("created_at", description="Sort field"),
    order: str = Query("desc", description="Sort order (asc/desc)"),
):
    """
    List memories in the current ecosystem.

    Supports filtering by entity type, entity ID, category, and importance.
    When ``flagged_for_review=true``, the endpoint composes the cascading-
    config review criteria (threshold + category list) and returns only
    memories matching either signal — the operator review-queue surface.
    """
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    # Build query
    query = db.query(AgentMemory).filter(AgentMemory.ecosystem_id == ecosystem_id)

    # Apply filters
    if entity_type:
        query = query.filter(AgentMemory.entity_type == entity_type)
    if entity_id is not None:
        query = query.filter(AgentMemory.entity_id == entity_id)
    if category:
        query = query.filter(AgentMemory.memory_category == category)
    if min_importance is not None:
        query = query.filter(AgentMemory.importance_score >= min_importance)
    if source_conversation_id is not None:
        query = query.filter(AgentMemory.source_conversation_id == source_conversation_id)

    # Operator-review queue — load the per-tenant criteria from the
    # cascading memory config and apply EITHER-OR. A memory matches when
    # importance >= operator_review_threshold OR category is in
    # operator_review_categories. The criteria themselves are tenant-
    # overridable; the endpoint just composes whatever the config says.
    if flagged_for_review:
        from sqlalchemy import or_
        from modules.cascading_config import CascadingConfigManager

        cfg_mgr = CascadingConfigManager(db)
        mem_cfg = cfg_mgr.get_agent_memory_config(ecosystem_id)
        review_cfg = (mem_cfg or {}).get("review", {}) or {}
        threshold = review_cfg.get("operator_review_threshold")
        categories = review_cfg.get("operator_review_categories") or []

        clauses = []
        if threshold is not None:
            clauses.append(AgentMemory.importance_score >= float(threshold))
        if categories:
            clauses.append(AgentMemory.memory_category.in_(list(categories)))

        if clauses:
            # Either-or — match any flagging signal.
            query = query.filter(or_(*clauses))
        # If the tenant has cleared both the threshold and the category
        # list, no clauses → the filter is a no-op (returns all memories
        # in the ecosystem). That's the explicit opt-out semantic; the
        # default config always has at least one clause active.
    
    # Apply sorting
    sort_field = getattr(AgentMemory, sort, AgentMemory.created_at)
    if order == "desc":
        query = query.order_by(sort_field.desc())
    else:
        query = query.order_by(sort_field.asc())
    
    # Apply pagination
    query = query.offset(offset).limit(limit)
    
    memories = query.all()
    
    # Get ecosystem slug for enrichment
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    ecosystem_slug = ecosystem.slug if ecosystem else None
    
    # Enrich with entity names and resource references
    enriched_memories = []
    for memory in memories:
        memory_dict = _enrich_memory_with_entity_name(memory, db)
        enrichment = _enrich_memory_response(memory, db, ecosystem_slug)
        memory_dict.update(enrichment)
        enriched_memories.append(MemoryRead(**memory_dict))
    
    return enriched_memories


@router.get("/stats", response_model=MemoryStats)
def get_memory_stats(
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Get memory statistics for the current ecosystem.
    """
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)
    
    manager = get_memory_manager(db)
    stats = manager.get_memory_stats(ecosystem_id=ecosystem_id)
    
    return MemoryStats(**stats)


@router.get("/categories")
def get_memory_categories():
    """
    Get list of valid memory categories.
    """
    return {
        "categories": [
            {"value": "preferences", "label": "Preferences", "description": "User likes, dislikes, communication style"},
            {"value": "facts", "label": "Facts", "description": "Important facts (allergies, location, occupation)"},
            {"value": "context", "label": "Context", "description": "Ongoing projects, technologies, goals"},
            {"value": "goals", "label": "Goals", "description": "User objectives and aspirations"}
        ]
    }


@router.get("/entity-types")
def get_entity_types():
    """
    Get list of valid entity types.
    """
    return {
        "entity_types": [
            {"value": "user", "label": "User", "description": "User-specific memories"},
            {"value": "agent", "label": "Agent", "description": "Agent-learned patterns and context"},
            {"value": "ecosystem", "label": "Ecosystem", "description": "Shared knowledge base"}
        ]
    }


@router.get("/{memory_id}", response_model=MemoryRead)
def get_memory(
    memory_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Get a specific memory by ID.
    """
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)
    
    memory = db.query(AgentMemory).filter(
        AgentMemory.id == memory_id,
        AgentMemory.ecosystem_id == ecosystem_id
    ).first()
    
    if not memory:
        raise HTTPException(status_code=404, detail="Memory not found")
    
    # Update access tracking
    memory.accessed_count += 1
    memory.last_accessed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(memory)
    
    # Get ecosystem slug for enrichment
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    ecosystem_slug = ecosystem.slug if ecosystem else None
    
    # Enrich with entity name and resource references
    enriched_memory = _enrich_memory_with_entity_name(memory, db)
    enrichment = _enrich_memory_response(memory, db, ecosystem_slug)
    enriched_memory.update(enrichment)
    
    return MemoryRead(**enriched_memory)


@router.post("", response_model=MemoryRead, status_code=status.HTTP_201_CREATED)
def create_memory(
    memory_data: MemoryCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Create a new memory manually.
    """
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)
    
    # Validate category
    valid_categories = ["preferences", "facts", "context", "goals"]
    if memory_data.category not in valid_categories:
        raise HTTPException(
            status_code=400, 
            detail=f"Invalid category. Must be one of: {', '.join(valid_categories)}"
        )
    
    # Validate entity type
    valid_entity_types = ["user", "agent", "ecosystem"]
    if memory_data.entity_type not in valid_entity_types:
        raise HTTPException(
            status_code=400, 
            detail=f"Invalid entity type. Must be one of: {', '.join(valid_entity_types)}"
        )
    
    # Create memory using memory store (handles embedding generation)
    import uuid
    memory_store = get_memory_store(db, ecosystem_id=ecosystem_id)
    
    memory_id = str(uuid.uuid4())
    namespace = (
        ecosystem_id,
        memory_data.entity_type,
        memory_data.entity_id,
        memory_data.category
    )
    
    memory_store.put(
        namespace,
        memory_id,
        {
            "text": memory_data.content,
            "importance": memory_data.importance,
        },
        source_conversation_id=memory_data.source_conversation_id
    )
    
    # Retrieve and return the created memory
    created_memory = db.query(AgentMemory).filter(
        AgentMemory.memory_id == memory_id
    ).first()
    
    # Get ecosystem slug for enrichment
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    ecosystem_slug = ecosystem.slug if ecosystem else None
    
    # Enrich with entity name and resource references
    enriched_memory = _enrich_memory_with_entity_name(created_memory, db)
    enrichment = _enrich_memory_response(created_memory, db, ecosystem_slug)
    enriched_memory.update(enrichment)
    
    return MemoryRead(**enriched_memory)


@router.put("/{memory_id}", response_model=MemoryRead)
def update_memory(
    memory_id: int,
    memory_data: MemoryUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Update an existing memory.
    """
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)
    
    memory = db.query(AgentMemory).filter(
        AgentMemory.id == memory_id,
        AgentMemory.ecosystem_id == ecosystem_id
    ).first()
    
    if not memory:
        raise HTTPException(status_code=404, detail="Memory not found")
    
    # Update fields
    if memory_data.content is not None:
        memory.content = memory_data.content
        # Regenerate embedding if content changed
        memory_store = get_memory_store(db, ecosystem_id=ecosystem_id)
        namespace = (
            memory.ecosystem_id,
            memory.entity_type,
            memory.entity_id,
            memory.memory_category
        )
        memory_store.put(
            namespace,
            memory.memory_id,
            {
                "text": memory_data.content,
                "importance": memory_data.importance or memory.importance_score,
            }
        )
    
    if memory_data.importance is not None:
        memory.importance_score = memory_data.importance
    
    if memory_data.category is not None:
        valid_categories = ["preferences", "facts", "context", "goals"]
        if memory_data.category not in valid_categories:
            raise HTTPException(
                status_code=400, 
                detail=f"Invalid category. Must be one of: {', '.join(valid_categories)}"
            )
        memory.memory_category = memory_data.category
    
    memory.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(memory)
    
    # Get ecosystem slug for enrichment
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    ecosystem_slug = ecosystem.slug if ecosystem else None
    
    # Enrich with entity name and resource references
    enriched_memory = _enrich_memory_with_entity_name(memory, db)
    enrichment = _enrich_memory_response(memory, db, ecosystem_slug)
    enriched_memory.update(enrichment)
    
    return MemoryRead(**enriched_memory)


@router.delete("/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_memory(
    memory_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Delete a memory.
    """
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)
    
    memory = db.query(AgentMemory).filter(
        AgentMemory.id == memory_id,
        AgentMemory.ecosystem_id == ecosystem_id
    ).first()
    
    if not memory:
        raise HTTPException(status_code=404, detail="Memory not found")
    
    db.delete(memory)
    db.commit()


@router.post("/search", response_model=List[MemorySearchResult])
def search_memories(
    search_request: MemorySearchRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Semantic search for memories using vector similarity.
    """
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)
    
    # Build namespace
    namespace = (
        ecosystem_id,
        search_request.entity_type or "user",
        search_request.entity_id or user.id,
        search_request.category or "preferences"
    )
    
    # Search using memory store
    memory_store = get_memory_store(db, ecosystem_id=ecosystem_id)
    results = memory_store.search(
        namespace,
        query=search_request.query,
        limit=search_request.limit
    )
    
    return [MemorySearchResult(**result) for result in results]


@router.post("/extract/{conversation_id}", status_code=status.HTTP_202_ACCEPTED)
async def trigger_extraction(
    conversation_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Manually trigger memory extraction for a conversation.
    
    Returns 202 Accepted immediately - extraction happens asynchronously.
    """
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)
    
    # Verify conversation exists and belongs to ecosystem
    conversation = db.query(Conversation).filter(
        Conversation.id == conversation_id,
        Conversation.ecosystem_id == ecosystem_id
    ).first()
    
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")
    
    # Trigger extraction (async)
    from modules.models import Message
    extractor = get_memory_extractor(db)
    messages = db.query(Message).filter(
        Message.conversation_id == conversation_id
    ).order_by(Message.created_at).all()
    
    # Run extraction
    memory_ids = await extractor.extract_from_conversation(conversation, messages)
    
    return {
        "status": "completed",
        "conversation_id": conversation_id,
        "memories_extracted": len(memory_ids),
        "memory_ids": memory_ids
    }


@router.get("/agent/{agent_id}/count")
def get_agent_memory_count(
    agent_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Get memory count for a specific agent.
    
    Returns total count and breakdown by category.
    """
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)
    
    # Count memories for this agent
    total = db.query(AgentMemory).filter(
        AgentMemory.ecosystem_id == ecosystem_id,
        AgentMemory.entity_type == "agent",
        AgentMemory.entity_id == agent_id
    ).count()
    
    # Count by category
    by_category = {}
    for category in ["preferences", "facts", "context", "goals"]:
        count = db.query(AgentMemory).filter(
            AgentMemory.ecosystem_id == ecosystem_id,
            AgentMemory.entity_type == "agent",
            AgentMemory.entity_id == agent_id,
            AgentMemory.memory_category == category
        ).count()
        by_category[category] = count
    
    return {
        "agent_id": agent_id,
        "total": total,
        "by_category": by_category
    }


@router.get("/agents/counts")
def get_agent_memory_counts_batch(
    request: Request,
    agent_ids: str = Query(
        ...,
        description="Comma-separated list of agent ids (max 100).",
    ),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Batched total-memory-count lookup for a list of agents.

    Used by surfaces that render a roster of agents and want a memory-count
    badge per card (the authenticated workspace agents page is the
    canonical caller). The previous N+1 pattern was N GET
    `/agent/{id}/count` calls; this endpoint collapses that to one
    GROUP BY query.

    Returns `{ counts: { [agent_id]: total } }`. Agents the caller asked
    about that have NO memories still appear in the map with value 0, so
    consumers can render badges deterministically without checking for
    key presence. Agents outside the caller's ecosystem are silently
    excluded — the memberships filter still applies.
    """
    MAX_IDS = 100
    raw_ids = [s.strip() for s in (agent_ids or "").split(",") if s.strip()]
    if not raw_ids:
        return {"counts": {}}
    try:
        parsed_ids: List[int] = list({int(x) for x in raw_ids})
    except ValueError:
        raise HTTPException(status_code=400, detail="agent_ids must be a comma-separated list of integers.")
    if len(parsed_ids) > MAX_IDS:
        raise HTTPException(
            status_code=400,
            detail=f"agent_ids may contain at most {MAX_IDS} entries (got {len(parsed_ids)}).",
        )

    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)

    rows = (
        db.query(AgentMemory.entity_id, func.count(AgentMemory.id))
        .filter(
            AgentMemory.ecosystem_id == ecosystem_id,
            AgentMemory.entity_type == "agent",
            AgentMemory.entity_id.in_(parsed_ids),
        )
        .group_by(AgentMemory.entity_id)
        .all()
    )

    # Pre-seed every requested id with zero so the response is
    # deterministic — consumers don't need to handle missing keys.
    counts: Dict[int, int] = {agent_id: 0 for agent_id in parsed_ids}
    for entity_id, total in rows:
        counts[int(entity_id)] = int(total)

    return {"counts": counts}


@router.get("/agent/{agent_id}/recent", response_model=List[MemoryRead])
def get_agent_recent_memories(
    agent_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    limit: int = Query(5, ge=1, le=20, description="Number of recent memories"),
):
    """
    Get recent memories for a specific agent.
    """
    ecosystem_id = get_ecosystem_id_from_header(request)
    require_ecosystem_membership(db, user, ecosystem_id)
    
    memories = db.query(AgentMemory).filter(
        AgentMemory.ecosystem_id == ecosystem_id,
        AgentMemory.entity_type == "agent",
        AgentMemory.entity_id == agent_id
    ).order_by(AgentMemory.created_at.desc()).limit(limit).all()
    
    # Get ecosystem slug for enrichment
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    ecosystem_slug = ecosystem.slug if ecosystem else None
    
    # Enrich with entity names and resource references
    enriched_memories = []
    for memory in memories:
        memory_dict = _enrich_memory_with_entity_name(memory, db)
        enrichment = _enrich_memory_response(memory, db, ecosystem_slug)
        memory_dict.update(enrichment)
        enriched_memories.append(MemoryRead(**memory_dict))
    
    return enriched_memories


@router.post("/prune", status_code=status.HTTP_200_OK)
def prune_old_memories(
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    age_days: int = Query(180, ge=30, le=730, description="Delete memories older than this"),
    importance_threshold: float = Query(0.3, ge=0.0, le=1.0, description="Delete memories below this importance"),
    accessed_threshold: int = Query(0, ge=0, description="Delete memories accessed less than this"),
):
    """
    Manually prune old, low-importance memories.
    
    Admin/superuser only.
    """
    ecosystem_id = get_ecosystem_id_from_header(request)
    
    # Require admin role
    if not user.is_superuser:
        membership = db.query(UserEcosystemMembership).filter_by(
            user_id=user.id, 
            ecosystem_id=ecosystem_id
        ).first()
        if not membership or membership.role not in ['admin', 'owner']:
            raise HTTPException(
                status_code=403, 
                detail="Admin role required"
            )
    
    # Prune memories
    manager = get_memory_manager(db)
    result = manager.prune_old_low_importance_memories(
        age_days=age_days,
        importance_threshold=importance_threshold,
        accessed_threshold=accessed_threshold
    )
    
    return {
        "status": "success",
        "pruned": result["pruned"],
        "criteria": {
            "age_days": age_days,
            "importance_threshold": importance_threshold,
            "accessed_threshold": accessed_threshold
        }
    }


@router.get("/admin/all-stats", response_model=PlatformMemoryStatsResponse)
def get_platform_memory_stats(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_superuser),
):
    """Cross-tenant memory statistics (superuser only).

    Returns per-ecosystem stats + platform-wide totals. Mirrors the
    shape of ``/ontology/admin/all-stats`` and
    ``/glossary/admin/platform-stats`` so a unified knowledge report
    can stitch all three uniformly.

    Active and inactive ecosystems are both included so degraded
    tenants don't disappear from the inventory. A tenant with zero
    memories shows up with ``total_memories=0`` rather than being
    omitted.
    """
    manager = get_memory_manager(db)
    ecosystems = db.query(Ecosystem).order_by(Ecosystem.id.asc()).all()

    per_eco: List[EcosystemMemoryStats] = []
    total_memories = 0
    total_accesses = 0
    by_category_platform: Dict[str, int] = {}
    ecosystems_with_memories = 0

    for eco in ecosystems:
        stats = manager.get_memory_stats(ecosystem_id=eco.id) or {}
        eco_total = int(stats.get("total_memories", 0) or 0)
        eco_accesses = int(stats.get("total_accesses", 0) or 0)
        eco_by_cat = stats.get("by_category", {}) or {}

        if eco_total > 0:
            ecosystems_with_memories += 1
        total_memories += eco_total
        total_accesses += eco_accesses
        for category, count in eco_by_cat.items():
            by_category_platform[category] = (
                by_category_platform.get(category, 0) + int(count or 0)
            )

        per_eco.append(EcosystemMemoryStats(
            ecosystem_id=eco.id,
            ecosystem_slug=eco.slug,
            ecosystem_name=eco.name,
            total_memories=eco_total,
            by_category=eco_by_cat,
            average_importance=float(stats.get("average_importance", 0.0) or 0.0),
            total_accesses=eco_accesses,
            old_memories_180d=int(stats.get("old_memories_180d", 0) or 0),
            low_importance_count=int(stats.get("low_importance_count", 0) or 0),
        ))

    return PlatformMemoryStatsResponse(
        ecosystems=per_eco,
        total_ecosystems_with_memories=ecosystems_with_memories,
        total_memories_platform=total_memories,
        total_accesses_platform=total_accesses,
        by_category_platform=by_category_platform,
    )
