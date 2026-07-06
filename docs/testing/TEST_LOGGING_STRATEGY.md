# Test Logging Strategy

**Last Updated**: November 1, 2025  
**Version**: 1.0

---

## Overview

LaborForge uses a **dual storage strategy** for test execution data:
1. **Database (Primary)**: Structured data in PostgreSQL for querying and API access
2. **Filesystem (Legacy)**: Detailed logs and historical analysis in `logs/` directory

---

## Storage Locations

### 1. Database Storage (Primary)

**Table**: `test_executions`

**What's Stored**:
- Execution metadata (ID, status, timestamps)
- Results summary (pass/fail counts)
- Detailed test results (JSON)
- Execution logs (JSON array)
- Error details (JSON array)
- Performance metrics (memory, CPU, tokens, cost)

**Access**: Via API endpoints (`/api/tests/executions`)

**Retention**: Permanent (until manually deleted)

**Location**: PostgreSQL container (`laborforge-dev-postgres-1`)

### 2. Filesystem Storage (Legacy)

**Directory**: `logs/test_results/`

**Structure**:
```
logs/
├── test_results/
│   ├── 20250812_110539_a9706319/     # Date_Time_RunID
│   │   ├── FAILED_TESTS_SUMMARY.md   # Summary of failures
│   │   ├── failed_tests/             # Individual failure details
│   │   │   └── test_name.md
│   │   └── error_tests/              # Collection errors
│   │       └── test_name.md
│   └── 20251101_220000_b1234567/     # Another run
└── test_results.json                 # Index file
```

**What's Stored**:
- Legacy pytest execution results
- Detailed failure reports (Markdown)
- Test collection errors
- Historical test run index

**Access**: Direct filesystem access in container

**Retention**: Manual cleanup (not auto-deleted)

**Location**: Docker volume mounted to `/app/logs`

---

## Folder Naming Convention

### Format
```
YYYYMMDD_HHMMSS_xxxxxxxx
```

### Components
- `YYYYMMDD`: Date (e.g., `20251101` for November 1, 2025)
- `HHMMSS`: Time in 24-hour format (e.g., `220000` for 10:00:00 PM)
- `xxxxxxxx`: First 8 characters of UUID run ID

### Benefits
- ✅ Chronological sorting
- ✅ Easy to find specific time periods
- ✅ Unique identification
- ✅ Better for automation

---

## Git & Docker Ignore Strategy

### `.gitignore` Rules

```gitignore
# Test Execution Logs (Generated at Runtime)
logs/
logs/**
*.log

# Test Results (Database-backed, regenerated)
test_results.json

# Coverage Reports (Regenerated)
htmlcov/
.coverage
.coverage.*
.pytest_cache/
```

**Rationale**:
- Test logs are **runtime artifacts** (not source code)
- Results are stored in **database** (primary source of truth)
- Logs can be **regenerated** by re-running tests
- Keeps repository clean and small

### `.dockerignore` Rules

```dockerignore
# Test Logs (Runtime volumes mount these)
logs/
logs/**
*.log

# Test Caches (Regenerated)
.pytest_cache/
.coverage*
htmlcov/

# Test Results (Runtime data)
test_results.json
```

**Rationale**:
- Logs are mounted as **Docker volumes** (not baked into image)
- Reduces image size
- Allows logs to persist across container restarts
- Separates runtime data from application code

---

## Volume Mounts

### Docker Compose Configuration

```yaml
services:
  api:
    volumes:
      - ./logs:/app/logs  # Mount logs directory
```

**Benefits**:
- Logs persist across container restarts
- Accessible from host filesystem
- Can be backed up independently
- Easy to clean up (`rm -rf logs/`)

---

## Accessing Logs

### From Host Machine

```bash
# View logs directory
ls -la logs/test_results/

# View specific test run
cat logs/test_results/20251101_220000_b1234567/FAILED_TESTS_SUMMARY.md

# Find recent failures
find logs/test_results/ -name "FAILED_TESTS_SUMMARY.md" -mtime -1
```

### From Docker Container

```bash
# Shell into API container
docker exec -it laborforge-dev-api-1 bash

# View logs
cd /app/logs/test_results
ls -la

# View specific run
cat 20251101_220000_b1234567/FAILED_TESTS_SUMMARY.md
```

