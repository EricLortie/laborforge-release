# LaborForge Development Docker Compose

This is the development version of the LaborForge Docker Compose configuration with enhanced features for local development.

## Key Features

### 🔒 **Localhost-Only Access**
- All services bind to `127.0.0.1` only for security
- No external network exposure
- Safe for development environments

### 📊 **Resource Management**
- **PostgreSQL**: 1GB RAM, 1 CPU
- **Redis**: 512MB RAM, 0.5 CPU  
- **API**: 2GB RAM, 2 CPU
- **Frontend**: 3GB RAM, 1.5 CPU
- **Ollama**: 4GB RAM, 4 CPU (GPU support)
- **Vector DBs**: 1-2GB RAM, 1-2 CPU

### 🏥 **Health Checks**
- All services include comprehensive health checks
- Proper dependency management with health conditions
- Faster startup with health-based orchestration

### 🗄️ **Vector Database Profiles**
Choose one vector database at a time:

```bash
# ChromaDB (default)
docker compose -f docker-compose.dev.yml --profile vdb_chroma up -d

# Qdrant
docker compose -f docker-compose.dev.yml --profile vdb_qdrant up -d

# Milvus
docker compose -f docker-compose.dev.yml --profile vdb_milvus up -d
```

## Usage

### Basic Startup
```bash
# Start with ChromaDB (default)
docker compose -f docker-compose.dev.yml --profile vdb_chroma up -d

# Start with Qdrant
docker compose -f docker-compose.dev.yml --profile vdb_qdrant up -d

# Start with Milvus
docker compose -f docker-compose.dev.yml --profile vdb_milvus up -d
```

### Service Access
- **Frontend**: http://localhost:3000
- **API**: http://localhost:8000
- **Nginx Proxy**: http://localhost:8080
- **PostgreSQL**: localhost:5433
- **Redis**: localhost:6379
- **Ollama**: localhost:11435  # Updated to match development compose file

### Vector Database Ports
- **ChromaDB**: localhost:8001
- **Qdrant**: localhost:6333, 6334
- **Milvus**: localhost:19530, 9091

## Development Features

### 🔄 **Hot Reloading**
- Frontend: Vite dev server with hot reload
- API: File watching disabled for stability
- Volume mounts for live code changes

### 🧪 **Testing Support**
- `/tests` directory mounted to API container
- `/data` and `/logs` directories mounted
- Environment variables for development

### 🚀 **Performance Optimizations**
- Redis memory limits and LRU policy
- PostgreSQL connection pooling
- Ollama GPU support (if available)
- Frontend Node.js memory optimization

## Differences from Production

1. **Resource Limits**: Stricter memory and CPU limits
2. **Localhost Binding**: All services bound to 127.0.0.1
3. **Development Ports**: Different port mappings
4. **Health Checks**: More comprehensive health monitoring
5. **Profile System**: Vector database selection via profiles
6. **Volume Mounts**: Source code mounted for live development

## Troubleshooting

### Health Check Failures
- Check service logs: `docker compose -f docker-compose.dev.yml logs <service>`
- Verify port availability on host
- Check resource limits (memory/CPU)

### Vector Database Issues
- Ensure only one profile is active
- Check health check endpoints
- Verify volume permissions

### Performance Issues
- Monitor resource usage: `docker stats`
- Adjust memory/CPU limits in compose file
- Consider disabling unused services 