// Package testtools provides test running and log viewing tools for the LaborForge CLI.
package testtools

import (
	"fmt"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/tools"
)

// TestTool runs pytest tests in the API container
type TestTool struct{}

func (t *TestTool) Name() string {
	return "run_tests"
}

func (t *TestTool) Description() string {
	return "Run pytest tests in the API container. Supports running all tests, unit tests only, integration tests, or specific test files."
}

func (t *TestTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"scope": map[string]any{
				"type":        "string",
				"description": "Test scope: 'all', 'unit', 'integration', or a specific path like 'tests/unit/agents/'",
				"enum":        []string{"all", "unit", "integration"},
				"default":     "unit",
			},
			"verbose": map[string]any{
				"type":        "boolean",
				"description": "Show verbose test output",
				"default":     true,
			},
			"pattern": map[string]any{
				"type":        "string",
				"description": "Test pattern to match (pytest -k option)",
			},
			"failfast": map[string]any{
				"type":        "boolean",
				"description": "Stop on first failure",
				"default":     false,
			},
		},
		"required": []string{},
	}
}

func (t *TestTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryTesting,
		RequiresDocker: true,
		RequiresAPI:    true,
	}
}

func (t *TestTool) Execute(args map[string]any) (*tools.Result, error) {
	scope := "unit"
	if s, ok := args["scope"].(string); ok {
		scope = s
	}

	verbose := true
	if v, ok := args["verbose"].(bool); ok {
		verbose = v
	}

	failfast := false
	if f, ok := args["failfast"].(bool); ok {
		failfast = f
	}

	pattern, _ := args["pattern"].(string)

	// Build pytest command
	testPath := "tests/"
	switch scope {
	case "unit":
		testPath = "tests/unit/"
	case "integration":
		testPath = "tests/integration/"
	case "all":
		testPath = "tests/"
	default:
		// Assume it's a custom path
		testPath = scope
	}

	pytestArgs := []string{"pytest", testPath}
	if verbose {
		pytestArgs = append(pytestArgs, "-v")
	}
	if failfast {
		pytestArgs = append(pytestArgs, "-x")
	}
	if pattern != "" {
		pytestArgs = append(pytestArgs, "-k", pattern)
	}
	pytestArgs = append(pytestArgs, "--tb=short")

	// Run in container
	dockerArgs := []string{
		"exec", "laborforge-dev-api-1",
	}
	dockerArgs = append(dockerArgs, pytestArgs...)

	cmd := executil.Command("docker", dockerArgs...)
	output, err := cmd.CombinedOutput()

	outputStr := string(output)

	// Parse results
	passed := strings.Contains(outputStr, " passed") || strings.Contains(outputStr, "passed,")
	failed := strings.Contains(outputStr, " failed") || strings.Contains(outputStr, "FAILED")

	var sb strings.Builder
	sb.WriteString(fmt.Sprintf("Test Results (%s):\n", scope))
	sb.WriteString(strings.Repeat("-", 40) + "\n")

	if !passed && !failed {
		// Command may have failed to run
		if err != nil {
			sb.WriteString("Test execution failed.\n")
			sb.WriteString(outputStr)
			return &tools.Result{
				Success: false,
				Message: sb.String(),
				Error:   err.Error(),
			}, nil
		}
	}

	// Include output
	sb.WriteString(outputStr)

	return &tools.Result{
		Success: !failed,
		Message: sb.String(),
		Data: map[string]any{
			"scope":  scope,
			"output": outputStr,
		},
	}, nil
}

// LogsTool views and searches container logs
type LogsTool struct{}

func (t *LogsTool) Name() string {
	return "view_logs"
}

func (t *LogsTool) Description() string {
	return "View container logs with optional filtering. Can search for errors, warnings, or specific patterns."
}

func (t *LogsTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"service": map[string]any{
				"type":        "string",
				"description": "Service to view logs for",
				"enum":        []string{"api", "frontend", "worker", "worker-low", "celery-beat", "postgres", "redis", "chroma"},
				"default":     "api",
			},
			"lines": map[string]any{
				"type":        "integer",
				"description": "Number of lines to show (default 100)",
				"default":     100,
			},
			"filter": map[string]any{
				"type":        "string",
				"description": "Filter pattern: 'errors', 'warnings', or a custom grep pattern",
				"enum":        []string{"all", "errors", "warnings"},
			},
			"since": map[string]any{
				"type":        "string",
				"description": "Show logs since timestamp (e.g., '30m', '1h', '2024-01-01')",
			},
		},
		"required": []string{},
	}
}

func (t *LogsTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryTesting,
		RequiresDocker: true,
	}
}

func (t *LogsTool) Execute(args map[string]any) (*tools.Result, error) {
	service := "api"
	if s, ok := args["service"].(string); ok {
		service = s
	}

	lines := 100
	if l, ok := args["lines"].(float64); ok {
		lines = int(l)
	}

	filter, _ := args["filter"].(string)
	since, _ := args["since"].(string)

	containerName := fmt.Sprintf("laborforge-dev-%s-1", service)

	// Build docker logs command
	dockerArgs := []string{"logs", containerName}
	dockerArgs = append(dockerArgs, "--tail", fmt.Sprintf("%d", lines))
	if since != "" {
		dockerArgs = append(dockerArgs, "--since", since)
	}

	cmd := executil.Command("docker", dockerArgs...)
	output, err := cmd.CombinedOutput()
	if err != nil {
		return &tools.Result{
			Success: false,
			Message: fmt.Sprintf("Failed to get logs for %s", service),
			Error:   err.Error(),
		}, nil
	}

	outputStr := string(output)

	// Apply filter
	if filter != "" && filter != "all" {
		logLines := strings.Split(outputStr, "\n")
		var filtered []string
		for _, line := range logLines {
			lineLower := strings.ToLower(line)
			switch filter {
			case "errors":
				if strings.Contains(lineLower, "error") ||
					strings.Contains(lineLower, "exception") ||
					strings.Contains(lineLower, "failed") ||
					strings.Contains(lineLower, "traceback") {
					filtered = append(filtered, line)
				}
			case "warnings":
				if strings.Contains(lineLower, "warn") ||
					strings.Contains(lineLower, "warning") {
					filtered = append(filtered, line)
				}
			default:
				if strings.Contains(lineLower, strings.ToLower(filter)) {
					filtered = append(filtered, line)
				}
			}
		}
		outputStr = strings.Join(filtered, "\n")
		if outputStr == "" {
			outputStr = fmt.Sprintf("No log lines matching '%s' found in last %d lines.", filter, lines)
		}
	}

	var sb strings.Builder
	sb.WriteString(fmt.Sprintf("Logs for %s", service))
	if filter != "" && filter != "all" {
		sb.WriteString(fmt.Sprintf(" (filter: %s)", filter))
	}
	sb.WriteString(":\n")
	sb.WriteString(strings.Repeat("-", 40) + "\n")
	sb.WriteString(outputStr)

	return &tools.Result{
		Success: true,
		Message: sb.String(),
	}, nil
}
