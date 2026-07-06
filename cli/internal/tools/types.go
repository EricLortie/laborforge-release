// Package tools provides the tool execution framework for the LaborForge CLI.
//
// Tools are organized into category packages (docker, database, lifecycle, config,
// cloud, health, testing, exports, security, federation, simulation, skill,
// openclaw, computer control, mcp, packages, etc.) and auto-register themselves
// via init() functions. This allows new tools to be added by simply creating a
// new file in the appropriate package.
//
// Architecture:
//
//	tools/
//	├── types.go         # Shared types (Tool interface, Result)
//	├── registry.go      # Global registry with auto-discovery
//	├── docker/          # Docker-related tools
//	│   ├── pull.go
//	│   ├── compose.go
//	│   └── init.go      # Registers all docker tools
//	├── database/        # Database tools
//	├── lifecycle/       # Reset, rebuild, restart
//	├── system/          # System checks
//	├── catalogtools/    # Bundle/ecosystem catalog
//	├── healthtools/     # Health checks and diagnostics
//	├── testtools/       # Test running and logs
//	├── config/          # API key and environment config
//	├── cloud/           # GCP and cloud operations
//	└── exports/         # Export download tools
//
// Adding a new tool:
//  1. Create a new file in the appropriate category package
//  2. Implement the Tool interface
//  3. Add registration in the package's init.go
package tools

// Result represents the outcome of a tool execution
type Result struct {
	// Success indicates if the tool executed successfully
	Success bool `json:"success"`

	// Message is the human-readable output
	Message string `json:"message"`

	// Error contains error details if Success is false
	Error string `json:"error,omitempty"`

	// Data contains structured output for programmatic use
	Data any `json:"data,omitempty"`
}

// Tool defines the interface for executable tools.
// All tools must implement this interface to be registered.
type Tool interface {
	// Name returns the tool's unique identifier (e.g., "docker_compose_up")
	Name() string

	// Description returns a human-readable description for the LLM
	Description() string

	// Parameters returns the JSON schema for the tool's parameters.
	// This is used by the LLM to understand how to call the tool.
	Parameters() map[string]any

	// Execute runs the tool with the given arguments and returns a Result.
	Execute(args map[string]any) (*Result, error)
}

// Category represents a logical grouping of tools
type Category string

const (
	CategoryDocker          Category = "docker"
	CategoryDatabase        Category = "database"
	CategorySystem          Category = "system"
	CategoryLifecycle       Category = "lifecycle"
	CategoryCatalog         Category = "catalog"
	CategoryHealth          Category = "health"
	CategoryTesting         Category = "testing"
	CategoryConfig          Category = "config"
	CategoryCloud           Category = "cloud"
	CategoryExports         Category = "exports"
	CategorySecurity        Category = "security"
	CategoryPasswordGate    Category = "password_gate"
	CategoryFederation      Category = "federation"
	CategorySimulation      Category = "simulation"
	CategorySkill           Category = "skill"
	CategoryOpenClaw        Category = "openclaw"
	CategoryComputerControl Category = "computer_control"
	CategoryMCP             Category = "mcp"
	CategoryPackages        Category = "packages"
)

// ToolMetadata provides additional information about a tool
type ToolMetadata struct {
	// Category is the logical grouping
	Category Category

	// RequiresDocker indicates if Docker must be running
	RequiresDocker bool

	// RequiresAPI indicates if the API must be accessible
	RequiresAPI bool

	// Dangerous indicates if this tool can cause data loss
	Dangerous bool
}

// ToolWithMetadata extends Tool with optional metadata
type ToolWithMetadata interface {
	Tool
	Metadata() ToolMetadata
}
