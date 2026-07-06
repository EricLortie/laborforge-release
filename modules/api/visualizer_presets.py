"""
Visualizer Presets API

CRUD operations for audio visualizer preset configurations.
Supports system-wide and ecosystem-specific presets.
"""

from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import or_, and_
import re

from modules.database import get_db
from modules.models import VisualizerPreset, User
from modules.schemas.audio_visualizer import (
    VisualizerConfig,
    VisualizerPreset as VisualizerPresetSchema,
    VisualizerPresetList,
    VisualizerType,
)
from modules.api.auth import current_active_user, get_current_superuser
from modules.api.dependencies import get_current_ecosystem_id
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/visualizer-presets", tags=["visualizer-presets"])


# =============================================================================
# Request/Response Schemas
# =============================================================================

class CreatePresetRequest(BaseModel):
    """Request body for creating a visualizer preset."""
    name: str = Field(..., min_length=1, max_length=100)
    description: Optional[str] = None
    category: str = Field(default="general", max_length=50)
    config: VisualizerConfig
    is_default: bool = False
    tags: List[str] = Field(default_factory=list)


class UpdatePresetRequest(BaseModel):
    """Request body for updating a visualizer preset."""
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    description: Optional[str] = None
    category: Optional[str] = Field(None, max_length=50)
    config: Optional[VisualizerConfig] = None
    is_default: Optional[bool] = None
    tags: Optional[List[str]] = None


class PresetResponse(BaseModel):
    """Response for a single preset."""
    id: int
    ecosystem_id: Optional[int]
    name: str
    slug: str
    description: Optional[str]
    category: str
    visualizer_type: str
    config: dict
    is_default: bool
    is_system: bool
    is_featured: bool
    usage_count: int
    thumbnail_url: Optional[str]
    tags: List[str]
    created_at: str
    updated_at: str


class PresetListResponse(BaseModel):
    """Response for preset list."""
    presets: List[PresetResponse]
    total: int


# =============================================================================
# Helper Functions
# =============================================================================

from modules.utils.slug_generator import slugify as _shared_slugify


def slugify(text: str) -> str:
    """Convert text to URL-safe slug (delegates to the shared slugifier)."""
    return _shared_slugify(text, max_length=100)


def preset_to_response(preset: VisualizerPreset) -> PresetResponse:
    """Convert database model to response."""
    return PresetResponse(
        id=preset.id,
        ecosystem_id=preset.ecosystem_id,
        name=preset.name,
        slug=preset.slug,
        description=preset.description,
        category=preset.category,
        visualizer_type=preset.visualizer_type,
        config=preset.config,
        is_default=preset.is_default,
        is_system=preset.is_system,
        is_featured=preset.is_featured,
        usage_count=preset.usage_count,
        thumbnail_url=preset.thumbnail_url,
        tags=preset.tags or [],
        created_at=preset.created_at.isoformat() if preset.created_at else "",
        updated_at=preset.updated_at.isoformat() if preset.updated_at else "",
    )


# =============================================================================
# API Endpoints
# =============================================================================

