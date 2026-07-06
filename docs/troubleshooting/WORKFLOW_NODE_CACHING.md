# Workflow Node Caching Issues

## Problem
After updating the `WorkflowNode` component design, changes may not appear immediately in the browser due to:
1. **Browser caching** of JavaScript bundles
2. **React component caching** 
3. **Vite dev server caching**
4. **Docker volume caching**

## Solutions

### 1. Hard Browser Refresh
**Windows/Linux**: `Ctrl + Shift + R` or `Ctrl + F5`  
**Mac**: `Cmd + Shift + R`

This forces the browser to bypass its cache and reload all assets.

### 2. Clear Browser Cache Completely
1. Open DevTools (F12)
2. Right-click the refresh button
3. Select "Empty Cache and Hard Reload"

### 3. Increment NODE_VERSION
In `frontend/src/components/workflows/WorkflowCanvas.tsx`:

```typescript
// Change this when WorkflowNode design changes
const NODE_VERSION = 'v2.1'; // Increment the version
```

This forces React to treat the node component as new.

### 4. Clear Vite Cache
```powershell
# Stop frontend container
cd docker
docker compose stop frontend

# Remove node_modules/.vite cache
docker compose run --rm frontend rm -rf node_modules/.vite

# Restart
docker compose up -d frontend
```

### 5. Full Container Rebuild
```powershell
cd docker

# Stop and remove frontend container
docker compose stop frontend
docker compose rm -f frontend

# Rebuild and start
docker compose build frontend
docker compose up -d frontend
```

### 6. Nuclear Option: Clear Everything
```powershell
cd docker

# Stop all services
docker compose down

# Remove volumes (WARNING: deletes all data)
docker compose down -v

# Rebuild everything
docker compose build
docker compose up -d
```

## Prevention

### For Developers
When making significant changes to `WorkflowNode.tsx`:

1. **Increment NODE_VERSION** in `WorkflowCanvas.tsx`
2. **Add a comment** in the commit message about visual changes
3. **Test with hard refresh** before committing

### For Users
When pulling updates that mention "node design" or "visual changes":

1. Always do a **hard browser refresh** first
2. If that doesn't work, try **clearing browser cache**
3. As last resort, **rebuild frontend container**

## Why This Happens

### React Component Caching
React may cache component definitions. When you update a component's JSX/styling, React might not realize it needs to re-render with the new definition.

### Vite Module Caching
Vite caches compiled modules in `node_modules/.vite`. If the cache becomes stale, it serves old versions.

### Browser Caching
Browsers aggressively cache JavaScript bundles. Even with `Cache-Control: no-cache`, some browsers ignore it during development.

### Docker Volume Persistence
Docker volumes persist `node_modules` between container restarts. If Vite's cache is in the volume, it survives restarts.

## Best Practices

### Development Workflow
1. Make changes to `WorkflowNode.tsx`
2. Increment `NODE_VERSION` in `WorkflowCanvas.tsx`
3. Save both files
4. Hard refresh browser (`Ctrl + Shift + R`)
5. Verify changes appear
6. Commit both files together

### Debugging Checklist
- [ ] Hard refresh browser
- [ ] Check browser console for errors
- [ ] Verify file was actually saved
- [ ] Check if Vite detected the change (terminal logs)
- [ ] Increment NODE_VERSION
- [ ] Clear browser cache
- [ ] Rebuild container

## Related Files
- `frontend/src/components/workflows/nodes/WorkflowNode.tsx` - Node component
- `frontend/src/components/workflows/WorkflowCanvas.tsx` - Canvas with nodeTypes registration
- `frontend/src/constants/nodeTypes.ts` - Node metadata and colors
- `frontend/vite.config.ts` - Vite configuration

## Additional Notes

### Why Not Disable Caching?
Caching is essential for performance. Disabling it would:
- Slow down development significantly
- Make production builds larger
- Increase bandwidth usage
- Hurt user experience

### Why NODE_VERSION Works
By changing a constant that React sees, we force React to re-evaluate the component tree. It's like telling React "this is a new version, ignore your cache."

### Future Improvements
Consider implementing:
- Hot Module Replacement (HMR) improvements
- Component fingerprinting
- Cache busting in production builds
- Automated version incrementing in build scripts
