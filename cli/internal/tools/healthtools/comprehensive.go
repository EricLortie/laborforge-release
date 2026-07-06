// Package healthtools provides comprehensive diagnostics for the LaborForge CLI.
package healthtools

import (
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/compose"
	"github.com/laborforge/cli/internal/tools"
)

// ComprehensiveDiagnosticsTool generates a full platform diagnostic report
type ComprehensiveDiagnosticsTool struct{}

func (t *ComprehensiveDiagnosticsTool) Name() string {
	return "diagnostics_comprehensive"
}

func (t *ComprehensiveDiagnosticsTool) Description() string {
	return "Generate comprehensive AI-ready diagnostics report. Collects Docker status, health endpoints, system resources, container logs, and configuration for AI analysis."
}

func (t *ComprehensiveDiagnosticsTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"include_logs": map[string]any{
				"type":        "boolean",
				"description": "Include recent container logs",
				"default":     true,
			},
			"log_lines": map[string]any{
				"type":        "integer",
				"description": "Number of log lines per container",
				"default":     50,
			},
			"output_format": map[string]any{
				"type":        "string",
				"description": "Output format: markdown, json",
				"enum":        []string{"markdown", "json"},
				"default":     "markdown",
			},
		},
		"required": []string{},
	}
}

func (t *ComprehensiveDiagnosticsTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryHealth,
		RequiresDocker: true,
	}
}

// DiagnosticsReport holds all diagnostic data
type DiagnosticsReport struct {
	Timestamp  time.Time           `json:"timestamp"`
	Platform   string              `json:"platform"`
	Docker     DockerStatus        `json:"docker"`
	Containers []ContainerInfo     `json:"containers"`
	Health     HealthStatus        `json:"health"`
	System     SystemResources     `json:"system"`
	Network    NetworkStatus       `json:"network"`
	Logs       map[string][]string `json:"logs,omitempty"`
	Config     ConfigStatus        `json:"config"`
	Issues     []string            `json:"issues"`
	Warnings   []string            `json:"warnings"`
	DurationMs int64               `json:"duration_ms"`
}

// DockerStatus holds Docker daemon information
type DockerStatus struct {
	Available     bool   `json:"available"`
	Version       string `json:"version"`
	ComposeV2     bool   `json:"compose_v2"`
	ImagesCount   int    `json:"images_count"`
	ContainersTot int    `json:"containers_total"`
}

// ContainerInfo holds individual container details
type ContainerInfo struct {
	Name    string `json:"name"`
	Status  string `json:"status"`
	Health  string `json:"health,omitempty"`
	Image   string `json:"image,omitempty"`
	Ports   string `json:"ports,omitempty"`
	Running bool   `json:"running"`
}

// HealthStatus holds API health check results
type HealthStatus struct {
	APIReachable bool           `json:"api_reachable"`
	APIStatus    string         `json:"api_status"`
	Database     bool           `json:"database"`
	Redis        bool           `json:"redis"`
	Workers      bool           `json:"workers"`
	Details      map[string]any `json:"details,omitempty"`
}

// SystemResources holds system resource info
type SystemResources struct {
	OS           string `json:"os"`
	Architecture string `json:"architecture"`
	CPUCount     int    `json:"cpu_count"`
	MemoryMB     int64  `json:"memory_mb,omitempty"`
	DiskUsage    string `json:"disk_usage,omitempty"`
	GoVersion    string `json:"go_version"`
}

// NetworkStatus holds network connectivity info
type NetworkStatus struct {
	APIEndpoint      string `json:"api_endpoint"`
	FrontendEndpoint string `json:"frontend_endpoint"`
	LocalAccess      bool   `json:"local_access"`
}

// ConfigStatus holds configuration file status
type ConfigStatus struct {
	APIKeysPresent     bool     `json:"api_keys_present"`
	MCPConfigPresent   bool     `json:"mcp_config_present"`
	DockerComposeValid bool     `json:"docker_compose_valid"`
	MissingFiles       []string `json:"missing_files,omitempty"`
}

