# Intelligent Docker Memory Management

## Overview

LaborForge implements an intelligent, proactive Docker memory management system that monitors, analyzes, and optimizes Docker memory usage using graduated response strategies based on industry best practices.

**Instead of blindly restarting Docker**, the system:
- Analyzes actual memory pressure and trends
- Uses graduated, minimal intervention strategies
- Provides transparency about decision making
- Reports effectiveness metrics
- Only restarts Docker when truly critical

## Architecture

### Components

```
┌─────────────────────────────────────────────────────────────┐
│                 ResetOrchestrator                           │
│  (Coordinates cleanup during system resets)                 │
└────────────────────┬────────────────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────────────────┐
│            DockerMemoryManager                              │
│  • Memory monitoring & analysis                             │
│  • Graduated response strategies                            │
│  • Trend detection & prediction                             │
│  • Effectiveness measurement                                │
└─────┬─────────────┬─────────────┬────────────────────────┬──┘
      │             │             │                        │
      ▼             ▼             ▼                        ▼
 System Memory  Docker Stats  Trend Analysis  Strategy Execution
   (Windows/    (Container   (Growth rates,    (Graduated
    Mac/Linux)   metrics)     fragmentation)    responses)
```

### Data Flow

1. **Pre-Cleanup Analysis**
   ```
   Collect Metrics → Analyze Trends → Determine Pressure → Recommend Strategy
   ```

2. **Strategy Execution**
   ```
   Explain Choice → Execute Cleanup → Monitor Progress
   ```

3. **Post-Cleanup Verification**
   ```
   Collect New Metrics → Compare Before/After → Report Effectiveness
   ```

## Memory Pressure Levels

The system uses five graduated pressure levels:

| Level | Threshold | Action | Description |
|-------|-----------|--------|-------------|
| **HEALTHY** | < 60% | None | Memory usage is optimal |
| **MODERATE** | 60-75% | Light prune if growing | Approaching limits |
| **HIGH** | 75-85% | Aggressive prune | Cleanup needed |
| **CRITICAL** | 85-95% | Restart containers | Serious pressure |
| **EMERGENCY** | > 95% | Restart Docker | Immediate action required |

## Cleanup Strategies

### 1. NONE
**When**: Memory is healthy (< 60%)
**Action**: No cleanup needed
**Duration**: Instant
**Disruption**: None

### 2. LIGHT_PRUNE
**When**: Moderate pressure (60-75%) with growth
**Actions**:
- Remove stopped containers
- Remove dangling images

**Duration**: 30-60 seconds
**Disruption**: Minimal (only unused resources)

### 3. AGGRESSIVE_PRUNE
**When**: High pressure (75-85%)
**Actions**:
- Remove stopped containers
- Remove all unused images
- Remove unused networks
- Clear build cache

**Duration**: 60-120 seconds
**Disruption**: Low (cleans all unused)

### 4. COMPACT_IMAGES
**When**: High fragmentation detected
**Actions**:
- Optimize image layers
- Rebuild images for compaction
- Remove duplicate layers

**Duration**: 2-5 minutes
**Disruption**: Moderate (rebuilds images)

### 5. RESTART_CONTAINERS
**When**: Critical pressure with high fragmentation
**Actions**:
- Identify memory-intensive containers (>500MB)
- Gracefully restart them
- Release fragmented memory

**Duration**: 1-3 minutes
**Disruption**: Moderate (service interruption)

### 6. RESTART_DOCKER
**When**: Emergency (>95%) or critical failures
**Actions**:
- Stop Docker Desktop/daemon
- Wait for complete shutdown
- Start Docker fresh
- Wait for services to be ready

**Duration**: 30-60 seconds
**Disruption**: High (all containers restart)

## Intelligent Decision Making

### Factors Considered

1. **Current Memory Usage**
   - System memory percentage
   - Available memory
   - Docker daemon memory

2. **Memory Trends**
   - Growth rate (MB/minute)
   - Historical patterns
   - Acceleration/deceleration

3. **Fragmentation**
   - Number of small containers
   - Memory allocation patterns
   - Wasted space between allocations

4. **Container Behavior**
   - Per-container usage
   - Memory limit compliance
   - OOM kill history

### Decision Algorithm

```python
def determine_strategy(metrics):
    pressure = metrics.pressure_level
    growth = metrics.memory_growth_rate
    fragmentation = metrics.fragmentation_score
    
    if pressure == EMERGENCY:
        return RESTART_DOCKER
    
    if pressure == CRITICAL:
        if fragmentation > 0.7:
            return RESTART_CONTAINERS
        else:
            return AGGRESSIVE_PRUNE
    
    if pressure == HIGH:
        if growth > 50 MB/min:
            return AGGRESSIVE_PRUNE
        else:
            return LIGHT_PRUNE
    
    if pressure == MODERATE:
        if growth > 50 MB/min:
            return LIGHT_PRUNE
        else:
            return NONE
    
    return NONE  # HEALTHY
```

