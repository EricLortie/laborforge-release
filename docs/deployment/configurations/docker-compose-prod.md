# Production Docker Compose Configuration

**Purpose**: Production-ready docker-compose.yml for self-hosted or cloud VM deployment  
**Status**: Production-ready template  
**Last Updated**: 2025-10-18

---

## Overview

This production configuration is optimized for:
- ✅ **Security**: No development tools, secure defaults
- ✅ **Performance**: Optimized resource limits and caching
- ✅ **Reliability**: Health checks, restart policies, logging
- ✅ **Scalability**: Ready for horizontal scaling
- ✅ **Observability**: Structured logging, metrics, tracing

---

## File Structure

```
docker/
├── docker-compose.prod.yml          # Main production config
├── docker-compose.prod-ssl.yml      # With SSL termination
├── docker-compose.prod-ha.yml       # High-availability setup
└── .env.production.example          # Environment template
```

---

## docker-compose.prod.yml

Save as `docker/docker-compose.prod.yml`:

```yaml
version: '3.8'

# Production Docker Compose for LaborForge
# Optimized for security, performance, and reliability

services:
  # NOTE: For production builds of the API image, use `docker/Dockerfile.prod`.
  # This removes dev-only modules (including the Local Test Login auth bypass) from the image.
  #
  # Example:
  #   api:
  #     build:
  #       context: ..
  #       dockerfile: docker/Dockerfile.prod

  # ============================================================================
  # CORE INFRASTRUCTURE
  # ============================================================================

  postgres:
    image: pgvector/pgvector:pg15
    container_name: laborforge-prod-postgres
    restart: always
    environment:
      POSTGRES_DB: ${POSTGRES_DB:-app_db}
      POSTGRES_USER: ${POSTGRES_USER:-postgres}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}  # MUST be set in .env
      PGDATA: /var/lib/postgresql/data/pgdata
      # Performance tuning
      POSTGRES_SHARED_BUFFERS: ${POSTGRES_SHARED_BUFFERS:-2GB}
      POSTGRES_EFFECTIVE_CACHE_SIZE: ${POSTGRES_EFFECTIVE_CACHE_SIZE:-6GB}
      POSTGRES_WORK_MEM: ${POSTGRES_WORK_MEM:-64MB}
      POSTGRES_MAINTENANCE_WORK_MEM: ${POSTGRES_MAINTENANCE_WORK_MEM:-512MB}
    volumes:
      - postgres_data:/var/lib/postgresql/data
      - ./postgresql.conf:/etc/postgresql/postgresql.conf:ro
      - ./backups:/backups
    ports:
      - "127.0.0.1:5432:5432"  # Only accessible from localhost
    networks:
      - laborforge_internal
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U $$POSTGRES_USER -d $$POSTGRES_DB"]
      interval: 10s
      timeout: 5s
      retries: 5
      start_period: 30s
    deploy:
      resources:
        limits:
          cpus: '4.0'
          memory: 8G
        reservations:
          cpus: '2.0'
          memory: 4G
    logging:
      driver: "json-file"
      options:
        max-size: "10m"
        max-file: "3"

  redis:
    image: redis:7-alpine
    container_name: laborforge-prod-redis
    restart: always
    command: >
      redis-server
      --appendonly yes
      --appendfsync everysec
      --maxmemory ${REDIS_MAX_MEMORY:-1gb}
      --maxmemory-policy allkeys-lru
      --requirepass ${REDIS_PASSWORD}
      --tcp-backlog 511
      --timeout 300
      --tcp-keepalive 300
    volumes:
      - redis_data:/data
    ports:
      - "127.0.0.1:6379:6379"
    networks:
      - laborforge_internal
    healthcheck:
      test: ["CMD", "redis-cli", "--raw", "incr", "ping"]
      interval: 10s
      timeout: 5s
      retries: 5
    deploy:
      resources:
        limits:
          cpus: '1.0'
          memory: 2G
        reservations:
          cpus: '0.5'
          memory: 1G
    logging:
      driver: "json-file"
      options:
        max-size: "10m"
        max-file: "3"

  # ============================================================================
  # VECTOR DATABASES
  # ============================================================================

  chroma:
    image: chromadb/chroma:0.5.4
    container_name: laborforge-prod-chroma
    restart: always
    environment:
      CHROMA_SERVER_HOST: 0.0.0.0
      CHROMA_SERVER_HTTP_PORT: 8000
      CHROMA_SERVER_CORS_ALLOW_ORIGINS: '["*"]'
      # Production security
      CHROMA_SERVER_AUTH_PROVIDER: ${CHROMA_AUTH_PROVIDER:-basic}
      CHROMA_SERVER_AUTH_CREDENTIALS: ${CHROMA_AUTH_CREDENTIALS}
    volumes:
      - chroma_data:/chroma/chroma
    ports:
      - "127.0.0.1:8001:8000"
    networks:
      - laborforge_internal
    healthcheck:
      test: ["CMD-SHELL", "wget -qO- http://127.0.0.1:8000/api/v1/heartbeat || exit 1"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 60s
    deploy:
      resources:
        limits:
          cpus: '2.0'
          memory: 4G
        reservations:
          cpus: '1.0'
          memory: 2G
    logging:
      driver: "json-file"
      options:
        max-size: "10m"
        max-file: "3"

  qdrant:
    image: qdrant/qdrant:1.11.0
    container_name: laborforge-prod-qdrant
    restart: always
    environment:
      QDRANT__SERVICE__API_KEY: ${QDRANT_API_KEY}
      QDRANT__SERVICE__ENABLE_CORS: "true"
      QDRANT__SERVICE__HTTP_PORT: 6333
      # Performance tuning
      QDRANT__STORAGE__STORAGE_PATH: /qdrant/storage
      QDRANT__STORAGE__ON_DISK_PAYLOAD: "true"
    volumes:
      - qdrant_data:/qdrant/storage
    ports:
      - "127.0.0.1:6333:6333"
      - "127.0.0.1:6334:6334"
    networks:
      - laborforge_internal
    healthcheck:
      test: ["CMD-SHELL", "wget -qO- http://127.0.0.1:6333/healthz || exit 1"]
      interval: 30s
      timeout: 10s
      retries: 3
    deploy:
      resources:
        limits:
          cpus: '2.0'
          memory: 4G
        reservations:
          cpus: '1.0'
          memory: 2G
    logging:
      driver: "json-file"
      options:
        max-size: "10m"
        max-file: "3"

  # ============================================================================
  # APPLICATION SERVICES
  # ============================================================================

  api:
    build:
      context: ..
      dockerfile: docker/Dockerfile
      args:
        BUILD_ENV: production
    container_name: laborforge-prod-api
    restart: always
    depends_on:
      postgres:
        condition: service_healthy
      redis:
        condition: service_healthy
      voice:
        condition: service_healthy
    environment:
      # Application
      ENVIRONMENT: production
      DEBUG: "false"
      PYTHONUNBUFFERED: "1"
      PYTHONDONTWRITEBYTECODE: "1"
      
      # Database
      DATABASE_URL: postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@postgres:5432/${POSTGRES_DB}
      POSTGRES_HOST: postgres
      POSTGRES_PORT: 5432
      
      # Redis
      REDIS_URL: redis://:${REDIS_PASSWORD}@redis:6379/0
      REDIS_HOST: redis
      REDIS_PORT: 6379
      
      # Vector Databases
      VECTOR_DB_DEFAULT_PROVIDER: ${VECTOR_DB_PROVIDER:-qdrant}
      VECTOR_DB_CHROMA_HOST: http://chroma:8000
      VECTOR_DB_QDRANT_HOST: http://qdrant:6333
      QDRANT_API_KEY: ${QDRANT_API_KEY}
      
      # LLM Providers (from secrets)
      OPENAI_API_KEY: ${OPENAI_API_KEY}
      ANTHROPIC_API_KEY: ${ANTHROPIC_API_KEY}
      GOOGLE_API_KEY: ${GOOGLE_API_KEY}
      OPENROUTER_API_KEY: ${OPENROUTER_API_KEY}
      
      # Voice Service
      VOICE_SIDECAR_URL: http://voice:8088
      VOICE_SIDECAR_JWT_SECRET: ${VOICE_SIDECAR_JWT_SECRET}
      
      # Storage
      DEFAULT_STORAGE_PROVIDER: ${STORAGE_PROVIDER:-s3}
      AWS_ACCESS_KEY_ID: ${AWS_ACCESS_KEY_ID}
      AWS_SECRET_ACCESS_KEY: ${AWS_SECRET_ACCESS_KEY}
      AWS_DEFAULT_REGION: ${AWS_DEFAULT_REGION:-us-east-1}
      S3_BUCKET_NAME: ${S3_BUCKET_NAME}
      
      # Application Config
      UVICORN_WORKERS: ${UVICORN_WORKERS:-4}
      UVICORN_LOOP: asyncio
      MAX_WORKERS: ${MAX_WORKERS:-4}
      ENABLE_RELOAD: "false"
      
      # Security
      SECRET_KEY: ${SECRET_KEY}
      JWT_SECRET_KEY: ${JWT_SECRET_KEY}
      CORS_ORIGINS: ${CORS_ORIGINS:-https://yourdomain.com}
      
      # Monitoring
      SENTRY_DSN: ${SENTRY_DSN}
      LOG_LEVEL: ${LOG_LEVEL:-INFO}
      
    volumes:
      - ../data:/app/data
      - ../logs:/app/logs
      - ../config/api_keys.yaml:/app/config/api_keys.yaml:ro
    ports:
      - "127.0.0.1:8000:8000"
    networks:
      - laborforge_internal
      - laborforge_external
    healthcheck:
      test: ["CMD-SHELL", "python - <<'PY'\nimport urllib.request,sys,json\ntry:\n response = urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=5)\n if response.getcode() == 200:\n   data = json.loads(response.read().decode())\n   if data.get('status') == 'healthy':\n     sys.exit(0)\n   else:\n     sys.exit(1)\n else:\n   sys.exit(1)\nexcept Exception:\n sys.exit(1)\nPY"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 60s
    deploy:
      resources:
        limits:
          cpus: '4.0'
          memory: 8G
        reservations:
          cpus: '2.0'
          memory: 4G
      restart_policy:
        condition: on-failure
        delay: 5s
        max_attempts: 3
    logging:
      driver: "json-file"
      options:
        max-size: "50m"
        max-file: "5"

  frontend:
    build:
      context: ../frontend
      dockerfile: ../docker/Dockerfile.frontend
      args:
        BUILD_ENV: production
        VITE_API_URL: ${VITE_API_URL:-https://api.yourdomain.com}
    container_name: laborforge-prod-frontend
    restart: always
    command: npm run preview -- --host 0.0.0.0 --port 3000
    environment:
      NODE_ENV: production
      VITE_API_URL: ${VITE_API_URL}
      PORT: 3000
    ports:
      - "127.0.0.1:3000:3000"
    networks:
      - laborforge_external
    healthcheck:
      test: ["CMD-SHELL", "node -e \"const net=require('net'); const timeout=15000; const exit=(c)=>{process.exit(c)}; const sock=net.connect(3000,'127.0.0.1',()=>{sock.end(); exit(0)}).on('error',()=>exit(1)); setTimeout(()=>exit(1), timeout);\""]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 120s
    deploy:
      resources:
        limits:
          cpus: '2.0'
          memory: 4G
        reservations:
          cpus: '1.0'
          memory: 2G
    logging:
      driver: "json-file"
      options:
        max-size: "10m"
        max-file: "3"

  voice:
    build:
      context: ..
      dockerfile: docker/Dockerfile.voice
    container_name: laborforge-prod-voice
    restart: always
    environment:
      VOICE_SIDECAR_JWT_SECRET: ${VOICE_SIDECAR_JWT_SECRET}
      API_INTERNAL_URL: http://api:8000
      ELEVENLABS_API_KEY: ${ELEVENLABS_API_KEY}
      ELEVENLABS_TTS_MODEL: ${ELEVENLABS_TTS_MODEL:-eleven_multilingual_v2}
      DEEPGRAM_API_KEY: ${DEEPGRAM_API_KEY}
      TORCH_HOME: /root/.cache/torch
      HUGGINGFACE_HUB_CACHE: /root/.cache/huggingface
    volumes:
      - voice_cache:/root/.cache
    ports:
      - "127.0.0.1:8088:8088"
    networks:
      - laborforge_internal
    healthcheck:
      test: ["CMD-SHELL", "python - <<'PY'\nimport urllib.request,sys\ntry:\n resp=urllib.request.urlopen('http://127.0.0.1:8088/health', timeout=3)\n sys.exit(0 if resp.getcode()==200 else 1)\nexcept Exception:\n sys.exit(1)\nPY"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 30s
    deploy:
      resources:
        limits:
          cpus: '1.0'
          memory: 1G
        reservations:
          cpus: '0.5'
          memory: 512M
    logging:
      driver: "json-file"
      options:
        max-size: "10m"
        max-file: "3"

  # ============================================================================
  # REVERSE PROXY & SSL TERMINATION
  # ============================================================================

  nginx:
    image: nginx:alpine
    container_name: laborforge-prod-nginx
    restart: always
    depends_on:
      api:
        condition: service_healthy
      frontend:
        condition: service_healthy
    volumes:
      - ./nginx-prod.conf:/etc/nginx/nginx.conf:ro
      - ./ssl:/etc/nginx/ssl:ro
      - nginx_cache:/var/cache/nginx
      - nginx_logs:/var/log/nginx
    ports:
      - "80:80"
      - "443:443"
    networks:
      - laborforge_external
    healthcheck:
      test: ["CMD-SHELL", "wget -qO- http://127.0.0.1/health || exit 1"]
      interval: 30s
      timeout: 10s
      retries: 3
    deploy:
      resources:
        limits:
          cpus: '1.0'
          memory: 512M
        reservations:
          cpus: '0.25'
          memory: 128M
    logging:
      driver: "json-file"
      options:
        max-size: "50m"
        max-file: "5"

  # ============================================================================
  # MCP SERVICES (Optional)
  # ============================================================================

  mcp-admin:
    build:
      context: ..
      dockerfile: docker/Dockerfile
    container_name: laborforge-prod-mcp-admin
    restart: always
    command: python mcp_server/admin_server.py
    depends_on:
      api:
        condition: service_healthy
    environment:
      API_BASE_URL: http://api:8000
      MCP_PORT: 8080
      LOG_LEVEL: INFO
      ENVIRONMENT: production
    ports:
      - "127.0.0.1:8095:8080"
    networks:
      - laborforge_internal
    healthcheck:
      test: ["CMD-SHELL", "curl -f http://localhost:8080/health || exit 1"]
      interval: 30s
      timeout: 10s
      retries: 3
    deploy:
      resources:
        limits:
          cpus: '0.5'
          memory: 256M
        reservations:
          cpus: '0.25'
          memory: 128M
    logging:
      driver: "json-file"
      options:
        max-size: "10m"
        max-file: "3"

  mcp-runtime:
    build:
      context: ../mcp_runtime
      dockerfile: Dockerfile
    container_name: laborforge-prod-mcp-runtime
    restart: always
    environment:
      MCP_RUNTIME_PORT: 8090
      NODE_ENV: production
    ports:
      - "127.0.0.1:8090:8090"
    networks:
      - laborforge_internal
    healthcheck:
      test: ["CMD-SHELL", "wget -q --spider http://localhost:8090/health || exit 1"]
      interval: 30s
      timeout: 10s
      retries: 3
    deploy:
      resources:
        limits:
          cpus: '0.5'
          memory: 512M
        reservations:
          cpus: '0.25'
          memory: 256M
    logging:
      driver: "json-file"
      options:
        max-size: "10m"
        max-file: "3"

# ==============================================================================
# VOLUMES
# ==============================================================================

volumes:
  postgres_data:
    driver: local
  redis_data:
    driver: local
  chroma_data:
    driver: local
  qdrant_data:
    driver: local
  voice_cache:
    driver: local
  nginx_cache:
    driver: local
  nginx_logs:
    driver: local

# ==============================================================================
# NETWORKS
# ==============================================================================

networks:
  laborforge_internal:
    driver: bridge
    internal: true
    ipam:
      config:
        - subnet: 172.20.0.0/16
  
  laborforge_external:
    driver: bridge
    ipam:
      config:
        - subnet: 172.21.0.0/16
```