func (t *ComprehensiveDiagnosticsTool) Execute(args map[string]any) (*tools.Result, error) {
	start := time.Now()

	includeLogs := true
	if v, ok := args["include_logs"].(bool); ok {
		includeLogs = v
	}

	logLines := 50
	if v, ok := args["log_lines"].(float64); ok {
		logLines = int(v)
	}

	outputFormat := "markdown"
	if v, ok := args["output_format"].(string); ok {
		outputFormat = v
	}

	report := &DiagnosticsReport{
		Timestamp: time.Now().UTC(),
		Platform:  "laborforge",
		Logs:      make(map[string][]string),
	}

	// Collect all diagnostics
	collectDockerStatus(report)
	collectContainerStatus(report)
	collectHealthStatus(report)
	collectSystemResources(report)
	collectNetworkStatus(report)
	collectConfigStatus(report)

	if includeLogs {
		collectContainerLogs(report, logLines)
	}

	report.DurationMs = time.Since(start).Milliseconds()

	// Generate output
	var output string
	if outputFormat == "json" {
		data, err := json.MarshalIndent(report, "", "  ")
		if err != nil {
			return &tools.Result{
				Success: false,
				Message: "Failed to generate JSON report",
				Error:   err.Error(),
			}, nil
		}
		output = string(data)
	} else {
		output = formatDiagnosticsMarkdown(report)
	}

	success := len(report.Issues) == 0

	return &tools.Result{
		Success: success,
		Message: output,
		Data: map[string]any{
			"issues_count":   len(report.Issues),
			"warnings_count": len(report.Warnings),
			"duration_ms":    report.DurationMs,
		},
	}, nil
}

func collectDockerStatus(report *DiagnosticsReport) {
	// Check Docker daemon
	cmd := executil.Command("docker", "version", "--format", "{{.Server.Version}}")
	output, err := cmd.Output()
	if err != nil {
		report.Docker.Available = false
		report.Issues = append(report.Issues, "Docker daemon not available")
		return
	}
	report.Docker.Available = true
	report.Docker.Version = strings.TrimSpace(string(output))

	// Check Docker Compose V2
	cmd = executil.Command("docker", "compose", "version")
	if cmd.Run() == nil {
		report.Docker.ComposeV2 = true
	} else {
		report.Warnings = append(report.Warnings, "Docker Compose V2 not available")
	}

	// Count images
	cmd = executil.Command("docker", "images", "-q")
	output, _ = cmd.Output()
	report.Docker.ImagesCount = len(strings.Split(strings.TrimSpace(string(output)), "\n"))

	// Count containers
	cmd = executil.Command("docker", "ps", "-aq")
	output, _ = cmd.Output()
	if len(strings.TrimSpace(string(output))) > 0 {
		report.Docker.ContainersTot = len(strings.Split(strings.TrimSpace(string(output)), "\n"))
	}
}

func collectContainerStatus(report *DiagnosticsReport) {
	containers := []string{
		"api", "frontend", "postgres", "redis", "chroma",
		"worker", "worker-low", "celery-beat", "mcp-gateway",
	}

	for _, name := range containers {
		containerName := compose.DefaultContainerName(name)
		info := ContainerInfo{Name: name}

		// Get status
		cmd := executil.Command("docker", "inspect", "--format",
			"{{.State.Status}}|{{.State.Health.Status}}|{{.Config.Image}}",
			containerName)
		output, err := cmd.Output()
		if err != nil {
			info.Status = "not created"
		} else {
			parts := strings.Split(strings.TrimSpace(string(output)), "|")
			info.Status = parts[0]
			info.Running = parts[0] == "running"
			if len(parts) > 1 && parts[1] != "" {
				info.Health = parts[1]
			}
			if len(parts) > 2 {
				info.Image = parts[2]
			}
		}

		// Get ports for running containers
		if info.Running {
			cmd = executil.Command("docker", "port", containerName)
			portOutput, _ := cmd.Output()
			info.Ports = strings.TrimSpace(string(portOutput))
		}

		report.Containers = append(report.Containers, info)

		// Track issues
		if name == "api" || name == "postgres" || name == "redis" {
			if !info.Running {
				report.Issues = append(report.Issues, fmt.Sprintf("Critical container %s is not running", name))
			}
		}
	}
}

