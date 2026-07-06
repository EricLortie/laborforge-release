# Railway Deployment Guide - Quick MVP Deployment

**Status**: Recommended for MVP stage  
**Deploy Time**: < 1 hour  
**Cost**: $20-100/month  
**Complexity**: ⭐ Low

---

## Why Railway for MVP?

Railway is **perfect for LaborForge's MVP stage** because:

✅ **Speed**: Deploy in under 1 hour with zero infrastructure management  
✅ **Cost-Effective**: Start at $5/month, scale to $100/month for active development  
✅ **Docker Native**: Automatically builds from your `docker-compose.yml`  
✅ **Database Included**: Managed PostgreSQL with pgvector support  
✅ **Auto-Deploys**: Connect to GitHub for automatic deployments  
✅ **Easy Rollback**: One-click rollback to previous deployments  
✅ **Zero Config**: Networking and SSL handled automatically

---

## Prerequisites

### Required
- Railway account (free to start)
- GitHub repository with LaborForge code
- API keys for at least ONE LLM provider (OpenAI, Anthropic, or plan to use Ollama)

### Recommended
- Railway CLI installed
- Basic understanding of environment variables
- 15-30 minutes for initial setup

---

## Architecture on Railway

```
Railway Project: laborforge-mvp
├── PostgreSQL Database (managed)
│   └── Extensions: pgvector
├── Redis Cache (managed)
├── API Service (from docker/Dockerfile)
├── Frontend Service (from docker/Dockerfile.frontend)
├── ChromaDB Service (from chromadb/chroma:latest)
├── Voice Service (from docker/Dockerfile.voice)
└── Nginx Proxy (from nginx:alpine)
```

**Cost Breakdown**:
- PostgreSQL: $5-20/month (starter plan)
- Redis: $3-10/month (starter plan)
- API Service: $5-30/month (based on usage)
- Frontend: $3-15/month
- Other services: $5-25/month combined
- **Total**: $21-100/month

---

## Step-by-Step Deployment

### Step 1: Create Railway Project

```bash
# Install Railway CLI
npm install -g @railway/cli

# Login to Railway
railway login

# Create new project
railway init

# Follow prompts:
# - Project name: laborforge-mvp
# - Start from scratch
```