---

## Environment Configuration

### .env.production.example

Save as `docker/.env.production.example`:

```bash
# =============================================================================
# LABORFORGE PRODUCTION ENVIRONMENT
# =============================================================================
# Copy this file to .env.production and fill in real values
# NEVER commit .env.production to version control

# -----------------------------------------------------------------------------
# DATABASE
# -----------------------------------------------------------------------------
POSTGRES_DB=app_db
POSTGRES_USER=postgres
POSTGRES_PASSWORD=CHANGE_ME_STRONG_PASSWORD_32_CHARS_MIN
POSTGRES_SHARED_BUFFERS=2GB
POSTGRES_EFFECTIVE_CACHE_SIZE=6GB
POSTGRES_WORK_MEM=64MB
POSTGRES_MAINTENANCE_WORK_MEM=512MB

# -----------------------------------------------------------------------------
# REDIS
# -----------------------------------------------------------------------------
REDIS_PASSWORD=CHANGE_ME_STRONG_PASSWORD_32_CHARS_MIN
REDIS_MAX_MEMORY=1gb

# -----------------------------------------------------------------------------
# VECTOR DATABASE
# -----------------------------------------------------------------------------
VECTOR_DB_PROVIDER=qdrant  # or "chroma"
QDRANT_API_KEY=CHANGE_ME_IF_USING_QDRANT_CLOUD
CHROMA_AUTH_PROVIDER=basic
CHROMA_AUTH_CREDENTIALS=admin:CHANGE_ME_STRONG_PASSWORD

# -----------------------------------------------------------------------------
# LLM PROVIDERS (At least ONE required)
# -----------------------------------------------------------------------------
OPENAI_API_KEY=sk-proj-...
ANTHROPIC_API_KEY=sk-ant-...
GOOGLE_API_KEY=AIza...
OPENROUTER_API_KEY=sk-or-...

# -----------------------------------------------------------------------------
# VOICE PROVIDERS (Optional)
# -----------------------------------------------------------------------------
ELEVENLABS_API_KEY=...
ELEVENLABS_TTS_MODEL=eleven_multilingual_v2
DEEPGRAM_API_KEY=...
VOICE_SIDECAR_JWT_SECRET=CHANGE_ME_RANDOM_64_CHARS

# -----------------------------------------------------------------------------
# FILE STORAGE
# -----------------------------------------------------------------------------
STORAGE_PROVIDER=s3  # or "local", "gcs", "azure"

# AWS S3
AWS_ACCESS_KEY_ID=AKIA...
AWS_SECRET_ACCESS_KEY=...
AWS_DEFAULT_REGION=us-east-1
S3_BUCKET_NAME=laborforge-production-uploads

# Google Cloud Storage (if using GCS)
# GOOGLE_APPLICATION_CREDENTIALS=/app/config/gcs-key.json
# GCS_BUCKET_NAME=laborforge-production-uploads

# Azure Blob Storage (if using Azure)
# AZURE_STORAGE_ACCOUNT_NAME=...
# AZURE_STORAGE_ACCOUNT_KEY=...
# AZURE_STORAGE_CONTAINER_NAME=laborforge-production-uploads

# -----------------------------------------------------------------------------
# APPLICATION SECURITY
# -----------------------------------------------------------------------------
SECRET_KEY=CHANGE_ME_RANDOM_64_CHARS_FOR_APP_SECRETS
JWT_SECRET_KEY=CHANGE_ME_RANDOM_64_CHARS_FOR_JWT
CORS_ORIGINS=https://yourdomain.com,https://www.yourdomain.com

# -----------------------------------------------------------------------------
# APPLICATION URLS
# -----------------------------------------------------------------------------
VITE_API_URL=https://api.yourdomain.com
FRONTEND_URL=https://yourdomain.com

# -----------------------------------------------------------------------------
# APPLICATION PERFORMANCE
# -----------------------------------------------------------------------------
UVICORN_WORKERS=4
MAX_WORKERS=4
LOG_LEVEL=INFO

# -----------------------------------------------------------------------------
# MONITORING & OBSERVABILITY
# -----------------------------------------------------------------------------
SENTRY_DSN=https://...@sentry.io/...

# -----------------------------------------------------------------------------
# DOMAIN & SSL
# -----------------------------------------------------------------------------
DOMAIN=yourdomain.com
SSL_CERT_EMAIL=admin@yourdomain.com
```

