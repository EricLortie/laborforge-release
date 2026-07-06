package remoteops

import (
	"encoding/json"
	"fmt"
	"os"
	"strings"

	"github.com/laborforge/cli/internal/tools"
)

// getProjectRoot attempts to find the project root
func getProjectRoot() string {
	wd, err := os.Getwd()
	if err != nil {
		return "."
	}
	return wd
}

// getClient creates a client from config
func getClient() (*Client, error) {
	cfg, err := LoadConfig(getProjectRoot())
	if err != nil {
		return nil, err
	}
	return NewClient(cfg), nil
}

// RemoteStatusTool gets remote instance status
type RemoteStatusTool struct{}

func (t *RemoteStatusTool) Name() string { return "remote_status" }
func (t *RemoteStatusTool) Description() string {
	return "Get status of the remote LaborForge instance via ops API"
}
func (t *RemoteStatusTool) Parameters() map[string]any {
	return map[string]any{
		"timeout": map[string]any{
			"type":        "integer",
			"description": "Request timeout in seconds",
			"default":     15,
		},
	}
}

func (t *RemoteStatusTool) Execute(args map[string]any) (*tools.Result, error) {
	client, err := getClient()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	timeout := getIntArg(args, "timeout", 15)
	resp := client.GetStatus(timeout)

	if !resp.OK {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Status check failed: %s", resp.Error),
			Data:    resp,
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: formatStatusResponse(resp.Data),
		Data:    resp.Data,
	}, nil
}

// RemoteAnalyticsTool gets extended analytics
type RemoteAnalyticsTool struct{}

func (t *RemoteAnalyticsTool) Name() string { return "remote_analytics" }
func (t *RemoteAnalyticsTool) Description() string {
	return "Get extended analytics from remote instance (agents, costs, health)"
}
func (t *RemoteAnalyticsTool) Parameters() map[string]any {
	return map[string]any{
		"timeout": map[string]any{
			"type":        "integer",
			"description": "Request timeout in seconds",
			"default":     30,
		},
	}
}

func (t *RemoteAnalyticsTool) Execute(args map[string]any) (*tools.Result, error) {
	client, err := getClient()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	timeout := getIntArg(args, "timeout", 30)
	resp := client.GetAnalytics(timeout)

	if !resp.OK {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Analytics fetch failed: %s", resp.Error),
			Data:    resp,
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: formatAnalyticsResponse(resp.Data),
		Data:    resp.Data,
	}, nil
}

// RemoteDiagnosticsTool runs remote diagnostics
type RemoteDiagnosticsTool struct{}

func (t *RemoteDiagnosticsTool) Name() string { return "remote_diagnostics" }
func (t *RemoteDiagnosticsTool) Description() string {
	return "Run diagnostics on remote instance (system resources, DB stats)"
}
func (t *RemoteDiagnosticsTool) Parameters() map[string]any {
	return map[string]any{
		"timeout": map[string]any{
			"type":        "integer",
			"description": "Request timeout in seconds",
			"default":     30,
		},
	}
}

func (t *RemoteDiagnosticsTool) Execute(args map[string]any) (*tools.Result, error) {
	client, err := getClient()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	timeout := getIntArg(args, "timeout", 30)
	resp := client.RunDiagnostics(timeout)

	if !resp.OK {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Diagnostics failed: %s", resp.Error),
			Data:    resp,
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: formatDiagnosticsResponse(resp.Data),
		Data:    resp.Data,
	}, nil
}

// RemoteErrorSummaryTool gets error summary
type RemoteErrorSummaryTool struct{}

func (t *RemoteErrorSummaryTool) Name() string { return "remote_errors" }
func (t *RemoteErrorSummaryTool) Description() string {
	return "Get error summary from remote instance for the last N hours"
}
func (t *RemoteErrorSummaryTool) Parameters() map[string]any {
	return map[string]any{
		"hours": map[string]any{
			"type":        "integer",
			"description": "Number of hours to look back",
			"default":     24,
		},
		"timeout": map[string]any{
			"type":        "integer",
			"description": "Request timeout in seconds",
			"default":     30,
		},
	}
}

