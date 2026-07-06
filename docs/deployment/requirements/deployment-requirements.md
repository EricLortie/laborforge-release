# Deployment Requirements & Integration Checklist

**Purpose**: Comprehensive checklist of all dependencies, integrations, and prerequisites for deploying LaborForge  
**Last Updated**: 2025-10-18

---

## Overview

LaborForge is a complex multi-service AI platform with specific requirements across infrastructure, external APIs, databases, and runtime dependencies. This document provides a complete checklist for deployment readiness.

---

## Quick Checklist

Use this for rapid pre-deployment verification:

### Infrastructure
- [ ] Container orchestration platform (Docker/Kubernetes/Cloud Run)
- [ ] PostgreSQL 15+ with pgvector extension
- [ ] Redis 7+ for caching
- [ ] At least ONE vector database (ChromaDB/Qdrant/Milvus)
- [ ] Object storage (S3/GCS/Azure Blob or local filesystem)
- [ ] Persistent volumes for data storage

### External APIs
- [ ] At least ONE LLM provider API key (OpenAI/Anthropic/Gemini)
- [ ] Optional: Voice provider API keys (ElevenLabs/Deepgram)
- [ ] Optional: Video provider API keys (HeyGen)
- [ ] Secrets management solution (for production)

### Application
- [ ] All Docker images built successfully
- [ ] Database migrations applied (`alembic upgrade head`)
- [ ] Provider system seeded (`modules.seed_provider_system`)
- [ ] At least one ecosystem created
- [ ] Health endpoints responding

---

## Detailed Requirements

### 1. Infrastructure Requirements

#### 1.1 Container Platform

**Required**: Docker-compatible container runtime

| Component | Requirement | Purpose |
|-----------|-------------|---------|
| Docker Engine | >= 20.10 | Container runtime |
| Docker Compose | >= 2.0 (optional) | Multi-container orchestration |
| Kubernetes | >= 1.24 (optional) | Production orchestration |
| Cloud Run/ECS | Latest (optional) | Managed containers |

**Verification**:
```bash
docker --version
docker compose version
```

---

#### 1.2 PostgreSQL Database

**Critical**: PostgreSQL 15+ with pgvector extension

##### Requirements

| Specification | Minimum | Recommended | Production |
|--------------|---------|-------------|------------|
| **Version** | PostgreSQL 15 | PostgreSQL 15 | PostgreSQL 15+ |
| **RAM** | 256MB | 1GB | 4GB+ |
| **Storage** | 10GB | 50GB | 100GB+ SSD |
| **Connections** | 20 | 100 | 200+ |
| **Extensions** | pgvector | pgvector | pgvector + pg_stat_statements |

##### Required Extensions

```sql
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;  -- Optional but recommended
```

##### LangGraph Checkpoint Tables

LaborForge uses LangGraph with PostgreSQL checkpointing. These tables are **automatically created** by the checkpointer:

- `checkpoints` - Conversation state snapshots
- `checkpoint_writes` - Incremental state writes  
- `checkpoint_blobs` - Large state objects

**Verification**:
```sql
-- Check pgvector extension
SELECT * FROM pg_extension WHERE extname = 'vector';

-- Check tables exist (after first run)
\dt checkpoints
\dt checkpoint_writes
\dt checkpoint_blobs
```

##### Connection Configuration

**Development**:
```bash
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/app_db
```

**Production** (with connection pooling):
```bash
DATABASE_URL=postgresql://user:pass@host:5432/db?pool_size=20&max_overflow=10
```

**Cloud SQL** (GCP):
```bash
DATABASE_URL=postgresql://user:pass@/db?host=/cloudsql/project:region:instance
```

---

#### 1.3 Redis Cache

**Required**: Redis 7+ for caching and session storage

##### Requirements

| Specification | Minimum | Recommended | Production |
|--------------|---------|-------------|------------|
| **Version** | Redis 7.0 | Redis 7.0 | Redis 7.2+ |
| **RAM** | 128MB | 512MB | 1GB+ |
| **Persistence** | Optional | AOF | AOF + RDB |
| **Eviction** | allkeys-lru | allkeys-lru | allkeys-lru |

