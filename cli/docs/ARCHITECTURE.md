# LaborForge CLI Architecture

## Current State Assessment

### What We Have
```
cli/
├── cmd/laborforge/main.go     # Entry point (594 lines - TOO BIG)
├── internal/
│   ├── app/                   # App lifecycle
│   ├── catalog/               # Bundle definitions
│   ├── compose/               # Docker abstraction
│   ├── config/                # State persistence
│   ├── install/               # Platform detection
│   ├── llm/                   # LLM clients
│   ├── setup/                 # Setup wizard
│   ├── tools/                 # Tool registry + implementations
│   ├── tui/                   # TUI screens (menu, chat)
│   └── ui/                    # UI primitives (theme, components)
```

### Issues Identified

| Issue | Severity | Impact |
|-------|----------|--------|
| main.go is monolithic (594 lines) | High | Hard to maintain, test, extend |
| No dependency injection | High | Tight coupling, hard to test |
| No interface abstractions | High | Can't swap implementations |
| Hardcoded strings everywhere | Medium | No i18n, hard to customize |
| No structured logging | Medium | Hard to debug in production |
| No error types | Medium | Inconsistent error handling |
| Limited test coverage | High | Regression risk |
| No component registry | Medium | Can't dynamically load components |
| Theme not configurable | Low | Can't customize appearance |
| No plugin system | Medium | Can't extend without code changes |

---

## Target Architecture

### Clean Architecture Layers

```
┌─────────────────────────────────────────────────────────────────┐
│                        PRESENTATION                              │
│  cmd/laborforge/         Entry point, CLI parsing                │
│  internal/cli/           Command handlers                        │
│  internal/tui/           Terminal UI screens                     │
│  internal/ui/            UI component library                    │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                        APPLICATION                               │
│  internal/app/           Application services                    │
│  internal/workflow/      Multi-step workflows                    │
│  internal/setup/         Setup orchestration                     │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                          DOMAIN                                  │
│  internal/domain/        Core types, interfaces                  │
│  internal/provider/      Provider abstractions                   │
│  internal/platform/      Platform abstractions                   │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                       INFRASTRUCTURE                             │
│  internal/llm/           LLM client implementations              │
│  internal/docker/        Docker/Compose implementations          │
│  internal/storage/       Config/state persistence                │
│  internal/logging/       Structured logging                      │
└─────────────────────────────────────────────────────────────────┘
```

### Directory Structure (Target)