func (t *RemoteErrorSummaryTool) Execute(args map[string]any) (*tools.Result, error) {
	client, err := getClient()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	hours := getIntArg(args, "hours", 24)
	timeout := getIntArg(args, "timeout", 30)
	resp := client.RunErrorSummary(hours, timeout)

	if !resp.OK {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Error summary failed: %s", resp.Error),
			Data:    resp,
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: formatJSON(resp.Data),
		Data:    resp.Data,
	}, nil
}

// RemoteTaskStatusTool gets task queue status
type RemoteTaskStatusTool struct{}

func (t *RemoteTaskStatusTool) Name() string { return "remote_tasks" }
func (t *RemoteTaskStatusTool) Description() string {
	return "Get task queue and execution status from remote instance"
}
func (t *RemoteTaskStatusTool) Parameters() map[string]any {
	return map[string]any{
		"limit": map[string]any{
			"type":        "integer",
			"description": "Maximum number of tasks to return",
			"default":     20,
		},
		"timeout": map[string]any{
			"type":        "integer",
			"description": "Request timeout in seconds",
			"default":     30,
		},
	}
}

func (t *RemoteTaskStatusTool) Execute(args map[string]any) (*tools.Result, error) {
	client, err := getClient()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	limit := getIntArg(args, "limit", 20)
	timeout := getIntArg(args, "timeout", 30)
	resp := client.RunTaskStatus(limit, timeout)

	if !resp.OK {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Task status failed: %s", resp.Error),
			Data:    resp,
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: formatJSON(resp.Data),
		Data:    resp.Data,
	}, nil
}

// RemoteModelSyncTool syncs models from provider
type RemoteModelSyncTool struct{}

func (t *RemoteModelSyncTool) Name() string { return "remote_model_sync" }
func (t *RemoteModelSyncTool) Description() string {
	return "Sync models from a provider API on the remote instance"
}
func (t *RemoteModelSyncTool) Parameters() map[string]any {
	return map[string]any{
		"provider": map[string]any{
			"type":        "string",
			"description": "Provider to sync from (e.g., openrouter, anthropic, openai)",
			"default":     "openrouter",
		},
		"timeout": map[string]any{
			"type":        "integer",
			"description": "Request timeout in seconds",
			"default":     60,
		},
	}
}

func (t *RemoteModelSyncTool) Execute(args map[string]any) (*tools.Result, error) {
	client, err := getClient()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	provider := getStringArg(args, "provider", "openrouter")
	timeout := getIntArg(args, "timeout", 60)
	resp := client.RunModelSync(provider, timeout)

	if !resp.OK {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Model sync failed: %s", resp.Error),
			Data:    resp,
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: formatJSON(resp.Data),
		Data:    resp.Data,
	}, nil
}

// RemoteConversationsTool gets conversation diagnostics
type RemoteConversationsTool struct{}

func (t *RemoteConversationsTool) Name() string { return "remote_conversations" }
func (t *RemoteConversationsTool) Description() string {
	return "Fetch and analyze conversations from remote instance"
}
func (t *RemoteConversationsTool) Parameters() map[string]any {
	return map[string]any{
		"limit": map[string]any{
			"type":        "integer",
			"description": "Maximum conversations to return",
			"default":     25,
		},
		"ecosystem_slug": map[string]any{
			"type":        "string",
			"description": "Filter by ecosystem slug (e.g., laborforge, the-lofts)",
		},
		"agent_name": map[string]any{
			"type":        "string",
			"description": "Filter by agent name (partial match)",
		},
		"hours": map[string]any{
			"type":        "integer",
			"description": "Only conversations from last N hours",
		},
		"errors_only": map[string]any{
			"type":        "boolean",
			"description": "Show only conversations with errors",
			"default":     false,
		},
		"timeout": map[string]any{
			"type":        "integer",
			"description": "Request timeout in seconds",
			"default":     60,
		},
	}
}

