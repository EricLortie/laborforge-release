# Troubleshooting LaborForge Seeding Issues

This guide helps you troubleshoot issues with the LaborForge data seeding process, particularly when ecosystems aren't visible on the frontend after installation.

## Quick Diagnosis

If you've completed the installation but don't see any ecosystems on the frontend (`/`), run this diagnostic script:

```bash
python scripts/debug_ecosystems.py
```

This will show you:
- What ecosystems exist in the database
- What users exist
- User-ecosystem memberships
- Potential issues and recommendations

## New Seeding Command

We've added a new `seed` command to the installer that allows you to run just the seeding process without going through the full reset:

### Basic Usage

```bash
# Interactive seeding with verbose output
python -m installer.cli.main seed

# Non-interactive seeding with verbose output
python -m installer.cli.main seed --no-interactive --verbose

# Seed with test data
python -m installer.cli.main seed --test-data --verbose

# Skip CSV validation for faster seeding
python -m installer.cli.main seed --skip-csv-validation --verbose
```

### Command Options

- `--profile, -p`: Use a specific installation profile
- `--interactive/--no-interactive`: Enable/disable interactive mode
- `--test-data`: Include test data in seeding
- `--vector-deps`: Include vector database dependencies
- `--light-mode/--heavy-mode`: Use light mode for faster seeding
- `--backend-only`: Seed only backend data
- `--verbose/--no-verbose`: Enable verbose output (default: enabled for seeding)
- `--docker-cleanup`: Perform Docker cleanup operations
- `--no-slowdowns`: Skip operations that slow down the process
- `--skip-csv-validation`: Skip CSV validation for faster seeding
- `--skip-docker-env-log`: Skip detailed Docker environment logging
- `--health-check-timeout`: Health check timeout in seconds
- `--health-check-interval`: Health check interval in seconds

## Common Issues and Solutions

### 1. Ecosystems Not Visible on Frontend

**Symptoms:**
- Installation completes successfully
- No ecosystems shown on the main page (`/`)
- Database appears to be seeded

**Diagnosis:**
```bash
python scripts/debug_ecosystems.py
```

**Common Causes:**
- Ecosystems created but `is_active=False`
- No user-ecosystem memberships created
- Frontend not properly connected to backend
- Database connection issues

**Solutions:**
```bash
# Re-run seeding with verbose output
python -m installer.cli.main seed --verbose

# Check if ecosystems are active
python -c "
from modules.database import SessionLocal
from modules.models import Ecosystem
db = SessionLocal()
ecosystems = db.query(Ecosystem).all()
for eco in ecosystems:
    print(f'{eco.name}: active={eco.is_active}')
db.close()
"
```

### 2. Seeding Process Fails

**Symptoms:**
- Seeding command fails with errors
- Database remains empty
- Error messages in logs

**Diagnosis:**
```bash
# Check API container logs
docker logs laborforge_api

# Check database connection
docker exec laborforge_api python -c "
from modules.database import engine
print('Database connected:', engine.connect() is not None)
"
```

**Common Causes:**
- Database not running
- API container not healthy
- CSV file validation errors
- Permission issues

**Solutions:**
```bash
# Ensure services are running
docker-compose -f docker/docker-compose.dev.yml up -d

# Wait for services to be healthy
docker-compose -f docker/docker-compose.dev.yml ps

# Re-run seeding
python -m installer.cli.main seed --verbose
```

### 3. CSV Validation Errors

**Symptoms:**
- Warning about CSV validation errors
- Some data imported, some not

**Diagnosis:**
```bash
# Check CSV files for syntax errors
python -c "
import csv
from pathlib import Path
for csv_file in Path('imports').rglob('*.csv'):
    try:
        with open(csv_file, 'r') as f:
            list(csv.DictReader(f))
        print(f'✅ {csv_file}')
    except Exception as e:
        print(f'❌ {csv_file}: {e}')
"
```

**Solutions:**
- Fix CSV syntax errors
- Ensure proper encoding (UTF-8)
- Check for missing required columns
- Use `--skip-csv-validation` for testing

## Enhanced Logging

The seeding process now includes enhanced logging to help diagnose issues:

- Ecosystem creation details
- User and agent import results
- Database verification steps
- Detailed error messages

## Manual Database Checks

If you need to manually inspect the database:

```bash
# Connect to database
docker exec -it laborforge_postgres psql -U laborforge -d laborforge

# Check ecosystems
SELECT id, name, slug, is_active, created_at FROM ecosystems;

# Check users
SELECT id, email, username, is_active FROM users;

# Check memberships
SELECT u.email, e.name, m.role 
FROM user_ecosystem_memberships m 
JOIN users u ON m.user_id = u.id 
JOIN ecosystems e ON m.ecosystem_id = e.id;
```

## Getting Help

If you're still experiencing issues:

1. Run the diagnostic script: `python scripts/debug_ecosystems.py`
2. Check the logs: `docker logs laborforge_api`
3. Run seeding with verbose output: `python -m installer.cli.main seed --verbose`
4. Check the troubleshooting output for specific error messages

The enhanced logging should provide clear information about what's happening during the seeding process and help identify the root cause of any issues. 