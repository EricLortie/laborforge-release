# LaborForge Go CLI - Launcher Port Analysis

## Executive Summary

The existing Python launcher (`installer/launcher.py` + `launcher_app/`) provides 50+ operations across Docker management, cloud operations, health checks, and platform administration. This document analyzes what to port and how to architect the Go CLI for scalability.

---

## Lifecycle Architecture

The CLI must support this progression:

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         INSTALLATION LIFECYCLE                           │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                          │
│  Phase 1: LAUNCHER INSTALL                                               │
│  ┌──────────────────────────────────────────────────────────────────┐   │
│  │  curl -sSL https://get.laborforge.io | sh                        │   │
│  │  - Downloads single binary                                        │   │
│  │  - Places in PATH                                                 │   │
│  │  - Creates ~/.laborforge/ config directory                        │   │
│  └──────────────────────────────────────────────────────────────────┘   │
│                              ↓                                           │
│  Phase 2: PREREQUISITES CHECK                                            │
│  ┌──────────────────────────────────────────────────────────────────┐   │
│  │  laborforge doctor                                                │   │
│  │  - Detect OS/arch                                                 │   │
│  │  - Check Docker installed & running                               │   │
│  │  - Check docker-compose (v1 or v2)                                │   │
│  │  - Check git, curl, etc.                                          │   │
│  │  - Offer to install missing components                            │   │
│  └──────────────────────────────────────────────────────────────────┘   │
│                              ↓                                           │
│  Phase 3: STACK INSTALL                                                  │
│  ┌──────────────────────────────────────────────────────────────────┐   │
│  │  laborforge install [--bundle standard] [--target docker]         │   │
│  │  - Pull/build container images                                    │   │
│  │  - Initialize volumes                                             │   │
│  │  - Run database migrations                                        │   │
│  │  - Seed initial data                                              │   │
│  └──────────────────────────────────────────────────────────────────┘   │
│                              ↓                                           │
│  Phase 4: CONFIGURE                                                      │
│  ┌──────────────────────────────────────────────────────────────────┐   │
│  │  laborforge config                                                │   │
│  │  - Set LLM provider + API key                                     │   │
│  │  - Configure storage backend                                      │   │
│  │  - Set up secrets provider                                        │   │
│  │  - Configure email/voice (optional)                               │   │
│  └──────────────────────────────────────────────────────────────────┘   │
│                              ↓                                           │
│  Phase 5: ENABLE & RUN                                                   │
│  ┌──────────────────────────────────────────────────────────────────┐   │
│  │  laborforge start                                                 │   │
│  │  - Validate configuration                                         │   │
│  │  - Start all services                                             │   │
│  │  - Run health checks                                              │   │
│  │  - Display access URLs                                            │   │
│  └──────────────────────────────────────────────────────────────────┘   │
│                                                                          │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## Module Architecture

### Proposed Go Package Structure