```
cli/
├── cmd/
│   └── laborforge/
│       └── main.go              # Minimal entry point (~50 lines)
│
├── internal/
│   ├── app/                     # Application container
│   │   ├── app.go               # Main app struct with DI
│   │   ├── options.go           # Functional options
│   │   └── lifecycle.go         # Startup/shutdown
│   │
│   ├── cli/                     # Command handlers
│   │   ├── root.go              # Root command setup
│   │   ├── version.go           # Version command
│   │   ├── doctor.go            # Doctor command
│   │   ├── status.go            # Status command
│   │   ├── health.go            # Health command
│   │   ├── setup.go             # Setup command
│   │   └── install.go           # Install command
│   │
│   ├── domain/                  # Core domain types
│   │   ├── provider.go          # Provider interface
│   │   ├── platform.go          # Platform state types
│   │   ├── bundle.go            # Bundle definitions
│   │   ├── errors.go            # Domain error types
│   │   └── events.go            # Domain events
│   │
│   ├── provider/                # Provider abstractions
│   │   ├── llm/                 # LLM provider interface
│   │   │   ├── provider.go      # Interface definition
│   │   │   ├── registry.go      # Provider registry
│   │   │   ├── openrouter/      # OpenRouter implementation
│   │   │   ├── anthropic/       # Anthropic implementation
│   │   │   ├── openai/          # OpenAI implementation
│   │   │   ├── google/          # Google implementation
│   │   │   └── ollama/          # Ollama implementation
│   │   │
│   │   └── platform/            # Platform provider interface
│   │       ├── provider.go      # Interface definition
│   │       ├── docker/          # Docker Compose implementation
│   │       └── kubernetes/      # Future: K8s implementation
│   │
│   ├── service/                 # Application services
│   │   ├── setup/               # Setup service
│   │   ├── health/              # Health check service
│   │   ├── doctor/              # Diagnostics service
│   │   └── install/             # Installation service
│   │
│   ├── ui/                      # UI Component Library
│   │   ├── theme/               # Theming system
│   │   │   ├── theme.go         # Theme interface
│   │   │   ├── default.go       # Default theme
│   │   │   ├── colors.go        # Color definitions
│   │   │   └── config.go        # Theme configuration
│   │   │
│   │   ├── components/          # Reusable components
│   │   │   ├── component.go     # Base component interface
│   │   │   ├── box.go           # Box/card component
│   │   │   ├── list.go          # List component
│   │   │   ├── table.go         # Table component
│   │   │   ├── input.go         # Input component
│   │   │   ├── select.go        # Select/menu component
│   │   │   ├── progress.go      # Progress bar component
│   │   │   ├── spinner.go       # Spinner component
│   │   │   ├── badge.go         # Status badge component
│   │   │   └── divider.go       # Divider component
│   │   │
│   │   ├── layout/              # Layout components
│   │   │   ├── header.go        # Header/banner
│   │   │   ├── footer.go        # Footer/status bar
│   │   │   ├── sidebar.go       # Sidebar layout
│   │   │   └── wizard.go        # Wizard layout
│   │   │
│   │   └── text/                # Text utilities
│   │       ├── format.go        # Text formatting
│   │       ├── wrap.go          # Text wrapping
│   │       └── highlight.go     # Syntax highlighting
│   │
│   ├── tui/                     # TUI Screens
│   │   ├── screen.go            # Screen interface
│   │   ├── manager.go           # Screen manager
│   │   ├── screens/             # Screen implementations
│   │   │   ├── welcome.go       # Welcome screen
│   │   │   ├── menu.go          # Main menu screen
│   │   │   ├── chat.go          # Chat screen
│   │   │   ├── setup/           # Setup wizard screens
│   │   │   └── install/         # Install wizard screens
│   │   └── shared/              # Shared TUI state
│   │
│   ├── config/                  # Configuration
│   │   ├── config.go            # Config types
│   │   ├── loader.go            # Config loading
│   │   ├── validator.go         # Config validation
│   │   └── defaults.go          # Default values
│   │
│   ├── storage/                 # Persistence
│   │   ├── storage.go           # Storage interface
│   │   ├── file.go              # File-based storage
│   │   └── keyring.go           # Secure credential storage
│   │
│   ├── logging/                 # Logging
│   │   ├── logger.go            # Logger interface
│   │   ├── console.go           # Console logger
│   │   └── file.go              # File logger
│   │
│   └── i18n/                    # Internationalization
│       ├── i18n.go              # Translation interface
│       ├── en.go                # English strings
│       └── loader.go            # Translation loading
│
├── pkg/                         # Public packages (if any)
│   └── version/                 # Version info
│
├── configs/                     # Default configurations
│   ├── theme.yaml               # Default theme
│   └── providers.yaml           # Provider definitions
│
├── scripts/                     # Build scripts
│   ├── build.sh                 # Build script
│   └── release.sh               # Release script
│
├── docs/                        # Documentation
│   ├── ARCHITECTURE.md          # This file
│   ├── COMPONENTS.md            # Component library docs
│   └── EXTENDING.md             # Extension guide
│
└── tests/                       # Test utilities
    ├── mocks/                   # Generated mocks
    └── fixtures/                # Test fixtures
```

---

## Component Library Design

### Base Component Interface

```go
// Component is the base interface for all UI components
type Component interface {
    // Render returns the styled string representation
    Render() string

    // Width returns the component width
    Width() int

    // Height returns the component height
    Height() int
}

// InteractiveComponent adds input handling
type InteractiveComponent interface {
    Component

    // Update handles input
    Update(msg tea.Msg) (InteractiveComponent, tea.Cmd)

    // Focused returns whether component has focus
    Focused() bool

    // Focus sets focus state
    Focus()
    Blur()
}
```

### Theme Interface

```go
// Theme defines the visual theme
type Theme interface {
    // Colors
    Primary() lipgloss.Color
    Secondary() lipgloss.Color
    Success() lipgloss.Color
    Warning() lipgloss.Color
    Error() lipgloss.Color

    // Text colors
    Text() lipgloss.Color
    TextMuted() lipgloss.Color
    TextDim() lipgloss.Color

    // Surface colors
    Surface() lipgloss.Color
    Background() lipgloss.Color
    Border() lipgloss.Color

    // Typography
    FontHeading() string
    FontBody() string

    // Spacing
    Padding() int
    Margin() int

    // Component styles
    BoxStyle() lipgloss.Style
    ButtonStyle() lipgloss.Style
    InputStyle() lipgloss.Style
}
```

### Provider Interface

```go
// LLMProvider defines the LLM provider interface
type LLMProvider interface {
    // Metadata
    ID() string
    Name() string
    Description() string

    // Configuration
    RequiresAPIKey() bool
    ValidateConfig(cfg ProviderConfig) error

    // Operations
    Chat(ctx context.Context, req ChatRequest) (*ChatResponse, error)
    ListModels(ctx context.Context) ([]Model, error)
    ValidateKey(ctx context.Context, key string) error
}

// ProviderRegistry manages providers
type ProviderRegistry interface {
    Register(provider LLMProvider)
    Get(id string) (LLMProvider, bool)
    List() []LLMProvider
    Default() LLMProvider
}
```

