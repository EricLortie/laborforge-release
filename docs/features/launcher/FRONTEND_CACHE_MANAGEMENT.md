# Frontend Cache Management in Launcher

## Overview
The launcher now includes a dedicated command for clearing the Vite dev server cache, providing a faster alternative to full container rebuilds when dealing with frontend caching issues.

## Access Path
```
Main Menu → 10. Docker Management → 11. Clear Frontend Cache (Vite)
```

## What It Does

### Cache Removal
- Removes `node_modules/.vite` directory from frontend container
- Preserves `node_modules` and all installed packages
- Only clears Vite's compiled module cache

### Smart Container Handling
- **Running Container**: Uses `docker compose exec -T frontend rm -rf node_modules/.vite`
- **Stopped Container**: Uses `docker compose run --rm frontend rm -rf node_modules/.vite`
- Automatically detects container state

### Post-Clear Actions
- Offers to restart frontend container (if running)
- Offers to start frontend container (if stopped)
- Provides clear next steps for the user

## When to Use

### Primary Use Cases
1. **Component styles are cached** - New styles not appearing
2. **Frontend changes not visible** - After rebuild, changes still don't show
3. **Browser hard refresh insufficient** - `Ctrl+Shift+R` doesn't help
4. **React component caching** - Component updates not rendering

### Not Needed For
- First-time setup
- Normal development workflow
- Backend/API changes
- Database changes

## Comparison with Other Options

### Cache Clear vs. Rebuild vs. Docker Cleanup

| Operation | Time | What It Clears | When to Use |
|-----------|------|----------------|-------------|
| **Clear Frontend Cache** | ~30 seconds | Vite cache only | Component/style caching issues |
| **Rebuild Frontend** | 2-3 minutes | Full container rebuild | Dependency changes, major updates |
| **Docker Cleanup** | 1-5 minutes | All unused Docker resources | Disk space issues, orphaned containers |

## Workflow Example

### Typical Scenario
1. You update `WorkflowNode.tsx` with new styles
2. Rebuild frontend container
3. Hard refresh browser
4. **Problem**: Old styles still showing

### Solution Steps
1. Run launcher: `python installer/launcher.py`
2. Select: `10. Docker Management`
3. Select: `11. Clear Frontend Cache (Vite)`
4. Confirm: `y` (yes)
5. Restart frontend: `y` (yes)
6. Wait 10 seconds for Vite to restart
7. Hard refresh browser: `Ctrl+Shift+R`

### If Still Not Working
1. Try: `9. Rebuild Specific Container` → `frontend` → `Without cache (clean)`
2. This does a full clean rebuild with `--no-cache`

## Technical Details

### Why Vite Caches
Vite caches compiled modules in `node_modules/.vite` to speed up development:
- Pre-bundled dependencies
- Transformed source files
- Optimized module graphs

### Why Cache Gets Stale
- Component definitions change but cache isn't invalidated
- React component tree changes
- Styled components update but cache persists
- Docker volume persistence between restarts

### Why This Works
- Forces Vite to recompile all modules from source
- Clears pre-bundled dependency cache
- Resets module graph
- Faster than full rebuild because:
  - Doesn't reinstall `node_modules`
  - Doesn't rebuild Docker image layers
  - Doesn't recreate container

## Implementation Details

### Code Location
`installer/launcher.py` → `_docker_clear_frontend_cache()`

### Key Features
```python
# Detect container state
result = subprocess.run(
    ["docker", "ps", "--filter", "name=frontend", "--format", "{{.Names}}"],
    capture_output=True,
    text=True
)
container_running = "frontend" in result.stdout

# Use appropriate command
if container_running:
    # exec for running container
    subprocess.run(["docker", "compose", "exec", "-T", "frontend", "rm", "-rf", "node_modules/.vite"])
else:
    # run for stopped container
    subprocess.run(["docker", "compose", "run", "--rm", "frontend", "rm", "-rf", "node_modules/.vite"])
```

### User Experience
- Clear explanations before action
- Confirmation prompt (default: yes)
- Progress indicators
- Helpful next steps
- Fallback suggestions if issues persist

## Granularity Decision

### Why This Level of Granularity?

**Too Coarse** (Rebuild Everything):
- Takes 5-10 minutes
- Rebuilds containers that don't need it
- Overkill for cache issues

**Just Right** (Clear Vite Cache):
- Takes 30 seconds
- Targets the specific problem
- Preserves everything else
- Easy to run repeatedly

**Too Fine** (Manual Commands):
- Requires Docker knowledge
- Error-prone
- Not user-friendly
- Hard to remember exact commands

### Menu Positioning
Placed in "BUILD & MAINTENANCE" section because:
- Related to build artifacts (cache)
- More targeted than "Clean Docker Resources"
- Less destructive than full rebuild
- Maintenance operation, not routine development

## Best Practices

### For Developers
1. **Increment NODE_VERSION** when changing `WorkflowNode.tsx`
2. **Clear cache** after major component redesigns
3. **Document** visual changes in commit messages
4. **Test** with cache clear before reporting bugs

### For Users
1. **Try hard refresh first** (`Ctrl+Shift+R`)
2. **Clear cache second** (this command)
3. **Rebuild third** (if cache clear doesn't work)
4. **Report issue** if rebuild doesn't work

## Future Enhancements

### Potential Additions
- Clear backend cache (Python `__pycache__`)
- Clear all caches at once
- Automated cache clear on rebuild
- Cache statistics/size reporting
- Scheduled cache clearing

### Monitoring
- Track how often users need this
- Identify patterns in cache issues
- Improve Vite configuration to reduce staleness
- Consider HMR improvements

## Related Documentation
- `docs/troubleshooting/WORKFLOW_NODE_CACHING.md` - Detailed caching troubleshooting
- `installer/launcher.py` - Implementation
- `frontend/vite.config.ts` - Vite configuration
- `docker/docker-compose.dev.yml` - Frontend container definition

## Command Reference

### Direct Docker Commands (if needed)
```bash
# If frontend is running
docker compose -f docker/docker-compose.dev.yml exec frontend rm -rf node_modules/.vite

# If frontend is stopped
docker compose -f docker/docker-compose.dev.yml run --rm frontend rm -rf node_modules/.vite

# Restart frontend
docker compose -f docker/docker-compose.dev.yml restart frontend
```

### Verification
```bash
# Check if cache exists
docker compose -f docker/docker-compose.dev.yml exec frontend ls -la node_modules/.vite

# Check cache size (before clear)
docker compose -f docker/docker-compose.dev.yml exec frontend du -sh node_modules/.vite
```

## Troubleshooting

### "Permission denied" Error
- Container may not have write access
- Try with `sudo` (Linux/Mac only)
- Check Docker volume permissions

### "Container not found" Error
- Frontend container doesn't exist
- Run: `docker compose up -d frontend` first
- Check: `docker ps -a | grep frontend`

### Cache Clear Doesn't Help
- Try full rebuild: Option 9 → frontend → Without cache
- Check browser cache: DevTools → Network → Disable cache
- Try different browser
- Check if changes were actually saved to file

### Frontend Won't Start After Clear
- Check logs: Option 6 → View Container Logs → frontend
- Look for Vite errors
- Check if port 5173 is available
- Try: `docker compose restart frontend`