### Via API

```bash
# Get recent test executions
curl https://localhost:8081/api/tests/executions?limit=10

# Get specific execution results
curl https://localhost:8081/api/tests/executions/{execution_id}
```

---

## Cleanup Strategy

### Manual Cleanup

```bash
# Remove all test logs
rm -rf logs/test_results/*

# Remove logs older than 30 days
find logs/test_results/ -type d -mtime +30 -exec rm -rf {} \;

# Keep only last 10 test runs
ls -t logs/test_results/ | tail -n +11 | xargs -I {} rm -rf logs/test_results/{}
```

### Automated Cleanup (Future)

**Planned Features**:
- Retention policy (e.g., keep last 100 runs)
- Auto-delete logs older than X days
- Compress old logs to `.tar.gz`
- Archive to S3/Azure Blob

---

## Cursor Integration

### `.cursorrules` Entry

Add to `.cursorrules`:

```markdown
## Test Execution Logs

When debugging test failures, check:
1. **Database**: Latest test results via API (`/api/tests/executions`)
2. **Filesystem**: Detailed logs in `logs/test_results/YYYYMMDD_HHMMSS_*/`
3. **Summary**: `logs/test_results/YYYYMMDD_HHMMSS_*/FAILED_TESTS_SUMMARY.md`

Test logs are stored in date-prefixed folders for easy navigation.
```

### Accessing in Cursor

1. **Open log file**:
   ```
   Ctrl/⌘ + P → logs/test_results/
   ```

2. **Reference in chat**:
   ```
   @logs/test_results/20251101_220000_b1234567/FAILED_TESTS_SUMMARY.md
   What's causing these test failures?
   ```

3. **Search logs**:
   ```
   Ctrl/⌘ + Shift + F → Search in: logs/
   ```

---

## Best Practices

### ✅ DO

- **Store structured data in database** (primary source)
- **Use filesystem for detailed logs** (debugging)
- **Mount logs as Docker volumes** (persistence)
- **Use date-prefixed folders** (organization)
- **Ignore logs in Git** (not source code)
- **Document log locations** (this file!)

### ❌ DON'T

- **Commit logs to Git** (bloats repository)
- **Bake logs into Docker images** (increases size)
- **Store sensitive data in logs** (security risk)
- **Rely on filesystem as primary storage** (use database)
- **Keep logs forever** (implement cleanup)

---

## Security Considerations

### What NOT to Log

- ❌ API keys or secrets
- ❌ User passwords
- ❌ Authentication tokens
- ❌ Personally identifiable information (PII)
- ❌ Full request/response bodies with sensitive data

### What's Safe to Log

- ✅ Test names and statuses
- ✅ Execution timestamps
- ✅ Pass/fail counts
- ✅ Error messages (sanitized)
- ✅ Performance metrics
- ✅ Stack traces (without secrets)

---

## Monitoring & Alerting (Future)

**Planned Features**:
- Real-time test failure notifications
- Slack/Discord integration
- Test success rate dashboards
- Performance regression alerts
- Flaky test detection

---

## Migration Path

### From Legacy to New System

**Current State**:
- ✅ Database storage implemented
- ✅ API endpoints available
- ✅ Web UI displays results
- ⚠️ Legacy filesystem logs still generated

**Future State**:
- Database as single source of truth
- Filesystem logs optional (debug mode)
- Automatic log rotation
- Cloud storage integration

---

## Summary

| Aspect | Strategy |
|--------|----------|
| **Primary Storage** | PostgreSQL database |
| **Secondary Storage** | Filesystem (`logs/`) |
| **Folder Naming** | `YYYYMMDD_HHMMSS_xxxxxxxx` |
| **Git Ignore** | Yes (runtime artifacts) |
| **Docker Ignore** | Yes (volume-mounted) |
| **Retention** | Manual cleanup (auto planned) |
| **Access** | API, filesystem, Cursor |
| **Security** | No secrets in logs |

---

**For questions or issues, see**: `docs/testing/` or ask in Cursor chat with `@TEST_LOGGING_STRATEGY.md`