func collectHealthStatus(report *DiagnosticsReport) {
	client := &http.Client{Timeout: 10 * time.Second}

	resp, err := client.Get(getAPIURL() + "/health")
	if err != nil {
		report.Health.APIReachable = false
		report.Health.APIStatus = "unreachable"
		report.Issues = append(report.Issues, "API health endpoint not reachable")
		return
	}
	defer resp.Body.Close()

	report.Health.APIReachable = true

	var healthData map[string]any
	if err := json.NewDecoder(resp.Body).Decode(&healthData); err != nil {
		report.Health.APIStatus = "parse_error"
		return
	}

	if status, ok := healthData["status"].(string); ok {
		report.Health.APIStatus = status
		if status != "healthy" {
			report.Issues = append(report.Issues, fmt.Sprintf("API reports unhealthy status: %s", status))
		}
	}

	// Parse service statuses
	if services, ok := healthData["services"].(map[string]any); ok {
		report.Health.Details = services

		if db, ok := services["database"].(map[string]any); ok {
			if st, ok := db["status"].(string); ok {
				report.Health.Database = st == "connected" || st == "healthy"
			}
		}
		if redis, ok := services["redis"].(map[string]any); ok {
			if st, ok := redis["status"].(string); ok {
				report.Health.Redis = st == "connected" || st == "healthy"
			}
		}
		if workers, ok := services["workers"].(map[string]any); ok {
			if st, ok := workers["status"].(string); ok {
				report.Health.Workers = st == "ok" || st == "healthy"
			}
		}
	}
}

func collectSystemResources(report *DiagnosticsReport) {
	report.System.OS = runtime.GOOS
	report.System.Architecture = runtime.GOARCH
	report.System.CPUCount = runtime.NumCPU()
	report.System.GoVersion = runtime.Version()

	// Get disk usage (platform-specific)
	if runtime.GOOS == "windows" {
		cmd := executil.Command("wmic", "logicaldisk", "get", "size,freespace,caption")
		output, err := cmd.Output()
		if err == nil {
			report.System.DiskUsage = strings.TrimSpace(string(output))
		}
	} else {
		cmd := executil.Command("df", "-h", "/")
		output, err := cmd.Output()
		if err == nil {
			lines := strings.Split(string(output), "\n")
			if len(lines) > 1 {
				report.System.DiskUsage = strings.TrimSpace(lines[1])
			}
		}
	}

	// Get memory info
	if runtime.GOOS == "linux" {
		data, err := os.ReadFile("/proc/meminfo")
		if err == nil {
			for _, line := range strings.Split(string(data), "\n") {
				if strings.HasPrefix(line, "MemTotal:") {
					parts := strings.Fields(line)
					if len(parts) >= 2 {
						if kb, err := strconv.ParseInt(parts[1], 10, 64); err == nil {
							report.System.MemoryMB = kb / 1024
						}
					}
				}
			}
		}
	}
}

func collectNetworkStatus(report *DiagnosticsReport) {
	apiURL := getAPIURL()
	frontendURL := getFrontendURL()

	report.Network.APIEndpoint = apiURL
	report.Network.FrontendEndpoint = frontendURL

	client := &http.Client{Timeout: 5 * time.Second}

	// Check API access
	resp, err := client.Get(apiURL + "/health")
	if err == nil {
		resp.Body.Close()
		report.Network.LocalAccess = true
	}

	// Check frontend access
	resp, err = client.Get(frontendURL)
	if err == nil {
		resp.Body.Close()
	} else {
		report.Warnings = append(report.Warnings, fmt.Sprintf("Frontend not accessible on %s", frontendURL))
	}
}

