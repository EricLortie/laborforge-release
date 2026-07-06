# LaborForge CLI - Interactive Installer Plan

## Overview

A **Go-based CLI** that provides a chat-driven interface for installing, configuring, and managing LaborForge across multiple environments. Single binary distribution with zero dependencies - download and run.

This is the **first-touch experience** for an open source autonomous AI ecosystem.

## Goals

1. **Zero dependencies** - Single binary, no runtime required
2. **Cross-platform** - Windows, Mac, Linux, ARM (Raspberry Pi)
3. **Chat-driven** - Natural language interaction with tool execution
4. **Multi-environment** - Docker, Kubernetes, cloud VMs, air-gapped
5. **Open source friendly** - Easy to audit, contribute, extend

---

## Distribution

### One-Line Install

```bash
# Unix/Mac/Linux
curl -fsSL https://laborforge.io/install.sh | sh

# Windows PowerShell
irm https://laborforge.io/install.ps1 | iex

# Or with version
curl -fsSL https://laborforge.io/install.sh | sh -s -- --version 1.2.0
```

### Direct Download

```bash
# Linux AMD64
wget https://github.com/anthropics/laborforge/releases/latest/download/laborforge-linux-amd64
chmod +x laborforge-linux-amd64
sudo mv laborforge-linux-amd64 /usr/local/bin/laborforge

# Mac (universal binary)
brew install laborforge/tap/laborforge

# Windows
winget install laborforge
# or download .exe from releases
```

### Verification

```bash
# GPG signature verification
gpg --verify laborforge-linux-amd64.sig laborforge-linux-amd64

# Checksum
sha256sum -c laborforge-linux-amd64.sha256
```

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         laborforge CLI (Go binary)                       │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                        Chat TUI (bubbletea)                        │  │
│  │  ┌─────────────────────────────────────────────────────────────┐  │  │
│  │  │  $ laborforge                                                │  │  │
│  │  │                                                              │  │  │
│  │  │  You: Install LaborForge with the standard bundle            │  │  │
│  │  │                                                              │  │  │
│  │  │  [Checking prerequisites...]                                 │  │  │
│  │  │  ✓ Docker 24.0.5                                             │  │  │
│  │  │  ✓ 16GB RAM                                                  │  │  │
│  │  │                                                              │  │  │
│  │  │  [Installing...] ████████████░░░░ 75% - Starting services    │  │  │
│  │  └─────────────────────────────────────────────────────────────┘  │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                                    │                                     │
│                    ┌───────────────┴───────────────┐                     │
│                    ▼                               ▼                     │
│  ┌─────────────────────────────┐  ┌─────────────────────────────────┐   │
│  │      LLM Client             │  │        Tool Registry             │   │
│  │  • OpenRouter               │  │  • System tools                  │   │
│  │  • Anthropic direct         │  │  • Docker tools                  │   │
│  │  • OpenAI                   │  │  • Kubernetes tools              │   │
│  │  • Ollama (local)           │  │  • Cloud tools                   │   │
│  │  • Streaming support        │  │  • Database tools                │   │
│  └─────────────────────────────┘  └─────────────────────────────────┘   │
│                                    │                                     │
└────────────────────────────────────┼─────────────────────────────────────┘
                                     │
              ┌──────────────────────┼──────────────────────┐
              ▼                      ▼                      ▼
   ┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐
   │  Local Docker   │    │   Kubernetes    │    │   Cloud VMs     │
   │  • compose up   │    │  • Helm charts  │    │  • Terraform    │
   │  • image pull   │    │  • kubectl      │    │  • cloud-init   │
   │  • logs/exec    │    │  • secrets      │    │  • SSH          │
   └─────────────────┘    └─────────────────┘    └─────────────────┘
```

---

## User Experience

### Interactive Mode (Default)

```
$ laborforge

╭───────────────────────────────────────────────────────────────╮
│  LaborForge v1.0.0                                            │
│  Open Source Autonomous AI Ecosystem                          │
│                                                               │
│  Type naturally. I'll help you install and manage LaborForge. │
╰───────────────────────────────────────────────────────────────╯