##### Configuration

```bash
# Redis configuration
maxmemory 512mb
maxmemory-policy allkeys-lru
appendonly yes
appendfsync everysec
```

**Verification**:
```bash
redis-cli ping
# Expected: PONG

redis-cli info memory
```

---

#### 1.4 Vector Databases

**Required**: At least ONE vector database provider

##### Provider Comparison

| Provider | Type | Best For | Min RAM | Storage | Deployment |
|----------|------|----------|---------|---------|------------|
| **ChromaDB** | Local | Development, Small datasets | 256MB | 10GB | Docker |
| **Qdrant** | Both | Production, Medium scale | 512MB | 50GB | Docker/Cloud |
| **Milvus** | Both | Enterprise, Large scale | 2GB | 100GB | Kubernetes |
| **PGVector** | Extension | ACID compliance | 0MB | 0GB | PostgreSQL |

##### ChromaDB Setup (Default)

```yaml
# docker-compose configuration
chroma:
  image: chromadb/chroma:0.5.4
  environment:
    CHROMA_SERVER_HOST: 0.0.0.0
    CHROMA_SERVER_HTTP_PORT: 8000
  volumes:
    - chroma_data:/chroma/chroma
  mem_limit: 1g
```

**Environment Variables**:
```bash
VECTOR_DB_DEFAULT_PROVIDER=chroma
VECTOR_DB_CHROMA_HOST=http://chroma:8000
```

**Verification**:
```bash
curl http://localhost:8001/api/v1/heartbeat
# Expected: {"nanosecond heartbeat": ...}
```

##### Qdrant Setup (Recommended for Production)

```yaml
qdrant:
  image: qdrant/qdrant:1.11.0
  ports:
    - "6333:6333"
  volumes:
    - qdrant_data:/qdrant/storage
  mem_limit: 1g
```

**Environment Variables**:
```bash
VECTOR_DB_DEFAULT_PROVIDER=qdrant
VECTOR_DB_QDRANT_HOST=http://qdrant:6333
QDRANT_API_KEY=your-api-key  # If using Qdrant Cloud
```

**Verification**:
```bash
curl http://localhost:6333/health
# Expected: {"status":"ok"}
```

##### PGVector Setup (In PostgreSQL)

**Advantages**:
- No additional service required
- ACID compliance
- Existing backup procedures

**Disadvantages**:
- Lower performance than specialized DBs
- Limited scaling options

```sql
-- Enable extension
CREATE EXTENSION IF NOT EXISTS vector;

-- Example table
CREATE TABLE embeddings (
    id SERIAL PRIMARY KEY,
    content TEXT,
    embedding vector(1536)  -- For OpenAI ada-002
);

-- Create index for fast similarity search
CREATE INDEX ON embeddings USING ivfflat (embedding vector_cosine_ops)
WITH (lists = 100);
```

---

#### 1.5 Object Storage

**Required**: File storage for uploads and documents

##### Provider Options

| Provider | Type | Cost | Best For |
|----------|------|------|----------|
| **Local Filesystem** | Local | Free | Development |
| **MinIO** | Local/Cloud | Free (self-hosted) | Development/Small prod |
| **AWS S3** | Cloud | $0.023/GB | Production |
| **Google Cloud Storage** | Cloud | $0.020/GB | Production (GCP) |
| **Azure Blob Storage** | Cloud | $0.018/GB | Production (Azure) |
| **Backblaze B2** | Cloud | $0.005/GB | Cost-optimized |

##### Configuration

**Local Filesystem** (Development):
```bash
DEFAULT_STORAGE_PROVIDER=local
LOCAL_STORAGE_PATH=/app/data/uploads
```

**MinIO** (Self-Hosted S3-Compatible):
```yaml
minio:
  image: minio/minio:latest
  command: server /data --console-address ":9001"
  environment:
    MINIO_ROOT_USER: minioadmin
    MINIO_ROOT_PASSWORD: minioadmin
  volumes:
    - minio_data:/data
```