```
cli/
├── cmd/laborforge/
│   └── main.go                    # Entry point
│
├── internal/
│   ├── app/                       # Application orchestration
│   │   ├── app.go                 # Main app runner
│   │   └── interactive.go         # Interactive TUI mode
│   │
│   ├── catalog/                   # Embedded data
│   │   ├── bundles.go             # Bundle definitions
│   │   ├── providers.go           # Provider configs
│   │   └── embed.go               # Embedded compose files
│   │
│   ├── config/                    # Configuration management
│   │   ├── config.go              # Main config loading
│   │   ├── state.go               # Launcher state persistence
│   │   ├── profiles.go            # Deployment profiles
│   │   └── env.go                 # Environment variable management
│   │
│   ├── llm/                       # LLM client implementations
│   │   ├── client.go
│   │   ├── openrouter.go
│   │   ├── anthropic.go
│   │   ├── openai.go
│   │   └── ollama.go
│   │
│   ├── tools/                     # Tool system (MCP-like)
│   │   ├── registry.go            # Tool registry
│   │   ├── types.go               # Common types
│   │   │
│   │   ├── system/                # System detection tools
│   │   │   ├── detect.go          # OS/arch detection
│   │   │   ├── prerequisites.go   # Prerequisite checking
│   │   │   └── resources.go       # Resource availability
│   │   │
│   │   ├── docker/                # Docker management tools
│   │   │   ├── compose.go         # Compose operations
│   │   │   ├── containers.go      # Container lifecycle
│   │   │   ├── images.go          # Image management
│   │   │   ├── volumes.go         # Volume management
│   │   │   ├── logs.go            # Log viewing
│   │   │   └── health.go          # Container health checks
│   │   │
│   │   ├── database/              # Database tools
│   │   │   ├── migrate.go         # Alembic migrations
│   │   │   ├── seed.go            # Database seeding
│   │   │   ├── backup.go          # Backup/restore
│   │   │   └── health.go          # Database health
│   │   │
│   │   ├── cloud/                 # Cloud provider tools
│   │   │   ├── gcp/               # GCP-specific
│   │   │   │   ├── vm.go          # VM management
│   │   │   │   ├── lb.go          # Load balancer
│   │   │   │   ├── storage.go     # GCS operations
│   │   │   │   └── analytics.go   # GA4 setup
│   │   │   ├── aws/               # AWS-specific (future)
│   │   │   └── azure/             # Azure-specific (future)
│   │   │
│   │   ├── health/                # Health & diagnostics tools
│   │   │   ├── quick.go           # Quick health checks
│   │   │   ├── comprehensive.go   # Full diagnostics
│   │   │   ├── workflow.go        # Workflow diagnostics
│   │   │   └── degradation.go     # Degradation management
│   │   │
│   │   └── admin/                 # Admin operations
│   │       ├── reset.go           # Reset operations
│   │       ├── export.go          # Export operations
│   │       └── remote.go          # Remote ops API
│   │
│   ├── compose/                   # Docker Compose abstraction
│   │   ├── context.go             # Compose context
│   │   ├── runner.go              # Command execution
│   │   └── services.go            # Service definitions
│   │
│   ├── install/                   # Installation system
│   │   ├── detector.go            # Platform state detection
│   │   ├── wizard.go              # Installation wizard
│   │   ├── bootstrap.go           # Platform bootstrapping
│   │   └── prerequisites.go       # Component installation
│   │
│   ├── remote/                    # Remote operations
│   │   ├── client.go              # Remote ops API client
│   │   └── ssh.go                 # SSH operations for GCP
│   │
│   └── tui/                       # Terminal UI
│       ├── model.go               # Bubbletea model
│       ├── styles.go              # Lipgloss styles
│       ├── menus.go               # Menu components
│       └── progress.go            # Progress indicators
│
├── embedded/                      # Embedded resources
│   ├── compose/                   # Docker compose templates
│   │   ├── docker-compose.dev.yml
│   │   └── docker-compose.yml
│   └── scripts/                   # Helper scripts
│
└── docs/
    └── LAUNCHER_PORT_ANALYSIS.md  # This file
```

---

## Feature Mapping: Python → Go

### Priority 1: Core Operations (Port Now)

| Python Function | Go Location | Status |
|-----------------|-------------|--------|
| Docker start/stop/restart | `tools/docker/compose.go` | ✅ Basic |
| Container status | `tools/docker/containers.go` | ✅ Basic |
| Container logs | `tools/docker/logs.go` | ✅ Basic |
| Prerequisite checks | `tools/system/prerequisites.go` | ✅ Basic |
| OS detection | `tools/system/detect.go` | ✅ Done |
| Database migrations | `tools/database/migrate.go` | ✅ Basic |
| Database seeding | `tools/database/seed.go` | ✅ Basic |
| Backup operations | `tools/database/backup.go` | ✅ Basic |
| Bundle definitions | `catalog/bundles.go` | ✅ Done |

