from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from pydantic import BaseModel

from modules.database import get_db
from modules.models import ContentCategory, Ecosystem, Content
from modules.api.dependencies import get_request_ecosystem_id
from modules.constants import ADMIN_ECOSYSTEM_ID

router = APIRouter()


def _validate_default_view_style(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    v = str(value).strip()
    if not v:
        return None
    allowed = {"file", "newsletter", "magazine"}
    if v not in allowed:
        raise HTTPException(status_code=400, detail="default_view_style must be one of: file, newsletter, magazine")
    return v


def _set_category_default_view_style(
    db: Session,
    *,
    ecosystem_id: int,
    category_slug: str,
    style: Optional[str],
) -> None:
    """
    Persist per-category default view style in Ecosystem.settings.content_views.by_category.

    This intentionally avoids a schema migration by storing taxonomy presentation
    defaults in the existing JSON settings column with cascading behavior.
    """
    eco = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not eco:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    settings = eco.settings or {}
    if not isinstance(settings, dict):
        settings = {}

    content_views = settings.get("content_views")
    if not isinstance(content_views, dict):
        content_views = {}

    by_category = content_views.get("by_category")
    if not isinstance(by_category, dict):
        by_category = {}

    if style:
        by_category[str(category_slug)] = {"style": style}
    else:
        by_category.pop(str(category_slug), None)

    content_views["by_category"] = by_category
    settings["content_views"] = content_views
    eco.settings = settings
    db.commit()

# ============================================================================
# Pydantic Models
# ============================================================================

class CategoryCreate(BaseModel):
    slug: str
    name: str
    description: Optional[str] = None
    icon: str = "Article"
    is_public: bool = True
    display_order: int = 0
    default_view_style: Optional[str] = None  # file | newsletter | magazine

class CategoryUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    icon: Optional[str] = None
    is_public: Optional[bool] = None
    display_order: Optional[int] = None
    default_view_style: Optional[str] = None  # file | newsletter | magazine

class CategoryResponse(BaseModel):
    id: int
    ecosystem_id: int
    slug: str
    name: str
    description: Optional[str]
    icon: str
    is_public: bool
    is_system: bool
    display_order: int
    default_view_style: Optional[str] = None
    document_count: int = 0  # Number of documents in this category

    class Config:
        from_attributes = True  # Pydantic V2: renamed from orm_mode

# ============================================================================
# Ecosystem-specific routes (for frontend compatibility)
# ============================================================================

@router.get("/ecosystems/{ecosystem_id}/categories", response_model=List[CategoryResponse])
async def list_ecosystem_categories(
    ecosystem_id: int,
    db: Session = Depends(get_db)
):
    """
    List categories for a specific ecosystem with document counts.
    Includes system categories from Admin (id=1) unless overridden.
    """
    # 1. Get Admin/System categories
    system_categories = db.query(ContentCategory).filter(
        ContentCategory.ecosystem_id == ADMIN_ECOSYSTEM_ID,
        ContentCategory.is_system == True
    ).all()

    # 2. Get Local categories
    local_categories = db.query(ContentCategory).filter(
        ContentCategory.ecosystem_id == ecosystem_id
    ).all()

    # 3. Merge logic: Local overrides System if slug matches
    merged_categories = {}
    
    # Add system categories first
    for cat in system_categories:
        merged_categories[cat.slug] = cat
        
    # Override with local categories
    for cat in local_categories:
        merged_categories[cat.slug] = cat
        
    # Convert to list and sort
    result = list(merged_categories.values())
    result.sort(key=lambda x: (x.display_order, x.name))
    
    # 4. Add document counts for this ecosystem
    # Also include per-category view style from cascading config (stored in Ecosystem.settings.content_views.by_category)
    try:
        from modules.cascading_config import CascadingConfigManager
        cfg_mgr = CascadingConfigManager(db)
        content_views, _, _ = cfg_mgr.get_content_views_config(ecosystem_id)
        by_category = content_views.get("by_category") if isinstance(content_views, dict) else None
        by_category = by_category if isinstance(by_category, dict) else {}
    except Exception:
        by_category = {}

    response_data = []
    for category in result:
        # Count documents in this category for this ecosystem
        doc_count = db.query(Content).filter(
            Content.category_id == category.id,
            Content.ecosystem_id == ecosystem_id
        ).count()
        
        # Convert to dict and add count
        cat_dict = {
            "id": category.id,
            "ecosystem_id": category.ecosystem_id,
            "slug": category.slug,
            "name": category.name,
            "description": category.description,
            "icon": category.icon,
            "is_public": category.is_public,
            "is_system": category.is_system,
            "display_order": category.display_order,
            "default_view_style": (by_category.get(category.slug) or {}).get("style") if category.slug else None,
            "document_count": doc_count
        }
        response_data.append(CategoryResponse(**cat_dict))
    
    return response_data

@router.post("/ecosystems/{ecosystem_id}/categories", response_model=CategoryResponse)
async def create_ecosystem_category(
    ecosystem_id: int,
    category: CategoryCreate,
    db: Session = Depends(get_db)
):
    """Create a new category for a specific ecosystem."""
    # Check for existing slug in this ecosystem
    existing = db.query(ContentCategory).filter(
        ContentCategory.ecosystem_id == ecosystem_id,
        ContentCategory.slug == category.slug
    ).first()
    
    if existing:
        raise HTTPException(status_code=400, detail="Category with this slug already exists")

    payload = category.dict()
    requested_style = _validate_default_view_style(payload.pop("default_view_style", None))

    new_category = ContentCategory(
        ecosystem_id=ecosystem_id,
        **payload,
        is_system=(ecosystem_id == ADMIN_ECOSYSTEM_ID) # Only Admin can create system categories
    )
    
    db.add(new_category)
    db.commit()
    db.refresh(new_category)
    if requested_style is not None:
        _set_category_default_view_style(db, ecosystem_id=ecosystem_id, category_slug=new_category.slug, style=requested_style)
    return new_category

@router.put("/ecosystems/{ecosystem_id}/categories/{category_id}", response_model=CategoryResponse)
async def update_ecosystem_category(
    ecosystem_id: int,
    category_id: int,
    category_update: CategoryUpdate,
    db: Session = Depends(get_db)
):
    """Update a category for a specific ecosystem."""
    cat = db.query(ContentCategory).filter(
        ContentCategory.id == category_id,
        ContentCategory.ecosystem_id == ecosystem_id
    ).first()
    
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found")
        
    updates = category_update.dict(exclude_unset=True)
    requested_style = None
    if "default_view_style" in updates:
        requested_style = _validate_default_view_style(updates.pop("default_view_style", None))
    for key, value in updates.items():
        setattr(cat, key, value)
        
    db.commit()
    db.refresh(cat)
    if "default_view_style" in category_update.dict(exclude_unset=True):
        _set_category_default_view_style(db, ecosystem_id=ecosystem_id, category_slug=cat.slug, style=requested_style)
    return cat

@router.delete("/ecosystems/{ecosystem_id}/categories/{category_id}")
async def delete_ecosystem_category(
    ecosystem_id: int,
    category_id: int,
    db: Session = Depends(get_db)
):
    """Delete a category (admin only)."""
    from modules.models import Content
    
    cat = db.query(ContentCategory).filter(
        ContentCategory.id == category_id,
        ContentCategory.ecosystem_id == ecosystem_id
    ).first()
    
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found")
    
    # Prevent deletion of system categories from admin ecosystem
    if cat.is_system and ecosystem_id == ADMIN_ECOSYSTEM_ID:
        raise HTTPException(status_code=400, detail="Cannot delete system categories")
    
    # Check for content using this category
    content_count = db.query(Content).filter(
        Content.category_id == category_id
    ).count()
    
    if content_count > 0:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot delete category with {content_count} content item(s). "
                   f"Please recategorize or delete content first."
        )

    db.delete(cat)
    db.commit()
    return {"status": "success"}