func (t *RemoteConversationsTool) Execute(args map[string]any) (*tools.Result, error) {
	client, err := getClient()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	opts := &ConversationDiagnostics{
		Limit:             getIntArg(args, "limit", 25),
		EcosystemSlug:     getStringArg(args, "ecosystem_slug", ""),
		AgentName:         getStringArg(args, "agent_name", ""),
		IncludeMessages:   true,
		IncludeMCPLogs:    true,
		IncludeErrorsOnly: getBoolArg(args, "errors_only", false),
		Format:            "summary",
	}

	if hours := getIntArg(args, "hours", 0); hours > 0 {
		opts.Hours = &hours
	}

	timeout := getIntArg(args, "timeout", 60)
	resp := client.RunConversationDiagnostics(opts, timeout)

	if !resp.OK {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Conversation diagnostics failed: %s", resp.Error),
			Data:    resp,
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: formatJSON(resp.Data),
		Data:    resp.Data,
	}, nil
}

// RemoteMCPTool gets MCP diagnostics
type RemoteMCPTool struct{}

func (t *RemoteMCPTool) Name() string { return "remote_mcp" }
func (t *RemoteMCPTool) Description() string {
	return "Diagnose MCP tool availability issues on remote instance"
}
func (t *RemoteMCPTool) Parameters() map[string]any {
	return map[string]any{
		"agent_name": map[string]any{
			"type":        "string",
			"description": "Find agent by name pattern (partial match)",
		},
		"tool_name": map[string]any{
			"type":        "string",
			"description": "Check specific tool availability (partial match)",
		},
		"include_all_tools": map[string]any{
			"type":        "boolean",
			"description": "List all discovered tools",
			"default":     false,
		},
		"check_discovery": map[string]any{
			"type":        "boolean",
			"description": "Attempt fresh discovery for servers with no tools",
			"default":     false,
		},
		"timeout": map[string]any{
			"type":        "integer",
			"description": "Request timeout in seconds",
			"default":     60,
		},
	}
}

func (t *RemoteMCPTool) Execute(args map[string]any) (*tools.Result, error) {
	client, err := getClient()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	opts := &MCPDiagnostics{
		AgentName:          getStringArg(args, "agent_name", ""),
		ToolName:           getStringArg(args, "tool_name", ""),
		IncludeAllTools:    getBoolArg(args, "include_all_tools", false),
		IncludePermissions: true,
		CheckDiscovery:     getBoolArg(args, "check_discovery", false),
	}

	timeout := getIntArg(args, "timeout", 60)
	resp := client.RunMCPDiagnostics(opts, timeout)

	if !resp.OK {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("MCP diagnostics failed: %s", resp.Error),
			Data:    resp,
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: formatJSON(resp.Data),
		Data:    resp.Data,
	}, nil
}

// RemoteHealthProbeTool probes a public health endpoint
type RemoteHealthProbeTool struct{}

func (t *RemoteHealthProbeTool) Name() string { return "remote_health_probe" }
func (t *RemoteHealthProbeTool) Description() string {
	return "Probe a public endpoint on the remote instance (no auth)"
}
func (t *RemoteHealthProbeTool) Parameters() map[string]any {
	return map[string]any{
		"path": map[string]any{
			"type":        "string",
			"description": "Path to probe (e.g., /health, /healthz)",
			"default":     "/health",
		},
		"timeout": map[string]any{
			"type":        "integer",
			"description": "Request timeout in seconds",
			"default":     8,
		},
	}
}

