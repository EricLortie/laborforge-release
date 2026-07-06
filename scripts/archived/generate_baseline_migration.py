#!/usr/bin/env python3
"""
Generate a complete baseline migration from models.py

This script introspects all SQLAlchemy models and generates explicit
Alembic op.create_table() calls, eliminating the need for create_all().

Usage:
    docker exec laborforge-dev-api-1 python scripts/generate_baseline_migration.py > new_baseline.py

Or to see what would be generated:
    docker exec laborforge-dev-api-1 python scripts/generate_baseline_migration.py --preview
"""

import argparse
import sys
from datetime import datetime
from typing import List, Set

from sqlalchemy import inspect, ForeignKeyConstraint, PrimaryKeyConstraint, UniqueConstraint, CheckConstraint
from sqlalchemy.schema import CreateTable, CreateIndex
from sqlalchemy.dialects import postgresql

# Import all models to ensure they're registered with Base
from modules.models import Base


def get_column_type_string(column) -> str:
    """Convert SQLAlchemy column type to Alembic-compatible string."""
    try:
        # Get the dialect-specific type representation
        type_obj = column.type
        type_name = type_obj.__class__.__name__

        # Handle common types
        if type_name == 'Integer':
            return 'sa.Integer()'
        elif type_name == 'BigInteger':
            return 'sa.BigInteger()'
        elif type_name == 'SmallInteger':
            return 'sa.SmallInteger()'
        elif type_name == 'String':
            length = getattr(type_obj, 'length', None)
            if length:
                return f'sa.String({length})'
            return 'sa.String()'
        elif type_name == 'Text':
            return 'sa.Text()'
        elif type_name == 'Boolean':
            return 'sa.Boolean()'
        elif type_name == 'Float':
            return 'sa.Float()'
        elif type_name == 'Numeric':
            precision = getattr(type_obj, 'precision', None)
            scale = getattr(type_obj, 'scale', None)
            if precision and scale:
                return f'sa.Numeric(precision={precision}, scale={scale})'
            return 'sa.Numeric()'
        elif type_name == 'DateTime':
            return 'sa.DateTime()'
        elif type_name == 'TIMESTAMP':
            tz = getattr(type_obj, 'timezone', False)
            return f'sa.TIMESTAMP(timezone={tz})'
        elif type_name == 'Date':
            return 'sa.Date()'
        elif type_name == 'Time':
            return 'sa.Time()'
        elif type_name == 'LargeBinary':
            return 'sa.LargeBinary()'
        elif type_name == 'JSON':
            return 'sa.JSON()'
        elif type_name == 'JSONB':
            return 'postgresql.JSONB()'
        elif type_name == 'ARRAY':
            item_type = get_column_type_string_simple(type_obj.item_type)
            return f'postgresql.ARRAY({item_type})'
        elif type_name == 'Enum':
            enums = type_obj.enums
            return f'sa.Enum({", ".join(repr(e) for e in enums)})'
        elif type_name == 'UUID':
            return 'postgresql.UUID()'
        else:
            # Fallback: try to represent it
            return f'sa.{type_name}()'
    except Exception as e:
        return f'sa.String()  # TODO: Fix type: {e}'


def get_column_type_string_simple(type_obj) -> str:
    """Simplified type string for nested types (like ARRAY item_type)."""
    type_name = type_obj.__class__.__name__
    if type_name == 'Float':
        return 'sa.Float'
    elif type_name == 'Integer':
        return 'sa.Integer'
    elif type_name == 'String':
        return 'sa.String'
    elif type_name == 'Text':
        return 'sa.Text'
    return f'sa.{type_name}'


def get_server_default_string(column) -> str:
    """Convert server_default to Alembic-compatible string."""
    if column.server_default is None:
        return None

    sd = column.server_default
    if hasattr(sd, 'arg'):
        arg = sd.arg
        if hasattr(arg, 'text'):
            return f"sa.text('{arg.text}')"
        elif isinstance(arg, str):
            return f"'{arg}'"
        else:
            return repr(arg)
    return None


def generate_column_definition(column) -> str:
    """Generate a single column definition."""
    parts = [f"sa.Column('{column.name}'"]

    # Type
    parts.append(get_column_type_string(column))

    # Primary key
    if column.primary_key:
        parts.append('primary_key=True')

    # Autoincrement
    if column.autoincrement is True:
        parts.append('autoincrement=True')

    # Nullable
    if not column.nullable and not column.primary_key:
        parts.append('nullable=False')
    elif column.nullable and column.primary_key:
        parts.append('nullable=True')

    # Server default
    sd = get_server_default_string(column)
    if sd:
        parts.append(f'server_default={sd}')

    # Index (simple index, not unique)
    if column.index and not column.unique:
        parts.append('index=True')

    # Unique
    if column.unique:
        parts.append('unique=True')

    return ', '.join(parts) + ')'


