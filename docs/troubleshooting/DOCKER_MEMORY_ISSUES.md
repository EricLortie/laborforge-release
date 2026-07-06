# Docker Memory Issues - Troubleshooting Guide

## Problem
Docker containers fail to start with "unhealthy" status, particularly the API container. This typically occurs due to Docker memory exhaustion.

## Symptoms
```
Container laborforge-dev-api-1  Error
dependency failed to start: container laborforge-dev-api-1 is unhealthy
```

## Root Cause
Docker Desktop accumulates memory over time, and stopping/starting containers doesn't fully release allocated memory. This can lead to insufficient memory for new containers to start properly.

## Solutions

### ✅ Automatic Solution (Implemented)
The reset process now includes automatic Docker memory cleanup in **Step 2.5**:
- Prunes stopped containers
- Prunes unused networks  
- Prunes dangling images
- Prunes build cache
- Waits 5 seconds for Docker to stabilize

This should resolve most memory-related startup failures automatically.

### Manual Solution 1: Restart Docker Desktop
If the automatic cleanup isn't sufficient, manually restart Docker Desktop:

**Windows:**
1. Right-click Docker Desktop icon in system tray
2. Select "Quit Docker Desktop"
3. Wait 10 seconds
4. Start Docker Desktop again from Start Menu

**macOS:**
1. Click Docker icon in menu bar
2. Select "Quit Docker Desktop"
3. Wait 10 seconds
4. Open Docker from Applications folder

**Why this works:** Restarting Docker Desktop fully releases all accumulated memory and resets the Docker daemon.

### Manual Solution 2: Increase Docker Desktop Memory Allocation

**Windows & macOS:**
1. Open Docker Desktop
2. Click Settings/Preferences (gear icon)
3. Go to "Resources" → "Advanced"
4. Increase "Memory" slider:
   - **Minimum recommended**: 4 GB
   - **Recommended for LaborForge**: 6 GB
   - **Ideal for development**: 8 GB+
5. Click "Apply & Restart"

**Why this works:** More memory allows Docker to run more containers simultaneously and handle larger workloads.

### Manual Solution 3: Docker System Prune (Aggressive)
If you want to manually clean up Docker:

```bash
# Remove all stopped containers, unused networks, dangling images, and build cache
docker system prune -af

# Also remove unused volumes (WARNING: This will delete data!)
docker volume prune -f
```

**⚠️ Warning:** This will remove **all** unused Docker resources, not just LaborForge.

## Prevention

### 1. Regular Docker Maintenance
Run this periodically (safe, only removes unused resources):
```bash
docker system prune -f
```

### 2. Monitor Docker Resource Usage
Check current Docker disk/memory usage:
```bash
docker system df
```

Example output:
```
TYPE            TOTAL     ACTIVE    SIZE      RECLAIMABLE
Images          15        5         2.5GB     1.8GB (72%)
Containers      12        8         1.2GB     400MB (33%)
Local Volumes   8         3         500MB     200MB (40%)
Build Cache     45        0         3.2GB     3.2GB (100%)
```

### 3. Configure Docker Desktop Memory Limits
Set appropriate memory limits based on your system:
- **8 GB System RAM**: Allocate 2-3 GB to Docker
- **16 GB System RAM**: Allocate 4-6 GB to Docker
- **32 GB+ System RAM**: Allocate 8-12 GB to Docker

## Integration with Reset Process

The optimized reset now includes automatic cleanup:

```
Step 1: Stopping all containers
Step 2: Clearing all volumes
Step 2.5: Cleaning up Docker memory and resources  ← NEW
  - Pruning stopped containers...
  - Pruning unused networks...
  - Pruning dangling images...
  - Pruning build cache...
  - Waiting for Docker to stabilize...
Step 3: Starting all services
```

This happens automatically during every reset and should prevent most memory-related failures.

## When to Contact Support

If you continue to experience startup failures after:
1. ✅ Automatic cleanup runs (Step 2.5)
2. ✅ Manual Docker Desktop restart
3. ✅ Increased Docker memory allocation to 6+ GB
4. ✅ Manual system prune

Then there may be a different underlying issue. Check:
- Container logs: `docker logs laborforge-dev-api-1`
- System resources: Task Manager (Windows) or Activity Monitor (macOS)
- Docker Desktop logs: Settings → Troubleshoot → View logs