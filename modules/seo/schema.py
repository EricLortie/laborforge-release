from __future__ import annotations

from datetime import datetime
from typing import Optional, Literal

from pydantic import BaseModel, Field


SeoPageType = Literal["website", "article", "profile"]


class SeoMetadataSubject(BaseModel):
    subject_type: str = Field(..., min_length=1, max_length=50)
    subject_id: int
    ecosystem_id: Optional[int] = None


class SeoMetadataUpsertGeneratedRequest(SeoMetadataSubject):
    generated_title: Optional[str] = Field(None, max_length=255)
    generated_description: Optional[str] = Field(None, max_length=500)
    generated_image_url: Optional[str] = Field(None, max_length=1000)
    generated_type: Optional[SeoPageType] = None
    generated_canonical_path: Optional[str] = Field(None, max_length=500)

    source_summary_id: Optional[int] = None


class SeoMetadataUpsertOverrideRequest(SeoMetadataSubject):
    override_title: Optional[str] = Field(None, max_length=255)
    override_description: Optional[str] = Field(None, max_length=500)
    override_image_url: Optional[str] = Field(None, max_length=1000)
    override_type: Optional[SeoPageType] = None
    override_canonical_path: Optional[str] = Field(None, max_length=500)


class SeoMetadataRecord(BaseModel):
    id: int
    ecosystem_id: Optional[int]
    subject_type: str
    subject_id: int

    generated_title: Optional[str]
    generated_description: Optional[str]
    generated_image_url: Optional[str]
    generated_type: Optional[str]
    generated_canonical_path: Optional[str]

    override_title: Optional[str]
    override_description: Optional[str]
    override_image_url: Optional[str]
    override_type: Optional[str]
    override_canonical_path: Optional[str]

    last_generated_at: Optional[datetime]
    last_generated_by_agent_id: Optional[int]
    source_summary_id: Optional[int]

    created_at: datetime
    updated_at: datetime


class SeoMetadataEffective(BaseModel):
    title: str
    description: str
    image_url: Optional[str]
    page_type: SeoPageType
    canonical_path: str
    canonical_url: Optional[str]
    site_name: str = "LaborForge"
    twitter_card: str



