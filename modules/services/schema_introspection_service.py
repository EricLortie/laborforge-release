"""
Schema Introspection Service

Provides database schema metadata for visualization and analysis.
Refactored from scripts/introspection/schema_inspector.py for API use.
"""

from __future__ import annotations

import warnings
from collections import defaultdict
from typing import Any, Dict, List, Optional, Set
from functools import lru_cache

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

# Suppress SQLAlchemy warnings about unknown types (e.g., pgvector's 'vector' type)
warnings.filterwarnings('ignore', message='Did not recognize type')

from modules.models import Base


class SchemaIntrospectionService:
    """
    Service for introspecting database schema and SQLAlchemy models.

    Provides:
    - Table metadata with categorization (system vs ecosystem)
    - Foreign key relationships
    - Column details with types
    - Row count statistics
    - Schema drift detection
    """

    # Tables that should always be categorized as system tables
    SYSTEM_TABLE_PATTERNS = {
        'alembic_version',
        'celery_',
        'periodic_task_health',
    }

    def __init__(self, db: Session):
        self.db = db
        self.engine: Engine = db.get_bind()
        self.inspector = inspect(self.engine)
        self.metadata = Base.metadata
        self._cache: Dict[str, Any] = {}

    def get_schema_metadata(
        self,
        include_columns: bool = True,
        include_indexes: bool = False,
        include_constraints: bool = False,
    ) -> Dict[str, Any]:
        """
        Get comprehensive schema metadata.

        Args:
            include_columns: Include detailed column information
            include_indexes: Include index definitions
            include_constraints: Include constraint definitions

        Returns:
            Schema metadata with tables, relationships, and summary
        """
        tables = self._get_tables(include_columns, include_indexes, include_constraints)
        relationships = self._get_relationships()
        categorization = self._categorize_tables()

        return {
            "tables": tables,
            "relationships": relationships,
            "summary": {
                "total_tables": len(tables),
                "system_tables": len(categorization["system"]),
                "ecosystem_tables": len(categorization["ecosystem"]),
                "total_relationships": len(relationships),
            },
        }

    def get_public_schema(self) -> Dict[str, Any]:
        """
        Get sanitized schema for public access.

        Returns only table names, categories, and relationships.
        No column details, defaults, or sensitive information.
        """
        categorization = self._categorize_tables()
        relationships = self._get_relationships()

        tables = []
        for table_name in sorted(self.metadata.tables.keys()):
            category = "system" if table_name in categorization["system"] else "ecosystem"
            table = self.metadata.tables[table_name]

            tables.append({
                "name": table_name,
                "category": category,
                "column_count": len(table.columns),
                "has_ecosystem_id": table_name in categorization["ecosystem"],
            })

        # Simplify relationships for public view
        public_relationships = [
            {
                "id": rel["id"],
                "source_table": rel["source_table"],
                "target_table": rel["target_table"],
                "relationship_type": rel["relationship_type"],
            }
            for rel in relationships
        ]

        return {
            "tables": tables,
            "relationships": public_relationships,
            "summary": {
                "total_tables": len(tables),
                "system_tables": len(categorization["system"]),
                "ecosystem_tables": len(categorization["ecosystem"]),
                "total_relationships": len(public_relationships),
            },
        }

    def get_table_details(self, table_name: str) -> Optional[Dict[str, Any]]:
        """
        Get detailed information for a specific table.

        Args:
            table_name: Name of the table

        Returns:
            Table details or None if not found
        """
        if table_name not in self.metadata.tables:
            return None

        table = self.metadata.tables[table_name]
        categorization = self._categorize_tables()
        category = "system" if table_name in categorization["system"] else "ecosystem"

        columns = []
        for col in table.columns:
            columns.append({
                "name": col.name,
                "type": str(col.type),
                "nullable": col.nullable,
                "primary_key": col.primary_key,
                "foreign_keys": [str(fk) for fk in col.foreign_keys],
                "default": self._safe_default(col.default),
                "autoincrement": getattr(col, 'autoincrement', None),
            })

        # Get indexes
        indexes = []
        for idx in table.indexes:
            indexes.append({
                "name": idx.name,
                "columns": [c.name for c in idx.columns],
                "unique": idx.unique,
            })

        # Get primary key
        pk_columns = [c.name for c in table.primary_key.columns]

        # Get foreign keys with details
        foreign_keys = []
        for fk in table.foreign_keys:
            foreign_keys.append({
                "column": fk.parent.name,
                "references_table": fk.column.table.name,
                "references_column": fk.column.name,
            })

        # Get relationships
        incoming_refs = []
        outgoing_refs = []

        for other_table_name, other_table in self.metadata.tables.items():
            for fk in other_table.foreign_keys:
                if fk.column.table.name == table_name:
                    incoming_refs.append({
                        "from_table": other_table_name,
                        "from_column": fk.parent.name,
                        "to_column": fk.column.name,
                    })

        for fk in table.foreign_keys:
            outgoing_refs.append({
                "to_table": fk.column.table.name,
                "from_column": fk.parent.name,
                "to_column": fk.column.name,
            })

        return {
            "name": table_name,
            "category": category,
            "columns": columns,
            "indexes": indexes,
            "primary_key": pk_columns,
            "foreign_keys": foreign_keys,
            "incoming_relationships": incoming_refs,
            "outgoing_relationships": outgoing_refs,
            "column_count": len(columns),
            "has_ecosystem_id": "ecosystem_id" in [c["name"] for c in columns],
        }

    def get_table_stats(self, ecosystem_id: Optional[int] = None) -> Dict[str, Any]:
        """
        Get row counts for all tables.

        Args:
            ecosystem_id: Optional ecosystem filter for scoped counts

        Returns:
            Row counts per table and totals
        """
        stats = {}
        total_rows = 0
        categorization = self._categorize_tables()

        for table_name in self.metadata.tables.keys():
            try:
                # Build query with optional ecosystem filter
                table = self.metadata.tables[table_name]
                has_ecosystem_id = "ecosystem_id" in [c.name for c in table.columns]

                if ecosystem_id and has_ecosystem_id:
                    query = text(f"SELECT COUNT(*) FROM {table_name} WHERE ecosystem_id = :eco_id")
                    result = self.db.execute(query, {"eco_id": ecosystem_id}).scalar()
                else:
                    query = text(f"SELECT COUNT(*) FROM {table_name}")
                    result = self.db.execute(query).scalar()

                count = int(result) if result else 0
                stats[table_name] = {
                    "count": count,
                    "category": "system" if table_name in categorization["system"] else "ecosystem",
                    "has_ecosystem_id": has_ecosystem_id,
                }
                total_rows += count

            except Exception as e:
                stats[table_name] = {
                    "count": -1,
                    "error": str(e),
                    "category": "system" if table_name in categorization["system"] else "ecosystem",
                }

        return {
            "tables": stats,
            "total_rows": total_rows,
            "table_count": len(stats),
            "ecosystem_scoped": ecosystem_id is not None,
            "ecosystem_id": ecosystem_id,
        }

    def detect_drift(self) -> List[Dict[str, Any]]:
        """
        Detect drift between SQLAlchemy models and actual database schema.

        Returns:
            List of drift items with type, severity, and description
        """
        try:
            with self.engine.connect() as connection:
                migration_context = MigrationContext.configure(connection)
                diff = compare_metadata(migration_context, self.metadata)
        except Exception as e:
            return [{
                "type": "error",
                "severity": "high",
                "description": f"Failed to detect drift: {str(e)}",
            }]

        drift_items = []

        for item in diff:
            operation = item[0]

            if operation == 'add_table':
                table = item[1]
                drift_items.append({
                    "type": "missing_table_in_db",
                    "table": table.name,
                    "severity": "high",
                    "description": f"Table '{table.name}' exists in models but not in database"
                })

            elif operation == 'remove_table':
                table = item[1]
                drift_items.append({
                    "type": "extra_table_in_db",
                    "table": table.name,
                    "severity": "medium",
                    "description": f"Table '{table.name}' exists in database but not in models"
                })

            elif operation == 'add_column':
                schema, table_name, column = item[1], item[2], item[3]
                drift_items.append({
                    "type": "missing_column_in_db",
                    "table": table_name,
                    "column": column.name,
                    "severity": "high",
                    "description": f"Column '{table_name}.{column.name}' exists in models but not in database"
                })

            elif operation == 'remove_column':
                schema, table_name, column = item[1], item[2], item[3]
                drift_items.append({
                    "type": "extra_column_in_db",
                    "table": table_name,
                    "column": column.name,
                    "severity": "medium",
                    "description": f"Column '{table_name}.{column.name}' exists in database but not in models"
                })

            elif operation == 'modify_type':
                schema, table_name, column_name, existing_type, new_type = item[1:]
                drift_items.append({
                    "type": "column_type_mismatch",
                    "table": table_name,
                    "column": column_name,
                    "severity": "high",
                    "description": f"Column '{table_name}.{column_name}' type mismatch: DB has {existing_type}, model has {new_type}"
                })

            elif operation == 'modify_nullable':
                schema, table_name, column_name, existing_nullable, new_nullable = item[1:]
                drift_items.append({
                    "type": "nullable_mismatch",
                    "table": table_name,
                    "column": column_name,
                    "severity": "medium",
                    "description": f"Column '{table_name}.{column_name}' nullable mismatch: DB={existing_nullable}, model={new_nullable}"
                })

            else:
                drift_items.append({
                    "type": "other_drift",
                    "operation": operation,
                    "severity": "low",
                    "description": f"Schema difference detected: {operation}"
                })

        return drift_items

    def _get_tables(
        self,
        include_columns: bool,
        include_indexes: bool,
        include_constraints: bool,
    ) -> List[Dict[str, Any]]:
        """Get table metadata from SQLAlchemy models."""
        categorization = self._categorize_tables()
        tables = []

        for table_name, table in sorted(self.metadata.tables.items()):
            category = "system" if table_name in categorization["system"] else "ecosystem"

            # Get primary key columns
            pk_columns = [c.name for c in table.primary_key.columns]

            # Key columns: PK + FK columns (for preview)
            fk_columns = [fk.parent.name for fk in table.foreign_keys]
            key_columns = list(dict.fromkeys(pk_columns + fk_columns))[:5]  # Dedupe, max 5

            table_data = {
                "name": table_name,
                "category": category,
                "column_count": len(table.columns),
                "primary_key": pk_columns,
                "key_columns": key_columns,
                "has_ecosystem_id": "ecosystem_id" in [c.name for c in table.columns],
            }

            if include_columns:
                table_data["columns"] = [
                    {
                        "name": col.name,
                        "type": str(col.type),
                        "nullable": col.nullable,
                        "primary_key": col.primary_key,
                        "foreign_key": len(col.foreign_keys) > 0,
                    }
                    for col in table.columns
                ]

            if include_indexes:
                table_data["indexes"] = [
                    {
                        "name": idx.name,
                        "columns": [c.name for c in idx.columns],
                        "unique": idx.unique,
                    }
                    for idx in table.indexes
                ]

            tables.append(table_data)

        return tables

    def _get_relationships(self) -> List[Dict[str, Any]]:
        """Extract foreign key relationships from metadata."""
        relationships = []
        rel_id = 0

        for table_name, table in self.metadata.tables.items():
            for fk in table.foreign_keys:
                rel_id += 1
                relationships.append({
                    "id": f"rel_{rel_id}",
                    "source_table": table_name,
                    "source_column": fk.parent.name,
                    "target_table": fk.column.table.name,
                    "target_column": fk.column.name,
                    "relationship_type": "foreign_key",
                })

        return relationships

    def _categorize_tables(self) -> Dict[str, Set[str]]:
        """Categorize tables into system vs ecosystem based on ecosystem_id presence."""
        if "categorization" in self._cache:
            return self._cache["categorization"]

        system_tables = set()
        ecosystem_tables = set()

        for table_name, table in self.metadata.tables.items():
            # Check for system table patterns
            is_system_pattern = any(
                table_name.startswith(pattern) or table_name == pattern
                for pattern in self.SYSTEM_TABLE_PATTERNS
            )

            has_ecosystem_id = "ecosystem_id" in [col.name for col in table.columns]

            if is_system_pattern or not has_ecosystem_id:
                system_tables.add(table_name)
            else:
                ecosystem_tables.add(table_name)

        result = {
            "system": system_tables,
            "ecosystem": ecosystem_tables,
        }
        self._cache["categorization"] = result
        return result

    def _safe_default(self, default: Any) -> Optional[str]:
        """Safely convert column default to string."""
        if default is None:
            return None
        try:
            if hasattr(default, 'arg'):
                return str(default.arg)
            return str(default)
        except Exception:
            return "<complex>"