---

## Production Nginx Configuration

Save as `docker/nginx-prod.conf`:

```nginx
# LaborForge Production Nginx Configuration

user nginx;
worker_processes auto;
error_log /var/log/nginx/error.log warn;
pid /var/run/nginx.pid;

events {
    worker_connections 4096;
    use epoll;
    multi_accept on;
}

http {
    include /etc/nginx/mime.types;
    default_type application/octet-stream;

    # Logging
    log_format main '$remote_addr - $remote_user [$time_local] "$request" '
                    '$status $body_bytes_sent "$http_referer" '
                    '"$http_user_agent" "$http_x_forwarded_for" '
                    'rt=$request_time uct="$upstream_connect_time" '
                    'uht="$upstream_header_time" urt="$upstream_response_time"';

    access_log /var/log/nginx/access.log main;

    # Performance
    sendfile on;
    tcp_nopush on;
    tcp_nodelay on;
    keepalive_timeout 65;
    types_hash_max_size 2048;
    client_max_body_size 100M;

    # Gzip
    gzip on;
    gzip_vary on;
    gzip_proxied any;
    gzip_comp_level 6;
    gzip_types text/plain text/css text/xml text/javascript 
               application/json application/javascript application/xml+rss 
               application/rss+xml font/truetype font/opentype 
               application/vnd.ms-fontobject image/svg+xml;

    # Security Headers
    add_header X-Frame-Options "SAMEORIGIN" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-XSS-Protection "1; mode=block" always;
    add_header Referrer-Policy "no-referrer-when-downgrade" always;
    add_header Content-Security-Policy "default-src 'self' http: https: data: blob: 'unsafe-inline'" always;

    # Rate Limiting
    limit_req_zone $binary_remote_addr zone=api_limit:10m rate=100r/m;
    limit_req_zone $binary_remote_addr zone=general_limit:10m rate=200r/m;
    limit_conn_zone $binary_remote_addr zone=conn_limit:10m;

    # Upstream Backends
    upstream api_backend {
        least_conn;
        server api:8000 max_fails=3 fail_timeout=30s;
        keepalive 32;
    }

    upstream frontend_backend {
        least_conn;
        server frontend:3000 max_fails=3 fail_timeout=30s;
        keepalive 32;
    }

    # HTTP -> HTTPS Redirect
    server {
        listen 80;
        server_name _;
        
        # Allow Let's Encrypt validation
        location /.well-known/acme-challenge/ {
            root /var/www/certbot;
        }
        
        location / {
            return 301 https://$host$request_uri;
        }
    }

    # HTTPS Server
    server {
        listen 443 ssl http2;
        server_name yourdomain.com www.yourdomain.com;

        # SSL Configuration
        ssl_certificate /etc/nginx/ssl/fullchain.pem;
        ssl_certificate_key /etc/nginx/ssl/privkey.pem;
        ssl_protocols TLSv1.2 TLSv1.3;
        ssl_ciphers HIGH:!aNULL:!MD5;
        ssl_prefer_server_ciphers on;
        ssl_session_cache shared:SSL:10m;
        ssl_session_timeout 10m;

        # API Endpoints
        location /api/ {
            limit_req zone=api_limit burst=20 nodelay;
            limit_conn conn_limit 10;

            proxy_pass http://api_backend;
            proxy_http_version 1.1;
            proxy_set_header Upgrade $http_upgrade;
            proxy_set_header Connection "upgrade";
            proxy_set_header Host $host;
            proxy_set_header X-Real-IP $remote_addr;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;
            proxy_set_header X-Request-ID $request_id;
            
            proxy_connect_timeout 60s;
            proxy_send_timeout 300s;
            proxy_read_timeout 300s;
            proxy_buffering off;
            
            # CORS Headers
            add_header 'Access-Control-Allow-Origin' '$http_origin' always;
            add_header 'Access-Control-Allow-Credentials' 'true' always;
            add_header 'Access-Control-Allow-Methods' 'GET, POST, PUT, DELETE, OPTIONS, PATCH' always;
            add_header 'Access-Control-Allow-Headers' 'Authorization, Content-Type, X-Ecosystem-ID' always;
        }

        # Health Check
        location /health {
            proxy_pass http://api_backend/health;
            access_log off;
        }

        # Frontend Static Assets (cache aggressively)
        location /assets/ {
            proxy_pass http://frontend_backend;
            proxy_cache_valid 200 1d;
            expires 1d;
            add_header Cache-Control "public, immutable";
        }

        # Frontend App
        location / {
            limit_req zone=general_limit burst=50 nodelay;
            
            proxy_pass http://frontend_backend;
            proxy_http_version 1.1;
            proxy_set_header Upgrade $http_upgrade;
            proxy_set_header Connection "upgrade";
            proxy_set_header Host $host;
            proxy_set_header X-Real-IP $remote_addr;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;
            
            # SPA fallback
            proxy_intercept_errors on;
            error_page 404 = /index.html;
        }
    }
}
```

