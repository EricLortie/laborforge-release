package system

import (
	"encoding/json"
	"fmt"
	"net/http"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/config"
	"github.com/laborforge/cli/internal/tools"
)

// getAPIURL returns the configured API URL or default
func getAPIURL() string {
	cfg, err := config.Load()
	if err != nil {
		return "http://localhost:17000"
	}
	return cfg.Server.APIURL()
}

// getFrontendURL returns the configured frontend URL or default
func getFrontendURL() string {
	cfg, err := config.Load()
	if err != nil {
		return "http://localhost:17003"
	}
	return cfg.Server.FrontendURL()
}

// StatusTool shows overall LaborForge status
type StatusTool struct{}

func (t *StatusTool) Name() string { return "status" }

func (t *StatusTool) Description() string {
	return "Show overall status of LaborForge installation including Docker, containers, and API health"
}

func (t *StatusTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"verbose": map[string]any{
				"type":        "boolean",
				"description": "Show detailed status information",
				"default":     false,
			},
		},
	}
}

func (t *StatusTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category: tools.CategorySystem,
	}
}

func (t *StatusTool) Execute(args map[string]any) (*tools.Result, error) {
	verbose, _ := args["verbose"].(bool)

	var sb strings.Builder
	sb.WriteString("LaborForge Status\n")
	sb.WriteString("==================\n\n")

	status := make(map[string]any)
	allHealthy := true

	// Check Docker
	dockerTool := &CheckDockerTool{}
	dockerResult, _ := dockerTool.Execute(nil)
	status["docker"] = dockerResult.Data

	if dockerResult.Success {
		sb.WriteString("✓ Docker: Running")
		if data, ok := dockerResult.Data.(map[string]any); ok {
			if version, ok := data["version"].(string); ok {
				sb.WriteString(fmt.Sprintf(" (v%s)", version))
			}
		}
		sb.WriteString("\n")
	} else {
		sb.WriteString("✗ Docker: " + dockerResult.Error + "\n")
		allHealthy = false
	}

	// Check API health
	client := &http.Client{Timeout: 5 * time.Second}
	resp, err := client.Get(getAPIURL() + "/health")
	if err != nil {
		sb.WriteString("✗ API: Not reachable\n")
		status["api"] = map[string]any{"healthy": false, "error": err.Error()}
		allHealthy = false
	} else {
		defer resp.Body.Close()
		if resp.StatusCode == http.StatusOK {
			sb.WriteString("✓ API: Healthy\n")

			if verbose {
				var healthData map[string]any
				if err := json.NewDecoder(resp.Body).Decode(&healthData); err == nil {
					status["api"] = healthData
				}
			} else {
				status["api"] = map[string]any{"healthy": true}
			}
		} else {
			sb.WriteString(fmt.Sprintf("✗ API: Unhealthy (status %d)\n", resp.StatusCode))
			status["api"] = map[string]any{"healthy": false, "status_code": resp.StatusCode}
			allHealthy = false
		}
	}

	// Check frontend
	resp, err = client.Get(getFrontendURL())
	if err != nil {
		sb.WriteString("✗ Frontend: Not reachable\n")
		status["frontend"] = map[string]any{"healthy": false}
		allHealthy = false
	} else {
		resp.Body.Close()
		sb.WriteString("✓ Frontend: Running\n")
		status["frontend"] = map[string]any{"healthy": true}
	}

	// Summary
	sb.WriteString("\n")
	if allHealthy {
		sb.WriteString("Platform is fully operational.\n")
		sb.WriteString(fmt.Sprintf("  → API: %s\n", getAPIURL()))
		sb.WriteString(fmt.Sprintf("  → UI:  %s\n", getFrontendURL()))
	} else {
		sb.WriteString("Some services need attention.\n")
	}

	return &tools.Result{
		Success: allHealthy,
		Message: sb.String(),
		Data:    status,
	}, nil
}