You: I want to set up LaborForge on my laptop for development

[Detecting environment...]
✓ macOS 14.2 (Apple Silicon)
✓ Docker Desktop 4.26.1
✓ 32GB RAM, 512GB free disk
✓ Ports 3000, 8000 available

I'll set you up with Docker Compose for local development.
Which bundle would you like?

  ► minimal   (16 agents)  - Admin ecosystem only, fastest
    standard  (31 agents)  - All ecosystems, recommended
    full      (34 agents)  - Everything + integrations

You: standard

[Pulling images...]      ████████████████████ 100%
[Running migrations...]  ████████████████████ 100%
[Seeding database...]    ████████████████░░░░ 80% - Seeding agents

✓ Installation complete!

  URL:      http://localhost:3000
  API:      http://localhost:8000
  Login:    admin@laborforge.io / admin

  Run 'laborforge logs' to see container output
  Run 'laborforge status' to check health

You: Show me the logs for the API container

[Streaming logs from laborforge-api...]
```

### Command Mode (CI/CD, Scripts)

```bash
# Non-interactive install
laborforge install --bundle standard --yes

# Specific commands
laborforge status
laborforge logs api --follow
laborforge exec api -- python -c "print('hello')"
laborforge backup --output ./backup.tar.gz
laborforge upgrade --version 2.0.0

# Environment-specific
laborforge install --target kubernetes --namespace laborforge
laborforge install --target gcp --project my-project --region us-central1
```

### Configuration via Environment

```bash
# LLM provider for the CLI itself
export LABORFORGE_LLM_PROVIDER=openrouter
export LABORFORGE_LLM_API_KEY=sk-or-...

# Or use local Ollama (no API key needed)
export LABORFORGE_LLM_PROVIDER=ollama
export LABORFORGE_LLM_MODEL=llama3.2

# Target environment
export LABORFORGE_TARGET=docker  # docker, kubernetes, gcp, aws, azure
```

---

## Tool System

The CLI has a built-in tool system similar to MCP. The LLM can invoke these tools during conversation.

### System Tools

| Tool | Description |
|------|-------------|
| `check_system` | Detect OS, architecture, available resources |
| `check_prerequisites` | Verify Docker/K8s/cloud CLI installed |
| `read_config` | Read laborforge.yaml configuration |
| `write_config` | Update configuration |
| `get_api_keys` | List configured API keys (masked) |
| `test_api_key` | Validate an API key works |

### Catalog Tools

| Tool | Description |
|------|-------------|
| `list_bundles` | List installation bundles |
| `list_ecosystems` | List available ecosystems |
| `list_integrations` | List available integrations |
| `get_bundle_details` | Detailed info about a bundle |

### Docker Tools

| Tool | Description |
|------|-------------|
| `docker_check` | Verify Docker is running |
| `docker_pull` | Pull LaborForge images |
| `docker_compose_up` | Start containers |
| `docker_compose_down` | Stop containers |
| `docker_logs` | Stream container logs |
| `docker_exec` | Execute command in container |
| `docker_stats` | Container resource usage |

### Kubernetes Tools

| Tool | Description |
|------|-------------|
| `k8s_check` | Verify kubectl/cluster access |
| `k8s_create_namespace` | Create namespace |
| `k8s_apply_helm` | Install via Helm chart |
| `k8s_get_pods` | List pods |
| `k8s_logs` | Stream pod logs |
| `k8s_port_forward` | Port forward to local |
| `k8s_create_secret` | Create secrets |

### Cloud Tools (GCP/AWS/Azure)

| Tool | Description |
|------|-------------|
| `cloud_check` | Verify cloud CLI authenticated |
| `cloud_create_vm` | Provision VM instance |
| `cloud_create_db` | Provision managed database |
| `cloud_create_redis` | Provision managed Redis |
| `cloud_setup_lb` | Configure load balancer |
| `cloud_setup_dns` | Configure DNS records |
| `cloud_deploy` | Full deployment pipeline |

### Database Tools

| Tool | Description |
|------|-------------|
| `db_migrate` | Run Alembic migrations |
| `db_seed` | Seed database with bundle |
| `db_backup` | Backup database |
| `db_restore` | Restore from backup |
| `db_reset` | Reset database (with confirmation) |

### Management Tools

| Tool | Description |
|------|-------------|
| `status` | Overall system health |
| `logs` | Aggregate logs |
| `backup` | Full system backup |
| `restore` | Restore from backup |
| `upgrade` | Upgrade to new version |
| `uninstall` | Remove installation |

---

## Multi-Environment Support

### Local Docker (Default)

```yaml
# laborforge.yaml (auto-generated)
target: docker
bundle: standard

