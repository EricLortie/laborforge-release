// Package healthtools provides health check and diagnostic tools for the LaborForge CLI.
package healthtools

import (
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/compose"
	"github.com/laborforge/cli/internal/config"
	"github.com/laborforge/cli/internal/tools"
)

// getAPIURL returns the configured API URL or default
func getAPIURL() string {
	cfg, err := config.Load()
	if err != nil {
		return "http://localhost:17000" // Default dev port
	}
	return cfg.Server.APIURL()
}

// getFrontendURL returns the configured frontend URL or default
func getFrontendURL() string {
	cfg, err := config.Load()
	if err != nil {
		return "http://localhost:17003" // Default dev port
	}
	return cfg.Server.FrontendURL()
}

// HealthTool checks platform health via API
type HealthTool struct{}

func (t *HealthTool) Name() string {
	return "health"
}

func (t *HealthTool) Description() string {
	return "Check platform health status. Returns health of API, database, Redis, and all services."
}

func (t *HealthTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"verbose": map[string]any{
				"type":        "boolean",
				"description": "Include detailed health information for each service",
				"default":     false,
			},
		},
		"required": []string{},
	}
}

func (t *HealthTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:    tools.CategoryHealth,
		RequiresAPI: true,
	}
}

func (t *HealthTool) Execute(args map[string]any) (*tools.Result, error) {
	verbose := false
	if v, ok := args["verbose"].(bool); ok {
		verbose = v
	}

	// Check API health endpoint
	client := &http.Client{Timeout: 10 * time.Second}
	resp, err := client.Get(getAPIURL() + "/health")
	if err != nil {
		return &tools.Result{
			Success: false,
			Message: "API health check failed",
			Error:   fmt.Sprintf("Cannot connect to API: %v", err),
		}, nil
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		return &tools.Result{
			Success: false,
			Message: fmt.Sprintf("API returned status %d", resp.StatusCode),
		}, nil
	}

	var healthData map[string]any
	if err := json.NewDecoder(resp.Body).Decode(&healthData); err != nil {
		return &tools.Result{
			Success: false,
			Message: "Failed to parse health response",
			Error:   err.Error(),
		}, nil
	}

	// Build response
	var sb strings.Builder
	sb.WriteString("Platform Health Status:\n\n")

	status := "healthy"
	if s, ok := healthData["status"].(string); ok {
		status = s
	}

	if status == "healthy" {
		sb.WriteString("✓ Overall: HEALTHY\n")
	} else {
		sb.WriteString("✗ Overall: " + strings.ToUpper(status) + "\n")
	}

	if verbose {
		sb.WriteString("\nService Details:\n")
		if services, ok := healthData["services"].(map[string]any); ok {
			for name, svc := range services {
				if svcMap, ok := svc.(map[string]any); ok {
					svcStatus := "unknown"
					if s, ok := svcMap["status"].(string); ok {
						svcStatus = s
					}
					icon := "✓"
					if svcStatus != "healthy" && svcStatus != "connected" && svcStatus != "ok" {
						icon = "✗"
					}
					sb.WriteString(fmt.Sprintf("  %s %s: %s\n", icon, name, svcStatus))
				}
			}
		}
	}

	return &tools.Result{
		Success: status == "healthy",
		Message: sb.String(),
		Data:    healthData,
	}, nil
}

// DoctorTool runs comprehensive diagnostics
type DoctorTool struct{}

func (t *DoctorTool) Name() string {
	return "doctor"
}

func (t *DoctorTool) Description() string {
	return "Run comprehensive platform diagnostics. Checks Docker, containers, database, Redis, disk space, and configuration."
}

func (t *DoctorTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
		"required":   []string{},
	}
}

func (t *DoctorTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryHealth,
		RequiresDocker: true,
	}
}

