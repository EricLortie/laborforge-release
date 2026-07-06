# CLI - CLAUDE.md

Go CLI application for LaborForge platform management. Interactive menu-driven interface with LLM-callable tools.

## CRITICAL: Building the CLI

**Use `make local` from the `cli/` directory.**  Auto-detects the OS
and produces the binary at the path host launchers expect
(`cli/laborforge.exe` on Windows; `cli/laborforge` on Linux/Mac):

```bash
cd cli
make local           # canonical dev build
```

`make` with no arguments now also runs `local`, so a bare `make` does
the right thing.

**Prefer `make local`** for dev — it's the canonical, leanest build. `make
build` now depends on `local`, so it ALSO refreshes the dev-path binary
(`cli/laborforge[.exe]`) before producing the `cli/build/laborforge` release
artefact — it no longer leaves a stale binary masking your change. Either
works now; `local` is just faster (it skips the extra artefact).

If you must invoke `go build` directly (e.g. in a script that can't
shell out to make), the equivalent commands are:

```bash
cd cli
go build -o laborforge.exe ./cmd/laborforge   # Windows
go build -o laborforge ./cmd/laborforge       # Linux/Mac
```

## Quick Reference

```bash
# Build (from cli/ directory)
cd cli
make local              # Local dev build (matches launcher expectations) ← canonical
make build              # Release artefact under cli/build/ (NOT what dev workflows need)
make build-all          # All platforms (release)

# Test
make test               # All tests
make test-coverage      # With HTML report