# ============================================================================
# Header-based routes (existing, for API compatibility)
# ============================================================================

@router.get("/categories", response_model=List[CategoryResponse])
async def list_categories(
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    db: Session = Depends(get_db)
):
    """
    List categories for the current ecosystem.
    Includes system categories from Admin (id=1) unless overridden.
    """
    if not ecosystem_id:
        raise HTTPException(status_code=400, detail="Ecosystem context required")

    # 1. Get Admin/System categories
    system_categories = db.query(ContentCategory).filter(
        ContentCategory.ecosystem_id == ADMIN_ECOSYSTEM_ID,
        ContentCategory.is_system == True
    ).all()

    # 2. Get Local categories
    local_categories = db.query(ContentCategory).filter(
        ContentCategory.ecosystem_id == ecosystem_id
    ).all()

    # 3. Merge logic: Local overrides System if slug matches
    merged_categories = {}
    
    # Add system categories first
    for cat in system_categories:
        merged_categories[cat.slug] = cat
        
    # Override with local categories
    for cat in local_categories:
        merged_categories[cat.slug] = cat
        
    # Convert to list and sort
    result = list(merged_categories.values())
    result.sort(key=lambda x: (x.display_order, x.name))
    
    return result

@router.post("/categories", response_model=CategoryResponse)
async def create_category(
    category: CategoryCreate,
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    db: Session = Depends(get_db)
):
    """Create a new category for the current ecosystem."""
    if not ecosystem_id:
        raise HTTPException(status_code=400, detail="Ecosystem context required")

    # Check for existing slug in this ecosystem
    existing = db.query(ContentCategory).filter(
        ContentCategory.ecosystem_id == ecosystem_id,
        ContentCategory.slug == category.slug
    ).first()
    
    if existing:
        raise HTTPException(status_code=400, detail="Category with this slug already exists")

    payload = category.dict()
    requested_style = _validate_default_view_style(payload.pop("default_view_style", None))
    new_category = ContentCategory(
        ecosystem_id=ecosystem_id,
        **payload,
        is_system=(ecosystem_id == ADMIN_ECOSYSTEM_ID) # Only Admin can create system categories
    )
    
    db.add(new_category)
    db.commit()
    db.refresh(new_category)
    if requested_style is not None:
        _set_category_default_view_style(db, ecosystem_id=ecosystem_id, category_slug=new_category.slug, style=requested_style)
    return new_category