### Priority 2: Installation & Config (Port Next)

| Python Function | Go Location | Notes |
|-----------------|-------------|-------|
| `StateDetector` | `install/detector.go` | Detect platform state |
| `InstallationWizard` | `install/wizard.go` | Interactive config |
| `PlatformBootstrapper` | `install/bootstrap.go` | Initialize platform |
| `EnvConfigManager` | `config/env.go` | Env var management |
| `load_launcher_state` | `config/state.go` | Persist preferences |
| `deployment_profiles` | `config/profiles.go` | Multi-deployment |

### Priority 3: Health & Diagnostics (Port Later)

| Python Function | Go Location | Notes |
|-----------------|-------------|-------|
| `run_quick_health_check` | `tools/health/quick.go` | Basic health |
| `generate_ai_diagnostics` | `tools/health/comprehensive.go` | Full report |
| `run_workflow_diagnostics` | `tools/health/workflow.go` | Workflow checks |
| `show_degradation_menu` | `tools/health/degradation.go` | Self-healing |
| Smart rebuild detection | `compose/runner.go` | Change detection |

### Priority 4: Cloud Operations (Port Last)

| Python Function | Go Location | Notes |
|-----------------|-------------|-------|
| GCP VM deploy | `tools/cloud/gcp/vm.go` | VM lifecycle |
| GCP Load Balancer | `tools/cloud/gcp/lb.go` | HTTPS LB |
| GCS Storage | `tools/cloud/gcp/storage.go` | Bucket setup |
| Remote ops client | `remote/client.go` | API client |
| SSH operations | `remote/ssh.go` | Remote exec |

---

## Command Structure

### Top-Level Commands

```
laborforge                      # Interactive TUI (default)
laborforge install              # Install the stack
laborforge start                # Start services
laborforge stop                 # Stop services
laborforge restart              # Restart services
laborforge status               # Show status
laborforge logs [service]       # View logs
laborforge config               # Configure settings
laborforge doctor               # Check prerequisites
laborforge backup               # Backup data
laborforge upgrade              # Upgrade version
laborforge uninstall            # Remove installation
laborforge version              # Show version
```

### Subcommand Groups

```
laborforge docker               # Docker management
  ├── status                    # Container status
  ├── logs [service]            # View logs
  ├── shell [service]           # Shell into container
  ├── rebuild [service]         # Rebuild container(s)
  ├── clean                     # Clean resources
  └── fresh                     # Fresh start (wipe volumes)

laborforge db                   # Database operations
  ├── migrate                   # Run migrations
  ├── seed                      # Seed data
  ├── backup                    # Create backup
  ├── restore                   # Restore backup
  └── reset                     # Reset database

laborforge health               # Health & diagnostics
  ├── check                     # Quick health check
  ├── diagnose                  # Full diagnostics
  ├── workflow                  # Workflow diagnostics
  └── degradation               # Degradation management

laborforge cloud                # Cloud operations
  ├── gcp                       # GCP submenu
  │   ├── deploy                # Deploy VM
  │   ├── manage                # Manage VM
  │   ├── lb                    # Load balancer
  │   └── storage               # GCS storage
  ├── remote                    # Remote ops
  │   ├── status                # Remote status
  │   ├── logs                  # Remote logs
  │   ├── deploy                # Git deploy
  │   └── exec                  # Remote exec
  └── aws                       # AWS (future)

laborforge admin                # Admin operations
  ├── reset                     # Full reset
  ├── export                    # Export ecosystem
  ├── import                    # Import ecosystem
  └── avatars                   # Generate avatars
```

---

## State Management

### Configuration Hierarchy

```
1. CLI flags (highest priority)
   --config, --bundle, --target, etc.

2. Environment variables
   LABORFORGE_LLM_PROVIDER, LABORFORGE_TARGET, etc.

3. Local config file
   ./laborforge.yaml (project-specific)

4. User config file
   ~/.laborforge/config.yaml (user defaults)

5. Embedded defaults (lowest priority)
   Built into binary
```