---

## Dependency Injection

### Application Container

```go
// App is the main application container
type App struct {
    // Core
    config    *Config
    logger    Logger
    theme     Theme

    // Registries
    providers ProviderRegistry
    commands  CommandRegistry
    screens   ScreenRegistry

    // Services
    setup     SetupService
    health    HealthService
    doctor    DoctorService
    install   InstallService
}

// NewApp creates a new application with options
func NewApp(opts ...Option) (*App, error) {
    app := &App{
        config: DefaultConfig(),
        logger: NewConsoleLogger(),
        theme:  NewDefaultTheme(),
    }

    for _, opt := range opts {
        if err := opt(app); err != nil {
            return nil, err
        }
    }

    return app, nil
}

// Option is a functional option
type Option func(*App) error

func WithConfig(cfg *Config) Option {
    return func(a *App) error {
        a.config = cfg
        return nil
    }
}

func WithLogger(l Logger) Option {
    return func(a *App) error {
        a.logger = l
        return nil
    }
}

func WithTheme(t Theme) Option {
    return func(a *App) error {
        a.theme = t
        return nil
    }
}
```

---

## Error Handling

### Domain Errors

```go
// ErrorCode represents error categories
type ErrorCode string

const (
    ErrCodeConfig      ErrorCode = "CONFIG"
    ErrCodeProvider    ErrorCode = "PROVIDER"
    ErrCodeNetwork     ErrorCode = "NETWORK"
    ErrCodeDocker      ErrorCode = "DOCKER"
    ErrCodeValidation  ErrorCode = "VALIDATION"
    ErrCodeInternal    ErrorCode = "INTERNAL"
)

// DomainError is a structured error
type DomainError struct {
    Code    ErrorCode
    Message string
    Cause   error
    Details map[string]interface{}
}

func (e *DomainError) Error() string {
    if e.Cause != nil {
        return fmt.Sprintf("[%s] %s: %v", e.Code, e.Message, e.Cause)
    }
    return fmt.Sprintf("[%s] %s", e.Code, e.Message)
}

// Error constructors
func NewConfigError(msg string, cause error) *DomainError {
    return &DomainError{Code: ErrCodeConfig, Message: msg, Cause: cause}
}

func NewProviderError(msg string, cause error) *DomainError {
    return &DomainError{Code: ErrCodeProvider, Message: msg, Cause: cause}
}
```

---

## Testing Strategy

### Test Structure

```
tests/
├── unit/                    # Unit tests (per package)
├── integration/             # Integration tests
├── e2e/                     # End-to-end tests
├── mocks/                   # Generated mocks
└── fixtures/                # Test data
```

### Mock Generation

```go
//go:generate mockgen -source=provider.go -destination=../tests/mocks/provider_mock.go
```

### Test Helpers

```go
// testutil package
func NewTestApp(t *testing.T, opts ...app.Option) *app.App {
    t.Helper()
    // Create app with test defaults
}

func NewMockProvider(t *testing.T) *MockLLMProvider {
    t.Helper()
    // Create mock provider
}
```

---

## Migration Plan

### Phase 1: Foundation (Current Sprint)
- [ ] Create domain types and interfaces
- [ ] Create component library base
- [ ] Create theme system
- [ ] Create logging system
- [ ] Create error types

### Phase 2: Refactor Core (Next Sprint)
- [ ] Extract commands from main.go
- [ ] Implement provider registry
- [ ] Refactor LLM clients to interface
- [ ] Add dependency injection

### Phase 3: Polish (Following Sprint)
- [ ] Complete component library
- [ ] Add comprehensive tests
- [ ] Add configuration loading
- [ ] Documentation

### Phase 4: Extend
- [ ] Plugin system for providers
- [ ] Plugin system for commands
- [ ] Internationalization
- [ ] Telemetry (optional)

---

## Build System

### Makefile

```makefile
VERSION ?= $(shell git describe --tags --always --dirty)
COMMIT  ?= $(shell git rev-parse --short HEAD)
DATE    ?= $(shell date -u +"%Y-%m-%dT%H:%M:%SZ")

LDFLAGS := -X main.version=$(VERSION) \
           -X main.commit=$(COMMIT) \
           -X main.date=$(DATE)

.PHONY: build
build:
	go build -ldflags "$(LDFLAGS)" -o bin/laborforge ./cmd/laborforge

.PHONY: test
test:
	go test -v -race -coverprofile=coverage.out ./...

.PHONY: lint
lint:
	golangci-lint run

.PHONY: generate
generate:
	go generate ./...

.PHONY: release
release:
	goreleaser release --clean
```

---

## Next Steps

1. **Immediate**: Create the foundation packages (domain, ui/theme, logging)
2. **Short-term**: Refactor main.go into cli/ package
3. **Medium-term**: Complete component library
4. **Long-term**: Plugin system and i18n