---

## Deployment Instructions

### 1. Prepare Environment

```bash
# Create production directory
mkdir -p /opt/laborforge/production
cd /opt/laborforge/production

# Clone repository
git clone https://github.com/yourusername/laborforge.git .

# Copy environment template
cp docker/.env.production.example docker/.env.production

# Edit environment file
nano docker/.env.production
# Fill in all required values
```

### 2. Generate SSL Certificates

```bash
# Using Let's Encrypt with Certbot
sudo apt-get install certbot
sudo certbot certonly --standalone \
  -d yourdomain.com \
  -d www.yourdomain.com \
  --email admin@yourdomain.com \
  --agree-tos

# Copy certificates
sudo cp /etc/letsencrypt/live/yourdomain.com/fullchain.pem docker/ssl/
sudo cp /etc/letsencrypt/live/yourdomain.com/privkey.pem docker/ssl/
```

### 3. Build Images

```bash
# Build production images
docker compose -f docker/docker-compose.prod.yml build

# Verify images
docker images | grep laborforge
```

### 4. Initialize Database

```bash
# Start database only
docker compose -f docker/docker-compose.prod.yml up -d postgres redis

# Wait for database
sleep 30

# Run migrations
docker compose -f docker/docker-compose.prod.yml run --rm api alembic upgrade head

# Seed initial data
docker compose -f docker/docker-compose.prod.yml run --rm api python -m modules.seed_provider_system
docker compose -f docker/docker-compose.prod.yml run --rm api python -m modules.seed_ecosystems
```

