# LaborForge Platform - Operations Guide

**Version**: 1.0.0  
**Last Updated**: October 2025  
**Audience**: DevOps Engineers, System Administrators, Technical Support

---

## Table of Contents

1. [Quick Start](#1-quick-start)
2. [Daily Operations](#2-daily-operations)
3. [Troubleshooting](#3-troubleshooting)
4. [Performance Monitoring](#4-performance-monitoring)
5. [Scaling Guidelines](#5-scaling-guidelines)
6. [Disaster Recovery](#6-disaster-recovery)
7. [Security Operations](#7-security-operations)
8. [Maintenance Windows](#8-maintenance-windows)
9. [Common Tasks](#9-common-tasks)
10. [Emergency Procedures](#10-emergency-procedures)

---

## 1. Quick Start

### 1.1 Initial Setup

```bash
# Clone repository
git clone https://github.com/your-org/laborforge.git
cd laborforge

# Create environment file
cp .env.example .env
# Edit .env with your configuration

# Start services
cd docker
docker-compose -f docker-compose.dev.yml up -d

# Wait for services to be healthy
docker-compose -f docker-compose.dev.yml ps

# Reset and seed database
python ../installer/launcher.py
# Select: Reset Database & Seed
```

### 1.2 Service Status Check

```bash
# Check all services
docker-compose -f docker/docker-compose.dev.yml ps

# Expected output:
# postgres    running    healthy
# backend     running    
# frontend    running    

# Check logs
docker-compose -f docker/docker-compose.dev.yml logs -f backend
docker-compose -f docker/docker-compose.dev.yml logs -f frontend
docker-compose -f docker/docker-compose.dev.yml logs -f postgres
```

### 1.3 Health Checks

**Database**:
```bash
# Connect to PostgreSQL
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db

# Run health check query
SELECT 
    (SELECT COUNT(*) FROM ecosystems) as ecosystems,
    (SELECT COUNT(*) FROM users) as users,
    (SELECT COUNT(*) FROM agents) as agents,
    (SELECT COUNT(*) FROM conversations) as conversations;
```

**API**:
```bash
# Health endpoint
curl http://localhost:8000/health

# Expected: {"status": "healthy"}

# API docs
open http://localhost:8000/api/docs
```

**Frontend**:
```bash
# Check frontend
open http://localhost:3000

# Should see login page
```

---

## 2. Daily Operations

### 2.1 Service Management

**Start Services**:
```bash
docker-compose -f docker/docker-compose.dev.yml up -d
```

**Stop Services**:
```bash
docker-compose -f docker/docker-compose.dev.yml down
```

**Restart Services**:
```bash
# All services
docker-compose -f docker/docker-compose.dev.yml restart

# Specific service
docker-compose -f docker/docker-compose.dev.yml restart backend
docker-compose -f docker/docker-compose.dev.yml restart frontend
docker-compose -f docker/docker-compose.dev.yml restart postgres
```

**View Logs**:
```bash
# All services
docker-compose -f docker/docker-compose.dev.yml logs -f

# Specific service
docker-compose -f docker/docker-compose.dev.yml logs -f backend

# Last 100 lines
docker-compose -f docker/docker-compose.dev.yml logs --tail=100 backend
```

### 2.2 Database Operations

**Backup Database**:
```bash
# Create backup
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    pg_dump -U postgres app_db > \
    backups/laborforge_$(date +%Y%m%d_%H%M%S).sql

# Compress backup
gzip backups/laborforge_$(date +%Y%m%d_%H%M%S).sql
```

**Restore Database**:
```bash
# Stop backend to prevent connections
docker-compose -f docker/docker-compose.dev.yml stop backend

# Restore
docker-compose -f docker/docker-compose.dev.yml exec -T postgres \
    psql -U postgres app_db < backups/laborforge_20251001_140000.sql

# Restart backend
docker-compose -f docker/docker-compose.dev.yml start backend
```

**Database Maintenance**:
```bash
# Vacuum (reclaim space)
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db -c "VACUUM ANALYZE;"

# Check database size
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db -c "\
        SELECT pg_size_pretty(pg_database_size('app_db'));"

# Check table sizes
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db -c "\
        SELECT 
            relname as table,
            pg_size_pretty(pg_total_relation_size(relid)) as size
        FROM pg_catalog.pg_statio_user_tables
        ORDER BY pg_total_relation_size(relid) DESC
        LIMIT 10;"
```

### 2.3 Log Management

**Log Rotation**:
```bash
# Rotate application logs
find logs/ -name "*.log" -type f -mtime +7 -exec gzip {} \;
find logs/ -name "*.log.gz" -type f -mtime +30 -delete

# Docker logs
docker-compose -f docker/docker-compose.dev.yml logs --since 24h > \
    logs/docker_$(date +%Y%m%d).log
```

**Monitor Logs**:
```bash
# Watch for errors
docker-compose -f docker/docker-compose.dev.yml logs -f | grep -i error

# Watch for warnings
docker-compose -f docker/docker-compose.dev.yml logs -f | grep -i warning

# Monitor specific pattern
docker-compose -f docker/docker-compose.dev.yml logs -f backend | grep "Task"
```

### 2.4 Scheduled Tasks

**View Scheduled Tasks**:
```bash
# Connect to database
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db

# Query scheduled tasks
SELECT 
    task_id,
    description,
    schedule,
    status,
    last_run,
    next_run,
    function_name
FROM tasks
WHERE schedule IS NOT NULL
ORDER BY next_run;
```

**Manually Trigger Task**:
```bash
# Via API
curl -X POST http://localhost:8000/api/tasks/{task_id}/trigger \
    -H "Authorization: Bearer YOUR_TOKEN"

# Via database (mark as pending)
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db -c "\
        UPDATE tasks 
        SET status = 'pending' 
        WHERE task_id = 'YOUR_TASK_ID';"
```

**Monitor Task Execution**:
```bash
# Check task status
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db -c "\
        SELECT 
            status,
            COUNT(*) as count
        FROM tasks
        GROUP BY status;"

# Check recent failures
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db -c "\
        SELECT 
            task_id,
            description,
            error,
            retry_count,
            updated_at
        FROM tasks
        WHERE status = 'failed'
        ORDER BY updated_at DESC
        LIMIT 10;"
```

---

## 3. Troubleshooting

### 3.1 Common Issues

#### **Issue: Backend won't start**

**Symptoms**:
- `docker-compose up` shows backend exiting
- Error: "Connection refused" to PostgreSQL

**Solution**:
```bash
# 1. Check if PostgreSQL is running
docker-compose -f docker/docker-compose.dev.yml ps postgres

# 2. Check PostgreSQL logs
docker-compose -f docker/docker-compose.dev.yml logs postgres

# 3. Wait for PostgreSQL health check
docker-compose -f docker/docker-compose.dev.yml up -d postgres
sleep 10

# 4. Restart backend
docker-compose -f docker/docker-compose.dev.yml up -d backend
```

#### **Issue: Frontend can't connect to API**

**Symptoms**:
- Network errors in browser console
- 502 Bad Gateway
- CORS errors

**Solution**:
```bash
# 1. Check backend is running
docker-compose -f docker/docker-compose.dev.yml ps backend

# 2. Check backend logs
docker-compose -f docker/docker-compose.dev.yml logs backend

# 3. Test API directly
curl http://localhost:8000/health

# 4. Check CORS settings in frontend/.env
VITE_API_URL=http://localhost:8000

# 5. Restart frontend
docker-compose -f docker/docker-compose.dev.yml restart frontend
```

#### **Issue: Database migration fails**

**Symptoms**:
- Alembic errors during startup
- "Relation does not exist" errors
- Schema version mismatch

**Solution**:
```bash
# 1. Check current migration status
docker-compose -f docker/docker-compose.dev.yml exec backend \
    alembic current

# 2. Check migration history
docker-compose -f docker/docker-compose.dev.yml exec backend \
    alembic history

# 3. Run migrations
docker-compose -f docker/docker-compose.dev.yml exec backend \
    alembic upgrade head

# 4. If corrupted, reset database
python installer/launcher.py
# Select: Reset Database & Seed
```

#### **Issue: Out of disk space**

**Symptoms**:
- Docker errors about space
- Database write failures
- "No space left on device"

**Solution**:
```bash
# 1. Check disk usage
df -h

# 2. Check Docker disk usage
docker system df

# 3. Clean up Docker
docker system prune -a --volumes

# 4. Remove old backups
find backups/ -name "*.sql.gz" -type f -mtime +30 -delete

# 5. Vacuum database
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db -c "VACUUM FULL;"
```

#### **Issue: High CPU usage**

**Symptoms**:
- System slow
- `top` shows high CPU for Docker
- API timeouts

**Solution**:
```bash
# 1. Identify resource hog
docker stats

# 2. Check running tasks
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db -c "\
        SELECT * FROM tasks WHERE status = 'running';"

# 3. Check long-running queries
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db -c "\
        SELECT pid, now() - query_start as duration, query
        FROM pg_stat_activity
        WHERE state = 'active'
        AND query NOT LIKE '%pg_stat_activity%'
        ORDER BY duration DESC;"

# 4. Kill long-running query (if needed)
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db -c "\
        SELECT pg_terminate_backend(PID_HERE);"
```

### 3.2 Debugging Tools

**PostgreSQL Query Analysis**:
```sql
-- Enable query logging
ALTER DATABASE app_db SET log_statement = 'all';
ALTER DATABASE app_db SET log_duration = on;

-- Check slow queries
SELECT 
    calls,
    total_time,
    mean_time,
    query
FROM pg_stat_statements
ORDER BY mean_time DESC
LIMIT 10;

-- Check active connections
SELECT 
    datname,
    count(*) as connections
FROM pg_stat_activity
GROUP BY datname;
```

**Backend Debugging**:
```bash
# Enter backend container
docker-compose -f docker/docker-compose.dev.yml exec backend bash

# Python shell with app context
python
>>> from modules.database import SessionLocal
>>> from modules.models import *
>>> db = SessionLocal()
>>> db.query(User).count()

# Run specific function
python
>>> from modules.scheduler import UnifiedTaskScheduler
>>> scheduler = UnifiedTaskScheduler()
>>> # Test scheduler methods
```

---

## 4. Performance Monitoring

### 4.1 Key Metrics

**Database Performance**:
```sql
-- Connection pool stats
SELECT 
    datname,
    numbackends as connections,
    xact_commit as commits,
    xact_rollback as rollbacks,
    blks_read as disk_reads,
    blks_hit as cache_hits,
    tup_returned as rows_returned,
    tup_fetched as rows_fetched
FROM pg_stat_database
WHERE datname = 'app_db';

-- Cache hit ratio (should be > 95%)
SELECT 
    sum(heap_blks_hit) / nullif(sum(heap_blks_hit) + sum(heap_blks_read), 0) * 100 
    as cache_hit_ratio
FROM pg_statio_user_tables;

-- Index usage
SELECT 
    schemaname,
    tablename,
    indexname,
    idx_scan as index_scans,
    idx_tup_read as index_tuples_read,
    idx_tup_fetch as index_tuples_fetched
FROM pg_stat_user_indexes
ORDER BY idx_scan DESC;
```

**API Performance**:
```bash
# Monitor request latency
docker-compose -f docker/docker-compose.dev.yml logs backend | \
    grep "INFO.*GET\|POST" | \
    tail -100

# Count requests by endpoint
docker-compose -f docker/docker-compose.dev.yml logs backend | \
    grep "INFO.*GET\|POST" | \
    awk '{print $6}' | \
    sort | uniq -c | sort -rn
```

**System Resources**:
```bash
# Container stats
docker stats --no-stream

# Disk usage
docker system df -v

# Database size growth
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db -c "\
        SELECT 
            current_date as date,
            pg_size_pretty(pg_database_size('app_db')) as size;"
```

### 4.2 Performance Baselines

**Normal Operation**:
- API response time: < 200ms (p50), < 500ms (p95)
- Database cache hit ratio: > 95%
- CPU usage: < 70%
- Memory usage: < 80%
- Disk I/O wait: < 10%

**Alert Thresholds**:
- API response time > 1s (p95)
- Database cache hit ratio < 90%
- CPU usage > 90%
- Memory usage > 95%
- Disk usage > 90%
- Error rate > 1%

---

## 5. Scaling Guidelines

### 5.1 Horizontal Scaling

**Backend**:
```yaml
# docker-compose.prod.yml
services:
  backend:
    deploy:
      replicas: 3
      resources:
        limits:
          cpus: '2'
          memory: 2G
```

**Database** (Managed Service Recommended):
- Use managed PostgreSQL (AWS RDS, Google Cloud SQL)
- Enable read replicas for read-heavy workloads
- Connection pooling with PgBouncer

### 5.2 Vertical Scaling

**Increase Resources**:
```yaml
services:
  postgres:
    deploy:
      resources:
        limits:
          cpus: '4'
          memory: 8G
```

**Optimize PostgreSQL**:
```sql
-- Increase shared buffers (25% of RAM)
ALTER SYSTEM SET shared_buffers = '2GB';

-- Increase work_mem for sorting
ALTER SYSTEM SET work_mem = '64MB';

-- Increase maintenance_work_mem
ALTER SYSTEM SET maintenance_work_mem = '512MB';

-- Reload configuration
SELECT pg_reload_conf();
```

### 5.3 Caching Layer

**Add Redis**:
```yaml
services:
  redis:
    image: redis:7
    ports:
      - "6379:6379"
    volumes:
      - redis_data:/data
```

**Implement Caching**:
```python
import redis

redis_client = redis.Redis(host='redis', port=6379, db=0)

def get_cached_or_query(key, query_func, ttl=3600):
    cached = redis_client.get(key)
    if cached:
        return json.loads(cached)
    
    result = query_func()
    redis_client.setex(key, ttl, json.dumps(result))
    return result
```

---

## 6. Disaster Recovery

### 6.1 Backup Strategy

**Automated Backups**:
```bash
# Create backup script: scripts/backup.sh
#!/bin/bash

BACKUP_DIR="/backups"
DATE=$(date +%Y%m%d_%H%M%S)

# Database backup
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    pg_dump -U postgres app_db | \
    gzip > $BACKUP_DIR/laborforge_$DATE.sql.gz

# Vector DB backup
tar -czf $BACKUP_DIR/chroma_$DATE.tar.gz data/chroma_db/

# Uploaded files backup
tar -czf $BACKUP_DIR/uploads_$DATE.tar.gz data/uploads/

# Keep last 30 days
find $BACKUP_DIR -name "*.gz" -type f -mtime +30 -delete

echo "Backup completed: $DATE"
```

**Schedule Backups**:
```bash
# Add to crontab
0 2 * * * /path/to/scripts/backup.sh >> /var/log/backup.log 2>&1
```

### 6.2 Recovery Procedures

**Full System Recovery**:
```bash
# 1. Stop all services
docker-compose -f docker/docker-compose.dev.yml down

# 2. Restore database
docker-compose -f docker/docker-compose.dev.yml up -d postgres
sleep 10

gunzip < backups/laborforge_20251001_020000.sql.gz | \
    docker-compose -f docker/docker-compose.dev.yml exec -T postgres \
    psql -U postgres app_db

# 3. Restore vector DB
rm -rf data/chroma_db
tar -xzf backups/chroma_20251001_020000.tar.gz -C data/

# 4. Restore uploads
rm -rf data/uploads
tar -xzf backups/uploads_20251001_020000.tar.gz -C data/

# 5. Start all services
docker-compose -f docker/docker-compose.dev.yml up -d

# 6. Verify
curl http://localhost:8000/health
```

**Partial Recovery** (Data Only):
```bash
# Restore specific table
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db -c "TRUNCATE TABLE conversations CASCADE;"

gunzip < backups/laborforge_20251001_020000.sql.gz | \
    docker-compose -f docker/docker-compose.dev.yml exec -T postgres \
    psql -U postgres app_db -c "\
        COPY conversations FROM STDIN WITH (FORMAT csv);"
```

---

## 7. Security Operations

### 7.1 Security Checklist

**Daily**:
- [ ] Review authentication logs
- [ ] Check for failed login attempts
- [ ] Monitor API error rates

**Weekly**:
- [ ] Review user access levels
- [ ] Check for outdated sessions
- [ ] Audit ecosystem permissions

**Monthly**:
- [ ] Update dependencies
- [ ] Security patches
- [ ] Review API keys rotation
- [ ] Audit database permissions

### 7.2 Access Control

**User Management**:
```sql
-- List all users
SELECT 
    id,
    username,
    email,
    role,
    is_active,
    last_login
FROM users
ORDER BY last_login DESC;

-- Disable user
UPDATE users SET is_active = FALSE WHERE id = USER_ID;

-- Change user role
UPDATE users SET role = 'viewer' WHERE id = USER_ID;

-- List user ecosystem memberships
SELECT 
    u.username,
    e.name as ecosystem,
    uem.role as ecosystem_role
FROM users u
JOIN user_ecosystem_membership uem ON u.id = uem.user_id
JOIN ecosystems e ON uem.ecosystem_id = e.id
WHERE u.id = USER_ID;
```

**API Key Rotation**:
```bash
# Update API keys in database
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db -c "\
        UPDATE ecosystem_api_keys
        SET api_key = 'NEW_KEY'
        WHERE provider = 'openai' AND ecosystem_id = 1;"

# Restart backend to reload keys
docker-compose -f docker/docker-compose.dev.yml restart backend
```

### 7.3 Audit Logs

**Query Audit Trail**:
```sql
-- Recent model capability changes
SELECT 
    pm.model_name,
    pmch.field_name,
    pmch.old_value,
    pmch.new_value,
    pmch.changed_by,
    pmch.changed_at
FROM provider_model_capability_history pmch
JOIN provider_models pm ON pmch.model_id = pm.id
ORDER BY pmch.changed_at DESC
LIMIT 100;

-- Recent task executions
SELECT 
    task_id,
    description,
    status,
    created_by,
    last_run,
    result
FROM tasks
WHERE last_run IS NOT NULL
ORDER BY last_run DESC
LIMIT 50;

-- Conversation activity
SELECT 
    c.id,
    u.username,
    a.name as agent,
    c.title,
    COUNT(m.id) as message_count,
    c.created_at
FROM conversations c
JOIN users u ON c.user_id = u.id
JOIN agents a ON c.agent_id = a.id
LEFT JOIN messages m ON c.id = m.conversation_id
WHERE c.created_at > NOW() - INTERVAL '7 days'
GROUP BY c.id, u.username, a.name
ORDER BY c.created_at DESC;
```

---

## 8. Maintenance Windows

### 8.1 Planned Maintenance

**Pre-Maintenance**:
```bash
# 1. Announce maintenance (send notification to users)

# 2. Create backup
./scripts/backup.sh

# 3. Stop accepting new requests (optional)
# Add maintenance page to frontend
```

**During Maintenance**:
```bash
# 1. Stop services
docker-compose -f docker/docker-compose.dev.yml down

# 2. Perform maintenance
# - Database migrations
# - Dependency updates
# - Configuration changes

# 3. Test in staging

# 4. Deploy to production

# 5. Start services
docker-compose -f docker/docker-compose.dev.yml up -d
```

**Post-Maintenance**:
```bash
# 1. Verify health
curl http://localhost:8000/health

# 2. Check logs for errors
docker-compose -f docker/docker-compose.dev.yml logs -f --tail=100

# 3. Monitor metrics for 30 minutes

# 4. Announce completion
```

### 8.2 Zero-Downtime Deployment

**Rolling Update**:
```bash
# 1. Deploy new backend version
docker-compose -f docker-compose.prod.yml up -d --no-deps --build backend

# 2. Health check new instances
curl http://backend:8000/health

# 3. Gradually shift traffic
# (Use load balancer to route)

# 4. Monitor for errors
docker-compose -f docker-compose.prod.yml logs -f backend | grep ERROR

# 5. Complete migration or rollback
```

---

## 9. Common Tasks

### 9.1 Reset Database

```bash
# DANGER: This will delete all data!

# 1. Stop backend
docker-compose -f docker/docker-compose.dev.yml stop backend

# 2. Drop and recreate database
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -c "DROP DATABASE app_db;"
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -c "CREATE DATABASE app_db;"

# 3. Run migrations and seed
python installer/launcher.py
# Select: Reset Database & Seed

# 4. Start backend
docker-compose -f docker/docker-compose.dev.yml start backend
```

### 9.2 Add New Ecosystem

```bash
# Via UI
# 1. Login as admin
# 2. Navigate to /settings/ecosystems
# 3. Click "Create Ecosystem"
# 4. Fill in details

# Via Database
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db -c "\
        INSERT INTO ecosystems (name, slug, description, settings)
        VALUES (
            'New Ecosystem',
            'new-ecosystem',
            'Description here',
            '{}'::jsonb
        );"
```

### 9.3 Update Provider API Keys

```bash
# 1. Edit config/api_keys.yaml
openai:
  api_key: sk-new-key-here

# 2. Re-import API keys
docker-compose -f docker/docker-compose.dev.yml exec backend \
    python -c "from modules.import_data import import_api_keys_from_config; import_api_keys_from_config()"

# 3. Restart backend
docker-compose -f docker/docker-compose.dev.yml restart backend
```

### 9.4 Clear Old Data

```bash
# Delete old conversations (>90 days)
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db -c "\
        DELETE FROM conversations
        WHERE created_at < NOW() - INTERVAL '90 days';"

# Delete old messages
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db -c "\
        DELETE FROM messages
        WHERE created_at < NOW() - INTERVAL '90 days';"

# Delete completed tasks (>30 days)
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db -c "\
        DELETE FROM tasks
        WHERE status = 'completed'
        AND updated_at < NOW() - INTERVAL '30 days';"

# Vacuum to reclaim space
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db -c "VACUUM ANALYZE;"
```

---

## 10. Emergency Procedures

### 10.1 Service Outage

**Quick Recovery**:
```bash
# 1. Check service status
docker-compose -f docker/docker-compose.dev.yml ps

# 2. Restart failed services
docker-compose -f docker/docker-compose.dev.yml restart

# 3. If persistent, recreate
docker-compose -f docker/docker-compose.dev.yml down
docker-compose -f docker/docker-compose.dev.yml up -d

# 4. Check logs
docker-compose -f docker/docker-compose.dev.yml logs -f
```

### 10.2 Data Corruption

**Recovery Steps**:
```bash
# 1. Stop backend immediately
docker-compose -f docker/docker-compose.dev.yml stop backend

# 2. Identify corruption
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db -c "\
        SELECT * FROM pg_stat_database_conflicts WHERE datname = 'app_db';"

# 3. Restore from latest backup
gunzip < backups/laborforge_LATEST.sql.gz | \
    docker-compose -f docker/docker-compose.dev.yml exec -T postgres \
    psql -U postgres app_db

# 4. Verify integrity
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db -c "\
        SELECT COUNT(*) FROM ecosystems;
        SELECT COUNT(*) FROM users;
        SELECT COUNT(*) FROM agents;"

# 5. Restart services
docker-compose -f docker/docker-compose.dev.yml start backend
```

### 10.3 Security Breach

**Immediate Actions**:
```bash
# 1. Disable all API access
docker-compose -f docker/docker-compose.dev.yml stop backend

# 2. Disable affected users
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db -c "\
        UPDATE users SET is_active = FALSE WHERE id IN (...);"

# 3. Rotate all API keys
# Update config/api_keys.yaml with new keys

# 4. Change admin passwords
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db -c "\
        UPDATE users 
        SET hashed_password = 'NEW_HASH_HERE'
        WHERE role = 'admin';"

# 5. Audit logs for suspicious activity
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db -c "\
        SELECT * FROM conversations 
        WHERE created_at > 'BREACH_TIME' 
        ORDER BY created_at;"

# 6. Restore services with new credentials
docker-compose -f docker/docker-compose.dev.yml start backend
```

---

## Appendix: Quick Reference

### Useful Commands

```bash
# Container shell access
docker-compose -f docker/docker-compose.dev.yml exec backend bash
docker-compose -f docker/docker-compose.dev.yml exec postgres bash
docker-compose -f docker/docker-compose.dev.yml exec frontend sh

# Database shell
docker-compose -f docker/docker-compose.dev.yml exec postgres \
    psql -U postgres -d app_db

# Python shell
docker-compose -f docker/docker-compose.dev.yml exec backend python

# View environment
docker-compose -f docker/docker-compose.dev.yml exec backend env

# Copy files
docker cp container_name:/path/in/container ./local/path
docker cp ./local/path container_name:/path/in/container
```

### Log Locations

```
Docker:
- Backend: docker-compose logs backend
- Frontend: docker-compose logs frontend
- PostgreSQL: docker-compose logs postgres

Application:
- Backend: logs/app.log
- Alembic: logs/alembic.log
- Scheduler: logs/scheduler.log
```

### Important Files

```
Configuration:
- .env
- config/api_keys.yaml
- docker/docker-compose.dev.yml

Data:
- data/chroma_db/ (Vector database)
- data/uploads/ (Uploaded files)
- data/postgres_data/ (PostgreSQL data)

Logs:
- logs/app.log
- logs/error.log
```

---

**Document Version**: 1.0.0  
**Last Updated**: October 1, 2025  
**Maintainer**: LaborForge DevOps Team