```bash
DEFAULT_STORAGE_PROVIDER=s3
S3_ENDPOINT_URL=http://minio:9000
S3_ACCESS_KEY_ID=minioadmin
S3_SECRET_ACCESS_KEY=minioadmin
S3_BUCKET_NAME=laborforge
```

**AWS S3** (Production):
```bash
DEFAULT_STORAGE_PROVIDER=s3
AWS_ACCESS_KEY_ID=AKIA...
AWS_SECRET_ACCESS_KEY=...
AWS_DEFAULT_REGION=us-east-1
S3_BUCKET_NAME=laborforge-uploads
```

**Verification**:
```bash
# Test file upload via API
curl -X POST http://localhost:8000/api/content/upload \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@test.pdf"
```

---

### 2. External API Requirements

#### 2.1 LLM Providers (At Least ONE Required)

##### OpenAI

**Cost**: Pay-per-token  
**Models**: GPT-4, GPT-4-Turbo, GPT-3.5-Turbo

```bash
OPENAI_API_KEY=sk-proj-...
```

**Verification**:
```python
from openai import OpenAI
client = OpenAI()
response = client.chat.completions.create(
    model="gpt-3.5-turbo",
    messages=[{"role": "user", "content": "test"}]
)
print(response.choices[0].message.content)
```

##### Anthropic

**Cost**: Pay-per-token  
**Models**: Claude 3.5 Sonnet, Claude 3 Opus

```bash
ANTHROPIC_API_KEY=sk-ant-...
```

**Verification**:
```python
from anthropic import Anthropic
client = Anthropic()
message = client.messages.create(
    model="claude-3-5-sonnet-20241022",
    max_tokens=1024,
    messages=[{"role": "user", "content": "test"}]
)
print(message.content[0].text)
```

##### Google Gemini

**Cost**: Free tier available, then pay-per-token  
**Models**: Gemini 1.5 Pro, Gemini 1.5 Flash

```bash
GOOGLE_API_KEY=AIza...
```

**Verification**:
```python
import google.generativeai as genai
genai.configure(api_key=os.getenv("GOOGLE_API_KEY"))
model = genai.GenerativeModel('gemini-1.5-flash')
response = model.generate_content("test")
print(response.text)
```

##### Ollama (Self-Hosted)

**Cost**: Free (hardware costs only)  
**Models**: Llama 3, Mistral, etc.

```bash
OLLAMA_ENDPOINT=http://ollama:11434
```

**Requirements**:
- GPU: 8GB+ VRAM (recommended)
- CPU: 16+ cores (fallback)
- RAM: 16GB+ system memory
- Disk: 10GB+ per model

**Verification**:
```bash
curl http://localhost:11434/api/generate \
  -d '{"model": "llama3.1", "prompt": "test"}'
```

##### OpenRouter (Multi-Provider Gateway)

**Cost**: Pay-per-token (varies by model)  
**Models**: 100+ models from multiple providers

```bash
OPENROUTER_API_KEY=sk-or-...
OPENROUTER_SITE_URL=https://yourdomain.com
OPENROUTER_APP_NAME=LaborForge
```

---

#### 2.2 Voice Providers (Optional)

##### ElevenLabs (Text-to-Speech)

**Cost**: $5-99/month  
**Quality**: Best-in-class voices

```bash
ELEVENLABS_API_KEY=...
ELEVENLABS_TTS_MODEL=eleven_multilingual_v2
```

**Usage**: Used in voice sidecar service

**Verification**:
```bash
curl -X POST https://api.elevenlabs.io/v1/text-to-speech/{voice_id} \
  -H "xi-api-key: $ELEVENLABS_API_KEY" \
  -d '{"text": "test"}'
```

##### Deepgram (Speech-to-Text)

**Cost**: Pay-per-minute  
**Quality**: Fast, accurate transcription

```bash
DEEPGRAM_API_KEY=...
```

