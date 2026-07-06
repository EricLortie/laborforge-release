# Launcher Group Rebuild Enhancement

**Date**: 2025-11-18  
**Issue**: No way to rebuild logical groups of containers that share the same Dockerfile  
**Impact**: When modifying `mcp_server/` or `modules/` code, users must manually rebuild many individual containers

---

## Problem Statement

Currently, `launcher.py` provides:
- **Option 8**: Rebuild ALL containers (slow, unnecessary for most changes)
- **Option 9**: Rebuild SPECIFIC container (tedious for 9+ MCP servers)
- **Missing**: Rebuild GROUPS of related containers

### Real-World Scenario (What Happened Today)

1. Modified `mcp_server/admin_server.py` to add tool parameters
2. Ran `docker compose build mcp-admin` (rebuilt image)
3. Ran `docker compose restart mcp-admin` ❌ (still had old code!)
4. Had to diagnose why old code was still running
5. Solution: `docker compose up -d mcp-admin` (recreate container)

**Time wasted**: ~30 minutes of debugging  
**Root cause**: Lack of understanding that `restart` ≠ `recreate`

---

## Proposed Enhancement

### Add New Menu Option: "Rebuild Container Groups"

```
BUILD & MAINTENANCE
------------------------------------------------------------
8. Rebuild All Containers
9. Rebuild Specific Container
10. Rebuild Container Group  # NEW
11. Clean Docker Resources
12. Clear Frontend Cache (Vite)
```

### Service Groups

```python
CONTAINER_GROUPS = {
    "mcp-all": {
        "name": "All MCP Servers",
        "services": [
            "mcp-admin", "mcp-search", "mcp-memory", "mcp-collaboration",
            "mcp-vector", "mcp-analytics", "mcp-content", "mcp-communication",
            "mcp-workflow"
        ],
        "description": "All Model Context Protocol servers (9 services)"
    },
    "mcp-platform": {
        "name": "Platform MCP Servers",
        "services": ["mcp-admin", "mcp-analytics"],
        "description": "System-wide MCP servers (not ecosystem-scoped)"
    },
    "mcp-ecosystem": {
        "name": "Ecosystem MCP Servers",
        "services": [
            "mcp-search", "mcp-memory", "mcp-collaboration", "mcp-vector",
            "mcp-content", "mcp-communication", "mcp-workflow"
        ],
        "description": "Per-ecosystem MCP servers (7 services)"
    },
    "backend": {
        "name": "Backend Services",
        "services": ["api", "worker", "celery-beat"],
        "description": "Core backend services (share same Dockerfile)"
    },
    "infrastructure": {
        "name": "Infrastructure Services",
        "services": ["postgres", "redis", "chroma", "nginx", "minio"],
        "description": "Database, cache, vector DB, reverse proxy, storage"
    }
}
```

### Implementation

```python
def _docker_rebuild_group(self):
    """Rebuild a group of related containers."""
    print("\n" + "="*60)
    print("REBUILD CONTAINER GROUP")
    print("="*60)
    
    print("\nAvailable Groups:")
    groups = list(CONTAINER_GROUPS.keys())
    for i, group_key in enumerate(groups, 1):
        group = CONTAINER_GROUPS[group_key]
        print(f"{i}. {group['name']} ({len(group['services'])} services)")
        print(f"   {group['description']}")
    print(f"{len(groups) + 1}. Cancel")
    
    choice = input(f"\nSelect group (1-{len(groups) + 1}): ").strip()
    
    try:
        choice_num = int(choice)
        if choice_num == len(groups) + 1:
            return
        if 1 <= choice_num <= len(groups):
            group_key = groups[choice_num - 1]
            group = CONTAINER_GROUPS[group_key]
            
            print(f"\n{group['name']} includes:")
            for service in group['services']:
                print(f"  - {service}")
            
            print("\nRebuild Options:")
            print("1. With cache (faster)")
            print("2. Without cache (clean build)")
            print("3. Cancel")
            
            rebuild_choice = input("\nSelect option (1-3): ").strip()
            
            if rebuild_choice == "3":
                return
            
            no_cache = rebuild_choice == "2"
            
            print("\n" + "="*60)
            if no_cache:
                print(f"Building {group['name']} without cache...")
            else:
                print(f"Building {group['name']} with cache...")
            print("="*60)
            
            # Build services
            services = group['services']
            cmd = ["docker", "compose", "-f", "docker/docker-compose.dev.yml", "build"]
            if no_cache:
                cmd.append("--no-cache")
            cmd.extend(services)
            
            print(f"\nCommand: {' '.join(cmd)}")
            print("\nThis may take several minutes...\n")
            
            result = subprocess.run(cmd, cwd=self.project_root)
            
            if result.returncode == 0:
                print("\n" + "="*60)
                print(f"[OK] {group['name']} rebuilt successfully!")
                print("="*60)
                
                # Important: Recreate containers to use new image
                recreate = self.get_yes_no(
                    f"\nRecreate containers to use new image? (y/n): ",
                    default="y"
                )
                
                if recreate:
                    print(f"\nRecreating {group['name']} containers...")
                    cmd = [
                        "docker", "compose", "-f", "docker/docker-compose.dev.yml",
                        "up", "-d"
                    ] + services
                    
                    print(f"Command: {' '.join(cmd)}\n")
                    result = subprocess.run(cmd, cwd=self.project_root)
                    
                    if result.returncode == 0:
                        print("\n" + "="*60)
                        print(f"[OK] {group['name']} containers recreated!")
                        print("="*60)
                        print("\nNext steps:")
                        print("1. Wait 10-30 seconds for services to start")
                        print("2. Check health: docker ps")
                        print(f"3. Verify changes are applied")
                    else:
                        print(f"\n[X] Failed to recreate containers (exit code: {result.returncode})")
                else:
                    print("\n[!] Important: Remember to recreate containers:")
                    print(f"   docker compose -f docker/docker-compose.dev.yml up -d {' '.join(services)}")
            else:
                print(f"\n[X] Build failed (exit code: {result.returncode})")
                
    except ValueError:
        print("[X] Invalid input. Please enter a number.")
    
    input("\nPress Enter to continue...")
```

