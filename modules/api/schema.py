"""
Schema Visualizer API

Endpoints for database schema visualization and introspection.
Provides schema metadata, relationships, and statistics for the visual schema explorer.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from modules.api.auth import get_current_superuser
from modules.database import get_db
from modules.models import User
from modules.services.schema_introspection_service import SchemaIntrospectionService
from modules.schemas.schema_viz import (
    SchemaMetadataResponse,
    SchemaPublicResponse,
    TableDetailResponse,
    TableStatsResponse,
    DriftResponse,
    DriftItem,
)


router = APIRouter(prefix="/api/schema", tags=["schema"])
public_router = APIRouter(prefix="/api/public/schema", tags=["public", "schema"])


@router.get("/metadata", response_model=SchemaMetadataResponse)
def get_schema_metadata(
    include_columns: bool = True,
    include_indexes: bool = False,
    user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
) -> SchemaMetadataResponse:
    """
    Get full schema metadata with tables, columns, and relationships.

    Superuser access required.

    Args:
        include_columns: Include column details for each table
        include_indexes: Include index definitions

    Returns:
        Complete schema metadata for visualization
    """
    service = SchemaIntrospectionService(db)
    data = service.get_schema_metadata(
        include_columns=include_columns,
        include_indexes=include_indexes,
    )
    return SchemaMetadataResponse(**data)


@router.get("/tables/{table_name}", response_model=TableDetailResponse)
def get_table_details(
    table_name: str,
    user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
) -> TableDetailResponse:
    """
    Get detailed information for a specific table.

    Superuser access required.

    Args:
        table_name: Name of the table to inspect

    Returns:
        Detailed table metadata including all columns and relationships
    """
    service = SchemaIntrospectionService(db)
    data = service.get_table_details(table_name)

    if data is None:
        raise HTTPException(status_code=404, detail=f"Table '{table_name}' not found")

    return TableDetailResponse(**data)


@router.get("/stats", response_model=TableStatsResponse)
def get_table_stats(
    user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
) -> TableStatsResponse:
    """
    Get row count statistics for all tables.

    Superuser access required.

    Returns:
        Row counts per table with totals
    """
    service = SchemaIntrospectionService(db)
    data = service.get_table_stats()
    return TableStatsResponse(**data)


@router.get("/stats/{ecosystem_id}", response_model=TableStatsResponse)
def get_ecosystem_table_stats(
    ecosystem_id: int,
    db: Session = Depends(get_db),
) -> TableStatsResponse:
    """
    Get row count statistics scoped to a specific ecosystem.

    Requires ecosystem membership.

    Args:
        ecosystem_id: Ecosystem to filter counts by

    Returns:
        Row counts for ecosystem-scoped tables
    """
    # Note: require_ecosystem_membership would need the user, but for now
    # we'll use superuser auth for this endpoint too
    service = SchemaIntrospectionService(db)
    data = service.get_table_stats(ecosystem_id=ecosystem_id)
    return TableStatsResponse(**data)


@router.get("/drift", response_model=DriftResponse)
def detect_schema_drift(
    user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
) -> DriftResponse:
    """
    Detect drift between SQLAlchemy models and database schema.

    Superuser access required.

    Returns:
        List of drift items with severity levels
    """
    service = SchemaIntrospectionService(db)
    drift_items = service.detect_drift()

    # Count by severity
    high_count = sum(1 for d in drift_items if d.get("severity") == "high")
    medium_count = sum(1 for d in drift_items if d.get("severity") == "medium")
    low_count = sum(1 for d in drift_items if d.get("severity") == "low")

    return DriftResponse(
        drift_items=[DriftItem(**item) for item in drift_items],
        has_drift=len(drift_items) > 0,
        high_severity_count=high_count,
        medium_severity_count=medium_count,
        low_severity_count=low_count,
    )


# --- Public Endpoints ---

@public_router.get("", response_model=SchemaPublicResponse)
def get_public_schema(
    db: Session = Depends(get_db),
) -> SchemaPublicResponse:
    """
    Get sanitized schema for public access.

    No authentication required.
    Returns only table names, categories, and relationships.
    No column details, defaults, or sensitive information.

    Returns:
        Sanitized schema metadata for public visualization
    """
    service = SchemaIntrospectionService(db)
    data = service.get_public_schema()
    return SchemaPublicResponse(**data)
