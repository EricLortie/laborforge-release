# Database Migrations Guide

## Overview

LaborForge uses Alembic for database schema management. This guide covers best practices for creating, testing, and managing database migrations.

## Migration Philosophy

**Golden Rule**: Create new migrations for schema changes. Never edit existing migrations that have been merged to main.

### Why Proper Migration Chains Matter

1. **Version Control**: Track schema evolution over time
2. **Collaboration**: Multiple developers can work on schema changes without conflicts
3. **Rollback Capability**: Revert changes when needed
4. **Production Safety**: Apply incremental changes without full database resets
5. **Data Migration**: Transform data alongside schema changes

## Creating Migrations

### Auto-Generate from Model Changes

The most common way to create migrations:

```bash
# Inside the API container
docker exec -it laborforge-dev-api-1 bash

# Create auto-generated migration
alembic revision --autogenerate -m "add user preferences table"

# Exit container
exit
```

**Important**: Always review auto-generated migrations before committing!

### Manual Migration Creation

For complex changes or data migrations:

```bash
# Inside the API container
docker exec -it laborforge-dev-api-1 bash

# Create blank migration
alembic revision -m "migrate legacy conversation format"

# Edit the generated file in alembic/versions/
# Add custom upgrade() and downgrade() logic

# Exit container
exit
```

## Migration File Structure

```python
"""add user preferences table

Revision ID: a1b2c3d4e5f6
Revises: f6e5d4c3b2a1
Create Date: 2025-10-08 12:00:00.000000
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic
revision = 'a1b2c3d4e5f6'
down_revision = 'f6e5d4c3b2a1'  # CRITICAL: Must match previous migration
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Apply schema changes."""
    # Create new table
    op.create_table(
        'user_preferences',
        sa.Column('id', sa.Integer(), nullable=False, autoincrement=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('theme', sa.String(20), nullable=False, server_default='light'),
        sa.Column('language', sa.String(10), nullable=False, server_default='en'),
        sa.Column('notifications_enabled', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    
    # Create indexes
    op.create_index('ix_user_preferences_user_id', 'user_preferences', ['user_id'], unique=True)


def downgrade() -> None:
    """Rollback schema changes."""
    # Remove indexes
    op.drop_index('ix_user_preferences_user_id', table_name='user_preferences')
    
    # Drop table
    op.drop_table('user_preferences')
```

## Common Migration Patterns

### Adding a Column

```python
def upgrade() -> None:
    op.add_column('agents', 
        sa.Column('is_verified', sa.Boolean(), nullable=False, server_default='false')
    )
    op.create_index('ix_agents_is_verified', 'agents', ['is_verified'])

def downgrade() -> None:
    op.drop_index('ix_agents_is_verified', table_name='agents')
    op.drop_column('agents', 'is_verified')
```

### Modifying a Column

```python
def upgrade() -> None:
    # Change column type
    op.alter_column('agents', 'description',
        type_=sa.Text(),
        existing_type=sa.String(500),
        existing_nullable=True
    )
    
    # Add NOT NULL constraint (after populating data)
    op.alter_column('agents', 'name',
        nullable=False,
        existing_type=sa.String(255)
    )

def downgrade() -> None:
    op.alter_column('agents', 'name',
        nullable=True,
        existing_type=sa.String(255)
    )
    
    op.alter_column('agents', 'description',
        type_=sa.String(500),
        existing_type=sa.Text(),
        existing_nullable=True
    )
```

### Renaming a Column

```python
def upgrade() -> None:
    op.alter_column('agents', 'api_key_id',
        new_column_name='provider_key_id'
    )

def downgrade() -> None:
    op.alter_column('agents', 'provider_key_id',
        new_column_name='api_key_id'
    )
```

### Data Migration

