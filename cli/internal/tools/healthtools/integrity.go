package healthtools

import (
	"encoding/json"
	"fmt"
	"net/http"
	"os/exec"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/compose"
	"github.com/laborforge/cli/internal/tools"
)

// IntegrityCheckTool runs platform integrity checks
type IntegrityCheckTool struct{}

func (t *IntegrityCheckTool) Name() string {
	return "integrity_check"
}

func (t *IntegrityCheckTool) Description() string {
	return "Run platform integrity checks. Validates ecosystems, agents, providers, and workflows are properly configured."
}

func (t *IntegrityCheckTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"scope": map[string]any{
				"type":        "string",
				"description": "Scope of integrity check: platform, ecosystem, agent",
				"enum":        []string{"platform", "ecosystem", "agent"},
				"default":     "platform",
			},
			"mode": map[string]any{
				"type":        "string",
				"description": "Check mode: light (fast) or deep (thorough)",
				"enum":        []string{"light", "deep"},
				"default":     "light",
			},
		},
		"required": []string{},
	}
}

func (t *IntegrityCheckTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:    tools.CategoryHealth,
		RequiresAPI: true,
	}
}

func (t *IntegrityCheckTool) Execute(args map[string]any) (*tools.Result, error) {
	scope := "platform"
	if v, ok := args["scope"].(string); ok {
		scope = v
	}

	mode := "light"
	if v, ok := args["mode"].(string); ok {
		mode = v
	}

	// Try to run integrity via API endpoint
	client := &http.Client{Timeout: 120 * time.Second}

	// Try the integrity run endpoint
	req, err := http.NewRequest("POST", getAPIURL()+"/api/integrity/run",
		strings.NewReader(fmt.Sprintf(`{"scope": "%s", "mode": "%s"}`, scope, mode)))
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to create request: " + err.Error(),
		}, nil
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("X-Ecosystem-ID", "1") // Admin ecosystem

	resp, err := client.Do(req)
	if err != nil {
		// Fallback to local checks
		return runLocalIntegrityChecks(scope)
	}
	defer resp.Body.Close()

	if resp.StatusCode == http.StatusUnauthorized || resp.StatusCode == http.StatusForbidden {
		// API requires auth, fall back to local checks
		return runLocalIntegrityChecks(scope)
	}

	if resp.StatusCode != http.StatusOK && resp.StatusCode != http.StatusCreated {
		return runLocalIntegrityChecks(scope)
	}

	var result map[string]any
	if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
		return runLocalIntegrityChecks(scope)
	}

	return formatIntegrityResult(result)
}

