# Installer/Launcher - CLAUDE.md

Interactive menu system for platform management, Docker operations, GCP deployment, and testing.

## Quick Reference

```bash
# Start launcher
python installer/launcher.py

# Main Menu:
# 0. Install Platform (if fresh)
# 1. Docker Management
# 2. Dev Reset (limited)
# 3. Full Reset (wipe + reinstall)
# 4. Seed Database
# 5. Status & Health
# 6. Tests
# 7. Cloud Operations
# 8. Advanced Tools
```

## Architecture

**Entry point**: `launcher.py` (12,000+ lines)

**Modular components** (`launcher_app/`):
- `compose_utils.py` - Docker Compose wrapper
- `smart_deploy.py` - Git-based change detection
- `health_ops.py` - Health checks
- `diagnostics.py` - AI diagnostics reports
- `test_results.py` - Pytest output parsing
- `degradation_management.py` - Self-healing tools
- `env_config.py` - Interactive .env management
- `cloud/` - GCP deployment operations

## Key Files

| File | Purpose |
|------|---------|
| `launcher.py` | Main menu system, InstallerLauncher class |
| `launcher_app/compose_utils.py` | ComposeContext, ComposeRunner |
| `launcher_app/smart_deploy.py` | Incremental rebuild detection |
| `launcher_app/cloud/gcp_vm_deploy.py` | GCE instance creation |
| `launcher_app/cloud/gcp_load_balancer.py` | HTTPS LB + managed SSL |
| `launcher_app/install/detector.py` | Platform state detection |
| `launcher_app/install/wizard.py` | Installation wizard |
| `launcher_app/install/bootstrap.py` | Bootstrap process |

## Platform States

```python
class PlatformState(Enum):
    FRESH = "fresh"           # No DB or empty
    BOOTSTRAPPED = "bootstrapped"  # Schema exists, no admin
    CONFIGURED = "configured"  # Admin ecosystem, no LLM
    OPERATIONAL = "operational"  # Fully configured
    ERROR = "error"           # Something broken
```

## Adding a Menu Option

1. Add to menu display:
   ```python
   def show_advanced_menu(self):
       print("20. New Operation")
   ```

2. Handle choice:
   ```python
   elif choice == "20":
       self.handle_new_operation()
   ```

3. Implement handler:
   ```python
   def handle_new_operation(self):
       try:
           # Implementation
           result = do_something(self.project_root)
           print(f"Success: {result}")
       except Exception as e:
           print(f"Error: {e}")
       input("Press Enter to continue...")
   ```

4. For substantial logic, create module in `launcher_app/`:
   ```python
   # launcher_app/new_feature.py
   def run_new_feature(project_root: Path) -> Result:
       return result
   ```

## Docker Execution Pattern

```python
def execute_in_container(self, cmd: List[str], service: str = "api"):
    result = self._compose_exec(
        service=service,
        args=cmd,
        capture_output=True,
        timeout=300
    )
    return result.returncode == 0
```

## State Persistence

Two gitignored JSON files:
- `.laborforge_launcher_state.json` - User preferences (GCP project, zone, etc.)
- `.laborforge_deployments.json` - Deployment profiles

```python
# Save state
save_launcher_state(self.project_root, {"gcp_project": project_id})

# Load state
state = load_launcher_state(self.project_root)
project = get_state_value(state, "gcp_project", "default")
```

## GCP Operations

**No host gcloud required** - runs inside `google/cloud-sdk:slim` container:

```python
# Finds ~/.config/gcloud credentials
# Mounts into container
# Runs gcloud commands inside container
```

**Key modules:**
- `gcp_prod_quickstart.py` - One-click VM + HTTPS LB + domain
- `gcp_vm_deploy.py` - Create GCE instances
- `gcp_load_balancer.py` - HTTPS LB with managed SSL
- `gcp_vm_manage.py` - Start/stop/migrate instances

## Health Check Patterns

**Dynamic polling** (not fixed sleep):
```python
def _wait_for_services_healthy(self, services, timeout=120):
    while time.time() - start_time < timeout:
        health = docker_inspect(container)
        if all_healthy:
            return True
        time.sleep(2)
    return False
```

## Gotchas

1. **sys.path import fix**: Lines 19-43 fix installer/ shadowing stdlib logging
2. **No PyYAML dependency**: Manual line-by-line YAML parsing for docker-compose
3. **Container name resolution**: Uses docker compose labels, not hardcoded names
4. **Test result parsing**: Multiple pytest output formats handled with fallbacks
5. **Remote ops config**: Requires `config/cloud_ops.yaml` with base_url + api_key

## Dependencies

**Standard library only** - no external packages required for launcher itself.

Optional:
- `psutil` - System resource metrics (skipped if missing)
- `yaml` (PyYAML) - Some YAML parsing (falls back gracefully)

Container dependencies:
- Docker + docker compose
- Python modules (via `docker exec api python -c "..."`)
