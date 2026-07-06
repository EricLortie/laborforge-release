# LaborForge Launcher Optimization Guide

## Overview

The LaborForge launcher has been optimized to address the 45+ minute reset time issue. This guide explains the optimizations and how to use them effectively.

## Key Performance Issues Identified

### 1. System Resource Check Bottleneck (6+ minutes)
- **Problem**: `docker system df` command times out after 15 seconds but blocks the process
- **Impact**: Major contributor to slow reset times
- **Solution**: Skip with `--skip-resource-check` and `--no-docker-df` flags

### 2. Sequential Service Startup (15-20 minutes)
- **Problem**: Services start one by one with health checks between each
- **Impact**: Unnecessary waiting time
- **Solution**: Use `--light-mode` for faster startup

### 3. Heavy Vector DB Services (5-10 minutes)
- **Problem**: Qdrant and Ollama started unnecessarily for basic functionality
- **Impact**: Additional startup time and resource usage
- **Solution**: Only start when specifically needed with `--vector-deps`

### 4. Excessive Health Checks
- **Problem**: Multiple health check cycles with long timeouts
- **Impact**: Slower service startup
- **Solution**: Optimized health check intervals and timeouts

### 5. Unnecessary Docker Operations
- **Problem**: Disk usage checks and environment logging
- **Impact**: Slower cleanup and preparation
- **Solution**: Skip with `--skip-docker-env-log` and `--no-docker-df`

## New Launcher Features

### Fast Reset Option
The launcher now offers a "Fast Reset" option that automatically applies all optimizations:

```bash
python -m installer reset --no-interactive --test-data --light-mode --no-slowdowns --skip-docker-env-log --skip-csv-validation
```

**Critical Note**: The `--no-interactive` flag is essential - without it, the CLI ignores all other flags and goes into interactive mode, defeating the purpose of the optimization.

**Expected Time**: 5-15 minutes instead of 45+ minutes

### Troubleshooting Menu
New option 9 provides comprehensive troubleshooting tools:

1. **Diagnose Reset Performance Issues** - Identifies specific bottlenecks
2. **Show Docker Performance Analysis** - Detailed Docker performance metrics
3. **Check System Resource Bottlenecks** - System-level performance analysis
4. **Optimize Docker Configuration** - Configuration recommendations
5. **Show Reset Time Breakdown** - Detailed time analysis and optimization tips

### Performance Status Indicator
The main menu now shows real-time Docker performance status to help identify issues before they occur.

## Optimization Flags Reference

| Flag | Description | Time Saved |
|------|-------------|------------|
| `--light-mode` | Faster startup, fewer services | 5-10 minutes |
| `--no-slowdowns` | Skip operations that slow down the process | 5-15 minutes |
| `--skip-docker-env-log` | Skip environment logging | 1-2 minutes |
| `--skip-csv-validation` | Skip CSV validation for faster reset | 1-3 minutes |
| `--no-docker-df` | Skip Docker disk usage operations | 3-5 minutes |
| `--skip-resource-check` | Skip system resource checks | 3-6 minutes |
| `--backend-only` | Skip frontend services | 3-5 minutes |

**Note**: `--no-slowdowns` automatically disables docker cleanup and verbose output.

## Usage Recommendations

### For Routine Resets
Use the **Fast Reset** option (option 1 in reset menu):
- Automatically applies all optimizations
- Skips unnecessary checks and services
- Completes in 5-15 minutes
- Suitable for development and testing

### For Production/Validation Resets
Use the **Standard Reset** option (option 2 in reset menu):
- Full validation and checks
- May take 30-60 minutes
- Use when you need complete system validation
- Recommended for production deployments

### When to Use Vector Dependencies
Only enable `--vector-deps` when you specifically need:
- Qdrant vector database
- Ollama local LLM support
- Vector similarity search functionality

For basic API and database functionality, leave this disabled.

## Performance Monitoring

