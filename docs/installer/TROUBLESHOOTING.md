# Schema Introspection Toolkit - Troubleshooting Guide

## Common Issues and Solutions

### ❌ "'ForeignKey' object has no attribute 'column_keys'"

**Error Message:**
```
AttributeError: 'ForeignKey' object has no attribute 'column_keys'
```

**Cause**: Bug in the schema inspector code (now fixed).

**Solution**: This was fixed in the latest version. If you still see this error:

```bash
# Pull latest code
git pull

# Restart launcher
python installer/launcher.py
```

**What was fixed**: Changed from `fk.column_keys` (which is for `ForeignKeyConstraint`) to `fk.parent.name` (correct for `ForeignKey` objects).

### ❌ "No such container: api-1"

**Error Message:**
```
Error response from daemon: No such container: api-1
```

**Cause**: The script is using the wrong container name. The actual container name is `laborforge-dev-api-1`, not `api-1`.

**Solutions:**

#### Solution 1: Restart the Launcher (If Using `installer/launcher.py`)
If you just updated the code, Python may be using a cached version:

```bash
# Exit the launcher completely (Ctrl+C or select Exit)
# Then restart it
python installer/launcher.py
```

**Why?** Python caches `.pyc` files. Restarting ensures the latest code is loaded.

#### Solution 2: Verify Container Name
Check what containers are actually running:

```bash
docker ps --format "{{.Names}}" | Select-String "api"
```

You should see: `laborforge-dev-api-1`

#### Solution 3: Use Docker Compose Instead
Instead of `docker exec`, use `docker compose exec` with the service name:

```bash
# Instead of this (requires container name):
docker exec laborforge-dev-api-1 python scripts/introspection/schema_inspector.py

# Use this (uses service name):
docker compose -f docker/docker-compose.dev.yml exec api python scripts/introspection/schema_inspector.py
```

#### Solution 4: Clear Python Cache
If restarting doesn't work, clear cached Python files:

```bash
# Windows PowerShell
Get-ChildItem -Path . -Include __pycache__ -Recurse -Force | Remove-Item -Force -Recurse

# Linux/Mac
find . -type d -name __pycache__ -exec rm -rf {} +
```

### ❌ "eralchemy2 not installed"

**Error Message:**
```
ImportError: No module named 'eralchemy2'
```

**Cause**: The Python package `eralchemy2` is not installed in the container.

**Solution**: Rebuild the container to install dependencies:

```bash
docker compose -f docker/docker-compose.dev.yml up -d --build api
```

**Why rebuild?** The dependencies are installed during the Docker build process, not at runtime.

### ❌ "Graphviz executable not found"

**Error Message:**
```
FileNotFoundError: [Errno 2] No such file or directory: 'dot'
```

**Cause**: The system-level Graphviz package is not installed.

**Solution**: Rebuild the container (Graphviz is installed in the Dockerfile):

```bash
docker compose -f docker/docker-compose.dev.yml up -d --build api
```

### ❌ "Failed building wheel for pygraphviz"

**Error Message:**
```
error: command '/usr/bin/gcc' failed with exit code 1
pygraphviz/graphviz_wrap.c:3023:10: fatal error: graphviz/cgraph.h: No such file or directory
```

**Cause**: The system-level Graphviz development libraries are missing.

**Solution**: This is fixed in the Dockerfile. Rebuild the container:

```bash
docker compose -f docker/docker-compose.dev.yml up -d --build api
```

**What was added to Dockerfile:**
```dockerfile
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      graphviz \
      libgraphviz-dev \
      pkg-config \
 && rm -rf /var/lib/apt/lists/*
```

### ❌ "Connection refused" (Database)

**Error Message:**
```
sqlalchemy.exc.OperationalError: (psycopg2.OperationalError) could not connect to server: Connection refused
```

**Cause**: PostgreSQL container is not running or not accessible.

**Solutions:**

#### Check if PostgreSQL is running:
```bash
docker ps | Select-String "postgres"
```

You should see: `laborforge-dev-postgres-1`

#### Check PostgreSQL logs:
```bash
docker logs laborforge-dev-postgres-1
```

#### Restart PostgreSQL:
```bash
docker compose -f docker/docker-compose.dev.yml restart postgres
```

#### Verify database connection from API container:
```bash
docker exec laborforge-dev-api-1 python -c "from modules.database import DATABASE_URL; print(DATABASE_URL)"
```

### ❌ "No module named 'modules'"

**Error Message:**
```
ImportError: No module named 'modules'
```

**Cause**: Script is not being run from the project root or inside the Docker container.

**Solutions:**

#### Run inside Docker container:
```bash
docker exec laborforge-dev-api-1 python scripts/introspection/schema_inspector.py
```

#### Or use docker compose:
```bash
docker compose -f docker/docker-compose.dev.yml exec api python scripts/introspection/schema_inspector.py
```