Alternatively, use Railway Dashboard:
1. Go to [railway.app](https://railway.app)
2. Click "New Project"
3. Select "Deploy from GitHub repo"
4. Connect your LaborForge repository

---

### Step 2: Add PostgreSQL Database

```bash
# Add PostgreSQL with pgvector
railway add postgresql

# Or via Dashboard:
# - Click "New" → "Database" → "Add PostgreSQL"
```

#### Enable pgvector Extension

```bash
# Connect to database
railway connect postgresql

# In psql prompt:
CREATE EXTENSION IF NOT EXISTS vector;

# Verify
\dx

# Exit
\q
```

**Important**: Railway's PostgreSQL includes pgvector by default on newer plans.

---

### Step 3: Add Redis Cache

```bash
# Add Redis
railway add redis

# Or via Dashboard:
# - Click "New" → "Database" → "Add Redis"
```

---

### Step 4: Deploy API Service

#### Option A: Using Railway CLI

```bash
# From project root
cd docker

# Deploy API service
railway up

# Railway will:
# 1. Detect Dockerfile
# 2. Build the image
# 3. Deploy to Railway
# 4. Generate a URL
```

#### Option B: Using Dashboard

1. Click "New" → "GitHub Repo"
2. Select LaborForge repository
3. Configure:
   - **Root Directory**: Leave empty (monorepo root)
   - **Dockerfile Path**: `docker/Dockerfile`
   - **Build Command**: (auto-detected)
   - **Start Command**: `uvicorn runtime.api:app --host 0.0.0.0 --port $PORT`

---

### Step 5: Configure Environment Variables

Railway automatically provides database URLs. Add your custom variables:

```bash
# Via CLI
railway variables set OPENAI_API_KEY="sk-..."
railway variables set ANTHROPIC_API_KEY="sk-ant-..."
railway variables set FRONTEND_URL="https://laborforge-mvp.railway.app"

# Via Dashboard:
# Click service → "Variables" tab → Add variables
```

#### Required Environment Variables

```bash
# Automatically provided by Railway
DATABASE_URL=${{Postgres.DATABASE_URL}}
REDIS_URL=${{Redis.REDIS_URL}}

# You must provide these
OPENAI_API_KEY=sk-...
ANTHROPIC_API_KEY=sk-ant-...
GOOGLE_API_KEY=...  # (Optional)

# Application config
FRONTEND_URL=https://your-frontend.railway.app
ENVIRONMENT=production
PYTHONUNBUFFERED=1
UVICORN_WORKERS=2
```

---

### Step 6: Deploy Frontend Service

```bash
# Add another service for frontend
railway service create frontend

# Configure
railway service frontend
railway variables set VITE_API_URL="https://your-api.railway.app"

# Deploy
railway up --service frontend
```

Or via Dashboard:
1. Click "New" → "Service"
2. Connect same GitHub repo
3. Configure:
   - **Dockerfile Path**: `docker/Dockerfile.frontend`
   - **Root Directory**: `frontend/`
   - **Start Command**: `npm run preview -- --host 0.0.0.0 --port $PORT`

---

### Step 7: Deploy Vector Database (ChromaDB)

Railway doesn't natively support ChromaDB, but you can deploy it as a service:

```bash
# Create ChromaDB service
railway service create chromadb

# Use Docker image
railway service chromadb
railway variables set \
  IMAGE=chromadb/chroma:latest \
  CHROMA_SERVER_HOST=0.0.0.0 \
  CHROMA_SERVER_HTTP_PORT=$PORT
```

**Alternative**: Use Qdrant Cloud (recommended for production)
```bash
# Sign up at https://qdrant.tech/cloud/
# Get API endpoint and key
railway variables set \
  QDRANT_URL="https://your-cluster.qdrant.io" \
  QDRANT_API_KEY="your-api-key"
```

---

### Step 8: Run Database Migrations

```bash
# Connect to API service
railway run bash

# Inside container
alembic upgrade head

# Verify tables created
python -c "from modules.database import engine; print(engine.table_names())"

# Exit
exit
```

---

### Step 9: Seed Initial Data

```bash
# Still in railway run bash session
python -m modules.seed_provider_system
python -m modules.seed_ecosystems
python -m scripts.import_all

# Or create admin user
python scripts/create_admin_user.py
```

---

### Step 10: Verify Deployment

#### Check Health Endpoints

```bash
# API health check
curl https://your-api.railway.app/health

# Expected response:
{
  "status": "healthy",
  "version": "0.4.5",
  "database": "connected",
  "redis": "connected"
}
```

#### Test Frontend

1. Open frontend URL in browser
2. Verify login page loads
3. Create test account
4. Test chat functionality

---

## Configuration Files

### Railway-Specific docker-compose.yml

Create `docker-compose.railway.yml`:

```yaml
version: '3.8'

services:
  api:
    build:
      context: .
      dockerfile: docker/Dockerfile
    environment:
      - DATABASE_URL=${DATABASE_URL}
      - REDIS_URL=${REDIS_URL}
      - OPENAI_API_KEY=${OPENAI_API_KEY}
      - ANTHROPIC_API_KEY=${ANTHROPIC_API_KEY}
      - FRONTEND_URL=${FRONTEND_URL}
      - VECTOR_DB_DEFAULT_PROVIDER=chroma
      - VECTOR_DB_CHROMA_HOST=${CHROMA_URL}
      - PORT=${PORT:-8000}
    ports:
      - "${PORT:-8000}:${PORT:-8000}"
    command: uvicorn runtime.api:app --host 0.0.0.0 --port ${PORT:-8000}

  frontend:
    build:
      context: frontend
      dockerfile: ../docker/Dockerfile.frontend
    environment:
      - VITE_API_URL=${API_URL}
      - PORT=${PORT:-3000}
    ports:
      - "${PORT:-3000}:${PORT:-3000}"
    command: npm run preview -- --host 0.0.0.0 --port ${PORT:-3000}
```

---

## Networking

Railway automatically handles networking between services:

```yaml
# Access other services using internal DNS
DATABASE_URL=postgresql://user:pass@postgres.railway.internal:5432/db
REDIS_URL=redis://redis.railway.internal:6379
CHROMA_URL=http://chromadb.railway.internal:8000
```

**Public URLs**:
- API: `https://your-project-api.up.railway.app`
- Frontend: `https://your-project-frontend.up.railway.app`

**Custom Domains** (optional):
1. Go to service settings
2. Click "Settings" → "Domains"
3. Add custom domain
4. Update DNS records

---

## Scaling on Railway

### Vertical Scaling

Railway automatically scales based on usage, but you can set limits:

```bash
# Set resource limits
railway service
railway variables set \
  RAILWAY_DEPLOYMENT_CPU_LIMIT=2 \
  RAILWAY_DEPLOYMENT_MEMORY_LIMIT=4096
```

### Horizontal Scaling

Railway Pro plan supports replicas:

```bash
# Scale API to 3 replicas
railway service api
railway scale 3
```

**Cost Impact**: Each replica costs additional compute time.

---

## Monitoring

### Built-in Monitoring

Railway provides:
- **Metrics Dashboard**: CPU, Memory, Network usage
- **Logs**: Real-time log streaming
- **Deploy History**: All deployments with rollback

#### View Logs

```bash
# Via CLI
railway logs --service api

# Via Dashboard
# Click service → "Deployments" → "Logs"
```

### Custom Monitoring

Add application-level monitoring:

```bash
# Install Sentry (optional)
railway variables set SENTRY_DSN="https://..."

# In your Python code
import sentry_sdk
sentry_sdk.init(dsn=os.getenv("SENTRY_DSN"))
```

---

## CI/CD with Railway

### Automatic Deployments

Railway automatically deploys on git push:

1. Connect GitHub repository
2. Select branch (e.g., `main`)
3. Railway detects changes and deploys

**Deployment Flow**:
```
git push origin main
  → Railway detects change
    → Builds Docker image
      → Runs health checks
        → Deploys new version
          → Gradual rollout
```

### Deployment Settings

```bash
# Set deployment branch
railway service settings --branch main

# Set health check endpoint
railway service settings --health-check-path /health

# Set health check timeout
railway service settings --health-check-timeout 30s
```

---

## Cost Optimization

### Reduce Costs

1. **Use Shared Plans**: Start with shared PostgreSQL/Redis
2. **Sleep Inactive Services**: Railway can sleep unused services
3. **Optimize Images**: Use multi-stage Docker builds
4. **Limit Resources**: Set CPU/memory limits
5. **Monitor Usage**: Check Railway usage dashboard weekly

### Cost Estimates

**Minimal Setup** ($20-30/month):
- PostgreSQL Starter: $5
- Redis Starter: $3
- API Service: $10-15
- Frontend: $5-10

**Active Development** ($50-75/month):
- PostgreSQL Pro: $10-15
- Redis Pro: $5-10
- API Service (2 workers): $20-30
- Frontend: $10-15
- ChromaDB: $5-10

**Production Ready** ($100-150/month):
- PostgreSQL Pro: $20
- Redis Pro: $10
- API Service (3 replicas): $40-60
- Frontend (CDN): $15-25
- Vector DB: $15-25

---

## Limitations

### Railway Limitations

❌ **No GPU Support**: Can't run Ollama with GPU acceleration
❌ **Volume Limitations**: Persistent storage limited to database services
❌ **No Load Balancer Config**: Limited control over load balancing
❌ **Resource Caps**: Max 32GB RAM, 32 vCPUs per service

### Workarounds

**For GPU Workloads**:
- Use external Ollama instance (e.g., on your local machine)
- Use cloud LLM providers (OpenAI, Anthropic)

**For Large Files**:
- Use external object storage (AWS S3, Cloudflare R2)
- Configure `FILE_STORAGE_PROVIDER=s3`

**For High Traffic**:
- Migrate to GCP Cloud Run or AWS ECS
- Railway works well up to ~10,000 requests/day

---

## Migration Path to Production

When you're ready to scale beyond Railway:

### Step 1: Export Data

```bash
# Export PostgreSQL
railway connect postgres
pg_dump -U user db_name > backup.sql

# Export Redis (if needed)
railway connect redis
redis-cli --rdb backup.rdb
```

### Step 2: Deploy to GCP/AWS

Follow [GCP Cloud Run Guide](./gcp-cloud-run.md) for production migration.

### Step 3: Import Data

```bash
# Import to Cloud SQL
gcloud sql import backup.sql

# Update DNS
# Point domain to new infrastructure

# Verify
curl https://api.yourdomain.com/health
```

### Step 4: Gradual Migration

Use Railway as staging environment:
- Keep Railway for preview deployments
- Use GCP for production traffic
- Maintain both until confident in migration

---

## Troubleshooting

### Common Issues

#### Build Failures

```bash
# Check build logs
railway logs --service api --deployment latest

# Common fixes
- Verify Dockerfile path
- Check dependency versions
- Ensure requirements.txt is complete
```

#### Database Connection Errors

```bash
# Verify DATABASE_URL
railway variables get DATABASE_URL

# Test connection
railway run python -c "from modules.database import engine; print(engine.connect())"
```

#### Out of Memory

```bash
# Increase memory limit
railway variables set RAILWAY_DEPLOYMENT_MEMORY_LIMIT=4096

# Or optimize application
- Reduce UVICORN_WORKERS
- Disable hot-reloading in production
- Enable memory profiling
```

#### Service Won't Start

```bash
# Check health check
railway variables get RAILWAY_HEALTHCHECK_PATH

# Verify endpoint responds
curl https://your-api.railway.app/health

# Adjust timeout if needed
railway variables set RAILWAY_HEALTHCHECK_TIMEOUT=60
```

---

## Security Best Practices

### Environment Variables

✅ **DO**:
- Use Railway's secret variables for API keys
- Rotate credentials regularly
- Use different keys per environment

❌ **DON'T**:
- Commit secrets to git
- Share API keys between services
- Use production keys in development

### Network Security

Railway services are private by default. Only expose necessary services:

```bash
# Make service public
railway service settings --public

# Make service private
railway service settings --private
```

### Database Security

```bash
# Enable SSL for PostgreSQL
railway variables set PGSSLMODE=require

# In your application
DATABASE_URL=postgresql://user:pass@host:5432/db?sslmode=require
```

---

## Next Steps

### After Successful Deployment

1. **Test Thoroughly**: 
   - Create test accounts
   - Test all agent types
   - Verify integrations work

2. **Set Up Monitoring**:
   - Configure Sentry for error tracking
   - Set up uptime monitoring (e.g., UptimeRobot)
   - Create alerts for critical metrics

3. **Document Your Setup**:
   - Record all environment variables
   - Document custom configurations
   - Create runbook for common tasks

4. **Plan for Scale**:
   - Monitor usage patterns
   - Identify bottlenecks early
   - Plan migration to GCP when needed

---

## Support Resources

- **Railway Docs**: https://docs.railway.app
- **Railway Discord**: https://discord.gg/railway
- **Railway Status**: https://status.railway.app
- **Pricing Calculator**: https://railway.app/pricing

---

## Summary

Railway is **ideal for LaborForge MVP** because it eliminates infrastructure complexity while providing enterprise-grade reliability. You can focus on product development and user validation without worrying about deployment details.

**When to Stay on Railway**:
- MVP stage (you are here)
- < 1,000 active users
- < 10,000 requests/day
- Budget < $150/month

**When to Migrate to GCP/AWS**:
- > 1,000 active users
- > 10,000 requests/day
- Need GPU acceleration
- Budget > $500/month
- Require advanced networking

---

*Railway deployment puts LaborForge in production in under 1 hour, perfect for validating your "vibe coding" AI agent workflows with real users.*
