### State Files

| File | Purpose | Location |
|------|---------|----------|
| `config.yaml` | Main configuration | `~/.laborforge/config.yaml` |
| `state.json` | Launcher state/preferences | `~/.laborforge/state.json` |
| `profiles.json` | Deployment profiles | `~/.laborforge/profiles.json` |
| `credentials/` | Provider credentials | `~/.laborforge/credentials/` |

### State Structure

```go
// LauncherState persists convenience preferences (no secrets)
type LauncherState struct {
    Version         string                 `json:"version"`
    LastUpdated     time.Time              `json:"last_updated"`
    ActiveProfile   string                 `json:"active_profile"`
    Preferences     map[string]string      `json:"preferences"`
    RecentProjects  []string               `json:"recent_projects"`
    HealthHistory   []HealthCheckResult    `json:"health_history"`
}

// DeploymentProfile stores per-deployment settings
type DeploymentProfile struct {
    ID              string                 `json:"id"`
    Name            string                 `json:"name"`
    Target          string                 `json:"target"` // docker, k8s, gcp
    GCPProject      string                 `json:"gcp_project,omitempty"`
    GCPZone         string                 `json:"gcp_zone,omitempty"`
    GCPInstance     string                 `json:"gcp_instance,omitempty"`
    Bundle          string                 `json:"bundle"`
    CreatedAt       time.Time              `json:"created_at"`
    LastUsed        time.Time              `json:"last_used"`
}
```

---

## Platform State Detection

The CLI must detect current platform state to show appropriate options:

```go
type PlatformState int

const (
    StateFresh        PlatformState = iota // Nothing installed
    StatePartial                           // Some components present
    StateBootstrapped                      // Database ready, needs seeding
    StateConfigured                        // Needs LLM provider
    StateOperational                       // Ready to use
    StateDegraded                          // Running but unhealthy
    StateStopped                           // Installed but stopped
)

type StateDetector struct {
    projectRoot string
}

func (d *StateDetector) Detect() (PlatformState, *StateDetails) {
    // Check for docker-compose files
    // Check for running containers
    // Check database migration status
    // Check for API key configuration
    // Check service health
}
```

---

## Smart Rebuild System

Port the Python smart rebuild logic:

```go
type ServiceDef struct {
    Name           string
    Dockerfile     string
    Dependencies   []string      // Files to watch
    DependsOn      []string      // Other services
    Priority       int           // Build order
    IsBuildable    bool          // vs restart-only
}

type DeploymentPlanner struct {
    services    map[string]ServiceDef
    gitRoot     string
}

func (p *DeploymentPlanner) DetectChanges(since string) []string {
    // Use git diff to detect changed files
    // Map files to affected services
    // Resolve dependency graph
    // Return ordered list of services to rebuild
}
```

---

## Embedded Resources

Use Go's `embed` package for compose files:

```go
package embedded

import "embed"

//go:embed compose/docker-compose.dev.yml
var DevComposeFile []byte

//go:embed compose/docker-compose.yml
var ProdComposeFile []byte

//go:embed scripts/install.sh
var InstallScript []byte
```

---

## Remote Operations Client

```go
type RemoteOpsClient struct {
    baseURL    string
    apiKey     string
    httpClient *http.Client
}

type RemoteOpsResponse struct {
    Success bool        `json:"success"`
    Message string      `json:"message"`
    Data    interface{} `json:"data"`
}

func (c *RemoteOpsClient) Status() (*RemoteOpsResponse, error)
func (c *RemoteOpsClient) Reset(options ResetOptions) (*RemoteOpsResponse, error)
func (c *RemoteOpsClient) Logs(service string, lines int) (*RemoteOpsResponse, error)
func (c *RemoteOpsClient) Deploy() (*RemoteOpsResponse, error)
func (c *RemoteOpsClient) Exec(command string) (*RemoteOpsResponse, error)
```