func collectConfigStatus(report *DiagnosticsReport) {
	requiredFiles := map[string]string{
		"api_keys":       "config/api_keys.yaml",
		"mcp_config":     "imports/packages/platform/system/mcp_server_registry.yaml",
		"docker_compose": "docker/docker-compose.dev.yml",
	}

	for key, path := range requiredFiles {
		if _, err := os.Stat(path); err == nil {
			switch key {
			case "api_keys":
				report.Config.APIKeysPresent = true
			case "mcp_config":
				report.Config.MCPConfigPresent = true
			case "docker_compose":
				report.Config.DockerComposeValid = true
			}
		} else {
			report.Config.MissingFiles = append(report.Config.MissingFiles, path)
			report.Warnings = append(report.Warnings, fmt.Sprintf("Configuration file missing: %s", path))
		}
	}
}

func collectContainerLogs(report *DiagnosticsReport, lines int) {
	containers := []string{"api", "worker", "celery-beat", "postgres", "redis"}

	for _, name := range containers {
		containerName := compose.DefaultContainerName(name)
		cmd := executil.Command("docker", "logs", "--tail", strconv.Itoa(lines), containerName)
		output, err := cmd.CombinedOutput()
		if err == nil {
			logLines := strings.Split(strings.TrimSpace(string(output)), "\n")
			if len(logLines) > 0 && logLines[0] != "" {
				report.Logs[name] = logLines
			}
		}
	}
}

func formatDiagnosticsMarkdown(report *DiagnosticsReport) string {
	var sb strings.Builder

	sb.WriteString("# LaborForge Diagnostics Report\n\n")
	sb.WriteString(fmt.Sprintf("**Generated:** %s\n", report.Timestamp.Format(time.RFC3339)))
	sb.WriteString(fmt.Sprintf("**Duration:** %dms\n\n", report.DurationMs))

	// Summary
	sb.WriteString("## Summary\n\n")
	if len(report.Issues) == 0 {
		sb.WriteString("✅ **All systems operational**\n\n")
	} else {
		sb.WriteString(fmt.Sprintf("⚠️ **%d issue(s) found**\n\n", len(report.Issues)))
		for _, issue := range report.Issues {
			sb.WriteString(fmt.Sprintf("- ❌ %s\n", issue))
		}
		sb.WriteString("\n")
	}

	if len(report.Warnings) > 0 {
		sb.WriteString(fmt.Sprintf("**%d warning(s):**\n", len(report.Warnings)))
		for _, warn := range report.Warnings {
			sb.WriteString(fmt.Sprintf("- ⚠️ %s\n", warn))
		}
		sb.WriteString("\n")
	}

	// Docker
	sb.WriteString("## Docker\n\n")
	if report.Docker.Available {
		sb.WriteString(fmt.Sprintf("- ✅ Docker %s\n", report.Docker.Version))
		if report.Docker.ComposeV2 {
			sb.WriteString("- ✅ Docker Compose V2\n")
		} else {
			sb.WriteString("- ❌ Docker Compose V2 not available\n")
		}
		sb.WriteString(fmt.Sprintf("- Images: %d\n", report.Docker.ImagesCount))
		sb.WriteString(fmt.Sprintf("- Total containers: %d\n", report.Docker.ContainersTot))
	} else {
		sb.WriteString("- ❌ Docker not available\n")
	}
	sb.WriteString("\n")

	// Containers
	sb.WriteString("## Containers\n\n")
	sb.WriteString("| Container | Status | Health |\n")
	sb.WriteString("|-----------|--------|--------|\n")
	for _, c := range report.Containers {
		status := c.Status
		if c.Running {
			status = "✅ " + status
		} else if status == "not created" {
			status = "○ " + status
		} else {
			status = "❌ " + status
		}
		health := c.Health
		if health == "" {
			health = "-"
		}
		sb.WriteString(fmt.Sprintf("| %s | %s | %s |\n", c.Name, status, health))
	}
	sb.WriteString("\n")

	// Health
	sb.WriteString("## API Health\n\n")
	if report.Health.APIReachable {
		sb.WriteString(fmt.Sprintf("- API Status: %s\n", report.Health.APIStatus))
		sb.WriteString(fmt.Sprintf("- Database: %v\n", report.Health.Database))
		sb.WriteString(fmt.Sprintf("- Redis: %v\n", report.Health.Redis))
		sb.WriteString(fmt.Sprintf("- Workers: %v\n", report.Health.Workers))
	} else {
		sb.WriteString("- ❌ API not reachable\n")
	}
	sb.WriteString("\n")

	// System
	sb.WriteString("## System Resources\n\n")
	sb.WriteString(fmt.Sprintf("- OS: %s/%s\n", report.System.OS, report.System.Architecture))
	sb.WriteString(fmt.Sprintf("- CPUs: %d\n", report.System.CPUCount))
	if report.System.MemoryMB > 0 {
		sb.WriteString(fmt.Sprintf("- Memory: %d MB\n", report.System.MemoryMB))
	}
	if report.System.DiskUsage != "" {
		sb.WriteString(fmt.Sprintf("- Disk: %s\n", report.System.DiskUsage))
	}
	sb.WriteString("\n")

	// Logs
	if len(report.Logs) > 0 {
		sb.WriteString("## Recent Logs\n\n")
		for container, lines := range report.Logs {
			sb.WriteString(fmt.Sprintf("### %s (last %d lines)\n\n", container, len(lines)))
			sb.WriteString("```\n")
			// Show last 20 lines max in markdown
			start := 0
			if len(lines) > 20 {
				start = len(lines) - 20
			}
			for _, line := range lines[start:] {
				sb.WriteString(line + "\n")
			}
			sb.WriteString("```\n\n")
		}
	}

	return sb.String()
}