func (t *DoctorTool) Execute(args map[string]any) (*tools.Result, error) {
	var sb strings.Builder
	sb.WriteString("LaborForge Doctor\n")
	sb.WriteString("=================\n\n")

	issues := 0

	// Check Docker
	sb.WriteString("Docker:\n")
	if dockerComposeV2Exists() {
		sb.WriteString("  ✓ Docker Compose V2 available\n")
	} else {
		sb.WriteString("  ✗ Docker Compose V2 not found\n")
		issues++
	}

	// Check containers
	sb.WriteString("\nContainers:\n")
	containers := []string{"api", "frontend", "postgres", "redis", "chroma"}
	for _, name := range containers {
		status := getContainerStatus(compose.DefaultContainerName(name))
		if strings.Contains(status, "running") || strings.Contains(status, "Up") {
			sb.WriteString(fmt.Sprintf("  ✓ %s: running\n", name))
		} else if status == "" {
			sb.WriteString(fmt.Sprintf("  ○ %s: not created\n", name))
		} else {
			sb.WriteString(fmt.Sprintf("  ✗ %s: %s\n", name, status))
			issues++
		}
	}

	// Check API health
	sb.WriteString("\nAPI Health:\n")
	client := &http.Client{Timeout: 5 * time.Second}
	resp, err := client.Get(getAPIURL() + "/health")
	if err != nil {
		sb.WriteString("  ✗ API not reachable\n")
		issues++
	} else {
		resp.Body.Close()
		if resp.StatusCode == http.StatusOK {
			sb.WriteString("  ✓ API responding\n")
		} else {
			sb.WriteString(fmt.Sprintf("  ✗ API returned %d\n", resp.StatusCode))
			issues++
		}
	}

	// Check frontend
	sb.WriteString("\nFrontend:\n")
	resp, err = client.Get(getFrontendURL())
	if err != nil {
		sb.WriteString("  ✗ Frontend not reachable\n")
		issues++
	} else {
		resp.Body.Close()
		sb.WriteString("  ✓ Frontend responding\n")
	}

	// Check required files
	sb.WriteString("\nConfiguration:\n")
	configFiles := []string{
		"config/api_keys.yaml",
		"imports/packages/platform/system/mcp_server_registry.yaml",
		"docker/docker-compose.dev.yml",
		"docker/initdb/01-rls-roles.sh",
	}
	for _, file := range configFiles {
		if fileExists(file) {
			sb.WriteString(fmt.Sprintf("  ✓ %s exists\n", file))
		} else {
			sb.WriteString(fmt.Sprintf("  ✗ %s missing\n", file))
			issues++
		}
	}

	// Check RLS role separation — required for the memory system's row-level
	// security policies to mean anything. If the postgres container is up we
	// query pg_roles for the two roles. If postgres is down we skip (not a
	// doctor issue on its own; the container check above will have flagged).
	sb.WriteString("\nRLS Role Separation:\n")
	pgStatus := getContainerStatus(compose.DefaultContainerName("postgres"))
	if strings.Contains(pgStatus, "running") || strings.Contains(pgStatus, "Up") {
		appRolePresent, appErr := roleExists("laborforge_app")
		adminRolePresent, adminErr := roleExists("laborforge_admin")
		adminHasBypassRLS, attrErr := roleHasAttr("laborforge_admin", "rolbypassrls")

		// Distinguish "definitely missing" (recommend repair) from
		// "check itself failed" (recommend investigation), so the doctor
		// stops lying when psql is unreachable for a non-missing-role
		// reason.
		if appErr != nil {
			sb.WriteString(fmt.Sprintf("  ✗ laborforge_app role check failed: %v\n", appErr))
			issues++
		} else if appRolePresent {
			sb.WriteString("  ✓ laborforge_app role exists (RLS-enforced)\n")
		} else {
			sb.WriteString("  ✗ laborforge_app role missing — run: lf doctor --repair-rls-roles\n")
			issues++
		}

		if adminErr != nil {
			sb.WriteString(fmt.Sprintf("  ✗ laborforge_admin role check failed: %v\n", adminErr))
			issues++
		} else if attrErr != nil {
			sb.WriteString(fmt.Sprintf("  ✗ laborforge_admin BYPASSRLS check failed: %v\n", attrErr))
			issues++
		} else if adminRolePresent && adminHasBypassRLS {
			sb.WriteString("  ✓ laborforge_admin role exists with BYPASSRLS\n")
		} else if adminRolePresent {
			sb.WriteString("  ✗ laborforge_admin exists but lacks BYPASSRLS — run: lf doctor --repair-rls-roles\n")
			issues++
		} else {
			sb.WriteString("  ✗ laborforge_admin role missing — run: lf doctor --repair-rls-roles\n")
			issues++
		}
	} else {
		sb.WriteString("  ○ postgres not running, skipped (start stack first)\n")
	}

	// Summary
	sb.WriteString("\n" + strings.Repeat("-", 40) + "\n")
	if issues == 0 {
		sb.WriteString("All checks passed! Platform is healthy.\n")
	} else {
		sb.WriteString(fmt.Sprintf("Found %d issue(s) that need attention.\n", issues))
	}

	return &tools.Result{
		Success: issues == 0,
		Message: sb.String(),
		Data: map[string]any{
			"issues": issues,
		},
	}, nil
}