docker:
  compose_file: docker-compose.yml
  project_name: laborforge

services:
  api:
    image: laborforge/api:latest
    ports: ["8000:8000"]
  frontend:
    image: laborforge/frontend:latest
    ports: ["3000:3000"]
  postgres:
    image: postgres:15
    volumes: ["pgdata:/var/lib/postgresql/data"]
  redis:
    image: redis:7-alpine
  chroma:
    image: chromadb/chroma:latest
```

### Kubernetes

```yaml
target: kubernetes

kubernetes:
  namespace: laborforge
  storage_class: standard
  ingress:
    enabled: true
    host: laborforge.mycompany.com
    tls: true

helm:
  chart: oci://ghcr.io/laborforge/helm/laborforge
  version: 1.0.0
  values:
    replicas:
      api: 3
      worker: 5
    resources:
      api:
        requests: { cpu: "500m", memory: "1Gi" }
        limits: { cpu: "2", memory: "4Gi" }
```

### Cloud VM (GCP Example)

```yaml
target: gcp

gcp:
  project: my-project
  region: us-central1
  zone: us-central1-a

  vm:
    name: laborforge-prod
    machine_type: e2-standard-4
    disk_size: 100GB

  database:
    type: cloud-sql
    tier: db-standard-2

  redis:
    type: memorystore
    tier: basic
    size: 2GB

  load_balancer:
    type: https
    managed_cert: true
    domain: laborforge.mycompany.com
```

### Air-Gapped / Offline

```bash
# On internet-connected machine: create offline bundle
laborforge bundle create --output laborforge-offline.tar.gz

# Contents:
# - CLI binary for target platform
# - All Docker images (exported)
# - Helm charts
# - Configuration templates
# - Checksums

# On air-gapped machine:
laborforge bundle install --input laborforge-offline.tar.gz
```

---

## Project Structure

```
cli/
├── cmd/
│   └── laborforge/
│       └── main.go              # Entry point
│
├── internal/
│   ├── tui/                     # Terminal UI (bubbletea)
│   │   ├── app.go               # Main TUI application
│   │   ├── chat.go              # Chat view
│   │   ├── progress.go          # Progress bars
│   │   ├── logs.go              # Log viewer
│   │   └── styles.go            # lipgloss styles
│   │
│   ├── llm/                     # LLM clients
│   │   ├── client.go            # Interface
│   │   ├── openrouter.go        # OpenRouter
│   │   ├── anthropic.go         # Anthropic direct
│   │   ├── openai.go            # OpenAI
│   │   └── ollama.go            # Local Ollama
│   │
│   ├── tools/                   # Tool implementations
│   │   ├── registry.go          # Tool registry
│   │   ├── system.go            # System tools
│   │   ├── catalog.go           # Catalog tools
│   │   ├── docker.go            # Docker tools
│   │   ├── kubernetes.go        # K8s tools
│   │   ├── cloud/
│   │   │   ├── gcp.go
│   │   │   ├── aws.go
│   │   │   └── azure.go
│   │   └── database.go          # Database tools
│   │
│   ├── config/                  # Configuration
│   │   ├── config.go            # Config structs
│   │   ├── loader.go            # YAML/env loading
│   │   └── defaults.go          # Embedded defaults
│   │
│   ├── catalog/                 # Bundle/ecosystem catalog
│   │   ├── catalog.go           # Catalog reader
│   │   ├── bundle.go            # Bundle definitions
│   │   └── embedded.go          # Embedded catalog data
│   │
│   └── installer/               # Installation logic
│       ├── installer.go         # Main installer
│       ├── docker.go            # Docker installer
│       ├── kubernetes.go        # K8s installer
│       └── cloud.go             # Cloud installer
│
├── embedded/                    # Embedded files (go:embed)
│   ├── catalog/                 # Bundle definitions
│   │   ├── bundles.yaml
│   │   └── ecosystems/
│   ├── templates/               # Config templates
│   │   ├── docker-compose.yml
│   │   ├── helm/
│   │   └── terraform/
│   └── scripts/                 # Helper scripts
│       ├── install.sh
│       └── install.ps1
│
├── go.mod
├── go.sum
├── Makefile                     # Build targets
└── .goreleaser.yaml             # Release automation
```

---

## Build & Release

### Makefile

```makefile
VERSION ?= $(shell git describe --tags --always)
LDFLAGS := -s -w -X main.version=$(VERSION)