@router.get("", response_model=PresetListResponse)
async def list_presets(
    category: Optional[str] = Query(None, description="Filter by category"),
    visualizer_type: Optional[str] = Query(None, description="Filter by visualizer type"),
    include_system: bool = Query(True, description="Include system presets"),
    featured_only: bool = Query(False, description="Only show featured presets"),
    search: Optional[str] = Query(None, description="Search by name"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    List visualizer presets.

    Returns both ecosystem-specific and system presets (if include_system=True).
    """
    query = db.query(VisualizerPreset)

    # Filter by ecosystem (include system presets if requested)
    if include_system:
        query = query.filter(
            or_(
                VisualizerPreset.ecosystem_id == ecosystem_id,
                VisualizerPreset.ecosystem_id.is_(None)
            )
        )
    else:
        query = query.filter(VisualizerPreset.ecosystem_id == ecosystem_id)

    # Apply filters
    if category:
        query = query.filter(VisualizerPreset.category == category)

    if visualizer_type:
        query = query.filter(VisualizerPreset.visualizer_type == visualizer_type)

    if featured_only:
        query = query.filter(VisualizerPreset.is_featured == True)

    if search:
        query = query.filter(VisualizerPreset.name.ilike(f"%{search}%"))

    # Get total count
    total = query.count()

    # Order and paginate
    presets = (
        query
        .order_by(
            VisualizerPreset.is_system.desc(),  # System presets first
            VisualizerPreset.is_featured.desc(),  # Featured next
            VisualizerPreset.usage_count.desc(),  # Most used
            VisualizerPreset.name.asc(),
        )
        .offset(skip)
        .limit(limit)
        .all()
    )

    return PresetListResponse(
        presets=[preset_to_response(p) for p in presets],
        total=total,
    )


@router.get("/types")
async def list_visualizer_types():
    """
    List all available visualizer types.
    """
    return {
        "types": [
            {"id": "bars", "name": "Bars", "description": "Classic equalizer bars"},
            {"id": "waveform", "name": "Waveform", "description": "Oscilloscope-style waveform"},
            {"id": "radial", "name": "Radial", "description": "Circular/radial bars"},
            {"id": "particles", "name": "Particles", "description": "Reactive particle system"},
            {"id": "orb", "name": "Orb", "description": "Pulsing energy orb"},
            {"id": "neural", "name": "Neural", "description": "AI-themed node network"},
            {"id": "spectrum", "name": "Spectrum", "description": "Gradient spectrum display"},
            {"id": "blocks", "name": "Blocks", "description": "Grid of reactive blocks"},
        ]
    }


@router.get("/categories")
async def list_categories(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    List all preset categories in use.
    """
    categories = (
        db.query(VisualizerPreset.category)
        .filter(
            or_(
                VisualizerPreset.ecosystem_id == ecosystem_id,
                VisualizerPreset.ecosystem_id.is_(None)
            )
        )
        .distinct()
        .all()
    )

    return {"categories": [c[0] for c in categories if c[0]]}


@router.get("/{preset_id}", response_model=PresetResponse)
async def get_preset(
    preset_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get a specific visualizer preset by ID.
    """
    preset = (
        db.query(VisualizerPreset)
        .filter(
            VisualizerPreset.id == preset_id,
            or_(
                VisualizerPreset.ecosystem_id == ecosystem_id,
                VisualizerPreset.ecosystem_id.is_(None)
            )
        )
        .first()
    )

    if not preset:
        raise HTTPException(status_code=404, detail="Preset not found")

    # Increment usage count
    preset.usage_count += 1
    db.commit()

    return preset_to_response(preset)


@router.get("/by-slug/{slug}", response_model=PresetResponse)
async def get_preset_by_slug(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get a specific visualizer preset by slug.
    """
    preset = (
        db.query(VisualizerPreset)
        .filter(
            VisualizerPreset.slug == slug,
            or_(
                VisualizerPreset.ecosystem_id == ecosystem_id,
                VisualizerPreset.ecosystem_id.is_(None)
            )
        )
        .first()
    )

    if not preset:
        raise HTTPException(status_code=404, detail="Preset not found")

    return preset_to_response(preset)


@router.post("", response_model=PresetResponse, status_code=201)
async def create_preset(
    request: CreatePresetRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Create a new visualizer preset.
    """
    slug = slugify(request.name)

    # Check for existing slug in this ecosystem
    existing = (
        db.query(VisualizerPreset)
        .filter(
            VisualizerPreset.ecosystem_id == ecosystem_id,
            VisualizerPreset.slug == slug,
        )
        .first()
    )

    if existing:
        # Append number to make unique
        count = 1
        while True:
            new_slug = f"{slug}-{count}"
            exists = (
                db.query(VisualizerPreset)
                .filter(
                    VisualizerPreset.ecosystem_id == ecosystem_id,
                    VisualizerPreset.slug == new_slug,
                )
                .first()
            )
            if not exists:
                slug = new_slug
                break
            count += 1

    # If setting as default, unset other defaults of same type
    if request.is_default:
        db.query(VisualizerPreset).filter(
            VisualizerPreset.ecosystem_id == ecosystem_id,
            VisualizerPreset.visualizer_type == request.config.type,
            VisualizerPreset.is_default == True,
        ).update({"is_default": False})

    preset = VisualizerPreset(
        ecosystem_id=ecosystem_id,
        created_by_user_id=current_user.id,
        name=request.name,
        slug=slug,
        description=request.description,
        category=request.category,
        visualizer_type=request.config.type,
        config=request.config.model_dump(),
        is_default=request.is_default,
        is_system=False,
        is_featured=False,
        tags=request.tags,
    )

    db.add(preset)
    db.commit()
    db.refresh(preset)

    return preset_to_response(preset)


@router.put("/{preset_id}", response_model=PresetResponse)
async def update_preset(
    preset_id: int,
    request: UpdatePresetRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Update an existing visualizer preset.

    Cannot update system presets unless superuser.
    """
    preset = (
        db.query(VisualizerPreset)
        .filter(
            VisualizerPreset.id == preset_id,
            VisualizerPreset.ecosystem_id == ecosystem_id,
        )
        .first()
    )

    if not preset:
        raise HTTPException(status_code=404, detail="Preset not found")

    if preset.is_system and not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Cannot modify system presets")

    # Update fields
    if request.name is not None:
        preset.name = request.name
        preset.slug = slugify(request.name)

    if request.description is not None:
        preset.description = request.description

    if request.category is not None:
        preset.category = request.category

    if request.config is not None:
        preset.config = request.config.model_dump()
        preset.visualizer_type = request.config.type

    if request.is_default is not None:
        if request.is_default:
            # Unset other defaults of same type
            db.query(VisualizerPreset).filter(
                VisualizerPreset.ecosystem_id == ecosystem_id,
                VisualizerPreset.visualizer_type == preset.visualizer_type,
                VisualizerPreset.is_default == True,
                VisualizerPreset.id != preset_id,
            ).update({"is_default": False})
        preset.is_default = request.is_default

    if request.tags is not None:
        preset.tags = request.tags

    db.commit()
    db.refresh(preset)

    return preset_to_response(preset)


@router.delete("/{preset_id}", status_code=204)
async def delete_preset(
    preset_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Delete a visualizer preset.

    Cannot delete system presets.
    """
    preset = (
        db.query(VisualizerPreset)
        .filter(
            VisualizerPreset.id == preset_id,
            VisualizerPreset.ecosystem_id == ecosystem_id,
        )
        .first()
    )

    if not preset:
        raise HTTPException(status_code=404, detail="Preset not found")

    if preset.is_system:
        raise HTTPException(status_code=403, detail="Cannot delete system presets")

    db.delete(preset)
    db.commit()

    return None


@router.post("/{preset_id}/duplicate", response_model=PresetResponse, status_code=201)
async def duplicate_preset(
    preset_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Duplicate an existing preset (including system presets).
    """
    source = (
        db.query(VisualizerPreset)
        .filter(
            VisualizerPreset.id == preset_id,
            or_(
                VisualizerPreset.ecosystem_id == ecosystem_id,
                VisualizerPreset.ecosystem_id.is_(None)
            )
        )
        .first()
    )

    if not source:
        raise HTTPException(status_code=404, detail="Preset not found")

    # Generate unique name and slug
    new_name = f"{source.name} (Copy)"
    slug = slugify(new_name)

    count = 1
    while True:
        exists = (
            db.query(VisualizerPreset)
            .filter(
                VisualizerPreset.ecosystem_id == ecosystem_id,
                VisualizerPreset.slug == slug,
            )
            .first()
        )
        if not exists:
            break
        count += 1
        new_name = f"{source.name} (Copy {count})"
        slug = slugify(new_name)

    preset = VisualizerPreset(
        ecosystem_id=ecosystem_id,
        created_by_user_id=current_user.id,
        name=new_name,
        slug=slug,
        description=source.description,
        category=source.category,
        visualizer_type=source.visualizer_type,
        config=source.config.copy() if source.config else {},
        is_default=False,
        is_system=False,
        is_featured=False,
        tags=source.tags.copy() if source.tags else [],
    )

    db.add(preset)
    db.commit()
    db.refresh(preset)

    return preset_to_response(preset)


# =============================================================================
# Admin Endpoints (Superuser Only)
# =============================================================================

@router.post("/system", response_model=PresetResponse, status_code=201)
async def create_system_preset(
    request: CreatePresetRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_superuser),
):
    """
    Create a system-wide preset (superuser only).
    """
    slug = slugify(request.name)

    # Check for existing system preset with same slug
    existing = (
        db.query(VisualizerPreset)
        .filter(
            VisualizerPreset.ecosystem_id.is_(None),
            VisualizerPreset.slug == slug,
        )
        .first()
    )

    if existing:
        raise HTTPException(
            status_code=400,
            detail=f"System preset with slug '{slug}' already exists"
        )

    preset = VisualizerPreset(
        ecosystem_id=None,
        created_by_user_id=current_user.id,
        name=request.name,
        slug=slug,
        description=request.description,
        category=request.category,
        visualizer_type=request.config.type,
        config=request.config.model_dump(),
        is_default=request.is_default,
        is_system=True,
        is_featured=False,
        tags=request.tags,
    )

    db.add(preset)
    db.commit()
    db.refresh(preset)

    return preset_to_response(preset)


@router.put("/system/{preset_id}/featured", response_model=PresetResponse)
async def set_preset_featured(
    preset_id: int,
    featured: bool = Query(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_superuser),
):
    """
    Set or unset a preset as featured (superuser only).
    """
    preset = db.query(VisualizerPreset).filter(VisualizerPreset.id == preset_id).first()

    if not preset:
        raise HTTPException(status_code=404, detail="Preset not found")

    preset.is_featured = featured
    db.commit()
    db.refresh(preset)

    return preset_to_response(preset)