```python
from sqlalchemy.sql import table, column

def upgrade() -> None:
    # First add new column
    op.add_column('agents',
        sa.Column('status', sa.String(20), nullable=True)
    )
    
    # Migrate data
    agents_table = table('agents',
        column('id', sa.Integer),
        column('is_active', sa.Boolean),
        column('status', sa.String)
    )
    
    # Set status based on is_active
    op.execute(
        agents_table.update().where(
            agents_table.c.is_active == True
        ).values(status='active')
    )
    
    op.execute(
        agents_table.update().where(
            agents_table.c.is_active == False
        ).values(status='inactive')
    )
    
    # Make column NOT NULL now that data is populated
    op.alter_column('agents', 'status',
        nullable=False,
        existing_type=sa.String(20)
    )
    
    # Optionally drop old column
    # op.drop_column('agents', 'is_active')

def downgrade() -> None:
    # Restore old column if dropped
    # op.add_column('agents', sa.Column('is_active', sa.Boolean(), nullable=True))
    
    # Migrate data back
    agents_table = table('agents',
        column('id', sa.Integer),
        column('is_active', sa.Boolean),
        column('status', sa.String)
    )
    
    # op.execute(
    #     agents_table.update().where(
    #         agents_table.c.status == 'active'
    #     ).values(is_active=True)
    # )
    
    # Drop new column
    op.drop_column('agents', 'status')
```

### Adding Foreign Keys

```python
def upgrade() -> None:
    # Add foreign key constraint
    op.create_foreign_key(
        'fk_conversations_ecosystem_id',  # Constraint name
        'conversations',  # Source table
        'ecosystems',  # Referenced table
        ['ecosystem_id'],  # Source columns
        ['id'],  # Referenced columns
        ondelete='CASCADE'  # Delete behavior
    )

def downgrade() -> None:
    op.drop_constraint('fk_conversations_ecosystem_id', 'conversations', type_='foreignkey')
```

### Creating Indexes

```python
def upgrade() -> None:
    # Simple index
    op.create_index('ix_agents_name', 'agents', ['name'])
    
    # Composite index
    op.create_index('ix_agents_ecosystem_active', 'agents', ['ecosystem_id', 'is_active'])
    
    # Unique index
    op.create_index('ix_users_email', 'users', ['email'], unique=True)
    
    # Partial index (PostgreSQL)
    op.create_index(
        'ix_agents_active_ecosystem',
        'agents',
        ['ecosystem_id'],
        postgresql_where=sa.text('is_active = true')
    )

def downgrade() -> None:
    op.drop_index('ix_agents_active_ecosystem', table_name='agents')
    op.drop_index('ix_users_email', table_name='users')
    op.drop_index('ix_agents_ecosystem_active', table_name='agents')
    op.drop_index('ix_agents_name', table_name='agents')
```

## Testing Migrations

### Test Migration in Development

```bash
# Apply migration
docker exec -it laborforge-dev-api-1 alembic upgrade head

# Check migration status
docker exec -it laborforge-dev-api-1 alembic current

# Test the application
# ... verify functionality ...

# Rollback if needed
docker exec -it laborforge-dev-api-1 alembic downgrade -1

# Re-apply to test again
docker exec -it laborforge-dev-api-1 alembic upgrade head
```

### Test with Reset & Reseed

```bash
# Full reset applies all migrations from scratch
python scripts/reset/reset_system.py

# Verify seeding still works
# Check that data loads correctly with new schema
```

### Migration Testing Checklist

- [ ] Migration applies cleanly (`alembic upgrade head`)
- [ ] Migration rolls back cleanly (`alembic downgrade -1`)
- [ ] Existing data is preserved (or migrated correctly)
- [ ] Application functionality works with new schema
- [ ] Indexes are created correctly
- [ ] Foreign key constraints work as expected
- [ ] Default values are appropriate
- [ ] NULL/NOT NULL constraints are correct
- [ ] Seeding scripts work with new schema

## Managing Migration Conflicts

### Scenario: Two Developers Create Migrations

**Developer A** creates migration `abc123`:
```python
revision = 'abc123'
down_revision = 'xyz789'  # Latest on main
```

**Developer B** creates migration `def456`:
```python
revision = 'def456'
down_revision = 'xyz789'  # Same parent!
```

**Resolution**:
1. Developer B merges their changes first
2. Developer A rebases and updates their migration:
   ```python
   revision = 'abc123'
   down_revision = 'def456'  # Now points to B's migration
   ```

### Handling Branch Conflicts

```bash
# Check migration history
docker exec -it laborforge-dev-api-1 alembic history

# If you see multiple heads (conflict):
# 1. Identify which migration should come first
# 2. Update the down_revision of the later migration
# 3. Test the chain: alembic upgrade head
```

## Advanced Topics

### Conditional Migrations