# Build for current platform
build:
	go build -ldflags "$(LDFLAGS)" -o bin/laborforge ./cmd/laborforge

# Build all platforms
build-all:
	GOOS=linux GOARCH=amd64 go build -ldflags "$(LDFLAGS)" -o bin/laborforge-linux-amd64 ./cmd/laborforge
	GOOS=linux GOARCH=arm64 go build -ldflags "$(LDFLAGS)" -o bin/laborforge-linux-arm64 ./cmd/laborforge
	GOOS=darwin GOARCH=amd64 go build -ldflags "$(LDFLAGS)" -o bin/laborforge-darwin-amd64 ./cmd/laborforge
	GOOS=darwin GOARCH=arm64 go build -ldflags "$(LDFLAGS)" -o bin/laborforge-darwin-arm64 ./cmd/laborforge
	GOOS=windows GOARCH=amd64 go build -ldflags "$(LDFLAGS)" -o bin/laborforge-windows-amd64.exe ./cmd/laborforge

# Create universal Mac binary
build-mac-universal:
	lipo -create -output bin/laborforge-darwin-universal bin/laborforge-darwin-amd64 bin/laborforge-darwin-arm64

test:
	go test -v ./...

lint:
	golangci-lint run
```

### GoReleaser Config

```yaml
# .goreleaser.yaml
builds:
  - id: laborforge
    main: ./cmd/laborforge
    binary: laborforge
    ldflags:
      - -s -w -X main.version={{.Version}}
    goos:
      - linux
      - darwin
      - windows
    goarch:
      - amd64
      - arm64

archives:
  - format: tar.gz
    format_overrides:
      - goos: windows
        format: zip
    files:
      - README.md
      - LICENSE

brews:
  - repository:
      owner: laborforge
      name: homebrew-tap
    homepage: https://laborforge.io
    description: "LaborForge CLI - Autonomous AI Ecosystem"

nfpms:
  - package_name: laborforge
    vendor: LaborForge
    homepage: https://laborforge.io
    maintainer: LaborForge Team
    description: "LaborForge CLI"
    formats:
      - deb
      - rpm
      - apk

checksum:
  name_template: 'checksums.txt'

signs:
  - artifacts: checksum

release:
  github:
    owner: laborforge
    name: cli