### Docker Desktop Settings
- **Memory**: Allocate 8GB+ for optimal performance
- **Disk Image Size**: Set to 100GB+ to avoid space issues
- **WSL 2 Backend**: Enable on Windows for better performance
- **Unnecessary Features**: Disable Kubernetes, etc.

### System Optimization
- Close unnecessary applications during reset
- Ensure >10GB free disk space
- Restart Docker Desktop before major operations
- Use SSD storage when possible

### Performance Indicators
- **Good**: Docker response <1 second
- **Warning**: Docker response 1-3 seconds
- **Critical**: Docker response >3 seconds or timeouts

## Troubleshooting Common Issues

### Docker Not Responding
```bash
# Restart Docker Desktop
# Check Windows Task Manager for resource usage
# Ensure adequate free disk space
```

### Slow Docker Operations
```bash
# Use --no-docker-df flag
# Skip resource checks with --skip-resource-check
# Restart Docker Desktop
```

### Health Check Timeouts
```bash
# Increase health check timeout in configuration
# Check container logs for specific issues
# Use --light-mode for faster startup
```

## Command Line Examples

### Fast Reset with Development Seeding (Recommended)
```bash
python -m installer reset --no-interactive --light-mode --no-slowdowns --skip-docker-env-log --skip-csv-validation --no-docker-df --skip-resource-check --seeding-strategy development
```

### Fast Reset with Production Seeding
```bash
python -m installer reset --no-interactive --light-mode --no-slowdowns --skip-docker-env-log --skip-csv-validation --no-docker-df --skip-resource-check --seeding-strategy production
```

### Fast Reset with Minimal Seeding
```bash
python -m installer reset --no-interactive --light-mode --no-slowdowns --skip-docker-env-log --skip-csv-validation --no-docker-df --skip-resource-check --seeding-strategy minimal
```

### Fast Reset with Custom Ecosystem Selection
```bash
python -m installer reset --no-interactive --light-mode --no-slowdowns --skip-docker-env-log --skip-csv-validation --no-docker-df --skip-resource-check --seeding-strategy custom --include-admin-ecosystem true --include-main-ecosystem true --include-additional-ecosystems true
```

### Backend-Only Fast Reset
```bash
python -m installer reset --no-interactive --backend-only --light-mode --no-slowdowns --skip-docker-env-log --skip-csv-validation --no-docker-df --skip-resource-check
```

### Full Reset (When Needed)
```bash
python -m installer reset --test-data --vector-deps --heavy-mode
```

## Expected Performance Improvements

| Operation | Before | After | Improvement |
|-----------|--------|-------|-------------|
| Fast Reset | N/A | 5-15 min | New option |
| Standard Reset | 45+ min | 30-60 min | 15-30 min saved |
| Light Mode | 15-20 min | 3-8 min | 7-17 min saved |
| No Slowdowns | 5-10 min | 1-3 min | 4-7 min saved |
| Skip CSV Validation | 2-5 min | 1-2 min | 1-3 min saved |
| Skip Docker Env Log | 1-2 min | 30 sec | 30-90 sec saved |
| No Docker DF | 3-5 min | 30 sec | 2.5-4.5 min saved |
| Skip Resource Check | 3-6 min | 30 sec | 2.5-5.5 min saved |

## Best Practices

1. **Always use Fast Reset for routine operations**
2. **Monitor Docker performance before major operations**
3. **Restart Docker Desktop if performance degrades**
4. **Use troubleshooting menu to diagnose issues**
5. **Only enable vector dependencies when needed**
6. **Keep adequate free disk space**
7. **Close unnecessary applications during reset**

## Support

If you continue to experience performance issues:
1. Use the troubleshooting menu (option 9)
2. Check Docker Desktop resource allocation
3. Restart Docker Desktop
4. Ensure adequate system resources
5. Consider using backend-only mode for faster operations 

## Recent Fixes