func runLocalIntegrityChecks(scope string) (*tools.Result, error) {
	var sb strings.Builder
	sb.WriteString("Platform Integrity Check (Local)\n")
	sb.WriteString(strings.Repeat("=", 45) + "\n\n")

	issues := 0
	warnings := 0

	// Check Docker containers
	sb.WriteString("Infrastructure:\n")
	containers := []string{"api", "postgres", "redis", "worker"}
	for _, c := range containers {
		status := getContainerStatus(compose.DefaultContainerName(c))
		if status == "running" {
			sb.WriteString(fmt.Sprintf("  ✓ %s: running\n", c))
		} else if status == "" {
			sb.WriteString(fmt.Sprintf("  ○ %s: not created\n", c))
			if c == "api" || c == "postgres" || c == "redis" {
				issues++
			} else {
				warnings++
			}
		} else {
			sb.WriteString(fmt.Sprintf("  ✗ %s: %s\n", c, status))
			issues++
		}
	}
	sb.WriteString("\n")

	// Check API health
	sb.WriteString("API Status:\n")
	client := &http.Client{Timeout: 10 * time.Second}
	resp, err := client.Get(getAPIURL() + "/health")
	if err != nil {
		sb.WriteString("  ✗ API not reachable\n")
		issues++
	} else {
		defer resp.Body.Close()
		var health map[string]any
		if err := json.NewDecoder(resp.Body).Decode(&health); err == nil {
			status := "unknown"
			if s, ok := health["status"].(string); ok {
				status = s
			}
			if status == "healthy" {
				sb.WriteString("  ✓ API healthy\n")
			} else {
				sb.WriteString(fmt.Sprintf("  ⚠ API status: %s\n", status))
				warnings++
			}

			// Check services
			if services, ok := health["services"].(map[string]any); ok {
				for name, svc := range services {
					if svcMap, ok := svc.(map[string]any); ok {
						if st, ok := svcMap["status"].(string); ok {
							if st == "connected" || st == "healthy" || st == "ok" {
								sb.WriteString(fmt.Sprintf("  ✓ %s: %s\n", name, st))
							} else {
								sb.WriteString(fmt.Sprintf("  ✗ %s: %s\n", name, st))
								issues++
							}
						}
					}
				}
			}
		}
	}
	sb.WriteString("\n")

	// Check required configuration files
	sb.WriteString("Configuration:\n")
	configs := []string{
		"config/api_keys.yaml",
		"docker/docker-compose.dev.yml",
	}
	for _, cfg := range configs {
		if fileExists(cfg) {
			sb.WriteString(fmt.Sprintf("  ✓ %s exists\n", cfg))
		} else {
			sb.WriteString(fmt.Sprintf("  ✗ %s missing\n", cfg))
			issues++
		}
	}
	sb.WriteString("\n")

	// Summary
	sb.WriteString(strings.Repeat("-", 45) + "\n")
	if issues == 0 && warnings == 0 {
		sb.WriteString("✓ All integrity checks passed\n")
	} else {
		if issues > 0 {
			sb.WriteString(fmt.Sprintf("✗ %d issue(s) found\n", issues))
		}
		if warnings > 0 {
			sb.WriteString(fmt.Sprintf("⚠ %d warning(s)\n", warnings))
		}
	}

	return &tools.Result{
		Success: issues == 0,
		Message: sb.String(),
		Data: map[string]any{
			"issues":   issues,
			"warnings": warnings,
			"scope":    scope,
		},
	}, nil
}

func formatIntegrityResult(data map[string]any) (*tools.Result, error) {
	var sb strings.Builder
	sb.WriteString("Platform Integrity Report\n")
	sb.WriteString(strings.Repeat("=", 45) + "\n\n")

	status := "unknown"
	if s, ok := data["status"].(string); ok {
		status = s
	}

	if status == "pass" || status == "healthy" {
		sb.WriteString("✓ Overall: PASS\n\n")
	} else {
		sb.WriteString(fmt.Sprintf("✗ Overall: %s\n\n", strings.ToUpper(status)))
	}

	// Format checks
	if checks, ok := data["checks"].([]any); ok {
		sb.WriteString("Checks:\n")
		for _, check := range checks {
			if checkMap, ok := check.(map[string]any); ok {
				checkKey := ""
				checkStatus := ""
				message := ""

				if k, ok := checkMap["check_key"].(string); ok {
					checkKey = k
				}
				if s, ok := checkMap["status"].(string); ok {
					checkStatus = s
				}
				if m, ok := checkMap["message"].(string); ok {
					message = m
				}

				icon := "✓"
				if checkStatus != "pass" && checkStatus != "healthy" {
					icon = "✗"
				}

				sb.WriteString(fmt.Sprintf("  %s %s: %s", icon, checkKey, checkStatus))
				if message != "" {
					sb.WriteString(fmt.Sprintf(" - %s", message))
				}
				sb.WriteString("\n")
			}
		}
	}

	success := status == "pass" || status == "healthy"

	return &tools.Result{
		Success: success,
		Message: sb.String(),
		Data:    data,
	}, nil
}

// NOTE: DegradationStatusTool was previously defined here but conflicted with
// the canonical implementation in internal/tools/degradation/. Both registered
// the name "degradation_status"; the dedicated package version is the source
// of truth (takes an env arg, calls GetDegradationStatus directly). This shim
// has been removed.

// TriageTool runs quick system triage
type TriageTool struct{}

