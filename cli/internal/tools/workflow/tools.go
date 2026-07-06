package workflow

import (
	"context"
	"fmt"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/tools"
)

// RunDiagnosticsTool runs workflow diagnostics for a specific category
type RunDiagnosticsTool struct{}

func (t *RunDiagnosticsTool) Name() string { return "workflow_diagnostics" }
func (t *RunDiagnosticsTool) Description() string {
	return "Run workflow diagnostics for a specific category"
}
func (t *RunDiagnosticsTool) Parameters() map[string]any {
	return map[string]any{
		"category": map[string]any{
			"type":        "string",
			"description": "Diagnostic category: provider, mcp, graph, memory, execution, or all",
		},
		"ecosystem_id": map[string]any{
			"type":        "integer",
			"description": "Ecosystem ID to test against",
			"default":     1,
		},
		"agent_id": map[string]any{
			"type":        "integer",
			"description": "Optional specific agent ID to test",
		},
		"env": map[string]any{
			"type":        "string",
			"description": "Environment (dev or prod)",
			"default":     "dev",
		},
	}
}

func (t *RunDiagnosticsTool) Execute(args map[string]any) (*tools.Result, error) {
	categoryStr, _ := args["category"].(string)
	if categoryStr == "" {
		return &tools.Result{
			Success: false,
			Error:   "category is required. Valid: provider, mcp, graph, memory, execution, all",
		}, nil
	}

	if !IsValidCategory(categoryStr) {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("invalid category '%s'. Valid: provider, mcp, graph, memory, execution, all", categoryStr),
		}, nil
	}

	category := DiagnosticCategory(categoryStr)

	ecosystemID := 1
	if eid, ok := args["ecosystem_id"].(float64); ok {
		ecosystemID = int(eid)
	}

	var agentID *int
	if aid, ok := args["agent_id"].(float64); ok {
		id := int(aid)
		agentID = &id
	}

	env, _ := args["env"].(string)
	if env == "" {
		env = "dev"
	}

	// Check container first
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	containerStatus, err := CheckContainerRunning(ctx, env)
	cancel()

	if err != nil || !containerStatus.Running {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("API container not running. Start it with: docker compose -f docker/docker-compose.%s.yml up -d api", env),
		}, nil
	}

	ctx, cancel = context.WithTimeout(context.Background(), DefaultTimeout())
	defer cancel()

	// Run all categories or single category
	if category == CategoryAll {
		result, err := RunAllDiagnostics(ctx, ecosystemID, agentID, env)
		if err != nil {
			return &tools.Result{
				Success: false,
				Error:   err.Error(),
			}, nil
		}

		message := FormatAllCategoriesResult(result)

		return &tools.Result{
			Success: result.Summary.Fail == 0,
			Message: message,
			Data:    result,
		}, nil
	}

	// Single category
	result, err := RunDiagnostics(ctx, category, ecosystemID, agentID, env)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	message := FormatDiagnosticResult(result)

	return &tools.Result{
		Success: result.Summary.Fail == 0,
		Message: message,
		Data:    result,
	}, nil
}

// CheckContainerTool checks if the API container is running
type CheckContainerTool struct{}

func (t *CheckContainerTool) Name() string { return "workflow_container_check" }
func (t *CheckContainerTool) Description() string {
	return "Check if the API container is running and healthy"
}
func (t *CheckContainerTool) Parameters() map[string]any {
	return map[string]any{
		"env": map[string]any{
			"type":        "string",
			"description": "Environment (dev or prod)",
			"default":     "dev",
		},
	}
}

func (t *CheckContainerTool) Execute(args map[string]any) (*tools.Result, error) {
	env, _ := args["env"].(string)
	if env == "" {
		env = "dev"
	}

	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()

	status, err := CheckContainerRunning(ctx, env)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	var message string
	if status.Running {
		message = fmt.Sprintf("[OK] Container %s is running\n", status.Name)
		if status.Status != "" {
			message += fmt.Sprintf("     Status: %s\n", status.Status)
		}
		if status.Health != "" {
			message += fmt.Sprintf("     Health: %s\n", status.Health)
		}
	} else {
		message = fmt.Sprintf("[X] Container %s is not running\n", status.Name)
		message += fmt.Sprintf("    Start with: docker compose -f docker/docker-compose.%s.yml up -d api\n", env)
	}

	return &tools.Result{
		Success: status.Running,
		Message: message,
		Data:    status,
	}, nil
}