@router.put("/categories/{category_id}", response_model=CategoryResponse)
async def update_category(
    category_id: int,
    category_update: CategoryUpdate,
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    db: Session = Depends(get_db)
):
    """Update a category."""
    if not ecosystem_id:
        raise HTTPException(status_code=400, detail="Ecosystem context required")

    cat = db.query(ContentCategory).filter(
        ContentCategory.id == category_id,
        ContentCategory.ecosystem_id == ecosystem_id
    ).first()
    
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found")
        
    updates = category_update.dict(exclude_unset=True)
    requested_style = None
    if "default_view_style" in updates:
        requested_style = _validate_default_view_style(updates.pop("default_view_style", None))
    for key, value in updates.items():
        setattr(cat, key, value)
        
    db.commit()
    db.refresh(cat)
    if "default_view_style" in category_update.dict(exclude_unset=True):
        _set_category_default_view_style(db, ecosystem_id=ecosystem_id, category_slug=cat.slug, style=requested_style)
    return cat

@router.delete("/categories/{category_id}")
async def delete_category(
    category_id: int,
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    db: Session = Depends(get_db)
):
    """Delete a category."""
    from modules.models import Content
    
    if not ecosystem_id:
        raise HTTPException(status_code=400, detail="Ecosystem context required")

    cat = db.query(ContentCategory).filter(
        ContentCategory.id == category_id,
        ContentCategory.ecosystem_id == ecosystem_id
    ).first()
    
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found")
    
    # Prevent deletion of system categories
    if cat.is_system and ecosystem_id == ADMIN_ECOSYSTEM_ID:
        raise HTTPException(status_code=400, detail="Cannot delete system categories")
        
    # Check for content using this category
    content_count = db.query(Content).filter(
        Content.category_id == category_id
    ).count()
    
    if content_count > 0:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot delete category with {content_count} content item(s). "
                   f"Please recategorize or delete content first."
        )
        
    db.delete(cat)
    db.commit()
    return {"status": "success"}
