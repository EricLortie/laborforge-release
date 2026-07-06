# Alembic Migration Guide

**For AI Agents & Developers**: How to create database migrations correctly

---

## CRITICAL: Container Name

**The API container is named `laborforge-dev-api-1` (NOT `api-1`)**

All examples in this guide use the correct container name.

---

## Quick Reference: Creating a New Migration

### ✅ **CORRECT Way (Automatic)**

```bash
# Let Alembic auto-generate the migration with correct down_revision
docker exec -it laborforge-dev-api-1 alembic revision --autogenerate -m "add_your_feature_name"

# This will:
# 1. Automatically detect model changes
# 2. Set the correct down_revision (latest head)
# 3. Generate upgrade() and downgrade() functions
# 4. Use proper naming convention

# ⚠️ ALWAYS verify after creating:
docker exec -it laborforge-dev-api-1 alembic heads  # Must show ONE head only!
```

### ❌ **WRONG Way (Manual)**

```python
# DON'T manually create migration files!
# DON'T set down_revision = None
# DON'T guess the down_revision value
# DON'T use fake sequential revision IDs (like a1b2c3d4e5f6)
```

---

## Step-by-Step: Creating a Migration

### 1. Make Changes to Models

Edit `modules/models.py`:

```python
class MyNewTable(Base):
    __tablename__ = "my_new_table"
    id = Column(Integer, primary_key=True)
    name = Column(String(255), nullable=False)
    # ... more columns
```

### 2. Generate Migration (Inside Docker Container)

```bash
# Start containers if not running
docker compose -f docker/docker-compose.dev.yml up -d

# Generate migration
docker exec -it laborforge-dev-api-1 alembic revision --autogenerate -m "add_my_new_table"

# Output will show:
# INFO  [alembic.autogenerate.compare] Detected added table 'my_new_table'
# Generating /app/alembic/versions/abc123def456_add_my_new_table.py ... done
```

### 3. Review the Generated Migration

```bash
# Check the generated file
cat alembic/versions/abc123def456_add_my_new_table.py
```

Look for:
- ✅ Correct `revision` ID (auto-generated)
- ✅ Correct `down_revision` (points to latest head)
- ✅ Proper `upgrade()` function
- ✅ Proper `downgrade()` function

### 4. Run the Migration

```bash
# Apply migration
docker exec -it laborforge-dev-api-1 alembic upgrade head

# Verify
docker exec -it laborforge-dev-api-1 alembic current
```

---

## Common Commands

### Check Current State

```bash
# Show current revision
docker exec -it laborforge-dev-api-1 alembic current

# Show migration history
docker exec -it laborforge-dev-api-1 alembic history

# Show heads (should be only ONE)
docker exec -it laborforge-dev-api-1 alembic heads

# Check for branches (should be empty)
docker exec -it laborforge-dev-api-1 alembic branches
```

### Create Migrations

```bash
# Auto-generate from model changes (RECOMMENDED)
docker exec -it laborforge-dev-api-1 alembic revision --autogenerate -m "description"

# Create empty migration (for data migrations only)
docker exec -it laborforge-dev-api-1 alembic revision -m "description"
```

### Apply Migrations

```bash
# Upgrade to latest
docker exec -it laborforge-dev-api-1 alembic upgrade head

# Upgrade one step
docker exec -it laborforge-dev-api-1 alembic upgrade +1

# Upgrade to specific revision
docker exec -it laborforge-dev-api-1 alembic upgrade abc123
```

### Rollback Migrations

```bash
# Downgrade one step
docker exec -it laborforge-dev-api-1 alembic downgrade -1

# Downgrade to specific revision
docker exec -it laborforge-dev-api-1 alembic downgrade abc123

# Downgrade to base (WARNING: drops all tables)
docker exec -it laborforge-dev-api-1 alembic downgrade base
```

---

## Troubleshooting

### Problem: "Multiple head revisions are present"

**Cause**: Two migrations have the same `down_revision`, creating a branch.

**Solution**:

```bash
# 1. Check which revisions are heads
docker exec -it laborforge-dev-api-1 alembic heads

# Output might show:
# abc123 (head)
# def456 (head)

# 2. Find the correct chain
docker exec -it laborforge-dev-api-1 alembic history

# 3. Fix the incorrect migration
# Edit the file and change down_revision to point to the correct parent

# 4. Verify fix
docker exec -it laborforge-dev-api-1 alembic heads
# Should show only ONE head now
```

**Prevention**: Always use `alembic revision --autogenerate` instead of manually creating files.

### Problem: "Can't locate revision identified by 'xyz'"

**Cause**: Migration file deleted or revision ID mismatch.

**Solution**:

```bash
# Check what the database thinks is current
docker exec -it laborforge-dev-postgres-1 psql -U laborforge -d laborforge -c "SELECT * FROM alembic_version;"

# Manually set to a known good revision
docker exec -it laborforge-dev-api-1 alembic stamp abc123

# Then upgrade
docker exec -it laborforge-dev-api-1 alembic upgrade head
```

### Problem: Migration fails during upgrade

**Cause**: SQL error, constraint violation, or data issue.

**Solution**:

```bash
# 1. Check the error message
docker logs laborforge-dev-api-1

# 2. Rollback the failed migration
docker exec -it laborforge-dev-api-1 alembic downgrade -1

# 3. Fix the migration file
# Edit alembic/versions/xyz_migration.py

# 4. Try again
docker exec -it laborforge-dev-api-1 alembic upgrade head
```

---

