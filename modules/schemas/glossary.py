"""
Pydantic schemas for glossary API.

Provides request/response models for vocabulary management
including term lookup, search, and CRUD operations.
"""

from datetime import datetime
from typing import Optional, List, Dict, Any

from pydantic import BaseModel, Field, ConfigDict


# =============================================================================
# TERM LOOKUP
# =============================================================================

class GlossaryTermResponse(BaseModel):
    """Full glossary term details."""
    id: int
    ecosystem_id: Optional[int] = None
    is_platform_term: bool = False
    term: str
    canonical_term: str
    definition: str
    short_definition: Optional[str] = None
    aliases: List[str] = Field(default_factory=list)
    domain: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    example: Optional[str] = None
    notes: Optional[str] = None
    broader_term_id: Optional[int] = None
    related_entity_id: Optional[int] = None
    status: str = "approved"
    deprecated_reason: Optional[str] = None
    superseded_by_id: Optional[int] = None
    source_type: str = "manual"
    source_id: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    # Additional fields for lookup results
    matched_via_alias: bool = False
    matched_alias: Optional[str] = None
    created: Optional[bool] = None  # For create responses

    model_config = ConfigDict(from_attributes=True)


class GlossaryLookupResponse(BaseModel):
    """Response for term lookup."""
    found: bool
    term: Optional[GlossaryTermResponse] = None
    query: str


class GlossaryDefinitionResponse(BaseModel):
    """Simple definition lookup response."""
    found: bool
    term: str
    definition: Optional[str] = None
    short_definition: Optional[str] = None


# =============================================================================
# TERM MANAGEMENT
# =============================================================================

class GlossaryTermCreate(BaseModel):
    """Request body for creating a glossary term."""
    term: str = Field(..., description="The term to define")
    definition: str = Field(..., description="Full definition")
    short_definition: Optional[str] = Field(None, max_length=500, description="One-liner definition")
    aliases: List[str] = Field(default_factory=list, description="Synonym list")
    domain: Optional[str] = Field(None, description="Knowledge domain (e.g., 'business', 'technical')")
    tags: List[str] = Field(default_factory=list, description="Categorization tags")
    example: Optional[str] = Field(None, description="Usage example sentence")
    notes: Optional[str] = Field(None, description="Additional notes or context")
    broader_term: Optional[str] = Field(None, description="Parent term name for hierarchy")
    status: str = Field("approved", description="draft, approved, or deprecated")
    platform_wide: bool = Field(False, description="If true, create as platform-wide term")


class GlossaryTermUpdate(BaseModel):
    """Request body for updating a glossary term."""
    definition: Optional[str] = None
    short_definition: Optional[str] = None
    aliases: Optional[List[str]] = None
    domain: Optional[str] = None
    tags: Optional[List[str]] = None
    example: Optional[str] = None
    notes: Optional[str] = None
    status: Optional[str] = None


class GlossaryTermDeprecate(BaseModel):
    """Request body for deprecating a term."""
    reason: str = Field(..., description="Why deprecated, what to use instead")
    superseded_by: Optional[str] = Field(None, description="Term name that replaces this one")


# =============================================================================
# SEARCH
# =============================================================================

class GlossarySearchResponse(BaseModel):
    """Response for glossary search."""
    total: int
    skip: int
    limit: int
    results: List[GlossaryTermResponse]


class GlossaryDomainsResponse(BaseModel):
    """Response for listing domains."""
    domains: List[str]
    count: int


# =============================================================================
# HIERARCHY
# =============================================================================

class GlossaryHierarchyResponse(BaseModel):
    """Response for term hierarchy."""
    term: GlossaryTermResponse
    broader: Optional[GlossaryTermResponse] = None
    narrower: List[GlossaryTermResponse] = Field(default_factory=list)


# =============================================================================
# STATISTICS
# =============================================================================

class GlossaryStatsResponse(BaseModel):
    """Glossary statistics."""
    ecosystem_id: Optional[int] = None
    total_terms: int = 0
    platform_terms: int = 0
    ecosystem_terms: int = 0
    domains: List[str] = Field(default_factory=list)
    domain_count: int = 0


class PlatformGlossaryStatsResponse(BaseModel):
    """Platform-wide glossary statistics (admin only)."""
    total_platform_terms: int
    total_ecosystem_terms: int
    ecosystems_with_terms: int
    domains: List[str]
