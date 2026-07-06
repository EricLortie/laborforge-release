# LaborForge CLI

A chat-driven CLI for installing, configuring, and managing LaborForge — the source-available autonomous AI ecosystem.

**LaborForge Console** ([`desktop/README.md`](desktop/README.md)) is the intended double-click front door: a Wails operator shell over the same `internal/appservice` backend that drives lifecycle, reset, disk, and stack health. The Console (`wails build` → `LaborForge.exe`) now drives the full setup journey (bootstrap → reset → smoke → handoff) — a functional beta, not yet CI-built, so the supported bring-up today is still **`lf`** (this binary). See [`docs/plans/CONSOLE_IA.md`](../docs/plans/CONSOLE_IA.md) for the target operator UI.

## Features

- **Chat-Driven Interface**: Natural language interaction powered by LLM
- **Multi-Environment Support**: Docker, Kubernetes, GCP, AWS, Azure
- **Single Binary**: Zero runtime dependencies, cross-platform
- **Tool System**: Extensible tools for system detection, Docker management, and more
- **Multiple LLM Providers**: OpenRouter, Anthropic, OpenAI, Ollama

## Installation

### Quick Install (curl)

```bash
curl -sSL https://get.laborforge.io | sh
```

### macOS (Homebrew)

```bash
brew install laborforge/tap/laborforge
```

### Windows (winget)

```powershell
winget install laborforge
```

### From Source

```bash
# Clone the repository
git clone https://github.com/laborforge/cli.git
cd cli

# Build
make build

# Install to GOPATH/bin
make install
```

## Usage

### Interactive Mode (Default)

```bash
laborforge
```

This starts the chat-driven TUI where you can:
- "Install LaborForge with the minimal bundle"
- "What bundles are available?"
- "Check if Docker is running"
- "Show me the logs"

### Non-Interactive Commands

```bash
# Install with specific bundle and target
laborforge install --bundle standard --target docker

# Show status
laborforge status

# View logs
laborforge logs [service] [-f]

# Start/Stop services
laborforge start
laborforge stop

# Backup data
laborforge backup -o backup.tar.gz

# Show version
laborforge version
```

## Configuration

Configuration is loaded from (in order of precedence):

1. Environment variables (`LABORFORGE_*`)
2. `./laborforge.yaml`
3. `~/.laborforge/laborforge.yaml`
4. `~/.config/laborforge/laborforge.yaml`
5. `/etc/laborforge/laborforge.yaml`

### Environment Variables

```bash
# LLM Provider Configuration
export LABORFORGE_LLM_PROVIDER=openrouter  # openrouter, anthropic, openai, ollama
export LABORFORGE_LLM_MODEL=anthropic/claude-sonnet-4
export LABORFORGE_LLM_API_KEY=your-api-key

# Or use provider-specific keys
export OPENROUTER_API_KEY=your-key
export ANTHROPIC_API_KEY=your-key
export OPENAI_API_KEY=your-key

# Target Environment
export LABORFORGE_TARGET=docker  # docker, kubernetes, gcp, aws, azure
```

### Configuration File

```yaml
# laborforge.yaml
llm:
  provider: openrouter
  model: anthropic/claude-sonnet-4
  # api_key: (use environment variable instead)

target:
  type: docker
  namespace: laborforge

docker:
  compose_file: docker-compose.yml
  project_name: laborforge
```

## Bundles

| Bundle | Description | Services |
|--------|-------------|----------|
| `minimal` | Essential services only | api, postgres, redis |
| `standard` | Full platform with UI | api, frontend, worker, postgres, redis, chroma |
| `full` | Everything including MCP | All standard + mcp-gateway, celery-beat |

## Development

### Prerequisites

- Go 1.22+
- Make

### Building

```bash
# Build for current platform
make build

# Build for all platforms
make build-all

# Run tests
make test

# Create release archives
make release
```

### Project Structure

```
cli/
├── cmd/laborforge/         # Main entry point
│   └── main.go
├── internal/
│   ├── app/               # Application orchestration
│   ├── catalog/           # Embedded bundle definitions
│   ├── config/            # Configuration management
│   ├── llm/               # LLM client implementations
│   │   ├── client.go      # Interface definition
│   │   ├── openrouter.go  # OpenRouter provider
│   │   ├── anthropic.go   # Anthropic provider
│   │   ├── openai.go      # OpenAI provider
│   │   └── ollama.go      # Ollama provider
│   ├── tools/             # Tool system
│   │   ├── registry.go    # Tool registry
│   │   ├── system.go      # System detection tools
│   │   └── docker.go      # Docker management tools
│   └── tui/               # Terminal UI
│       ├── model.go       # Bubbletea model
│       └── styles.go      # Lipgloss styles
├── go.mod
├── Makefile
└── .goreleaser.yaml
```

## License

Apache 2.0