```python
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

def upgrade() -> None:
    conn = op.get_bind()
    inspector = inspect(conn)
    
    # Check if column exists before adding
    columns = [c['name'] for c in inspector.get_columns('agents')]
    if 'status' not in columns:
        op.add_column('agents',
            sa.Column('status', sa.String(20), nullable=False, server_default='active')
        )
```

### Multi-Step Migrations

For complex changes, break into multiple migrations:

1. **Migration 1**: Add new column (nullable)
2. **Migration 2**: Populate data
3. **Migration 3**: Make column NOT NULL
4. **Migration 4**: Drop old column (if applicable)

This allows for safer rollbacks and easier debugging.

### Performance Considerations

```python
# Bad: Locking table during migration
def upgrade() -> None:
    op.add_column('large_table',
        sa.Column('new_column', sa.String(255), nullable=False, server_default='')
    )

# Better: Add column with default, then update in batches
def upgrade() -> None:
    # Add column as nullable first
    op.add_column('large_table',
        sa.Column('new_column', sa.String(255), nullable=True)
    )
    
    # Note: Batch updates should be done in application code or separate script
    # for very large tables (millions of rows)
    
    # After data is populated, make NOT NULL if needed
    op.alter_column('large_table', 'new_column', nullable=False)
```

## Best Practices Summary

### DO ✅

1. **Review auto-generated migrations** before committing
2. **Test both upgrade and downgrade** paths
3. **Keep migrations atomic** - one logical change per migration
4. **Use server defaults** for new NOT NULL columns on existing tables
5. **Create indexes** for foreign keys and frequently queried columns
6. **Document complex logic** with comments
7. **Consider data migration** when changing column types or constraints
8. **Test with production-like data volumes** when possible

### DON'T ❌

1. **Never edit merged migrations** - always create new ones
2. **Don't skip migration testing** - always test upgrade and downgrade
3. **Don't make large data changes** in migrations without chunking
4. **Don't forget foreign key constraints** and CASCADE behavior
5. **Don't ignore migration conflicts** - resolve them properly
6. **Don't commit migrations without reviewing** auto-generated content
7. **Don't use raw SQL** unless absolutely necessary (use Alembic operations)
8. **Don't delete migrations** that have been applied to production

## Common Issues & Solutions

### Issue: "Target database is not up to date"

```bash
# Check current version
docker exec -it laborforge-dev-api-1 alembic current

# Apply pending migrations
docker exec -it laborforge-dev-api-1 alembic upgrade head
```

### Issue: "Multiple heads detected"

```bash
# View migration history
docker exec -it laborforge-dev-api-1 alembic history

# Fix by updating down_revision in one migration to point to the other
# Then merge heads if needed:
docker exec -it laborforge-dev-api-1 alembic merge heads -m "merge migration branches"
```

### Issue: Migration fails partway through

```bash
# Check Alembic version table
docker exec -it laborforge-dev-api-1 psql -U user -d laborforge -c "SELECT * FROM alembic_version;"

# If migration is partially applied:
# 1. Manually fix database state
# 2. Or downgrade to known good state
docker exec -it laborforge-dev-api-1 alembic downgrade <previous_version>

# 3. Fix the migration file
# 4. Try again
docker exec -it laborforge-dev-api-1 alembic upgrade head
```

## Resources

- [Alembic Documentation](https://alembic.sqlalchemy.org/)
- [SQLAlchemy Core Documentation](https://docs.sqlalchemy.org/en/latest/core/)
- [PostgreSQL Data Types](https://www.postgresql.org/docs/current/datatype.html)

## Quick Reference

```bash
# Create migration (auto-generate)
docker exec -it laborforge-dev-api-1 alembic revision --autogenerate -m "description"

# Create blank migration
docker exec -it laborforge-dev-api-1 alembic revision -m "description"

# Apply all migrations
docker exec -it laborforge-dev-api-1 alembic upgrade head

# Rollback one migration
docker exec -it laborforge-dev-api-1 alembic downgrade -1

# Rollback to specific version
docker exec -it laborforge-dev-api-1 alembic downgrade <revision_id>

# Check current version
docker exec -it laborforge-dev-api-1 alembic current

# View migration history
docker exec -it laborforge-dev-api-1 alembic history

# View SQL without applying
docker exec -it laborforge-dev-api-1 alembic upgrade head --sql

# Stamp database at specific version (without running migrations)
docker exec -it laborforge-dev-api-1 alembic stamp head
```