**Verification**:
```bash
curl -X POST https://api.deepgram.com/v1/listen \
  -H "Authorization: Token $DEEPGRAM_API_KEY" \
  -H "Content-Type: audio/wav" \
  --data-binary @test.wav
```

##### Local Whisper (Self-Hosted STT)

**Cost**: Free (hardware costs only)  
**Quality**: Good, slower than cloud

```bash
# Included in voice sidecar
# No API key required
```

**Requirements**:
- CPU: 4+ cores
- RAM: 4GB+
- Optional: GPU for faster processing

---

#### 2.3 Video Providers (Optional)

##### HeyGen (AI Video Generation)

**Cost**: Pay-per-video  
**Use Case**: Avatar videos

```bash
HEYGEN_API_KEY=...
```

**MCP Integration**: Configured via MCP server definitions

---

### 3. Runtime Dependencies

#### 3.1 Python Packages

**Critical Packages** (must be exact versions):

```txt
# Core Framework
fastapi>=0.115.0
uvicorn[standard]>=0.30.0
pydantic>=2.5.0

# LangGraph (CRITICAL - specific versions)
langgraph>=0.6.6
langgraph-checkpoint-postgres>=2.0.0
langgraph-supervisor>=0.0.29

# Database Drivers
psycopg2-binary>=2.9.0
psycopg[binary,pool]>=3.1.0
pgvector>=0.2.4
alembic>=1.7.0

# LLM Providers
openai>=1.100.0
anthropic>=0.64.0
langchain>=0.3.27
langchain-openai>=0.3.30
langchain-anthropic>=0.3.19
langchain-ollama>=0.3.6
langchain-google-genai==2.1.9
litellm>=1.76.2
```

**Verification**:
```bash
# In container or venv
pip list | grep -E "langgraph|psycopg|fastapi"
```

---

#### 3.2 Node.js Packages (Frontend)

```json
{
  "dependencies": {
    "react": "^18.2.0",
    "react-dom": "^18.2.0",
    "react-router-dom": "^6.20.0",
    "@mui/material": "^5.15.0",
    "@tanstack/react-query": "^5.0.0",
    "axios": "^1.6.0"
  },
  "devDependencies": {
    "vite": "^5.0.0",
    "typescript": "^5.0.0"
  }
}
```

**Verification**:
```bash
cd frontend
npm list --depth=0
```

---

### 4. Network & Port Requirements

#### 4.1 Required Ports

| Service | Port | Protocol | Access Level |
|---------|------|----------|-------------|
| **API** | 8000 | HTTP | Public/Internal |
| **Frontend** | 3000 | HTTP | Public |
| **Nginx** | 80, 443 | HTTP/HTTPS | Public |
| **PostgreSQL** | 5432 | TCP | Internal only |
| **Redis** | 6379 | TCP | Internal only |
| **ChromaDB** | 8000 | HTTP | Internal only |
| **Qdrant** | 6333, 6334 | HTTP | Internal only |
| **Ollama** | 11434 | HTTP | Internal only |
| **Voice** | 8088 | HTTP | Internal only |

#### 4.2 Firewall Rules

**Development** (All on localhost):
```bash
# No firewall rules needed
# All services bind to 127.0.0.1
```

**Production** (Cloud deployment):
```bash
# Allow HTTPS
allow tcp:443 from 0.0.0.0/0

# Allow HTTP (redirect to HTTPS)
allow tcp:80 from 0.0.0.0/0

# Internal services (VPC/private network)
allow tcp:5432 from 10.0.0.0/8  # PostgreSQL
allow tcp:6379 from 10.0.0.0/8  # Redis
allow tcp:8000 from 10.0.0.0/8  # ChromaDB
```

---

### 5. Resource Requirements

#### 5.1 Development Environment

```yaml
Minimum:
  RAM: 8GB
  CPU: 4 cores
  Disk: 20GB SSD
  Network: 10 Mbps

Services Memory Allocation:
  PostgreSQL: 256MB
  Redis: 128MB
  ChromaDB: 512MB
  API: 1GB
  Frontend: 1GB
  Total: ~3GB
```