```

---

## Implementation Phases

### Phase 1: Core CLI (MVP)

**Goal:** Basic chat TUI that can install via Docker

1. Project setup (Go modules, structure)
2. Chat TUI with bubbletea
3. LLM client (OpenRouter first)
4. Tool system framework
5. System detection tools
6. Docker tools (compose up/down/logs)
7. Catalog embedding (bundles, ecosystems)
8. Basic installation flow
9. Cross-platform build

**Deliverable:** Can `laborforge` → chat → install standard bundle on Docker

### Phase 2: Full Docker Support

1. All Docker tools (exec, stats, backup)
2. Configuration management
3. Database tools (migrate, seed, backup)
4. Upgrade/rollback support
5. Health checks and diagnostics
6. Improved error handling

**Deliverable:** Complete Docker workflow

### Phase 3: Kubernetes Support

1. kubectl/cluster detection
2. Helm chart embedding
3. K8s tools (apply, pods, logs, port-forward)
4. Secrets management
5. Ingress configuration
6. Horizontal scaling

**Deliverable:** Full Kubernetes deployment

### Phase 4: Cloud Support

1. GCP tools (VM, Cloud SQL, Memorystore)
2. AWS tools (EC2, RDS, ElastiCache)
3. Azure tools (VMs, databases)
4. Terraform embedding
5. One-command cloud deploy

**Deliverable:** `laborforge install --target gcp` works

### Phase 5: Advanced Features

1. Offline bundles
2. Multi-cluster management
3. Plugin system for custom tools
4. Web UI companion
5. Self-update mechanism
6. Telemetry (opt-in)

---

## Dependencies

### Core

```go
require (
    github.com/charmbracelet/bubbletea v0.25.0   // TUI framework
    github.com/charmbracelet/lipgloss v0.9.1     // Styling
    github.com/charmbracelet/bubbles v0.17.1     // TUI components
    github.com/spf13/cobra v1.8.0                // CLI commands
    github.com/spf13/viper v1.18.2               // Configuration
    gopkg.in/yaml.v3 v3.0.1                      // YAML parsing
)
```

### LLM

```go
require (
    github.com/sashabaranov/go-openai v1.20.0    // OpenAI/OpenRouter
    // Anthropic SDK (or raw HTTP)
)
```

### Infrastructure

```go
require (
    github.com/docker/docker v24.0.0             // Docker API
    github.com/docker/compose/v2 v2.24.0         // Compose
    k8s.io/client-go v0.29.0                     // Kubernetes
    helm.sh/helm/v3 v3.14.0                      // Helm
)
```

### Cloud

```go
require (
    cloud.google.com/go v0.112.0                 // GCP
    github.com/aws/aws-sdk-go-v2 v1.24.0         // AWS
    github.com/Azure/azure-sdk-for-go v68.0.0    // Azure
)
```

---

## Example Tool Implementation

```go
// internal/tools/docker.go

package tools

import (
    "context"
    "github.com/docker/docker/client"
)

type DockerTools struct {
    client *client.Client
}

func NewDockerTools() (*DockerTools, error) {
    cli, err := client.NewClientWithOpts(client.FromEnv)
    if err != nil {
        return nil, err
    }
    return &DockerTools{client: cli}, nil
}

// Tool: docker_check
func (d *DockerTools) Check(ctx context.Context) (*ToolResult, error) {
    info, err := d.client.Info(ctx)
    if err != nil {
        return &ToolResult{
            Success: false,
            Error:   "Docker is not running or not accessible",
        }, nil
    }

    return &ToolResult{
        Success: true,
        Data: map[string]any{
            "version":    info.ServerVersion,
            "containers": info.Containers,
            "images":     info.Images,
            "memory":     info.MemTotal,
        },
    }, nil
}

// Tool: docker_compose_up
func (d *DockerTools) ComposeUp(ctx context.Context, args ComposeUpArgs) (*ToolResult, error) {
    // Implementation using compose API
    // Returns streaming progress
}

// Register tools
func (d *DockerTools) Register(registry *Registry) {
    registry.Add(Tool{
        Name:        "docker_check",
        Description: "Check if Docker is running and get system info",
        Parameters:  nil,
        Handler:     d.Check,
    })

    registry.Add(Tool{
        Name:        "docker_compose_up",
        Description: "Start LaborForge containers using Docker Compose",
        Parameters: []Parameter{
            {Name: "detach", Type: "boolean", Default: true},
            {Name: "build", Type: "boolean", Default: false},
        },
        Handler:     d.ComposeUp,
    })
}
```

---

## Success Metrics

1. **Installation success rate** > 95% on first try
2. **Time to running** < 5 minutes for Docker
3. **Binary size** < 50MB
4. **Startup time** < 500ms
5. **Zero external dependencies** at runtime
6. **Works offline** after initial setup

---

## Related Files

- `imports/catalog/` - Bundle and ecosystem definitions (embedded into CLI)
- `docker/` - Docker Compose files (templates embedded)
- `helm/` - Kubernetes Helm charts (embedded)
- `terraform/` - Cloud infrastructure templates (embedded)