def generate_foreign_key_constraint(fk_constraint) -> str:
    """Generate ForeignKeyConstraint definition."""
    local_cols = [c.name for c in fk_constraint.columns]
    remote_cols = [f"{fk.column.table.name}.{fk.column.name}" for fk in fk_constraint.elements]

    parts = [
        f"sa.ForeignKeyConstraint({local_cols!r}, {remote_cols!r}"
    ]

    if fk_constraint.name:
        parts.append(f"name='{fk_constraint.name}'")
    if fk_constraint.ondelete:
        parts.append(f"ondelete='{fk_constraint.ondelete}'")
    if fk_constraint.onupdate:
        parts.append(f"onupdate='{fk_constraint.onupdate}'")

    return ', '.join(parts) + ')'


def generate_table_definition(table) -> str:
    """Generate complete table definition."""
    lines = [f"    op.create_table('{table.name}',"]

    # Columns
    for column in table.columns:
        col_def = generate_column_definition(column)
        lines.append(f"        {col_def},")

    # Foreign key constraints
    for fk in table.foreign_key_constraints:
        fk_def = generate_foreign_key_constraint(fk)
        lines.append(f"        {fk_def},")

    # Primary key constraint (if composite or named)
    pk = table.primary_key
    if pk and (len(pk.columns) > 1 or pk.name):
        pk_cols = [c.name for c in pk.columns]
        if pk.name:
            lines.append(f"        sa.PrimaryKeyConstraint({', '.join(repr(c) for c in pk_cols)}, name='{pk.name}'),")
        else:
            lines.append(f"        sa.PrimaryKeyConstraint({', '.join(repr(c) for c in pk_cols)}),")

    # Unique constraints
    for constraint in table.constraints:
        if isinstance(constraint, UniqueConstraint) and constraint.name:
            cols = [c.name for c in constraint.columns]
            lines.append(f"        sa.UniqueConstraint({', '.join(repr(c) for c in cols)}, name='{constraint.name}'),")

    lines.append("    )")
    return '\n'.join(lines)


def generate_index_definition(index) -> str:
    """Generate index creation."""
    cols = [c.name for c in index.columns]
    parts = [f"    op.create_index('{index.name}', '{index.table.name}', [{', '.join(repr(c) for c in cols)}]"]

    if index.unique:
        parts.append("unique=True")

    return ', '.join(parts) + ')'


def get_table_creation_order(tables) -> List:
    """Sort tables by foreign key dependencies."""
    # Use SQLAlchemy's built-in sorting
    try:
        return list(Base.metadata.sorted_tables)
    except Exception:
        # Fallback: return as-is
        return list(tables)


def generate_migration(preview: bool = False) -> str:
    """Generate the complete migration file content."""

    tables = get_table_creation_order(Base.metadata.tables.values())

    # Header
    output = f'''"""Complete baseline migration from models.py

Auto-generated on {datetime.now().isoformat()}

This migration creates ALL tables explicitly without using create_all().
It replaces the old baseline that relied on Base.metadata.create_all().

Revision ID: baseline_v2
Revises: None
Create Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers
revision: str = 'baseline_v2'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create all tables."""
'''

    # Generate table definitions
    for table in tables:
        if table.name.startswith('_'):  # Skip internal tables
            continue
        output += '\n' + generate_table_definition(table) + '\n'

    # Generate indexes (non-primary, non-unique that aren't inline)
    output += '\n    # Indexes\n'
    for table in tables:
        for index in table.indexes:
            if not index.unique:  # Unique indexes created with constraints
                output += generate_index_definition(index) + '\n'

    # Downgrade
    output += '''

def downgrade() -> None:
    """Drop all tables in reverse order."""
'''
    for table in reversed(tables):
        if table.name.startswith('_'):
            continue
        output += f"    op.drop_table('{table.name}')\n"

    return output


def main():
    parser = argparse.ArgumentParser(description='Generate baseline migration from models.py')
    parser.add_argument('--preview', action='store_true', help='Preview table count only')
    parser.add_argument('--tables', action='store_true', help='List all tables')
    args = parser.parse_args()

    if args.tables:
        tables = get_table_creation_order(Base.metadata.tables.values())
        print(f"Found {len(tables)} tables:\n")
        for t in tables:
            print(f"  - {t.name} ({len(t.columns)} columns)")
        return

    if args.preview:
        tables = list(Base.metadata.tables.values())
        print(f"Would generate migration for {len(tables)} tables")
        print("\nRun without --preview to generate the full migration.")
        return

    print(generate_migration())


if __name__ == '__main__':
    main()