// DiagnosticsHelpTool shows help for diagnostic categories
type DiagnosticsHelpTool struct{}

func (t *DiagnosticsHelpTool) Name() string { return "workflow_help" }
func (t *DiagnosticsHelpTool) Description() string {
	return "Show help for workflow diagnostic categories"
}
func (t *DiagnosticsHelpTool) Parameters() map[string]any {
	return map[string]any{}
}

func (t *DiagnosticsHelpTool) Execute(args map[string]any) (*tools.Result, error) {
	return &tools.Result{
		Success: true,
		Message: GetDiagnosticsHelp(),
	}, nil
}

// QuickHealthTool runs a quick health check across all categories
type QuickHealthTool struct{}

func (t *QuickHealthTool) Name() string { return "workflow_quick_health" }
func (t *QuickHealthTool) Description() string {
	return "Run quick health check on workflow components"
}
func (t *QuickHealthTool) Parameters() map[string]any {
	return map[string]any{
		"ecosystem_id": map[string]any{
			"type":        "integer",
			"description": "Ecosystem ID to test against",
			"default":     1,
		},
		"env": map[string]any{
			"type":        "string",
			"description": "Environment (dev or prod)",
			"default":     "dev",
		},
	}
}

func (t *QuickHealthTool) Execute(args map[string]any) (*tools.Result, error) {
	ecosystemID := 1
	if eid, ok := args["ecosystem_id"].(float64); ok {
		ecosystemID = int(eid)
	}

	env, _ := args["env"].(string)
	if env == "" {
		env = "dev"
	}

	// Check container first
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	containerStatus, err := CheckContainerRunning(ctx, env)
	cancel()

	if err != nil || !containerStatus.Running {
		return &tools.Result{
			Success: false,
			Error:   "API container not running",
		}, nil
	}

	ctx, cancel = context.WithTimeout(context.Background(), DefaultTimeout())
	defer cancel()

	result, err := RunAllDiagnostics(ctx, ecosystemID, nil, env)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	// Build quick summary
	var sb strings.Builder
	sb.WriteString("WORKFLOW HEALTH CHECK\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")

	categories := []DiagnosticCategory{
		CategoryProvider,
		CategoryMCP,
		CategoryGraph,
		CategoryMemory,
		CategoryExecution,
	}

	for _, cat := range categories {
		diagResult, ok := result.Results[cat]
		if !ok {
			continue
		}

		displayName := CategoryDisplay[cat]
		grade := GetHealthGrade(diagResult.Summary)

		var icon string
		switch grade {
		case GradeExcellent, GradeGood:
			icon = "[OK]"
		case GradeFair:
			icon = "[!] "
		case GradePoor:
			icon = "[X] "
		default:
			icon = "[?] "
		}

		sb.WriteString(fmt.Sprintf("%s %-20s %d/%d\n",
			icon, displayName, diagResult.Summary.Pass, diagResult.Summary.Total))
	}

	sb.WriteString("\n" + strings.Repeat("-", 50) + "\n")
	sb.WriteString(fmt.Sprintf("Overall: %s (%d passed, %d failed)\n",
		result.Grade, result.Summary.Pass, result.Summary.Fail))
	sb.WriteString(fmt.Sprintf("Duration: %dms\n", result.DurationMs))

	return &tools.Result{
		Success: result.Summary.Fail == 0,
		Message: sb.String(),
		Data:    result,
	}, nil
}

// ProviderDiagnosticsTool runs provider-specific diagnostics
type ProviderDiagnosticsTool struct{}

func (t *ProviderDiagnosticsTool) Name() string { return "workflow_provider" }
func (t *ProviderDiagnosticsTool) Description() string {
	return "Run provider credential and model diagnostics"
}
func (t *ProviderDiagnosticsTool) Parameters() map[string]any {
	return map[string]any{
		"ecosystem_id": map[string]any{
			"type":        "integer",
			"description": "Ecosystem ID to test against",
			"default":     1,
		},
		"env": map[string]any{
			"type":        "string",
			"description": "Environment (dev or prod)",
			"default":     "dev",
		},
	}
}