#### 5.2 Production Environment (Small)

```yaml
Recommended:
  RAM: 16GB
  CPU: 8 cores
  Disk: 100GB SSD
  Network: 100 Mbps

Services Memory Allocation:
  PostgreSQL: 2GB
  Redis: 512MB
  Vector DB: 1GB
  API: 4GB
  Frontend: 2GB
  Voice: 512MB
  Total: ~10GB
```

#### 5.3 Production Environment (Medium)

```yaml
Recommended:
  RAM: 32GB
  CPU: 16 cores
  Disk: 500GB SSD
  Network: 1 Gbps

Services Memory Allocation:
  PostgreSQL: 4GB
  Redis: 1GB
  Vector DB: 2GB
  API: 8GB (2 replicas @ 4GB)
  Frontend: 4GB (2 replicas @ 2GB)
  Voice: 1GB
  Ollama: 8GB (with GPU)
  Total: ~28GB
```

---

### 6. Security Requirements

#### 6.1 Secrets Management

**Development**:
- Use `config/api_keys.yaml` (gitignored)
- Never commit secrets

**Production**:
- Use cloud secrets manager (Google Secret Manager, AWS Secrets Manager, etc.)
- Rotate secrets regularly (90 days)
- Use separate secrets per environment

#### 6.2 SSL/TLS Certificates

**Required for Production**:
- Valid SSL certificate for domain
- Options:
  - Let's Encrypt (free)
  - Cloud provider managed certificates
  - Commercial certificate authority

**Configuration**:
```nginx
server {
    listen 443 ssl http2;
    server_name yourdomain.com;
    
    ssl_certificate /etc/nginx/ssl/cert.pem;
    ssl_certificate_key /etc/nginx/ssl/key.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
}
```

#### 6.3 Database Security

- Enable SSL/TLS for database connections
- Use strong passwords (20+ characters)
- Restrict network access to database
- Enable audit logging
- Regular security updates

---

### 7. Deployment Checklist

#### Pre-Deployment

- [ ] All services have Docker images built
- [ ] Docker images pushed to registry
- [ ] Infrastructure provisioned (databases, storage, etc.)
- [ ] Secrets configured in secrets manager
- [ ] Network/firewall rules configured
- [ ] DNS records created/updated
- [ ] SSL certificates obtained

#### Deployment

- [ ] Database migrations applied (`alembic upgrade head`)
- [ ] Provider system seeded (`seed_provider_system.py`)
- [ ] Ecosystem created (at least one)
- [ ] API deployed and health check passing
- [ ] Frontend deployed and accessible
- [ ] All services communicating properly
- [ ] Vector database accessible from API
- [ ] File storage working (upload/download test)

#### Post-Deployment

- [ ] Smoke tests passed
- [ ] Monitoring configured
- [ ] Alerts configured
- [ ] Logging verified
- [ ] Backup jobs scheduled
- [ ] Documentation updated
- [ ] Team trained on deployment procedures

---

### 8. Environment-Specific Configuration

#### Development

```bash
ENVIRONMENT=development
DEBUG=true
ENABLE_RELOAD=true
UVICORN_WORKERS=1
LOG_LEVEL=DEBUG
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/app_db
REDIS_URL=redis://localhost:6379/0
VECTOR_DB_DEFAULT_PROVIDER=chroma
VECTOR_DB_CHROMA_HOST=http://localhost:8001
DEFAULT_STORAGE_PROVIDER=local
LOCAL_STORAGE_PATH=/app/data/uploads
```

#### Staging

```bash
ENVIRONMENT=staging
DEBUG=false
ENABLE_RELOAD=false
UVICORN_WORKERS=2
LOG_LEVEL=INFO
DATABASE_URL=postgresql://user:pass@staging-db:5432/app_db
REDIS_URL=redis://staging-redis:6379/0
VECTOR_DB_DEFAULT_PROVIDER=qdrant
VECTOR_DB_QDRANT_HOST=https://staging-qdrant.yourdomain.com
DEFAULT_STORAGE_PROVIDER=s3
S3_BUCKET_NAME=laborforge-staging-uploads
```