---

## Implementation Phases

### Phase 1: Core CLI (Current)
- [x] Project structure
- [x] Basic commands (install, start, stop, status, logs)
- [x] LLM providers (OpenRouter, Anthropic, OpenAI, Ollama)
- [x] Tool registry system
- [x] Basic Docker tools
- [x] Bundle definitions
- [x] Build system (Makefile, GoReleaser)

### Phase 2: Installation System
- [ ] Platform state detection
- [ ] Installation wizard
- [ ] Prerequisite installer (Docker, etc.)
- [ ] Environment configuration
- [ ] State persistence
- [ ] Deployment profiles

### Phase 3: Docker Management
- [ ] Smart rebuild detection
- [ ] Individual container operations
- [ ] Volume management
- [ ] Resource cleanup
- [ ] Fresh start (wipe)
- [ ] Production vs dev environments

### Phase 4: Health & Diagnostics
- [ ] Quick health checks
- [ ] Comprehensive diagnostics
- [ ] Workflow diagnostics
- [ ] Degradation management
- [ ] Self-healing triggers

### Phase 5: Cloud Operations
- [ ] GCP VM deployment
- [ ] GCP Load Balancer
- [ ] GCS Storage setup
- [ ] Remote ops client
- [ ] SSH-based operations

### Phase 6: Admin Operations
- [ ] Full reset
- [ ] Ecosystem export/import
- [ ] Avatar generation
- [ ] Schema analysis
- [ ] Migration integrity

---

## Key Design Decisions

### 1. Tool System Architecture

Tools are the primary abstraction for all operations:

```go
// Every operation is a Tool
type Tool interface {
    Name() string
    Description() string
    Parameters() map[string]any
    Execute(args map[string]any) (*Result, error)
}

// LLM can invoke tools via chat
// CLI can invoke tools directly via commands
// Both use the same underlying implementation
```

### 2. Compose Context

All Docker operations go through a unified context:

```go
type ComposeContext struct {
    ProjectRoot  string
    Environment  string // "dev" or "prod"
    ComposeFile  string
    ProjectName  string
}

func (c *ComposeContext) Run(args ...string) error
func (c *ComposeContext) Exec(service string, cmd ...string) error
func (c *ComposeContext) GetServices() []string
```

### 3. Progressive Enhancement

The CLI works at any installation stage:

```
Fresh system      → Shows "install" prominently
Partially installed → Shows what's missing
Fully operational   → Shows all management options
```

### 4. Offline Capability

Core operations work without internet:

- Docker management (local)
- Configuration (local)
- Logs and diagnostics (local)
- Health checks (local)

Only these require network:
- Initial installation (pull images)
- LLM chat features
- Cloud operations
- Remote ops API

---

## Migration Path

For users coming from Python launcher:

1. **Command Mapping**
   - `python installer/launcher.py` → `laborforge`
   - Menu option 1 → `laborforge docker`
   - Menu option 5 → `laborforge health`
   - etc.

2. **State Migration**
   - Detect existing `.laborforge_launcher_state.json`
   - Import to new `~/.laborforge/state.json`
   - One-time migration on first run

3. **Backwards Compatibility**
   - Python launcher continues to work
   - Go CLI is additive, not replacement
   - Gradual feature parity

---

## Summary

The Go CLI must support a complete lifecycle from fresh system to operational platform. The tool-based architecture ensures:

1. **Scalability** - Add new tools without touching core
2. **Testability** - Each tool is independently testable
3. **Discoverability** - LLM can explore available tools
4. **Consistency** - Same interface for CLI and chat

Next immediate steps:
1. Implement `install/detector.go` for platform state
2. Add `config/state.go` for persistence
3. Expand Docker tools with smart rebuild
4. Add health check tools
