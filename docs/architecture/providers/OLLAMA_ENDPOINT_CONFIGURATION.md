# Ollama Endpoint Configuration

**Last Updated**: 2025-11-12  
**Status**: ✅ Standardized across all provider code

---

## Overview

This document explains how Ollama endpoint configuration works in LaborForge, ensuring consistent behavior across all environments (host, Docker containers, API workers, Celery workers).

---

## Configuration Priority (Cascading)

Ollama endpoints are resolved using a **3-tier cascading configuration**:

### 1. **Explicit Parameter** (Highest Priority)
```python
client = Client(endpoint="http://custom-host:11434")
```

### 2. **Environment Variable Override**
```bash
export OLLAMA_ENDPOINT="http://ollama-server:11434"
```

or in `.env`:
```
OLLAMA_ENDPOINT=http://host.docker.internal:11434
```

### 3. **Docker-Aware Default** (Fallback)
```python
# Default: http://host.docker.internal:11434
```

This default works in:
- ✅ Docker containers (API, workers, celery-beat)
- ✅ Host machine (Docker Desktop resolves `host.docker.internal`)
- ✅ All platforms (Windows, macOS, Linux with Docker)

---

## Why `host.docker.internal:11434`?

### **The Problem with `localhost:11434`**

- **In API container**: `localhost` = API container ❌ (Ollama not there)
- **In worker container**: `localhost` = worker container ❌ (Ollama not there)
- **On host machine**: `localhost` = host ✅ (Ollama is here)

### **The Solution: `host.docker.internal`**

Docker provides a **special DNS name** that containers can use to reach the host:

- **In API container**: `host.docker.internal` = host machine ✅
- **In worker container**: `host.docker.internal` = host machine ✅
- **On host machine**: `host.docker.internal` = localhost ✅ (Docker Desktop)

---

## Implementation

### **Files Updated (2025-11-12)**

#### 1. `modules/providers/ollama.py`
```python
class Client(BaseLLMClient):
    def __init__(self, endpoint: str = None, ...):
        # Cascading resolution
        if endpoint is None:
            endpoint = os.getenv("OLLAMA_ENDPOINT", "http://host.docker.internal:11434")
        
        self.endpoint = endpoint.rstrip('/')
```

#### 2. `modules/providers/setup.py`
```python
class OllamaSetup:
    def __init__(self, endpoint: str = None):
        if endpoint is None:
            endpoint = os.getenv("OLLAMA_ENDPOINT", "http://host.docker.internal:11434")
        
        self.endpoint = endpoint.rstrip('/')

def setup_ollama_embedding(model_name: str = None, endpoint: str = None) -> bool:
    setup = OllamaSetup(endpoint)  # Uses cascading config
    return setup.setup_embedding_model(model_name)
```

#### 3. `modules/providers/vector/base.py` (Already Correct)
```python
endpoint = provider_config.get('config_data', {}).get('base_url', 'http://host.docker.internal:11434')
```

#### 4. `modules/providers/litellm_unified.py` (Already Correct)
```python
base_url = litellm_params.get("api_base", "http://host.docker.internal:11434")
```

---

## Environment Configuration

### **Docker Compose (Workers)**

`docker/docker-compose.dev.yml`:

```yaml
worker:
  env_file:
    - .env  # Load all environment variables
  environment:
    - OLLAMA_ENDPOINT=${OLLAMA_ENDPOINT:-http://host.docker.internal:11434}
```

### **Local Development**

For local development outside Docker:

```bash
# .env
OLLAMA_ENDPOINT=http://localhost:11434
```

### **Custom Ollama Container**

If running Ollama in a Docker container:

```yaml
services:
  ollama:
    image: ollama/ollama
    ports:
      - "11434:11434"
    networks: [laborforge_network]

  worker:
    environment:
      - OLLAMA_ENDPOINT=http://ollama:11434  # Use service name
```

---

## Testing

### **Verify Ollama Connection from Worker**

```bash
# Shell into worker container
docker exec -it worker-1 bash

# Test connection
curl http://host.docker.internal:11434/api/tags

# Or use Python
python -c "
import requests
print(requests.get('http://host.docker.internal:11434/api/tags').json())
"
```

### **Test Embedding Dimension Detection**

```bash
# Trigger a RAG task
curl -X POST https://laborforge.local:8081/api/content/upload \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@test.txt"

# Check worker logs
docker logs -f worker-1 | grep "OLLAMA"
```

---

## Troubleshooting

### **Issue**: `Connection refused on localhost:11434`

**Cause**: Old code using `localhost` instead of `host.docker.internal`

**Fix**: Restart workers to pick up new code:
```bash
docker compose -f docker/docker-compose.dev.yml restart worker celery-beat
```

### **Issue**: `Connection refused on host.docker.internal:11434`

**Cause**: Ollama not running on host

**Fix**: 
1. Start Ollama: `ollama serve`
2. Or use environment override: `OLLAMA_ENDPOINT=http://actual-host:11434`

### **Issue**: Workers don't see environment variables

**Cause**: Missing `env_file: - .env` in worker service

**Fix**: Already fixed in `docker-compose.dev.yml` (2025-11-12)

---

## Best Practices

1. ✅ **Never hardcode `localhost:11434`** in provider code
2. ✅ **Always use cascading configuration** (parameter → env → default)
3. ✅ **Use `host.docker.internal:11434`** as Docker-aware default
4. ✅ **Load `.env` file** in all Docker services (API, workers, beat)
5. ✅ **Test in worker containers**, not just API container

---

## References

- Docker DNS: https://docs.docker.com/desktop/networking/#i-want-to-connect-from-a-container-to-a-service-on-the-host
- Cascading Config: `modules/cascading_config.py`
- Provider Pattern: `docs/architecture/providers/`

