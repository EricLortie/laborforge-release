# Docker Setup Guide

## Overview

LaborForge uses Docker Compose to orchestrate multiple services including the API, frontend, database, and vector databases.

**Related:** Frontend dev URLs, Vite `fs.allow`, dual config files, and host-vs-container pitfalls are summarized in [Dev environment and Vite audit](./DEV_ENVIRONMENT_AND_VITE_AUDIT.md).

## Services

### Core Services
- **API**: FastAPI backend service
- **Frontend**: React/TypeScript frontend
- **PostgreSQL**: Primary database
- **Redis**: Caching and session storage
- **Nginx**: Reverse proxy

### Vector Database Services
- **ChromaDB**: Vector database for embeddings
- **Qdrant**: Alternative vector database
- **Milvus**: Enterprise-grade vector database

### Local LLM
- **Ollama**: Local LLM service

## Memory Allocation Fix

### Problem
The API service was experiencing memory allocation errors with the `watchfiles` library used for hot-reloading:
```
_rust_notify.WatchfilesRustInternalError: error in underlying watcher: Cannot allocate memory (os error 12)
```

### Solution
1. **Memory Limits**: Added resource limits to the API service
2. **File Watcher Configuration**: Added environment variables to control file watching behavior
3. **Reload Control**: Made hot-reloading configurable via `ENABLE_RELOAD` environment variable

### Configuration Files

#### Production (Default)
- **File**: `docker/docker-compose.yml`
- **Reload**: Disabled (`ENABLE_RELOAD=false`)
- **Memory**: 2GB limit, 512MB reservation
- **File Watching**: Optimized settings to prevent memory issues

#### Development
- **File**: `docker/docker-compose.dev.yml`
- **Reload**: Enabled (`ENABLE_RELOAD=true`)
- **Memory**: 4GB limit, 1GB reservation
- **Source Mounting**: Full source code mounted for hot reloading

## Usage

### Production Mode (Default)
```bash
# Start all services
docker-compose -f docker/docker-compose.yml up -d

# Rebuild and restart
docker-compose -f docker/docker-compose.yml build api
docker-compose -f docker/docker-compose.yml up -d
```

### Development Mode
```bash
# Start with hot reloading enabled
docker-compose -f docker/docker-compose.dev.yml up -d

# Rebuild and restart
docker-compose -f docker/docker-compose.dev.yml build api
docker-compose -f docker/docker-compose.dev.yml up -d
```

## Environment Variables

### API Service
- `ENABLE_RELOAD`: Controls hot-reloading (true/false)
- `WATCHFILES_FORCE_POLLING`: Forces polling instead of native file watching
- `WATCHFILES_IGNORE_PERMISSIONS`: Ignores permission issues with file watching

### Database
- `DATABASE_URL`: PostgreSQL connection string
- `REDIS_URL`: Redis connection string

### Vector Databases
- `VECTOR_DB_DEFAULT_PROVIDER`: Default vector database provider
- `VECTOR_DB_CHROMA_HOST`: ChromaDB host URL
- `VECTOR_DB_QDRANT_HOST`: Qdrant host URL

## Troubleshooting

### Memory Issues
If you encounter memory allocation errors:
1. Use the production configuration (default)
2. Increase memory limits in docker-compose.yml
3. Disable reload with `ENABLE_RELOAD=false`

### File Watching Issues
If file watching causes problems:
1. Set `WATCHFILES_FORCE_POLLING=true`
2. Set `WATCHFILES_IGNORE_PERMISSIONS=true`
3. Use production mode without reload

### Container Startup Issues
1. Check logs: `docker logs laborforge_api`
2. Verify all services are running: `docker-compose ps`
3. Restart specific service: `docker-compose restart api` 