# Run
./laborforge            # Interactive mode (default)
./laborforge --chat     # Chat-driven TUI
```

## LLM Provider Architecture

**IMPORTANT**: The CLI has TWO modes for LLM access, designed for different scenarios:

### Mode 1: Direct Providers (Pre-Installation)
**Use case**: Installing LaborForge when the stack isn't running yet

- Providers: `openrouter`, `anthropic`, `openai`, `ollama`
- Requires API key configuration
- Simple, standalone implementation
- CLI tools only (no MCP, no memory)
- Files: `internal/llm/openrouter.go`, `anthropic.go`, etc.

### Mode 2: Platform API (Post-Installation)
**Use case**: Stack is running, leverage full platform capabilities

- Provider: `laborforge`
- Uses public API endpoints (`/api/public/agents/{id}/chat`)
- No authentication required
- Full platform features: LangGraph execution, MCP tools, memory, proper provider handling
- File: `internal/llm/laborforge.go`

### Automatic Selection

The chat mode (`--chat`, post-reset review) automatically:
1. Checks if stack is healthy (`/health` endpoint)
2. If running → uses platform API with admin agent
3. If not running → falls back to direct providers

See `internal/app/app.go:tryLaborForgeClient()` for the preference logic.

### Why Both Modes Exist

The simple direct providers are **required** for installation scenarios where the platform doesn't exist yet. The platform API is an **enhancement** when available, not a replacement.

### Debugging

If the platform agents work (chatting in the web UI), but the CLI chat fails, check:
1. Is the CLI using the `laborforge` provider or falling back to direct?
2. Log output shows: `Using LaborForge API for chat` (good) vs `falling back to direct provider` (check why)

### Configuration Precedence

1. **LaborForge API** (if stack is running and has enabled agents)
2. Environment variables (`LABORFORGE_LLM_PROVIDER`, `OPENROUTER_API_KEY`, etc.)
3. Config files (`laborforge.yaml`, `~/.laborforge/config.yaml`)
4. `config/api_keys.yaml` (backend config, read by CLI)
5. Defaults (openrouter + anthropic/claude-sonnet-4)

## Architecture

**Layered design:**
- `cmd/laborforge/main.go` - Entry point (minimal)
- `internal/cli/` - Command handlers, menu system
- `internal/tools/` - LLM-callable tools (auto-registered)

- `internal/domain/` - Core types and interfaces
- `internal/provider/` - LLM provider implementations
- `internal/ui/` - Terminal UI components (Lipgloss/Bubbletea)

**Key patterns:**
- **Tool auto-registration**: Tools register via `init()` functions, triggered by blank imports in `cli/cli.go`
- **Two registries**: CommandRegistry (Cobra CLI) and ToolRegistry (LLM-callable tools)
- **Cascading config**: Environment → file → defaults (see `internal/config/loader.go`)
- **Global singletons**: `GlobalRegistry()`, `Global()` for tool registry

## Package Analyzer (`lf analyze`)

Pre-seed validator that runs three layers against `imports/packages/**`:
structural (reader validations), composition (slug alignment, platform prompt
presence, stale rebrand, `ASSEMBLY_ORDER` drift), and security (signatures,
capability wildcards, prompt injection, risk score).

Produces a single `ImportAnalysisReport` with verdict `pass|escalate|reject`.

```bash
lf analyze                               # human summary, exit 0 on pass
lf analyze --profile=strict              # treat packages as untrusted externals
lf analyze --fail-on=escalate            # exit 2 on escalate OR reject
lf analyze --json > report.json          # full per-package report
lf analyze --docker=false                # run against host python (no container)
lf analyze --root /custom/path           # override the imports root
```

Exit codes: `0` pass / `1` analyzer crash / `2` verdict breached `--fail-on`.

**Two profiles:**
- `seed` (default) — bundled platform packages are trusted code. Security
  findings are informational; only structural + composition errors block.
- `strict` — untrusted external uploads. Security findings become blockers.

**Implementation:**
- CLI: `cli/internal/cli/analyze.go` (Go wrapper, builds a Python driver)
- Reset gate: `cli/internal/tools/lifecycle/analyzer_gate.go` (shared helper)
- Analyzer: `modules/import_package/analyzer.py` (single source of truth)
- Exposed via HTTP at `/api/admin/packages/analyze` and MCP tools
  `analyze_package_imports` / `get_package_analysis_summary` on the admin server.

## Reset System

The CLI provides an interactive reset menu for platform resets with profile-based configuration.

### Pre-Seed Analyzer Gate (Step 6d)

Before the seed step, `reset` calls the package analyzer in seed profile and
halts the reset if verdict is `reject`. This catches missing manifests,
composition bugs (slug mismatches), and cross-package corruption before any
DB write occurs.

- `verdict == reject` → hard halt. Operator runs `lf analyze` to see details.
- `verdict == escalate` → warning surfaced in progress UI; reset continues.
- `verdict == pass` → proceed silently to seed.

The gate fails open only when the analyzer itself cannot run (e.g. stack
not yet up); it never silently swallows a reject verdict.

### Reset Profiles

| Profile | Description | MCP Servers | Est. Time |
|---------|-------------|-------------|-----------|
| `minimal` | Absolute minimum for quick testing | 28/37 | ~2 min |
| `dev` | Fast development reset, skip AI generation | 31/37 | ~5 min |
| `standard` | Full reset with all features | 37/37 | ~15 min |
| `full` | Complete with tests & simulations | 37/37 | ~30 min |
| `custom` | User-configured options | Variable | Variable |

### Running a Reset

```bash
# Interactive menu (recommended)
./laborforge
# Select "Reset (Full)" or "Reset (Dev)" from menu

# Or via tool directly
./laborforge --chat
> Use the reset tool with profile=dev
```

### Data Preservation Across Resets

A reset drops **every** table. Pass `snapshot_first=true` (tool) / `--snapshot-first`
to snapshot each tenant's agents, memories, eval, degradation, and timeline
before the wipe and restore them after seeding. Credentials re-seed from
`config/api_keys.yaml` (all runtime `ecosystem_secrets` have a seed source — but
runtime-only edits to secrets do NOT round-trip to the yaml, so mirror them
first). **Conversations, uploaded files, and cost/federation/checkpoint data are
not preserved.** Full survives-vs-lost table, the credential re-seed audit, and
manual export options:
[docs/operations/RESET_AND_DATA_PRESERVATION.md](../docs/operations/RESET_AND_DATA_PRESERVATION.md).

### MCP Server Profiles

The reset selectively starts MCP servers based on profile options:

| Skip Flag | MCP Servers Affected |
|-----------|---------------------|
| `SkipVision` | mcp-vision |
| `SkipBrowser` | mcp-browser |
| `SkipSocial` | mcp-social, mcp-collaboration, mcp-discovery |
| `SkipFederation` | mcp-federation |
| `SkipClaudeCode` | mcp-claude-code |
| `SkipExternalSkills` | mcp-external-skills |

Core MCP servers (14) and infrastructure servers (14) are always started.

### Reset System Files

| File | Purpose |
|------|---------|
| `internal/tools/lifecycle/reset.go` | Main reset tool implementation |
| `internal/tools/lifecycle/reset_options.go` | Profile definitions, option structs |
| `internal/tools/lifecycle/mcp_profiles.go` | MCP server categorization and filtering |
| `internal/tui/reset_menu.go` | Interactive Bubbletea TUI menu |

### Environment Variables (Seed Control)

| Variable | Effect |
|----------|--------|
| `SKIP_VOICE_SEEDING` | Skip voice settings |
| `SKIP_VIDEO_CONFIG` | Skip video configuration |
| `SKIP_SOCIAL_FEATURES` | Skip social rooms/reactions |
| `SKIP_FEDERATION` | Skip ActivityPub setup |
| `SKIP_DOCUMENT_SEEDING` | Skip all documents |
| `LIMIT_DOCUMENT_SEEDING` | Limit to 5 docs per ecosystem |
| `MCP_COMPLIANCE_SKIP` | Skip MCP compliance audit |
| `ENABLE_ECOSYSTEM_BRANDING_SEEDING` | AI-generated logos/covers (set to "false" to skip) |
| `ENABLE_AGENT_AVATAR_SEEDING` | AI-generated avatars (set to "true" to enable; default off) |

## Key Files

| File | Purpose |
|------|---------|
| `internal/app/app.go` | Chat mode entry point, LLM client selection |
| `internal/cli/cli.go` | CLI struct, command registration hub |
| `internal/cli/menu.go` | Menu system, agent chat handling |
| `internal/cli/registry.go` | CommandRegistry with thread-safe access |
| `internal/tools/registry.go` | Tool auto-discovery and registration |
| `internal/tools/types.go` | Tool interface definition |
| `internal/config/loader.go` | Cascading configuration, API key loading |
| `internal/llm/client.go` | LLM client interface and factory |
| `internal/llm/laborforge.go` | LaborForge API client (talks to platform agents) |
| `internal/llm/openrouter.go` | Direct OpenRouter client |
| `internal/domain/errors.go` | Structured error types with codes |

## Adding a New Tool

1. Create file in `internal/tools/{category}/` (e.g., `internal/tools/docker/new_tool.go`)
2. Implement `Tool` interface
3. Register in `init()`:
   ```go
   func init() {
       tools.Register(&NewTool{})
   }
   ```
4. Ensure blank import exists in `internal/tools/imports.go`

## Tool Interface

```go
type Tool interface {
    Name() string
    Description() string
    Execute(args map[string]any) (*Result, error)
}

// Optional metadata
type ToolWithMetadata interface {
    Tool
    Metadata() Metadata  // Category, flags, schema
}
```

## Configuration

**File locations (in order):**
1. `./laborforge.yaml`
2. `~/.laborforge/laborforge.yaml`
3. `~/.config/laborforge/laborforge.yaml`

**Environment variables:**
- `LABORFORGE_LLM_PROVIDER` - Provider name (openrouter, openai, etc.)
- `LABORFORGE_LLM_MODEL` - Model ID
- `OPENROUTER_API_KEY`, `ANTHROPIC_API_KEY`, etc.

## Windows Bat Files

| File | Location | Executable Path |
|------|----------|-----------------|
| `cli/LaborForge.bat` | Main launcher | `cli/laborforge.exe` |
| `WINDOWS_LAUNCH_LABORFORGE.bat` | Root shortcut | `cli/build/laborforge.exe` |

**After modifying CLI code, rebuild to `cli/laborforge.exe`** for the bat file to pick up changes.

## Gotchas

1. **Build location**: Use `make local` (or `make` bare) from `cli/` — it auto-detects the OS and produces the binary where the host launchers expect. `make build` now depends on `local`, so it refreshes that same dev binary too (plus the `cli/build/` release artefact); the old "stale binary masks your change" footgun is fixed. `make install` puts both `laborforge` and `lf` on GOPATH/bin.
2. **Type assertions without checking**: Some code does `args["confirm"].(bool)` - if wrong type, silently becomes zero value
3. **Global singletons**: Testing requires resetting global state; not fully dependency-injected
4. **init() ordering**: Tool registration order can matter if tools depend on each other
5. **Two command systems**: Cobra commands in `cli/` and Tool registry in `tools/` - use tools for LLM-callable operations
6. **LLM provider fallback**: Chat mode tries `laborforge` provider first, falls back to direct. Check logs to see which is being used.
7. **Tool Parameters JSON Schema**: The `Parameters()` method must return valid JSON Schema. Do NOT put `"required": true` inside property definitions - use only the top-level `"required": []string{...}` array. Invalid schemas cause OpenRouter to return "Provider returned error" with HTTP 400.
8. **Tool calling protocol**: OpenRouter/OpenAI require proper tool_call_id tracking. When LLM returns tool calls, the assistant message must include `tool_calls` array, and tool result messages must include `tool_call_id`. The `llm.Message` struct has these fields - use them.

## Troubleshooting

### "Provider returned error" in CLI chat but web UI works

1. **Check which provider CLI is using** - Look for log line:
   - `Using LaborForge API for chat agent=admin` = Good, using platform
   - `falling back to direct provider` = Problem, not using platform

2. **Rebuild CLI to correct location**:
   ```bash
   cd cli
   make local
   ```

3. **Verify stack is running**: The CLI tries `localhost:17000` to connect to the API

### Changes not taking effect

The bat file uses `cli/laborforge.exe`. If you built elsewhere, your changes won't be seen:
```bash
# WRONG - builds to repo root
cd /path/to/laborforge
go build -o laborforge.exe ./cli/cmd/laborforge

# WRONG - builds to cli/build/laborforge (release path; launcher ignores it)
cd /path/to/laborforge/cli
make build

# CORRECT - builds to cli/laborforge[.exe] via Makefile auto-detect
cd /path/to/laborforge/cli
make local
```

### CLI can't find API key

The CLI reads API keys from (in order):
1. `LABORFORGE_LLM_API_KEY` env var
2. Provider-specific env vars (`OPENROUTER_API_KEY`, etc.)
3. `config/api_keys.yaml` in the repo

If using `laborforge` provider, no API key needed - it uses the platform's configuration.

## Dependencies

- `github.com/spf13/cobra` - CLI framework
- `github.com/spf13/viper` - Configuration
- `github.com/charmbracelet/bubbletea` - TUI framework
- `github.com/charmbracelet/lipgloss` - Terminal styling

See `go.mod` for full dependency list.