### Database Reset Issue (Fixed)
- **Problem**: Database tables were persisting between resets, causing migration failures
- **Root Cause**: Database reset logic was not completely clearing existing schema, and active connections prevented database drops
- **Solution**: 
  - **Multiple reset approaches**: Tries `DROP DATABASE WITH (FORCE)` first, then falls back to schema operations
  - **Connection termination**: Actively terminates any remaining database connections before reset
  - **Retry mechanism**: Automatically retries failed database resets up to 3 times
  - **Enhanced verification**: Double-checks that database is truly empty before proceeding
  - **Enhanced volume cleanup**: Added timeouts to prevent cleanup operations from hanging
- **Result**: Database now properly resets to clean state every time, with automatic retry on failures

### Performance Optimizations (Working)
- ✅ System resource checks skipped (3-6 minutes saved)
- ✅ Docker disk usage operations skipped (3-5 minutes saved)
- ✅ CSV validation skipped (1-3 minutes saved)
- ✅ Docker environment logging skipped (1-2 minutes saved)
- ✅ Frontend health checks skipped in fast mode (2-3 minutes saved)
- ✅ Reduced service wait times in fast mode (10 seconds saved) 

## Cleanup Options

### Safe Cleanup (Default - Recommended)
- **What it does**: Only affects LaborForge volumes and containers
- **Safety**: Won't interfere with other Docker projects on your system
- **Use case**: Routine resets, development environments, shared systems
- **Command**: `--no-aggressive-cleanup` (default)

### Aggressive Cleanup (Use with Caution)
- **What it does**: Removes ALL unused Docker resources (volumes, containers, images, networks)
- **Safety**: ⚠️ **WARNING**: Can affect other Docker projects on your system
- **Use case**: Complete system cleanup, dedicated development machines, troubleshooting
- **Command**: `--aggressive-cleanup`

### When to Use Each

| Scenario | Recommended Option | Why |
|----------|-------------------|-----|
| Routine development | Safe cleanup | Fast, safe, won't break other projects |
| Troubleshooting | Aggressive cleanup | Ensures complete cleanup of all Docker state |
| Shared system | Safe cleanup | Protects other users' projects |
| Dedicated dev machine | Aggressive cleanup | Maximum cleanup, faster resets |
| Production-like testing | Safe cleanup | Mimics production constraints | 

## Seeding Strategies

### Development (Default - Recommended)
- **What gets seeded**: All available ecosystems + test data
- **Ecosystems**: admin, laborforge, sonder-uncertainly, hipster-energy-club, system, tests
- **Use case**: Full development environment, testing all features
- **Command**: `--seeding-strategy development`

### Production
- **What gets seeded**: Only required ecosystems (admin + main brand)
- **Ecosystems**: admin, laborforge
- **Use case**: Production deployment, minimal data
- **Command**: `--seeding-strategy production`

### Minimal
- **What gets seeded**: Only required ecosystems, no test data
- **Ecosystems**: admin, laborforge
- **Use case**: Clean development environment, no test clutter
- **Command**: `--seeding-strategy minimal`

### Custom
- **What gets seeded**: User-selected ecosystems
- **Ecosystems**: Choose from available options
- **Use case**: Specific development needs, selective testing
- **Command**: `--seeding-strategy custom --include-admin-ecosystem true --include-main-ecosystem true --include-additional-ecosystems false`

### Ecosystem Requirements

| Ecosystem | Required | Purpose | Contents |
|-----------|----------|---------|----------|
| **admin** | ✅ Always | System defaults, technical configuration | System prompts, default tools, admin users |
| **laborforge** | ✅ Always | Main brand, core functionality | Brand configuration, main agents, user setup |
| **sonder-uncertainly** | ❌ Optional | Additional ecosystem | Uncertain Eric, specialized agents |
| **hipster-energy-club** | ❌ Optional | Additional ecosystem | Hipster Energy, specialized agents |
| **system** | ❌ Optional | System-level data | System configuration, global settings |
| **tests** | ❌ Optional | Test data | Test scenarios, validation data | 