// QuickHealthTool provides a fast health check
type QuickHealthTool struct{}

func (t *QuickHealthTool) Name() string {
	return "health_quick"
}

func (t *QuickHealthTool) Description() string {
	return "Run quick health check. Fast verification of Docker, core containers, and API connectivity."
}

func (t *QuickHealthTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
		"required":   []string{},
	}
}

func (t *QuickHealthTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category: tools.CategoryHealth,
	}
}

func (t *QuickHealthTool) Execute(args map[string]any) (*tools.Result, error) {
	start := time.Now()
	var sb strings.Builder
	issues := 0

	sb.WriteString("Quick Health Check\n")
	sb.WriteString(strings.Repeat("=", 40) + "\n\n")

	// Check Docker
	cmd := executil.Command("docker", "info")
	if err := cmd.Run(); err != nil {
		sb.WriteString("❌ Docker: Not running\n")
		issues++
	} else {
		sb.WriteString("✅ Docker: Running\n")
	}

	// Check critical containers
	critical := []string{"api", "postgres", "redis"}
	for _, name := range critical {
		containerName := compose.DefaultContainerName(name)
		cmd := executil.Command("docker", "inspect", "--format", "{{.State.Running}}", containerName)
		output, err := cmd.Output()
		if err != nil || strings.TrimSpace(string(output)) != "true" {
			sb.WriteString(fmt.Sprintf("❌ %s: Not running\n", name))
			issues++
		} else {
			sb.WriteString(fmt.Sprintf("✅ %s: Running\n", name))
		}
	}

	// Check API
	client := &http.Client{Timeout: 5 * time.Second}
	resp, err := client.Get(getAPIURL() + "/health")
	if err != nil {
		sb.WriteString("❌ API: Not reachable\n")
		issues++
	} else {
		resp.Body.Close()
		if resp.StatusCode == http.StatusOK {
			sb.WriteString("✅ API: Healthy\n")
		} else {
			sb.WriteString(fmt.Sprintf("⚠️ API: Status %d\n", resp.StatusCode))
			issues++
		}
	}

	sb.WriteString("\n")
	duration := time.Since(start)
	sb.WriteString(fmt.Sprintf("Completed in %dms\n", duration.Milliseconds()))

	if issues > 0 {
		sb.WriteString(fmt.Sprintf("\n⚠️ %d issue(s) found\n", issues))
	} else {
		sb.WriteString("\n✅ All checks passed\n")
	}

	return &tools.Result{
		Success: issues == 0,
		Message: sb.String(),
		Data: map[string]any{
			"issues":      issues,
			"duration_ms": duration.Milliseconds(),
		},
	}, nil
}

