"""
Glossary API endpoints.

Provides REST access to vocabulary management including:
- Term lookup (with cascading resolution)
- Definition retrieval
- Term search
- CRUD operations
- Hierarchy navigation
- Statistics
"""

from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import User, Ecosystem, GlossaryTerm
from modules.api.auth import current_active_user, get_current_superuser
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.api.dependencies import get_current_ecosystem_id
from modules.log_handlers_utils import get_logger
from modules.services.glossary_service import GlossaryService
from modules.schemas.glossary import (
    GlossaryTermResponse,
    GlossaryLookupResponse,
    GlossaryDefinitionResponse,
    GlossaryTermCreate,
    GlossaryTermUpdate,
    GlossaryTermDeprecate,
    GlossarySearchResponse,
    GlossaryDomainsResponse,
    GlossaryHierarchyResponse,
    GlossaryStatsResponse,
    PlatformGlossaryStatsResponse,
)

router = APIRouter(prefix="/glossary", tags=["glossary"])
logger = get_logger(__name__)


# =============================================================================
# TERM LOOKUP (Primary Agent Interface)
# =============================================================================

@router.get("/lookup", response_model=GlossaryLookupResponse)
def lookup_term(
    term: str = Query(..., description="Term to look up"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Look up a term with cascading resolution.

    Resolution order:
    1. Ecosystem-specific term (exact match)
    2. Ecosystem alias match
    3. Platform-wide term (exact match)
    4. Platform alias match

    Returns the first match found, with indication if matched via alias.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = GlossaryService(db, ecosystem_id)
    result = service.lookup_term(term)

    if result:
        return GlossaryLookupResponse(
            found=True,
            term=GlossaryTermResponse(**result),
            query=term
        )

    return GlossaryLookupResponse(found=False, term=None, query=term)


@router.get("/define", response_model=GlossaryDefinitionResponse)
def get_definition(
    term: str = Query(..., description="Term to define"),
    short: bool = Query(False, description="Return short definition if available"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get just the definition for a term (convenience endpoint).

    Useful for quick lookups without full term metadata.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = GlossaryService(db, ecosystem_id)
    result = service.lookup_term(term)

    if result:
        definition = result.get("short_definition") if short and result.get("short_definition") else result.get("definition")
        return GlossaryDefinitionResponse(
            found=True,
            term=result["term"],
            definition=result.get("definition"),
            short_definition=result.get("short_definition")
        )

    return GlossaryDefinitionResponse(found=False, term=term)


# =============================================================================
# SEARCH
# =============================================================================

@router.get("/terms", response_model=GlossarySearchResponse)
def search_terms(
    q: str = Query("", description="Search query for terms/definitions"),
    domain: Optional[str] = Query(None, description="Filter by domain"),
    include_platform: bool = Query(True, description="Include platform-wide terms"),
    include_deprecated: bool = Query(False, description="Include deprecated terms"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Search glossary terms.

    Searches term names, definitions, and aliases.
    Results include both ecosystem-specific and platform-wide terms by default.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = GlossaryService(db, ecosystem_id)

    terms = service.search_terms(
        query=q if q else None,
        domain=domain,
        include_platform=include_platform,
        include_deprecated=include_deprecated,
        limit=limit,
        offset=skip
    )

    total = service.count_terms(
        domain=domain,
        include_platform=include_platform,
        include_deprecated=include_deprecated
    )

    return GlossarySearchResponse(
        total=total,
        skip=skip,
        limit=limit,
        results=[GlossaryTermResponse(**t) for t in terms]
    )


@router.get("/domains", response_model=GlossaryDomainsResponse)
def list_domains(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get list of all domains in use."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = GlossaryService(db, ecosystem_id)
    domains = service.list_domains()

    return GlossaryDomainsResponse(domains=domains, count=len(domains))


# =============================================================================
# TERM CRUD
# =============================================================================

@router.get("/terms/{term_id}", response_model=GlossaryTermResponse)
def get_term(
    term_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get a specific term by ID."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    term = db.query(GlossaryTerm).filter(
        GlossaryTerm.id == term_id,
        GlossaryTerm.archived_at.is_(None)
    ).first()

    if not term:
        raise HTTPException(status_code=404, detail=f"Term {term_id} not found")

    # Check access
    if term.ecosystem_id is not None and term.ecosystem_id != ecosystem_id:
        raise HTTPException(status_code=403, detail="Term belongs to different ecosystem")

    service = GlossaryService(db, ecosystem_id)
    return GlossaryTermResponse(**service._term_to_dict(term))


@router.post("/terms", response_model=GlossaryTermResponse, status_code=201)
def create_term(
    body: GlossaryTermCreate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Create a new glossary term.

    If a term with the same name already exists in the scope,
    it will be updated instead.

    Set platform_wide=true to create a platform-wide term (superuser only).
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    # Platform-wide terms require superuser
    if body.platform_wide and not user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="Only superusers can create platform-wide terms"
        )

    service = GlossaryService(db, ecosystem_id)

    result = service.add_term(
        term=body.term,
        definition=body.definition,
        short_definition=body.short_definition,
        aliases=body.aliases,
        domain=body.domain,
        tags=body.tags,
        example=body.example,
        notes=body.notes,
        broader_term=body.broader_term,
        status=body.status,
        source_type="api",
        source_id=f"user_{user.id}",
        added_by_user_id=user.id,
        platform_wide=body.platform_wide
    )

    return GlossaryTermResponse(**result)


@router.patch("/terms/{term_id}", response_model=GlossaryTermResponse)
def update_term(
    term_id: int,
    body: GlossaryTermUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Update an existing glossary term."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    # Check term exists and access
    term = db.query(GlossaryTerm).filter(GlossaryTerm.id == term_id).first()
    if not term:
        raise HTTPException(status_code=404, detail=f"Term {term_id} not found")

    # Platform terms require superuser
    if term.ecosystem_id is None and not user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="Only superusers can update platform-wide terms"
        )

    # Ecosystem terms require membership
    if term.ecosystem_id is not None and term.ecosystem_id != ecosystem_id:
        raise HTTPException(status_code=403, detail="Term belongs to different ecosystem")

    service = GlossaryService(db, ecosystem_id)

    # Build update kwargs from non-None values
    update_kwargs = {}
    if body.definition is not None:
        update_kwargs["definition"] = body.definition
    if body.short_definition is not None:
        update_kwargs["short_definition"] = body.short_definition
    if body.aliases is not None:
        update_kwargs["aliases"] = body.aliases
    if body.domain is not None:
        update_kwargs["domain"] = body.domain
    if body.tags is not None:
        update_kwargs["tags"] = body.tags
    if body.example is not None:
        update_kwargs["example"] = body.example
    if body.notes is not None:
        update_kwargs["notes"] = body.notes
    if body.status is not None:
        update_kwargs["status"] = body.status

    if not update_kwargs:
        raise HTTPException(status_code=400, detail="No fields to update")

    result = service.update_term(term_id, **update_kwargs)
    if not result:
        raise HTTPException(status_code=404, detail=f"Term {term_id} not found")

    return GlossaryTermResponse(**result)


@router.post("/terms/{term_id}/deprecate", response_model=GlossaryTermResponse)
def deprecate_term(
    term_id: int,
    body: GlossaryTermDeprecate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Mark a term as deprecated."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    # Check access
    term = db.query(GlossaryTerm).filter(GlossaryTerm.id == term_id).first()
    if not term:
        raise HTTPException(status_code=404, detail=f"Term {term_id} not found")

    if term.ecosystem_id is None and not user.is_superuser:
        raise HTTPException(status_code=403, detail="Only superusers can deprecate platform terms")

    if term.ecosystem_id is not None and term.ecosystem_id != ecosystem_id:
        raise HTTPException(status_code=403, detail="Term belongs to different ecosystem")

    service = GlossaryService(db, ecosystem_id)
    result = service.deprecate_term(term_id, body.reason, body.superseded_by)

    if not result:
        raise HTTPException(status_code=404, detail=f"Term {term_id} not found")

    return GlossaryTermResponse(**result)


@router.delete("/terms/{term_id}")
def archive_term(
    term_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Archive a term (soft delete)."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    # Check access
    term = db.query(GlossaryTerm).filter(GlossaryTerm.id == term_id).first()
    if not term:
        raise HTTPException(status_code=404, detail=f"Term {term_id} not found")

    if term.ecosystem_id is None and not user.is_superuser:
        raise HTTPException(status_code=403, detail="Only superusers can archive platform terms")

    if term.ecosystem_id is not None and term.ecosystem_id != ecosystem_id:
        raise HTTPException(status_code=403, detail="Term belongs to different ecosystem")

    service = GlossaryService(db, ecosystem_id)
    success = service.archive_term(term_id)

    if not success:
        raise HTTPException(status_code=404, detail=f"Term {term_id} not found")

    return {"message": f"Term {term_id} archived", "term_id": term_id}


# =============================================================================
# HIERARCHY
# =============================================================================

@router.get("/terms/{term_id}/hierarchy", response_model=GlossaryHierarchyResponse)
def get_term_hierarchy(
    term_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get term hierarchy (broader and narrower terms).

    Returns the term with its parent (broader) term and child (narrower) terms.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = GlossaryService(db, ecosystem_id)
    result = service.get_term_hierarchy(term_id)

    if not result:
        raise HTTPException(status_code=404, detail=f"Term {term_id} not found")

    return GlossaryHierarchyResponse(
        term=GlossaryTermResponse(**result["term"]),
        broader=GlossaryTermResponse(**result["broader"]) if result.get("broader") else None,
        narrower=[GlossaryTermResponse(**t) for t in result.get("narrower", [])]
    )


# =============================================================================
# STATISTICS
# =============================================================================

@router.get("/stats", response_model=GlossaryStatsResponse)
def get_stats(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get glossary statistics for this ecosystem."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = GlossaryService(db, ecosystem_id)
    stats = service.get_stats()

    return GlossaryStatsResponse(**stats)


# =============================================================================
# ADMIN ENDPOINTS (Superuser Only)
# =============================================================================

@router.get("/admin/platform-stats", response_model=PlatformGlossaryStatsResponse)
def get_platform_stats(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_superuser),
):
    """Get platform-wide glossary statistics (superuser only)."""
    from sqlalchemy import func

    # Platform terms
    platform_count = db.query(func.count(GlossaryTerm.id)).filter(
        GlossaryTerm.ecosystem_id.is_(None),
        GlossaryTerm.archived_at.is_(None)
    ).scalar() or 0

    # Ecosystem terms
    ecosystem_count = db.query(func.count(GlossaryTerm.id)).filter(
        GlossaryTerm.ecosystem_id.isnot(None),
        GlossaryTerm.archived_at.is_(None)
    ).scalar() or 0

    # Ecosystems with terms
    ecosystems_with_terms = db.query(
        func.count(func.distinct(GlossaryTerm.ecosystem_id))
    ).filter(
        GlossaryTerm.ecosystem_id.isnot(None),
        GlossaryTerm.archived_at.is_(None)
    ).scalar() or 0

    # All domains
    domains = db.query(GlossaryTerm.domain).filter(
        GlossaryTerm.domain.isnot(None),
        GlossaryTerm.archived_at.is_(None)
    ).distinct().all()

    return PlatformGlossaryStatsResponse(
        total_platform_terms=platform_count,
        total_ecosystem_terms=ecosystem_count,
        ecosystems_with_terms=ecosystems_with_terms,
        domains=sorted([d[0] for d in domains if d[0]])
    )


@router.post("/admin/invalidate-cache")
def invalidate_cache(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_superuser),
):
    """Invalidate all glossary caches (superuser only)."""
    service = GlossaryService(db, None)
    service.invalidate_all_cache()

    return {"message": "Glossary cache invalidated"}
