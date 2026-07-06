"""
Schema Visualization Schemas

Pydantic schemas for the schema visualizer API.
Provides type-safe responses for schema metadata endpoints.
"""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class ColumnInfo(BaseModel):
    """Column metadata for detailed table views."""

    name: str = Field(..., description="Column name")
    type: str = Field(..., description="Column data type")
    nullable: bool = Field(False, description="Whether column allows null values")
    primary_key: bool = Field(False, description="Whether column is part of primary key")
    foreign_key: bool = Field(False, description="Whether column has a foreign key constraint")
    default: Optional[str] = Field(None, description="Default value expression")
    autoincrement: Optional[bool] = Field(None, description="Whether column auto-increments")


class IndexInfo(BaseModel):
    """Index metadata."""

    name: str = Field(..., description="Index name")
    columns: List[str] = Field(default_factory=list, description="Columns in the index")
    unique: bool = Field(False, description="Whether index enforces uniqueness")


class RelationshipRef(BaseModel):
    """Reference to a related table."""

    table: str = Field(..., alias="from_table", description="Related table name")
    column: str = Field(..., alias="from_column", description="Column in related table")
    target_column: str = Field(..., alias="to_column", description="Column in this table")

    class Config:
        populate_by_name = True


class TableSummary(BaseModel):
    """Summary table info for list views."""

    name: str = Field(..., description="Table name")
    category: str = Field(..., description="Table category: 'system' or 'ecosystem'")
    column_count: int = Field(..., description="Number of columns")
    primary_key: List[str] = Field(default_factory=list, description="Primary key columns")
    key_columns: List[str] = Field(default_factory=list, description="Key columns for preview")
    has_ecosystem_id: bool = Field(False, description="Whether table has ecosystem_id column")
    columns: Optional[List[ColumnInfo]] = Field(None, description="Column details (optional)")
    indexes: Optional[List[IndexInfo]] = Field(None, description="Index details (optional)")


class TablePublicSummary(BaseModel):
    """Sanitized table info for public access."""

    name: str = Field(..., description="Table name")
    category: str = Field(..., description="Table category: 'system' or 'ecosystem'")
    column_count: int = Field(..., description="Number of columns")
    has_ecosystem_id: bool = Field(False, description="Whether table has ecosystem_id column")


class Relationship(BaseModel):
    """Foreign key relationship between tables."""

    id: str = Field(..., description="Unique relationship identifier")
    source_table: str = Field(..., description="Table containing the foreign key")
    source_column: str = Field(..., description="Foreign key column name")
    target_table: str = Field(..., description="Referenced table")
    target_column: str = Field(..., description="Referenced column")
    relationship_type: str = Field("foreign_key", description="Type of relationship")


class RelationshipPublic(BaseModel):
    """Sanitized relationship info for public access."""

    id: str = Field(..., description="Unique relationship identifier")
    source_table: str = Field(..., description="Table containing the foreign key")
    target_table: str = Field(..., description="Referenced table")
    relationship_type: str = Field("foreign_key", description="Type of relationship")


class SchemaSummary(BaseModel):
    """Summary statistics for the schema."""

    total_tables: int = Field(..., description="Total number of tables")
    system_tables: int = Field(..., description="Number of system tables")
    ecosystem_tables: int = Field(..., description="Number of ecosystem-scoped tables")
    total_relationships: int = Field(..., description="Total number of relationships")


class SchemaMetadataResponse(BaseModel):
    """Full schema metadata response for admin view."""

    tables: List[TableSummary] = Field(..., description="List of table metadata")
    relationships: List[Relationship] = Field(..., description="List of relationships")
    summary: SchemaSummary = Field(..., description="Schema summary statistics")


class SchemaPublicResponse(BaseModel):
    """Sanitized schema response for public access."""

    tables: List[TablePublicSummary] = Field(..., description="List of table summaries")
    relationships: List[RelationshipPublic] = Field(..., description="List of relationships")
    summary: SchemaSummary = Field(..., description="Schema summary statistics")


class TableDetailResponse(BaseModel):
    """Detailed table information."""

    name: str = Field(..., description="Table name")
    category: str = Field(..., description="Table category")
    columns: List[ColumnInfo] = Field(..., description="All column details")
    indexes: List[IndexInfo] = Field(default_factory=list, description="Index definitions")
    primary_key: List[str] = Field(default_factory=list, description="Primary key columns")
    foreign_keys: List[Dict[str, str]] = Field(default_factory=list, description="Foreign key constraints")
    incoming_relationships: List[Dict[str, str]] = Field(
        default_factory=list,
        description="Tables referencing this table",
    )
    outgoing_relationships: List[Dict[str, str]] = Field(
        default_factory=list,
        description="Tables this table references",
    )
    column_count: int = Field(..., description="Number of columns")
    has_ecosystem_id: bool = Field(False, description="Whether table has ecosystem_id")


class TableStats(BaseModel):
    """Row count statistics for a single table."""

    count: int = Field(..., description="Row count (-1 if error)")
    category: str = Field(..., description="Table category")
    has_ecosystem_id: bool = Field(False, description="Whether table has ecosystem_id")
    error: Optional[str] = Field(None, description="Error message if count failed")


class TableStatsResponse(BaseModel):
    """Row count statistics response."""

    tables: Dict[str, TableStats] = Field(..., description="Stats per table")
    total_rows: int = Field(..., description="Total rows across all tables")
    table_count: int = Field(..., description="Number of tables")
    ecosystem_scoped: bool = Field(False, description="Whether counts are ecosystem-filtered")
    ecosystem_id: Optional[int] = Field(None, description="Ecosystem ID if scoped")


class DriftItem(BaseModel):
    """Schema drift item."""

    type: str = Field(..., description="Type of drift")
    severity: str = Field(..., description="Severity level: high, medium, low")
    description: str = Field(..., description="Human-readable description")
    table: Optional[str] = Field(None, description="Affected table")
    column: Optional[str] = Field(None, description="Affected column")
    operation: Optional[str] = Field(None, description="Drift operation type")


class DriftResponse(BaseModel):
    """Schema drift detection response."""

    drift_items: List[DriftItem] = Field(..., description="List of drift items")
    has_drift: bool = Field(..., description="Whether any drift was detected")
    high_severity_count: int = Field(0, description="Number of high severity items")
    medium_severity_count: int = Field(0, description="Number of medium severity items")
    low_severity_count: int = Field(0, description="Number of low severity items")
