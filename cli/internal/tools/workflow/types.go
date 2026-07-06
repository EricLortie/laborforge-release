// Package workflow provides tools for running agential workflow diagnostics.
// It executes diagnostic scripts inside the API container and displays results.
package workflow

import "time"

// DiagnosticCategory represents a workflow diagnostic category
type DiagnosticCategory string

const (
	CategoryProvider  DiagnosticCategory = "provider"
	CategoryMCP       DiagnosticCategory = "mcp"
	CategoryGraph     DiagnosticCategory = "graph"
	CategoryMemory    DiagnosticCategory = "memory"
	CategoryExecution DiagnosticCategory = "execution"
	CategoryAll       DiagnosticCategory = "all"
)

// ValidCategories lists all valid diagnostic categories
var ValidCategories = []DiagnosticCategory{
	CategoryProvider,
	CategoryMCP,
	CategoryGraph,
	CategoryMemory,
	CategoryExecution,
	CategoryAll,
}

// CheckStatus represents the status of a diagnostic check
type CheckStatus string

const (
	StatusPass CheckStatus = "pass"
	StatusFail CheckStatus = "fail"
	StatusWarn CheckStatus = "warn"
	StatusSkip CheckStatus = "skip"
)

// DiagnosticCheck represents a single diagnostic check result
type DiagnosticCheck struct {
	Name    string      `json:"name"`
	Status  CheckStatus `json:"status"`
	Message string      `json:"message,omitempty"`
	Details any         `json:"details,omitempty"`
}

// DiagnosticSummary represents summary statistics for diagnostics
type DiagnosticSummary struct {
	Total int `json:"total"`
	Pass  int `json:"pass"`
	Fail  int `json:"fail"`
	Warn  int `json:"warn"`
	Skip  int `json:"skip"`
}

// DiagnosticResult represents the full result of a workflow diagnostic run
type DiagnosticResult struct {
	Category      DiagnosticCategory `json:"category"`
	CategoriesRun []string           `json:"categories_run,omitempty"`
	EcosystemID   int                `json:"ecosystem_id,omitempty"`
	AgentID       *int               `json:"agent_id,omitempty"`
	Checks        []DiagnosticCheck  `json:"checks"`
	Summary       DiagnosticSummary  `json:"summary"`
	DurationMs    int64              `json:"duration_ms"`
	Error         string             `json:"error,omitempty"`
	RawOutput     string             `json:"raw_output,omitempty"`
}

// HealthGrade represents the overall health grade of diagnostics
type HealthGrade string

const (
	GradeExcellent HealthGrade = "EXCELLENT"
	GradeGood      HealthGrade = "GOOD"
	GradeFair      HealthGrade = "FAIR"
	GradePoor      HealthGrade = "POOR"
	GradeUnknown   HealthGrade = "UNKNOWN"
)

// CategoryResults maps categories to their diagnostic results
type CategoryResults map[DiagnosticCategory]*DiagnosticResult

// AllCategoriesResult represents results from running all diagnostic categories
type AllCategoriesResult struct {
	Results     CategoryResults   `json:"results"`
	Summary     DiagnosticSummary `json:"summary"`
	Grade       HealthGrade       `json:"grade"`
	DurationMs  int64             `json:"duration_ms"`
	EcosystemID int               `json:"ecosystem_id"`
	AgentID     *int              `json:"agent_id,omitempty"`
}

// ContainerStatus represents the API container status
type ContainerStatus struct {
	Running bool   `json:"running"`
	Name    string `json:"name,omitempty"`
	Status  string `json:"status,omitempty"`
	Health  string `json:"health,omitempty"`
	Error   string `json:"error,omitempty"`
}

// DefaultTimeout returns the default timeout for workflow operations
func DefaultTimeout() time.Duration {
	return 5 * time.Minute
}

// GetHealthGrade determines the health grade based on summary
func GetHealthGrade(summary DiagnosticSummary) HealthGrade {
	if summary.Total == 0 {
		return GradeUnknown
	}
	if summary.Fail == 0 && summary.Warn == 0 {
		return GradeExcellent
	}
	if summary.Fail == 0 {
		return GradeGood
	}
	if summary.Fail <= 2 {
		return GradeFair
	}
	return GradePoor
}

// IsValidCategory checks if a category string is valid
func IsValidCategory(category string) bool {
	for _, c := range ValidCategories {
		if string(c) == category {
			return true
		}
	}
	return false
}

// CategoryDisplay returns human-readable category names
var CategoryDisplay = map[DiagnosticCategory]string{
	CategoryProvider:  "Provider Credentials",
	CategoryMCP:       "MCP Servers",
	CategoryGraph:     "Graph Factory",
	CategoryMemory:    "Memory Store",
	CategoryExecution: "Agent Execution",
	CategoryAll:       "All Categories",
}
