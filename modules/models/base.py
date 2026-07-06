# modules/models/base.py
"""
Base model components and common imports for all model modules.

This module provides the shared SQLAlchemy Base class, utility functions,
and common imports needed by all model files in the models/ package.
"""

from typing import Optional
from datetime import datetime, timezone

from sqlalchemy import (
    Column,
    Integer,
    String,
    Float,
    Boolean,
    JSON,
    Text,
    ForeignKey,
    TIMESTAMP,
    func,
    select,
    event,
    inspect,
    UniqueConstraint,
    CheckConstraint,
    Index,
    DateTime,
    Date,
    BigInteger,
    DECIMAL,
    Numeric,
    Computed,
)
from sqlalchemy.dialects.postgresql import JSONB, ARRAY
from sqlalchemy.orm import synonym, relationship, backref

# Import the shared Base from the canonical location
from modules.base import Base, utc_now  # noqa: F401 — re-exported for model defaults


# Export everything for convenient importing
__all__ = [
    # Base class
    "Base",
    # Utility functions
    "utc_now",
    # Type hints
    "Optional",
    # DateTime
    "datetime",
    "timezone",
    # SQLAlchemy column types
    "Column",
    "Integer",
    "String",
    "Float",
    "Boolean",
    "JSON",
    "Text",
    "ForeignKey",
    "TIMESTAMP",
    "func",
    "select",
    "event",
    "inspect",
    "UniqueConstraint",
    "CheckConstraint",
    "Index",
    "DateTime",
    "Date",
    "BigInteger",
    "DECIMAL",
    "Numeric",
    "Computed",
    # PostgreSQL types
    "JSONB",
    "ARRAY",
    # ORM
    "synonym",
    "relationship",
    "backref",
]