// ExportDiagnosticsTool exports diagnostics to a file
type ExportDiagnosticsTool struct{}

func (t *ExportDiagnosticsTool) Name() string {
	return "diagnostics_export"
}

func (t *ExportDiagnosticsTool) Description() string {
	return "Export comprehensive diagnostics to a file. Generates both markdown and JSON reports for AI analysis or archiving."
}

func (t *ExportDiagnosticsTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"output_dir": map[string]any{
				"type":        "string",
				"description": "Output directory for the report files",
				"default":     "logs/ai_diagnostics",
			},
		},
		"required": []string{},
	}
}

func (t *ExportDiagnosticsTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryHealth,
		RequiresDocker: true,
	}
}

func (t *ExportDiagnosticsTool) Execute(args map[string]any) (*tools.Result, error) {
	outputDir := "logs/ai_diagnostics"
	if v, ok := args["output_dir"].(string); ok && v != "" {
		outputDir = v
	}

	// Create output directory
	if err := os.MkdirAll(outputDir, 0755); err != nil {
		return &tools.Result{
			Success: false,
			Message: "Failed to create output directory",
			Error:   err.Error(),
		}, nil
	}

	// Generate report
	compTool := &ComprehensiveDiagnosticsTool{}
	result, err := compTool.Execute(map[string]any{
		"include_logs":  true,
		"log_lines":     100.0,
		"output_format": "json",
	})
	if err != nil {
		return result, err
	}

	// Parse the JSON to get the report
	var report DiagnosticsReport
	if err := json.Unmarshal([]byte(result.Message), &report); err != nil {
		return &tools.Result{
			Success: false,
			Message: "Failed to parse diagnostics report",
			Error:   err.Error(),
		}, nil
	}

	timestamp := time.Now().Format("20060102_150405")

	// Write JSON file
	jsonPath := filepath.Join(outputDir, fmt.Sprintf("diagnostics_%s.json", timestamp))
	jsonData, _ := json.MarshalIndent(report, "", "  ")
	if err := os.WriteFile(jsonPath, jsonData, 0644); err != nil {
		return &tools.Result{
			Success: false,
			Message: "Failed to write JSON report",
			Error:   err.Error(),
		}, nil
	}

	// Write Markdown file
	mdPath := filepath.Join(outputDir, fmt.Sprintf("diagnostics_%s.md", timestamp))
	mdContent := formatDiagnosticsMarkdown(&report)
	if err := os.WriteFile(mdPath, []byte(mdContent), 0644); err != nil {
		return &tools.Result{
			Success: false,
			Message: "Failed to write Markdown report",
			Error:   err.Error(),
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("Diagnostics exported to:\n- %s\n- %s", jsonPath, mdPath),
		Data: map[string]any{
			"json_path":      jsonPath,
			"markdown_path":  mdPath,
			"issues_count":   len(report.Issues),
			"warnings_count": len(report.Warnings),
		},
	}, nil
}

func init() {
	tools.Register(&ComprehensiveDiagnosticsTool{})
	tools.Register(&QuickHealthTool{})
	tools.Register(&ExportDiagnosticsTool{})
}