## Metrics Collection

### System Memory

**Windows**:
```powershell
wmic OS get FreePhysicalMemory,TotalVisibleMemorySize /Value
```

**Linux**:
```bash
/proc/meminfo (MemTotal, MemAvailable)
```

**macOS**:
```bash
vm_stat
```

### Docker Stats

```bash
docker stats --no-stream --format "json"
# Per container: memory usage, limit, percent
```

### Container Counts

```bash
docker ps -a -q  # Total
docker ps -q     # Running
```

## Usage

### Automatic (During Reset)

The memory manager automatically runs during system resets:

```bash
python -m installer reset --no-interactive --test-data
```

The system will:
1. Analyze memory state
2. Choose optimal strategy
3. Execute cleanup
4. Report effectiveness

### Manual Override

Force Docker restart regardless of analysis:

```bash
python -m installer reset --restart-docker
```

This overrides the intelligent decision and forces `RESTART_DOCKER` strategy.

### Programmatic Usage

```python
from scripts.reset.docker_memory_manager import DockerMemoryManager

# Create manager
manager = DockerMemoryManager()

# Analyze current state
metrics = manager.analyze_memory_state()

print(f"Memory: {metrics.memory_percent:.1f}%")
print(f"Pressure: {metrics.pressure_level.value}")
print(f"Recommended: {metrics.recommended_strategy.value}")

# Execute recommended strategy
success = manager.execute_strategy(metrics.recommended_strategy)
```

## Example Output

### Healthy System (No Action)

```
======================================================================
INTELLIGENT DOCKER MEMORY MANAGEMENT
======================================================================
Phase 1: Analyzing memory state...
Docker Memory Analysis
======================================================================
System Memory: 3.1GB / 6.6GB (47.2%)
Containers: 8 running, 8 total
Pressure Level: healthy
Recommended Strategy: none

Phase 2: Executing strategy: none
  → Memory usage is healthy. No cleanup needed at this time.

No memory cleanup action required
======================================================================
Docker memory management completed
======================================================================
```

### Moderate Pressure (Light Cleanup)

```
======================================================================
INTELLIGENT DOCKER MEMORY MANAGEMENT
======================================================================
Phase 1: Analyzing memory state...
Docker Memory Analysis
======================================================================
System Memory: 4.2GB / 6.6GB (63.7%)
Containers: 8 running, 8 total
Pressure Level: moderate
Memory Growth Rate: 45.2 MB/min
Recommended Strategy: light_prune

Top Memory Consumers:
  1. api: 890.3MB (29.7%)
  2. frontend: 654.1MB (21.8%)
  3. voice: 412.8MB (13.8%)
  4. chroma: 301.2MB (10.0%)
  5. postgres: 187.5MB (6.3%)

Phase 2: Executing strategy: light_prune
  → Memory usage is at 63.7% (moderate pressure).
     Light pruning will remove stopped containers and dangling images.
  → Memory growth rate: +45.2 MB/minute
Executing light Docker prune...
Light prune completed successfully

Phase 3: Verifying memory cleanup effectiveness...
Docker Memory Analysis
======================================================================
System Memory: 3.9GB / 6.6GB (58.4%)
Containers: 8 running, 8 total
Pressure Level: healthy

  Results:
    Memory freed: 347.2 MB
    Usage before: 63.7%
    Usage after:  58.4%
    Improvement:  -5.3%
    ✓ Cleanup was moderately effective
    Pressure level: moderate → healthy
======================================================================
Docker memory management completed
======================================================================
```

### Critical Pressure (Container Restart)

```
======================================================================
INTELLIGENT DOCKER MEMORY MANAGEMENT
======================================================================
Phase 1: Analyzing memory state...
Docker Memory Analysis
======================================================================
System Memory: 5.8GB / 6.6GB (87.9%)
Containers: 8 running, 8 total
Pressure Level: critical
Memory Growth Rate: 78.3 MB/min
Fragmentation Score: 0.82
Recommended Strategy: restart_containers

Top Memory Consumers:
  1. api: 1.2GB (40.1%)
  2. frontend: 987.3MB (33.0%)
  3. voice: 654.9MB (21.9%)

Phase 2: Executing strategy: restart_containers
  → Memory usage is at 87.9% with high fragmentation.
     Restarting memory-intensive containers to release fragmented memory.
  → Memory growth rate: +78.3 MB/minute
Restarting memory-hungry containers...
Restarting container: api
Restarting container: frontend
Container restarts completed

Phase 3: Verifying memory cleanup effectiveness...
  Results:
    Memory freed: 1247.8 MB
    Usage before: 87.9%
    Usage after:  69.2%
    Improvement:  -18.7%
    ✓ Cleanup was highly effective!
    Pressure level: critical → moderate
======================================================================
Docker memory management completed
======================================================================
```

