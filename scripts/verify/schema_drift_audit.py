#!/usr/bin/env python3
"""
Schema Drift Audit

Compares SQLAlchemy model definitions against the actual PostgreSQL database schema.
Identifies missing columns, type mismatches, and extra columns.

Usage:
    docker exec laborforge-dev-api-1 python scripts/verify/schema_drift_audit.py

Exit codes:
    0 = no drift detected
    1 = drift detected (missing columns, etc.)
    2 = error running audit
"""

from __future__ import annotations

import json
import sys
from typing import Any, Dict, List, Set

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine


def get_model_columns(model_class) -> Dict[str, Dict[str, Any]]:
    """Extract column definitions from a SQLAlchemy model."""
    columns = {}
    for column in model_class.__table__.columns:
        col_type = str(column.type)
        columns[column.name] = {
            "type": col_type,
            "nullable": column.nullable,
            "primary_key": column.primary_key,
            "has_default": column.default is not None or column.server_default is not None,
        }
    return columns


def get_db_columns(engine: Engine, table_name: str) -> Dict[str, Dict[str, Any]]:
    """Get actual columns from the database."""
    inspector = inspect(engine)

    # Check if table exists
    if table_name not in inspector.get_table_names():
        return {}

    columns = {}
    for col in inspector.get_columns(table_name):
        columns[col["name"]] = {
            "type": str(col["type"]),
            "nullable": col.get("nullable", True),
            "has_default": col.get("default") is not None,
        }
    return columns


def compare_schemas(
    model_columns: Dict[str, Dict[str, Any]],
    db_columns: Dict[str, Dict[str, Any]],
    table_name: str,
) -> Dict[str, Any]:
    """Compare model schema vs database schema."""
    model_names = set(model_columns.keys())
    db_names = set(db_columns.keys())

    missing_in_db = model_names - db_names
    extra_in_db = db_names - model_names

    # Check for type mismatches on common columns
    type_mismatches = []
    for col_name in model_names & db_names:
        model_type = model_columns[col_name]["type"].upper()
        db_type = db_columns[col_name]["type"].upper()

        # Normalize common type variations
        model_type_norm = normalize_type(model_type)
        db_type_norm = normalize_type(db_type)

        if model_type_norm != db_type_norm:
            # Check if it's a compatible type (e.g., VARCHAR vs TEXT)
            if not types_compatible(model_type_norm, db_type_norm):
                type_mismatches.append({
                    "column": col_name,
                    "model_type": model_type,
                    "db_type": db_type,
                })

    return {
        "table": table_name,
        "missing_in_db": sorted(list(missing_in_db)),
        "extra_in_db": sorted(list(extra_in_db)),
        "type_mismatches": type_mismatches,
        "has_drift": bool(missing_in_db or type_mismatches),
    }


def normalize_type(type_str: str) -> str:
    """Normalize SQL type strings for comparison."""
    type_str = type_str.upper().strip()

    # Remove length specifiers for comparison
    if "VARCHAR" in type_str:
        return "VARCHAR"
    if "CHAR(" in type_str:
        return "CHAR"
    if type_str.startswith("NUMERIC"):
        return "NUMERIC"
    if type_str.startswith("DECIMAL"):
        return "NUMERIC"
    if "TIMESTAMP" in type_str:
        return "TIMESTAMP"
    if type_str == "DATETIME":
        return "TIMESTAMP"
    if type_str in ("INT", "INTEGER", "BIGINT", "SMALLINT"):
        return "INTEGER"
    if type_str in ("BOOL", "BOOLEAN"):
        return "BOOLEAN"
    if type_str in ("TEXT", "CLOB"):
        return "TEXT"
    if type_str in ("JSON", "JSONB"):
        return "JSON"
    if type_str.startswith("DOUBLE") or type_str == "FLOAT":
        return "FLOAT"
    if "ARRAY" in type_str or type_str.startswith("FLOAT[]"):
        return "ARRAY"

    return type_str


def types_compatible(t1: str, t2: str) -> bool:
    """Check if two normalized types are compatible."""
    # VARCHAR and TEXT are often interchangeable
    if {t1, t2} == {"VARCHAR", "TEXT"}:
        return True
    # JSON and JSONB
    if {t1, t2} == {"JSON", "JSONB"}:
        return True
    # Integer variants
    if t1 in ("INTEGER", "BIGINT", "SMALLINT") and t2 in ("INTEGER", "BIGINT", "SMALLINT"):
        return True
    return t1 == t2


def audit_all_models(engine: Engine) -> Dict[str, Any]:
    """Audit all SQLAlchemy models against the database."""
    from modules.models import Base

    results = {
        "tables_checked": 0,
        "tables_with_drift": 0,
        "total_missing_columns": 0,
        "total_type_mismatches": 0,
        "drift_details": [],
    }

    for table_name, table in Base.metadata.tables.items():
        # Get the model class for this table
        model_class = None
        for mapper in Base.registry.mappers:
            if hasattr(mapper.class_, "__tablename__") and mapper.class_.__tablename__ == table_name:
                model_class = mapper.class_
                break

        if model_class is None:
            continue

        model_columns = get_model_columns(model_class)
        db_columns = get_db_columns(engine, table_name)

        if not db_columns:
            # Table doesn't exist in DB
            results["drift_details"].append({
                "table": table_name,
                "missing_in_db": list(model_columns.keys()),
                "extra_in_db": [],
                "type_mismatches": [],
                "has_drift": True,
                "table_missing": True,
            })
            results["tables_with_drift"] += 1
            results["total_missing_columns"] += len(model_columns)
            continue

        comparison = compare_schemas(model_columns, db_columns, table_name)
        results["tables_checked"] += 1

        if comparison["has_drift"]:
            results["tables_with_drift"] += 1
            results["total_missing_columns"] += len(comparison["missing_in_db"])
            results["total_type_mismatches"] += len(comparison["type_mismatches"])
            results["drift_details"].append(comparison)

    results["success"] = results["tables_with_drift"] == 0
    return results


def main() -> int:
    try:
        from modules.database import engine

        print("Running schema drift audit...", file=sys.stderr)
        results = audit_all_models(engine)

        # Output JSON for parsing
        print(json.dumps(results, indent=2, sort_keys=False))

        if not results["success"]:
            print(f"\nDrift detected in {results['tables_with_drift']} table(s)", file=sys.stderr)
            print(f"  Missing columns: {results['total_missing_columns']}", file=sys.stderr)
            print(f"  Type mismatches: {results['total_type_mismatches']}", file=sys.stderr)
            return 1

        print("\nNo schema drift detected.", file=sys.stderr)
        return 0

    except Exception as e:
        print(json.dumps({"success": False, "error": str(e)}, indent=2))
        return 2


if __name__ == "__main__":
    sys.exit(main())