#### Production

```bash
ENVIRONMENT=production
DEBUG=false
ENABLE_RELOAD=false
UVICORN_WORKERS=4
LOG_LEVEL=WARNING
DATABASE_URL=${SECRET:database-url}
REDIS_URL=${SECRET:redis-url}
VECTOR_DB_DEFAULT_PROVIDER=qdrant
VECTOR_DB_QDRANT_HOST=${SECRET:qdrant-url}
QDRANT_API_KEY=${SECRET:qdrant-api-key}
DEFAULT_STORAGE_PROVIDER=s3
S3_BUCKET_NAME=laborforge-production-uploads
SENTRY_DSN=${SECRET:sentry-dsn}
```

---

### 9. Integration Testing

#### Health Check Endpoints

```bash
# API health
curl http://localhost:8000/health
# Expected: {"status": "healthy", "database": "connected", "redis": "connected"}

# Frontend
curl http://localhost:3000
# Expected: HTML response

# Vector DB (ChromaDB)
curl http://localhost:8001/api/v1/heartbeat
# Expected: {"nanosecond heartbeat": ...}

# Redis
redis-cli ping
# Expected: PONG
```

#### End-to-End Test

```python
# test_deployment.py
import requests
import os

API_URL = os.getenv("API_URL", "http://localhost:8000")

def test_health():
    response = requests.get(f"{API_URL}/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["database"] == "connected"
    assert data["redis"] == "connected"

def test_provider_list():
    response = requests.get(f"{API_URL}/api/providers")
    assert response.status_code == 200
    providers = response.json()
    assert len(providers) > 0

def test_ecosystem_list():
    response = requests.get(f"{API_URL}/api/ecosystems")
    assert response.status_code == 200
    ecosystems = response.json()
    assert len(ecosystems) >= 1

if __name__ == "__main__":
    test_health()
    test_provider_list()
    test_ecosystem_list()
    print("✓ All deployment tests passed")
```

---

### 10. Troubleshooting Common Issues

#### Issue: Database Connection Failure

**Symptoms**:
```
sqlalchemy.exc.OperationalError: could not connect to server
```

**Solutions**:
1. Verify DATABASE_URL format
2. Check PostgreSQL is running: `docker ps | grep postgres`
3. Test connection: `psql $DATABASE_URL`
4. Check firewall rules
5. Verify credentials

#### Issue: LangGraph Checkpoint Errors

**Symptoms**:
```
ModuleNotFoundError: No module named 'langgraph.checkpoint.postgres'
```

**Solutions**:
1. Install missing package: `pip install langgraph-checkpoint-postgres>=2.0.0`
2. Rebuild Docker image
3. Verify requirements.txt includes both:
   - `langgraph>=0.6.6`
   - `langgraph-checkpoint-postgres>=2.0.0`

#### Issue: Vector Database Connection Timeout

**Symptoms**:
```
requests.exceptions.ConnectionError: Connection refused
```

**Solutions**:
1. Verify vector DB service is running
2. Check VECTOR_DB_*_HOST environment variable
3. Test connectivity: `curl http://vector-db-host:port/health`
4. Check network/firewall rules

#### Issue: Out of Memory

**Symptoms**:
```
Container killed (OOMKilled)
```

**Solutions**:
1. Increase container memory limits
2. Reduce UVICORN_WORKERS
3. Enable swap (development only)
4. Optimize database queries
5. Review application memory usage

---

## Summary

LaborForge requires careful attention to:

1. **LangGraph Integration**: PostgreSQL 15+ with checkpoint tables
2. **Vector Databases**: At least one provider configured
3. **External APIs**: LLM provider API keys
4. **Resource Allocation**: Adequate CPU/RAM for all services
5. **Security**: Proper secrets management and network isolation

Use this checklist systematically to ensure successful deployment.

---

*This requirements document considers the full complexity of LaborForge's architecture, including LangGraph checkpointing, multi-provider vector databases, and extensive external API integrations.*
