## Best Practices Implemented

### ✅ Container Memory Limits

All containers have memory limits defined in `docker-compose.dev.yml`:

```yaml
services:
  postgres:
    mem_limit: 256m
    cpus: "0.25"
  
  redis:
    mem_limit: 128m
    cpus: "0.25"
    command: redis-server --maxmemory 128mb --maxmemory-policy allkeys-lru
  
  api:
    mem_limit: 3g
    cpus: "1.5"
  
  frontend:
    mem_limit: 2.5g
    cpus: "1.0"
    environment:
      NODE_OPTIONS: --max-old-space-size=2048
```

### ✅ Monitoring and Alerting

- Real-time memory tracking
- Growth rate monitoring
- Threshold-based alerts
- Top consumer identification

### ✅ Graduated Responses

- Minimal intervention first
- Escalate only when needed
- Preserve service availability
- Measure effectiveness

### ✅ Trend Analysis

- Historical data (last 100 measurements)
- Growth rate calculation
- Fragmentation detection
- Predictive cleanup

### ✅ Platform Awareness

- Windows: WMIC queries, Docker Desktop process
- macOS: vm_stat, Docker.app process
- Linux: /proc/meminfo, dockerd process

## Troubleshooting

### Memory Still Growing After Cleanup

**Possible Causes**:
- Application memory leaks
- Insufficient container limits
- Database query issues
- Cache accumulation

**Solutions**:
1. Check application logs for memory leaks
2. Profile application code
3. Review container memory limits
4. Optimize database queries
5. Implement cache eviction policies

### Cleanup Not Effective

**Possible Causes**:
- Active workload using memory
- Legitimate memory requirements
- Insufficient cleanup strategy

**Solutions**:
1. Check if system is under load
2. Review if memory usage is legitimate
3. Use `--restart-docker` to force full cleanup
4. Consider increasing system RAM

### Frequent Docker Restarts

**Possible Causes**:
- Undersized system
- Memory-hungry applications
- Insufficient container limits

**Solutions**:
1. Increase system RAM allocation
2. Optimize application memory usage
3. Adjust container memory limits
4. Review Docker Desktop settings

## Configuration

### Memory Thresholds

Adjust in `scripts/reset/docker_memory_manager.py`:

```python
THRESHOLDS = {
    MemoryPressureLevel.HEALTHY: 60,    # < 60%
    MemoryPressureLevel.MODERATE: 75,   # 60-75%
    MemoryPressureLevel.HIGH: 85,       # 75-85%
    MemoryPressureLevel.CRITICAL: 95,   # 85-95%
    MemoryPressureLevel.EMERGENCY: 98,  # > 95%
}
```

### Growth Rate Alarm

Adjust sensitivity:

```python
MEMORY_GROWTH_ALARM_RATE = 50  # MB/minute
```

### History Size

Adjust trend analysis window:

```python
max_history_size = 100  # measurements
```

## Performance Impact

| Strategy | Duration | CPU Usage | Disk I/O | Network | Disruption |
|----------|----------|-----------|----------|---------|------------|
| NONE | < 1s | Minimal | None | None | None |
| LIGHT_PRUNE | 30-60s | Low | Low | None | Minimal |
| AGGRESSIVE_PRUNE | 60-120s | Medium | Medium | None | Low |
| COMPACT_IMAGES | 2-5m | High | High | None | Moderate |
| RESTART_CONTAINERS | 1-3m | Medium | Low | Low | Moderate |
| RESTART_DOCKER | 30-60s | Medium | Low | Medium | High |

## Related Documentation

- [Docker Resource Constraints](https://docs.docker.com/config/containers/resource_constraints/)
- [Docker Memory Management](https://docs.docker.com/config/containers/resource_constraints/#memory)
- [Docker Stats](https://docs.docker.com/engine/reference/commandline/stats/)
- [Container Memory Limits](https://docs.docker.com/compose/compose-file/deploy/#resources)

## Future Enhancements

- [ ] Persistent metrics storage for long-term analysis
- [ ] Web dashboard for real-time monitoring
- [ ] Alerting integration (email, Slack, etc.)
- [ ] Machine learning for predictive cleanup
- [ ] Container-specific memory profiling
- [ ] Automated memory leak detection
- [ ] Integration with Kubernetes resource quotas
- [ ] Memory optimization recommendations

## Conclusion

The intelligent Docker memory management system provides:

✅ **Proactive monitoring** instead of reactive restarts  
✅ **Graduated responses** instead of heavy-handed solutions  
✅ **Transparency** about decision making and effectiveness  
✅ **Best practices** from Docker documentation  
✅ **Minimal disruption** to running services  
✅ **Measurable results** with before/after metrics  

This replaces the need for manual Docker restarts with an intelligent, automated system that makes smart decisions based on actual memory state and trends.