## Best Practices

### ✅ DO

1. **Always use `--autogenerate`** for model changes
2. **Review generated migrations** before applying
3. **Test migrations** in development first
4. **Keep migrations small** (one logical change per migration)
5. **Write descriptive messages** (`-m "add_user_email_verification"`)
6. **Test both upgrade and downgrade** functions
7. **Commit migrations** to version control

### ❌ DON'T

1. **Don't manually create migration files** (use `alembic revision`)
2. **Don't edit applied migrations** (create a new one instead)
3. **Don't skip migrations** (apply them in order)
4. **Don't set `down_revision = None`** (unless it's the first migration)
5. **Don't delete migration files** (unless you know what you're doing)
6. **Don't run migrations on production** without testing first

---

## Migration File Structure

### Auto-Generated Migration

```python
"""Add user email verification

Revision ID: abc123def456
Revises: xyz789
Create Date: 2025-10-28 12:34:56.789012

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'abc123def456'  # ✅ Auto-generated unique ID
down_revision = 'xyz789'    # ✅ Points to previous migration
branch_labels = None
depends_on = None


def upgrade():
    # ✅ Auto-generated from model changes
    op.create_table(
        'email_verification',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('token', sa.String(255), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE')
    )
    op.create_index('idx_email_verification_token', 'email_verification', ['token'])


def downgrade():
    # ✅ Auto-generated reverse operations
    op.drop_index('idx_email_verification_token', table_name='email_verification')
    op.drop_table('email_verification')
```

### Manual Data Migration

For data migrations (not model changes), create an empty migration:

```bash
docker exec -it laborforge-dev-api-1 alembic revision -m "migrate_user_data"
```

Then manually write the upgrade/downgrade:

```python
def upgrade():
    # Use op.execute() for raw SQL
    op.execute("""
        UPDATE users 
        SET email_verified = true 
        WHERE email_verified_at IS NOT NULL
    """)


def downgrade():
    # Reverse the operation
    op.execute("""
        UPDATE users 
        SET email_verified = false 
        WHERE email_verified_at IS NULL
    """)
```

---

## For AI Agents: Checklist

When creating a new migration, follow these steps:

- [ ] 1. Add/modify models in `modules/models.py`
- [ ] 2. Run `docker exec -it laborforge-dev-api-1 alembic revision --autogenerate -m "description"`
- [ ] 3. Review the generated migration file
- [ ] 4. Check that `down_revision` is correct (not `None`, points to actual previous migration)
- [ ] 5. **CRITICAL**: Verify only ONE head exists: `docker exec -it laborforge-dev-api-1 alembic heads`
- [ ] 6. Test the migration: `docker exec -it laborforge-dev-api-1 alembic upgrade head`
- [ ] 7. Test the rollback: `docker exec -it laborforge-dev-api-1 alembic downgrade -1`
- [ ] 8. Re-apply: `docker exec -it laborforge-dev-api-1 alembic upgrade head`
- [ ] 9. Commit the migration file to git

**WARNING**: If step 5 shows more than ONE head, you have created a branch. Fix it before committing!

---

## Integration with Reset Script

The reset script automatically runs migrations:

```bash
python scripts/reset/reset_database.py --reset-optimized
```

This will:
1. Drop all tables
2. Run all migrations in order (`alembic upgrade head`)
3. Seed data from YAML files

If migrations fail, the script will show the error and stop.

---

## Advanced: Merging Branches

If you accidentally create a branch (multiple heads), you can merge them:

```bash
# Create a merge migration
docker exec -it laborforge-dev-api-1 alembic merge -m "merge_branches" abc123 def456

# This creates a new migration that depends on both heads
# Apply it
docker exec -it laborforge-dev-api-1 alembic upgrade head
```

---

## Quick Command Reference

| Task | Command |
|------|---------|
| Create migration (auto) | `docker exec -it laborforge-dev-api-1 alembic revision --autogenerate -m "msg"` |
| Create migration (empty) | `docker exec -it laborforge-dev-api-1 alembic revision -m "msg"` |
| Apply migrations | `docker exec -it laborforge-dev-api-1 alembic upgrade head` |
| Rollback one | `docker exec -it laborforge-dev-api-1 alembic downgrade -1` |
| Show current | `docker exec -it laborforge-dev-api-1 alembic current` |
| Show history | `docker exec -it laborforge-dev-api-1 alembic history` |
| Show heads | `docker exec -it laborforge-dev-api-1 alembic heads` |
| Check branches | `docker exec -it laborforge-dev-api-1 alembic branches` |
| Merge branches | `docker exec -it laborforge-dev-api-1 alembic merge -m "msg" rev1 rev2` |
| Set revision | `docker exec -it laborforge-dev-api-1 alembic stamp revision_id` |

---

## Related Documentation

- **Database Models**: `modules/models.py`
- **Alembic Config**: `alembic.ini`
- **Migration Files**: `alembic/versions/`
- **Reset Script**: `scripts/reset/reset_database.py`

---

## Summary

**Golden Rules**:
1. Always use `alembic revision --autogenerate` instead of manually creating migration files
2. Container name is `laborforge-dev-api-1` (NOT `api-1`)
3. Always verify `alembic heads` shows ONE head after creating a migration

```bash
# The TWO commands you need to remember:
docker exec -it laborforge-dev-api-1 alembic revision --autogenerate -m "your_change_description"
docker exec -it laborforge-dev-api-1 alembic heads  # Verify ONE head!
```

That's it! Alembic will handle the rest automatically.