---

## User Education: Restart vs Recreate

### Add Educational Message After Rebuild

```python
def _show_rebuild_reminder(self):
    """Show critical reminder about restart vs recreate."""
    print("\n" + "="*60)
    print("IMPORTANT: REBUILD REQUIRES RECREATION")
    print("="*60)
    print("\nWhen you rebuild an image:")
    print("  ❌ docker compose restart <service>  # Uses OLD container")
    print("  ✅ docker compose up -d <service>    # Recreates from NEW image")
    print("\nReason:")
    print("  - 'restart' restarts the existing container")
    print("  - 'up -d' recreates the container from the current image")
    print("\nFor services WITHOUT volume mounts (e.g., MCP servers):")
    print("  You MUST recreate after rebuilding to see code changes!")
    print("\nFor services WITH volume mounts (e.g., api with ..:/app):")
    print("  No rebuild needed - changes appear immediately!")
    print("="*60)
```

---

## Additional Recommendations

### 1. Add `--recreate` Flag to Rebuild Commands

Automatically recreate containers after rebuild (opt-out instead of opt-in):

```python
def _docker_rebuild_specific(self):
    # ... existing code ...
    
    # After successful build
    recreate = self.get_yes_no(
        f"\nRecreate {service} container to use new image? (y/n): ",
        default="y"  # Default to YES
    )
    
    if recreate:
        print(f"\nRecreating {service}...")
        cmd = ["docker", "compose", "-f", "docker/docker-compose.dev.yml", "up", "-d", service]
        subprocess.run(cmd, cwd=self.project_root)
```

### 2. Add Smart Detection

Detect if container has volume mounts and skip recreation suggestion:

```python
def _has_volume_mount(self, service: str) -> bool:
    """Check if service has code volume mounted."""
    # Check docker-compose.dev.yml for volume mounts
    # Services with ..:/app mount don't need recreation
    VOLUME_MOUNTED_SERVICES = ["api", "worker", "celery-beat"]
    return service in VOLUME_MOUNTED_SERVICES
```

### 3. Update Menu Item 13 "Check Rebuild Requirements"

Add recommendation for group rebuilds:

```python
if rebuild_required:
    print("\n Recommended Actions:")
    print("1. Rebuild Container Group (option 10) - rebuild related services")
    print("2. Rebuild All Containers (option 8) - comprehensive but slower")
    print("3. Rebuild Specific Container (option 9) - one at a time")
```

---

## Benefits

1. **Faster Workflows**: Rebuild only what's needed (9 MCP servers vs 20+ total services)
2. **Fewer Mistakes**: Automatic recreation prompt prevents "still has old code" issues
3. **Better DX**: Logical grouping matches mental model ("I changed MCP code")
4. **Education**: Clear messaging about restart vs recreate
5. **Time Savings**: 2-5 minutes (group rebuild) vs 15+ minutes (full rebuild)

---

## Implementation Checklist

- [ ] Add `CONTAINER_GROUPS` dictionary to `launcher.py`
- [ ] Implement `_docker_rebuild_group()` method
- [ ] Add menu option 10 "Rebuild Container Group"
- [ ] Add `_show_rebuild_reminder()` educational message
- [ ] Update `_docker_rebuild_specific()` to default recreate to YES
- [ ] Add `_has_volume_mount()` helper method
- [ ] Update menu item 13 with group rebuild suggestion
- [ ] Test all group rebuild scenarios
- [ ] Update documentation with restart vs recreate guidance

---

## Quick Reference Card (Add to Docs)

```
CODE CHANGE         | SERVICES AFFECTED      | ACTION NEEDED
--------------------|------------------------|---------------------------
mcp_server/*.py     | All MCP Servers        | Rebuild Group: mcp-all
modules/*.py        | Backend + MCP Servers  | Rebuild Group: backend + mcp-all
frontend/src/*      | Frontend               | No rebuild (volume mount)
docker/Dockerfile   | All backend services   | Rebuild All
requirements.txt    | All backend services   | Rebuild All (--no-cache)
```