#### If running on host (not recommended):
```bash
cd /path/to/laborforge
export PYTHONPATH=/path/to/laborforge
python scripts/introspection/schema_inspector.py
```

### ❌ Launcher Shows Old Container Names

**Symptoms:**
- Launcher code shows `laborforge-dev-api-1`
- But errors still mention `api-1`
- Recent code changes don't seem to take effect

**Cause**: Python is using cached `.pyc` files from a previous version.

**Solutions:**

#### Solution 1: Completely exit and restart the launcher
```bash
# In the launcher, select "Exit" (don't just Ctrl+C out of a submenu)
# Then restart
python installer/launcher.py
```

#### Solution 2: Clear Python cache
```bash
# Windows PowerShell
Get-ChildItem -Path installer -Include __pycache__ -Recurse -Force | Remove-Item -Force -Recurse

# Linux/Mac
find installer -type d -name __pycache__ -exec rm -rf {} +
```

#### Solution 3: Force Python to not use cache
```bash
python -B installer/launcher.py
```

The `-B` flag tells Python not to write `.pyc` files.

### ❌ "Timeout" Errors

**Error Message:**
```
subprocess.TimeoutExpired: Command timed out after 60 seconds
```

**Cause**: The operation is taking longer than expected (large database, slow I/O).

**Solutions:**

#### Increase timeout in launcher.py:
The timeout is set in the `subprocess.run()` call. For schema inspector, it's 60 seconds:

```python
result = subprocess.run(
    [...],
    timeout=60  # Increase this if needed
)
```

#### Run directly (no timeout):
```bash
docker exec laborforge-dev-api-1 python scripts/introspection/schema_inspector.py
```

#### Check container performance:
```bash
docker stats laborforge-dev-api-1
```

## Container Naming Reference

### Correct Container Names

| Service | Container Name |
|---------|---------------|
| API | `laborforge-dev-api-1` |
| Frontend | `laborforge-dev-frontend-1` |
| PostgreSQL | `laborforge-dev-postgres-1` |
| ChromaDB | `laborforge-dev-chroma-1` |
| Redis | `laborforge-dev-redis-1` |

### How to Find Container Names

```bash
# List all containers
docker ps --format "table {{.Names}}\t{{.Image}}\t{{.Status}}"

# Find specific service
docker ps --format "{{.Names}}" | Select-String "api"

# Using docker compose
docker compose -f docker/docker-compose.dev.yml ps
```

### Docker Command Patterns

```bash
# Using docker exec (requires full container name)
docker exec laborforge-dev-api-1 python script.py

# Using docker compose exec (uses service name)
docker compose -f docker/docker-compose.dev.yml exec api python script.py
```

## Getting Help

### Check Container Status
```bash
# Are containers running?
docker ps

# Check specific container
docker ps --filter "name=laborforge-dev-api"

# View logs
docker logs laborforge-dev-api-1

# Check resource usage
docker stats laborforge-dev-api-1
```

### Verify Installation
```bash
# Check if eralchemy2 is installed
docker exec laborforge-dev-api-1 python -c "import eralchemy2; print(eralchemy2.__version__)"

# Check if Graphviz is installed
docker exec laborforge-dev-api-1 which dot

# Check database connection
docker exec laborforge-dev-api-1 python -c "from modules.database import DATABASE_URL; print(DATABASE_URL)"
```

### Test Commands Manually
```bash
# Test schema inspector
docker exec laborforge-dev-api-1 python scripts/introspection/schema_inspector.py

# Test ERD generator
docker exec laborforge-dev-api-1 python scripts/introspection/generate_erd.py --output /tmp/test.png

# Test model analyzer
docker exec laborforge-dev-api-1 python scripts/analyze_models.py
```

## Still Having Issues?

1. **Check the main README**: `scripts/introspection/README.md`
2. **Review container naming**: `.cursor/rules/container-naming.mdc`
3. **Check Docker setup**: `.cursor/rules/docker-commands.mdc`
4. **View implementation summary**: `docs/features/SCHEMA_INTROSPECTION_TOOLKIT.md`

## Quick Fixes Checklist

- [ ] Restart the launcher completely (exit and rerun)
- [ ] Clear Python cache (`__pycache__` directories)
- [ ] Verify container names with `docker ps`
- [ ] Rebuild containers if dependencies changed
- [ ] Check PostgreSQL is running
- [ ] Try running commands directly (bypass launcher)
- [ ] Check Docker logs for errors

---

**Last Updated**: 2025-10-31  
**Related Docs**:
- `scripts/introspection/README.md` - Main documentation
- `.cursor/rules/container-naming.mdc` - Container naming conventions
- `docs/features/SCHEMA_INTROSPECTION_TOOLKIT.md` - Implementation summary