// Helper functions

func dockerComposeV2Exists() bool {
	cmd := executil.Command("docker", "compose", "version")
	return cmd.Run() == nil
}

func getContainerStatus(name string) string {
	cmd := executil.Command("docker", "inspect", "--format", "{{.State.Status}}", name)
	output, err := cmd.Output()
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(output))
}

// roleExists checks whether a Postgres role is defined in the running cluster.
// Executes psql inside the postgres container — avoids needing a psql binary
// on the host.
//
// Return contract:
//   - (true, nil)   role exists.
//   - (false, nil)  role definitely does not exist (psql returned cleanly,
//     row count is 0).
//   - (false, err)  the check itself failed (docker exec / psql could not
//     run, network partition, etc.). Caller should treat this as
//     "unknown" and surface the err to the operator, NOT lie and report
//     the role as missing.
func roleExists(roleName string) (bool, error) {
	q := fmt.Sprintf("SELECT 1 FROM pg_roles WHERE rolname = '%s'", strings.ReplaceAll(roleName, "'", ""))
	out, err := runDockerCapture(
		"exec", compose.DefaultContainerName("postgres"),
		"psql", "-U", "postgres", "-d", "app_db", "-tA", "-c", q,
	)
	if err != nil {
		return false, err
	}
	return strings.TrimSpace(out) == "1", nil
}

// roleHasAttr checks a pg_roles boolean attribute for a role. Used to confirm
// the admin role carries BYPASSRLS — otherwise RLS isn't actually bypassed
// and cross-tenant operations will silently return zero rows.
//
// Return contract: same shape as roleExists — (false, err) means "check
// failed," NOT "attribute absent."
func roleHasAttr(roleName, attr string) (bool, error) {
	safeRole := strings.ReplaceAll(roleName, "'", "")
	safeAttr := strings.ReplaceAll(attr, ";", "")
	q := fmt.Sprintf("SELECT %s FROM pg_roles WHERE rolname = '%s'", safeAttr, safeRole)
	out, err := runDockerCapture(
		"exec", compose.DefaultContainerName("postgres"),
		"psql", "-U", "postgres", "-d", "app_db", "-tA", "-c", q,
	)
	if err != nil {
		return false, err
	}
	return strings.TrimSpace(out) == "t", nil
}

// fileExists checks if a file exists, searching from project root
// This handles running from subdirectories like cli/
func fileExists(path string) bool {
	// First try direct path
	if _, err := os.Stat(path); err == nil {
		return true
	}

	// Find project root by looking for docker-compose file
	cwd, err := os.Getwd()
	if err != nil {
		return false
	}

	dir := cwd
	for i := 0; i < 6; i++ {
		// Check if this looks like project root
		if _, err := os.Stat(filepath.Join(dir, "docker", "docker-compose.dev.yml")); err == nil {
			// Found project root, check for the file from here
			fullPath := filepath.Join(dir, path)
			if _, err := os.Stat(fullPath); err == nil {
				return true
			}
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			break
		}
		dir = parent
	}
	return false
}