func (t *TriageTool) Name() string {
	return "triage"
}

func (t *TriageTool) Description() string {
	return "Run quick system triage. Gets recent errors, health status, and active issues in a compact format for rapid diagnosis."
}

func (t *TriageTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"hours": map[string]any{
				"type":        "integer",
				"description": "Look back period in hours for errors",
				"default":     24,
			},
		},
		"required": []string{},
	}
}

func (t *TriageTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryHealth,
		RequiresDocker: true,
	}
}

func (t *TriageTool) Execute(args map[string]any) (*tools.Result, error) {
	hours := 24
	if v, ok := args["hours"].(float64); ok {
		hours = int(v)
	}

	var sb strings.Builder
	sb.WriteString("System Triage\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")

	issues := 0

	// Quick health check
	sb.WriteString("Health:\n")
	client := &http.Client{Timeout: 5 * time.Second}
	resp, err := client.Get(getAPIURL() + "/health")
	if err != nil {
		sb.WriteString("  ✗ API: unreachable\n")
		issues++
	} else {
		defer resp.Body.Close()
		var health map[string]any
		if err := json.NewDecoder(resp.Body).Decode(&health); err == nil {
			if status, ok := health["status"].(string); ok {
				if status == "healthy" {
					sb.WriteString("  ✓ API: healthy\n")
				} else {
					sb.WriteString(fmt.Sprintf("  ⚠ API: %s\n", status))
					issues++
				}
			}
		}
	}

	// Check critical containers
	critical := []string{"api", "postgres", "redis"}
	for _, name := range critical {
		status := getContainerStatus(compose.DefaultContainerName(name))
		if status == "running" {
			sb.WriteString(fmt.Sprintf("  ✓ %s: running\n", name))
		} else {
			sb.WriteString(fmt.Sprintf("  ✗ %s: %s\n", name, status))
			issues++
		}
	}
	sb.WriteString("\n")

	// Check for errors in logs
	sb.WriteString(fmt.Sprintf("Recent Errors (last %dh):\n", hours))
	errorCount := countContainerErrors(compose.DefaultContainerName("api"), hours)
	if errorCount > 0 {
		sb.WriteString(fmt.Sprintf("  ⚠ API logs: %d error(s)\n", errorCount))
	} else {
		sb.WriteString("  ✓ No errors in API logs\n")
	}

	workerErrors := countContainerErrors(compose.DefaultContainerName("worker"), hours)
	if workerErrors > 0 {
		sb.WriteString(fmt.Sprintf("  ⚠ Worker logs: %d error(s)\n", workerErrors))
	} else {
		sb.WriteString("  ✓ No errors in worker logs\n")
	}
	sb.WriteString("\n")

	// Summary
	sb.WriteString(strings.Repeat("-", 50) + "\n")
	if issues == 0 {
		sb.WriteString("✓ System appears healthy\n")
	} else {
		sb.WriteString(fmt.Sprintf("⚠ %d issue(s) detected - investigate further\n", issues))
	}

	return &tools.Result{
		Success: issues == 0,
		Message: sb.String(),
		Data: map[string]any{
			"issues":        issues,
			"api_errors":    errorCount,
			"worker_errors": workerErrors,
		},
	}, nil
}

func countContainerErrors(containerName string, hours int) int {
	// Get recent logs and count error lines
	// This is a simplified version - just count lines with "ERROR" or "Exception"
	cmd := dockerExec("logs", "--since", fmt.Sprintf("%dh", hours), containerName)
	output, err := cmd.CombinedOutput()
	if err != nil {
		return 0
	}

	count := 0
	for _, line := range strings.Split(string(output), "\n") {
		lineLower := strings.ToLower(line)
		if strings.Contains(lineLower, "error") || strings.Contains(lineLower, "exception") {
			count++
		}
	}
	return count
}

func dockerExec(args ...string) *exec.Cmd {
	return executil.Command("docker", args...)
}

func init() {
	tools.Register(&IntegrityCheckTool{})
	tools.Register(&TriageTool{})
}