func (t *ProviderDiagnosticsTool) Execute(args map[string]any) (*tools.Result, error) {
	ecosystemID := 1
	if eid, ok := args["ecosystem_id"].(float64); ok {
		ecosystemID = int(eid)
	}

	env, _ := args["env"].(string)
	if env == "" {
		env = "dev"
	}

	// Check container first
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	containerStatus, err := CheckContainerRunning(ctx, env)
	cancel()

	if err != nil || !containerStatus.Running {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("API container not running. Start it with: docker compose -f docker/docker-compose.%s.yml up -d api", env),
		}, nil
	}

	ctx, cancel = context.WithTimeout(context.Background(), DefaultTimeout())
	defer cancel()

	result, err := RunDiagnostics(ctx, CategoryProvider, ecosystemID, nil, env)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	return &tools.Result{
		Success: result.Summary.Fail == 0,
		Message: FormatDiagnosticResult(result),
		Data:    result,
	}, nil
}

// MCPDiagnosticsTool runs MCP server diagnostics
type MCPDiagnosticsTool struct{}

func (t *MCPDiagnosticsTool) Name() string { return "workflow_mcp" }
func (t *MCPDiagnosticsTool) Description() string {
	return "Run MCP server connection and tool diagnostics"
}
func (t *MCPDiagnosticsTool) Parameters() map[string]any {
	return map[string]any{
		"ecosystem_id": map[string]any{
			"type":        "integer",
			"description": "Ecosystem ID to test against",
			"default":     1,
		},
		"env": map[string]any{
			"type":        "string",
			"description": "Environment (dev or prod)",
			"default":     "dev",
		},
	}
}

func (t *MCPDiagnosticsTool) Execute(args map[string]any) (*tools.Result, error) {
	ecosystemID := 1
	if eid, ok := args["ecosystem_id"].(float64); ok {
		ecosystemID = int(eid)
	}

	env, _ := args["env"].(string)
	if env == "" {
		env = "dev"
	}

	// Check container first
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	containerStatus, err := CheckContainerRunning(ctx, env)
	cancel()

	if err != nil || !containerStatus.Running {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("API container not running. Start it with: docker compose -f docker/docker-compose.%s.yml up -d api", env),
		}, nil
	}

	ctx, cancel = context.WithTimeout(context.Background(), DefaultTimeout())
	defer cancel()

	result, err := RunDiagnostics(ctx, CategoryMCP, ecosystemID, nil, env)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	return &tools.Result{
		Success: result.Summary.Fail == 0,
		Message: FormatDiagnosticResult(result),
		Data:    result,
	}, nil
}

// ExecutionDiagnosticsTool runs agent execution diagnostics
type ExecutionDiagnosticsTool struct{}

func (t *ExecutionDiagnosticsTool) Name() string { return "workflow_execution" }
func (t *ExecutionDiagnosticsTool) Description() string {
	return "Run end-to-end agent execution diagnostics"
}
func (t *ExecutionDiagnosticsTool) Parameters() map[string]any {
	return map[string]any{
		"ecosystem_id": map[string]any{
			"type":        "integer",
			"description": "Ecosystem ID to test against",
			"default":     1,
		},
		"agent_id": map[string]any{
			"type":        "integer",
			"description": "Optional specific agent ID to test",
		},
		"env": map[string]any{
			"type":        "string",
			"description": "Environment (dev or prod)",
			"default":     "dev",
		},
	}
}

func (t *ExecutionDiagnosticsTool) Execute(args map[string]any) (*tools.Result, error) {
	ecosystemID := 1
	if eid, ok := args["ecosystem_id"].(float64); ok {
		ecosystemID = int(eid)
	}

	var agentID *int
	if aid, ok := args["agent_id"].(float64); ok {
		id := int(aid)
		agentID = &id
	}

	env, _ := args["env"].(string)
	if env == "" {
		env = "dev"
	}

	// Check container first
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	containerStatus, err := CheckContainerRunning(ctx, env)
	cancel()

	if err != nil || !containerStatus.Running {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("API container not running. Start it with: docker compose -f docker/docker-compose.%s.yml up -d api", env),
		}, nil
	}

	ctx, cancel = context.WithTimeout(context.Background(), DefaultTimeout())
	defer cancel()

	result, err := RunDiagnostics(ctx, CategoryExecution, ecosystemID, agentID, env)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	return &tools.Result{
		Success: result.Summary.Fail == 0,
		Message: FormatDiagnosticResult(result),
		Data:    result,
	}, nil
}