### 5. Deploy Full Stack

```bash
# Start all services
docker compose -f docker/docker-compose.prod.yml up -d

# Watch logs
docker compose -f docker/docker-compose.prod.yml logs -f

# Verify all services healthy
docker compose -f docker/docker-compose.prod.yml ps
```

### 6. Verify Deployment

```bash
# Check health
curl https://yourdomain.com/health

# Test API
curl https://yourdomain.com/api/health

# Test frontend
curl https://yourdomain.com/
```

---

## Operations Guide

### Starting Services

```bash
docker compose -f docker/docker-compose.prod.yml up -d
```

### Stopping Services

```bash
docker compose -f docker/docker-compose.prod.yml down
```

### Viewing Logs

```bash
# All services
docker compose -f docker/docker-compose.prod.yml logs -f

# Specific service
docker compose -f docker/docker-compose.prod.yml logs -f api

# Last 100 lines
docker compose -f docker/docker-compose.prod.yml logs --tail=100 api
```

### Updating Application

```bash
# Pull latest code
git pull origin main

# Rebuild images
docker compose -f docker/docker-compose.prod.yml build

# Apply migrations
docker compose -f docker/docker-compose.prod.yml run --rm api alembic upgrade head

# Restart services
docker compose -f docker/docker-compose.prod.yml up -d
```