func (t *RemoteHealthProbeTool) Execute(args map[string]any) (*tools.Result, error) {
	client, err := getClient()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	path := getStringArg(args, "path", "/health")
	timeout := getIntArg(args, "timeout", 8)
	resp := client.ProbePublic(path, timeout)

	message := fmt.Sprintf("Probe %s: HTTP %d", resp.URL, resp.StatusCode)
	if resp.RawText != "" {
		message += "\n" + resp.RawText
	}

	return &tools.Result{
		Success: resp.OK,
		Message: message,
		Data:    resp,
	}, nil
}

// Helper functions

func getStringArg(args map[string]any, key, defaultVal string) string {
	if v, ok := args[key].(string); ok && v != "" {
		return v
	}
	return defaultVal
}

func getIntArg(args map[string]any, key string, defaultVal int) int {
	if v, ok := args[key].(float64); ok {
		return int(v)
	}
	if v, ok := args[key].(int); ok {
		return v
	}
	return defaultVal
}

func getBoolArg(args map[string]any, key string, defaultVal bool) bool {
	if v, ok := args[key].(bool); ok {
		return v
	}
	return defaultVal
}

func formatJSON(data map[string]interface{}) string {
	if data == nil {
		return ""
	}
	b, err := json.MarshalIndent(data, "", "  ")
	if err != nil {
		return fmt.Sprintf("%v", data)
	}
	return string(b)
}

func formatStatusResponse(data map[string]interface{}) string {
	if data == nil {
		return "No data"
	}

	var sb strings.Builder
	sb.WriteString("REMOTE STATUS\n")
	sb.WriteString(strings.Repeat("=", 40) + "\n")

	if status, ok := data["status"].(string); ok {
		sb.WriteString(fmt.Sprintf("Status:    %s\n", status))
	}
	if env, ok := data["environment"].(string); ok {
		sb.WriteString(fmt.Sprintf("Env:       %s\n", env))
	}
	if version, ok := data["version"].(string); ok {
		sb.WriteString(fmt.Sprintf("Version:   %s\n", version))
	}

	sb.WriteString("\nServices:\n")
	services := []string{"database", "redis", "workers"}
	for _, svc := range services {
		if v, ok := data[svc].(bool); ok {
			icon := "[X]"
			if v {
				icon = "[OK]"
			}
			sb.WriteString(fmt.Sprintf("  %-12s %s\n", svc+":", icon))
		}
	}

	sb.WriteString("\nMetrics:\n")
	metrics := []string{"ecosystems", "agents", "users"}
	for _, m := range metrics {
		if v, ok := data[m].(float64); ok {
			sb.WriteString(fmt.Sprintf("  %-12s %d\n", m+":", int(v)))
		}
	}

	return sb.String()
}

func formatAnalyticsResponse(data map[string]interface{}) string {
	if data == nil {
		return "No data"
	}
	// For now, return formatted JSON - could be enhanced with specific formatting
	return formatJSON(data)
}

func formatDiagnosticsResponse(data map[string]interface{}) string {
	if data == nil {
		return "No data"
	}

	var sb strings.Builder
	sb.WriteString("REMOTE DIAGNOSTICS\n")
	sb.WriteString(strings.Repeat("=", 40) + "\n\n")

	// System resources
	if resources, ok := data["system_resources"].(map[string]interface{}); ok {
		sb.WriteString("System Resources:\n")
		for k, v := range resources {
			sb.WriteString(fmt.Sprintf("  %-20s %v\n", k+":", v))
		}
		sb.WriteString("\n")
	}

	// Database stats
	if dbStats, ok := data["database_stats"].(map[string]interface{}); ok {
		sb.WriteString("Database Stats:\n")
		for k, v := range dbStats {
			sb.WriteString(fmt.Sprintf("  %-20s %v\n", k+":", v))
		}
		sb.WriteString("\n")
	}

	// Pool status
	if poolStatus, ok := data["pool_status"].(map[string]interface{}); ok {
		sb.WriteString("Connection Pool:\n")
		for k, v := range poolStatus {
			sb.WriteString(fmt.Sprintf("  %-20s %v\n", k+":", v))
		}
	}

	return sb.String()
}
