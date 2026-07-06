package remoteops

import (
	"time"
)

// Config holds remote ops configuration
type Config struct {
	BaseURL     string `json:"base_url"`
	APIKey      string `json:"api_key"`
	Provider    string `json:"provider"`     // e.g., "gcp"
	TargetType  string `json:"target_type"`  // e.g., "gce_compose"
	DisplayName string `json:"display_name"` // Human-readable name
}

// Response represents an ops API response
type Response struct {
	OK          bool                   `json:"ok"`
	StatusCode  int                    `json:"status_code"`
	URL         string                 `json:"url"`
	ContentType string                 `json:"content_type"`
	Data        map[string]interface{} `json:"data,omitempty"`
	RawText     string                 `json:"raw_text,omitempty"`
	Error       string                 `json:"error,omitempty"`
}

// StatusResponse represents the status endpoint response
type StatusResponse struct {
	Status      string           `json:"status"`
	Environment string           `json:"environment,omitempty"`
	Version     string           `json:"version,omitempty"`
	Uptime      int64            `json:"uptime_seconds,omitempty"`
	Database    bool             `json:"database"`
	Redis       bool             `json:"redis"`
	Workers     bool             `json:"workers"`
	Ecosystems  int              `json:"ecosystems,omitempty"`
	Agents      int              `json:"agents,omitempty"`
	Users       int              `json:"users,omitempty"`
	Metrics     map[string]int64 `json:"metrics,omitempty"`
}

// AnalyticsResponse represents extended analytics data
type AnalyticsResponse struct {
	Agents          []AgentSummary         `json:"agents,omitempty"`
	Costs           *CostBreakdown         `json:"costs,omitempty"`
	ProviderHealth  map[string]bool        `json:"provider_health,omitempty"`
	IntegrityReport map[string]interface{} `json:"integrity_report,omitempty"`
	RecentErrors    []ErrorEntry           `json:"recent_errors,omitempty"`
	ModelUsage      map[string]int64       `json:"model_usage,omitempty"`
}

// AgentSummary represents agent summary data
type AgentSummary struct {
	ID                int       `json:"id"`
	Name              string    `json:"name"`
	Slug              string    `json:"slug"`
	EcosystemID       int       `json:"ecosystem_id"`
	EcosystemSlug     string    `json:"ecosystem_slug,omitempty"`
	Model             string    `json:"model,omitempty"`
	Provider          string    `json:"provider,omitempty"`
	Enabled           bool      `json:"enabled"`
	ConversationCount int       `json:"conversation_count,omitempty"`
	LastActive        time.Time `json:"last_active,omitempty"`
}

// CostBreakdown represents LLM cost data
type CostBreakdown struct {
	TotalCost   float64            `json:"total_cost"`
	ByProvider  map[string]float64 `json:"by_provider,omitempty"`
	ByModel     map[string]float64 `json:"by_model,omitempty"`
	ByEcosystem map[string]float64 `json:"by_ecosystem,omitempty"`
	Period      string             `json:"period,omitempty"`
}

// ErrorEntry represents a recent error
type ErrorEntry struct {
	Timestamp time.Time `json:"timestamp"`
	Level     string    `json:"level"`
	Source    string    `json:"source,omitempty"`
	Message   string    `json:"message"`
	Details   string    `json:"details,omitempty"`
}

// ActionRequest represents an action request
type ActionRequest struct {
	ActionType string                 `json:"action_type"`
	Payload    map[string]interface{} `json:"payload"`
}

// ActionResponse represents an action request response
type ActionResponse struct {
	ActionID          string `json:"action_id"`
	ConfirmationToken string `json:"confirmation_token,omitempty"`
	RequiresConfirm   bool   `json:"requires_confirmation"`
	Preview           string `json:"preview,omitempty"`
	Warning           string `json:"warning,omitempty"`
}

// ActionConfirmation represents action confirmation request
type ActionConfirmation struct {
	ActionID          string `json:"action_id"`
	ConfirmationToken string `json:"confirmation_token"`
}

// DiagnosticsResult represents diagnostics output
type DiagnosticsResult struct {
	Timestamp       time.Time              `json:"timestamp"`
	SystemResources map[string]interface{} `json:"system_resources,omitempty"`
	DatabaseStats   map[string]interface{} `json:"database_stats,omitempty"`
	PoolStatus      map[string]interface{} `json:"pool_status,omitempty"`
	DurationMs      int64                  `json:"duration_ms"`
}

// ConversationDiagnostics represents conversation diagnostic filters
type ConversationDiagnostics struct {
	Limit             int    `json:"limit,omitempty"`
	EcosystemID       *int   `json:"ecosystem_id,omitempty"`
	EcosystemSlug     string `json:"ecosystem_slug,omitempty"`
	AgentID           *int   `json:"agent_id,omitempty"`
	AgentName         string `json:"agent_name,omitempty"`
	ConversationType  string `json:"conversation_type,omitempty"`
	Status            string `json:"status,omitempty"`
	Search            string `json:"search,omitempty"`
	Hours             *int   `json:"hours,omitempty"`
	IncludeMessages   bool   `json:"include_messages"`
	IncludeMCPLogs    bool   `json:"include_mcp_logs"`
	IncludeEmptyOnly  bool   `json:"include_empty_only"`
	IncludeErrorsOnly bool   `json:"include_errors_only"`
	Format            string `json:"format,omitempty"`
}

// MCPDiagnostics represents MCP diagnostic filters
type MCPDiagnostics struct {
	AgentID            *int   `json:"agent_id,omitempty"`
	AgentName          string `json:"agent_name,omitempty"`
	ToolName           string `json:"tool_name,omitempty"`
	EcosystemID        *int   `json:"ecosystem_id,omitempty"`
	IncludeAllTools    bool   `json:"include_all_tools"`
	IncludePermissions bool   `json:"include_permissions"`
	CheckDiscovery     bool   `json:"check_discovery"`
}

// ShellExecRequest represents a shell execution request
type ShellExecRequest struct {
	Command        string `json:"command"`
	TimeoutSeconds int    `json:"timeout_seconds"`
	WorkingDir     string `json:"working_dir,omitempty"`
}

// ShellExecResult represents shell execution output
type ShellExecResult struct {
	ExitCode   int    `json:"exit_code"`
	Stdout     string `json:"stdout"`
	Stderr     string `json:"stderr"`
	DurationMs int64  `json:"duration_ms"`
}