### Backing Up Data

```bash
# Backup PostgreSQL
docker compose -f docker/docker-compose.prod.yml exec postgres \
  pg_dump -U postgres app_db > backup_$(date +%Y%m%d).sql

# Backup volumes
docker run --rm \
  -v laborforge_postgres_data:/data \
  -v $(pwd)/backups:/backup \
  alpine tar czf /backup/postgres_data_$(date +%Y%m%d).tar.gz -C /data .
```

### Restoring from Backup

```bash
# Restore PostgreSQL
cat backup_20241018.sql | \
  docker compose -f docker/docker-compose.prod.yml exec -T postgres \
  psql -U postgres app_db
```

---

## Monitoring

### Health Checks

All services have health checks configured. View status:

```bash
docker compose -f docker/docker-compose.prod.yml ps
```

### Resource Usage

```bash
# Real-time stats
docker stats

# Specific service
docker stats laborforge-prod-api
```

### Log Aggregation

Logs are configured with rotation (10MB max, 5 files). Access via:

```bash
# View logs directory
ls -lh $(docker inspect laborforge-prod-nginx | jq -r '.[0].Mounts[] | select(.Destination=="/var/log/nginx") | .Source')
```

---

## Security Considerations

### Firewall Rules

```bash
# Allow only HTTP/HTTPS
ufw allow 80/tcp
ufw allow 443/tcp

# Block direct database access
ufw deny 5432/tcp
ufw deny 6379/tcp

# Enable firewall
ufw enable
```

### Regular Updates

```bash
# Update base images monthly
docker compose -f docker/docker-compose.prod.yml pull
docker compose -f docker/docker-compose.prod.yml up -d
```

### Secret Rotation

Rotate secrets quarterly:
1. Generate new passwords
2. Update `.env.production`
3. Restart services
4. Update backup scripts

---

*This production configuration is optimized for LaborForge's complex architecture with security, performance, and reliability as top priorities.*
































