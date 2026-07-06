package openclaw

import (
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/tools"
)

const (
	ContainerName = "laborforge-dev-openclaw-1"
	ServiceName   = "openclaw"
	ProfileName   = "openclaw"
	GatewayPort   = 17789 // Maps to 18789 in container
	BridgePort    = 17790 // Maps to 18790 in container
)

// StatusTool checks OpenClaw status
type StatusTool struct{}

func (t *StatusTool) Name() string { return "openclaw_status" }

func (t *StatusTool) Description() string {
	return "Check OpenClaw external agent runtime status - shows if installed, running, healthy, and configured"
}

func (t *StatusTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
	}
}

func (t *StatusTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryOpenClaw,
		RequiresDocker: true,
	}
}

func (t *StatusTool) Execute(args map[string]any) (*tools.Result, error) {
	status := getOpenClawStatus()

	// Build human-readable message
	var msg strings.Builder
	msg.WriteString("OpenClaw Status:\n")
	msg.WriteString(fmt.Sprintf("  Installed: %v\n", status["installed"]))
	msg.WriteString(fmt.Sprintf("  Onboarded: %v\n", status["onboarded"]))
	msg.WriteString(fmt.Sprintf("  Running: %v\n", status["running"]))
	msg.WriteString(fmt.Sprintf("  Healthy: %v\n", status["healthy"]))

	if gatewayURL, ok := status["gateway_url"].(string); ok && gatewayURL != "" {
		msg.WriteString(fmt.Sprintf("  Gateway: %s\n", gatewayURL))
	}

	return &tools.Result{
		Success: true,
		Message: msg.String(),
		Data:    status,
	}, nil
}

// StartTool starts OpenClaw container
type StartTool struct{}

func (t *StartTool) Name() string { return "openclaw_start" }

func (t *StartTool) Description() string {
	return "Start OpenClaw external agent runtime container with the openclaw Docker profile"
}

func (t *StartTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"wait": map[string]any{
				"type":        "boolean",
				"description": "Wait for OpenClaw to become healthy before returning",
				"default":     true,
			},
		},
	}
}

func (t *StartTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryOpenClaw,
		RequiresDocker: true,
	}
}

func (t *StartTool) Execute(args map[string]any) (*tools.Result, error) {
	wait := true
	if v, ok := args["wait"].(bool); ok {
		wait = v
	}

	// Check if installed
	if !isInstalled() {
		return &tools.Result{
			Success: false,
			Error:   "OpenClaw is not installed. Add the openclaw service to docker-compose.dev.yml first.",
		}, nil
	}

	// Check if onboarded
	if !isOnboarded() {
		return &tools.Result{
			Success: false,
			Error:   "OpenClaw has not been onboarded. Run the OpenClaw onboarding wizard first.",
		}, nil
	}

	// Check if already running
	if isRunning() {
		return &tools.Result{
			Success: true,
			Message: "OpenClaw is already running",
			Data: map[string]any{
				"was_running": true,
				"gateway_url": fmt.Sprintf("http://localhost:%d", GatewayPort),
			},
		}, nil
	}

	// Validate/patch model config before starting
	ensureValidModelConfig()

	// Start with profile
	composeFile := findComposeFile()
	if err := runComposeWithProfile(composeFile, []string{"up", "-d", ServiceName}); err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to start OpenClaw: " + err.Error(),
		}, nil
	}

	// Wait for health if requested
	if wait {
		healthy := false
		for i := 0; i < 15; i++ {
			time.Sleep(2 * time.Second)
			if isHealthy() {
				healthy = true
				break
			}
		}

		if !healthy {
			return &tools.Result{
				Success: true,
				Message: "OpenClaw started but health check not passing yet",
				Data: map[string]any{
					"was_running": false,
					"healthy":     false,
					"gateway_url": fmt.Sprintf("http://localhost:%d", GatewayPort),
				},
			}, nil
		}
	}

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("OpenClaw started and healthy (http://localhost:%d)", GatewayPort),
		Data: map[string]any{
			"was_running": false,
			"healthy":     true,
			"gateway_url": fmt.Sprintf("http://localhost:%d", GatewayPort),
		},
	}, nil
}

// StopTool stops OpenClaw container
type StopTool struct{}

func (t *StopTool) Name() string { return "openclaw_stop" }

func (t *StopTool) Description() string {
	return "Stop OpenClaw external agent runtime container"
}

func (t *StopTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
	}
}

func (t *StopTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryOpenClaw,
		RequiresDocker: true,
	}
}

func (t *StopTool) Execute(args map[string]any) (*tools.Result, error) {
	if !isRunning() {
		return &tools.Result{
			Success: true,
			Message: "OpenClaw is not running",
		}, nil
	}

	composeFile := findComposeFile()
	if err := runComposeWithProfile(composeFile, []string{"stop", ServiceName}); err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to stop OpenClaw: " + err.Error(),
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: "OpenClaw stopped",
	}, nil
}

// SeedTool seeds OpenClaw agents into LaborForge database
type SeedTool struct{}

func (t *SeedTool) Name() string { return "openclaw_seed" }

func (t *SeedTool) Description() string {
	return "Seed OpenClaw agents (like Molty) into LaborForge database so they can be accessed through the platform"
}

func (t *SeedTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
	}
}

func (t *SeedTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryOpenClaw,
		RequiresDocker: true,
		RequiresAPI:    true,
	}
}

func (t *SeedTool) Execute(args map[string]any) (*tools.Result, error) {
	// Execute the seeder inside the API container
	seedScript := `
from modules.database import SessionLocal
from modules.seed_external_agents import seed_external_agents

db = SessionLocal()
try:
    result = seed_external_agents(db)
    import json
    print(json.dumps(result))
finally:
    db.close()
`

	cmd := executil.Command("docker", "exec", "laborforge-dev-api-1",
		"python", "-c", seedScript)

	output, err := cmd.CombinedOutput()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to seed OpenClaw agents: %v\nOutput: %s", err, string(output)),
		}, nil
	}

	// Try to parse JSON result
	var result map[string]any
	if jsonErr := json.Unmarshal(output, &result); jsonErr == nil {
		agentsCreated, _ := result["agents_created"].(float64)
		agentsUpdated, _ := result["agents_updated"].(float64)
		errors, _ := result["errors"].([]any)

		msg := fmt.Sprintf("OpenClaw agents seeded: %d created, %d updated", int(agentsCreated), int(agentsUpdated))
		if len(errors) > 0 {
			msg += fmt.Sprintf(" (%d errors)", len(errors))
		}

		return &tools.Result{
			Success: len(errors) == 0,
			Message: msg,
			Data:    result,
		}, nil
	}

	// Fallback to raw output
	return &tools.Result{
		Success: true,
		Message: strings.TrimSpace(string(output)),
	}, nil
}

// Helper functions

func getOpenClawStatus() map[string]any {
	status := map[string]any{
		"installed":   isInstalled(),
		"onboarded":   isOnboarded(),
		"running":     isRunning(),
		"healthy":     isHealthy(),
		"gateway_url": "",
	}

	if status["running"].(bool) {
		status["gateway_url"] = fmt.Sprintf("http://localhost:%d", GatewayPort)
	}

	return status
}

func isInstalled() bool {
	// Check if openclaw service exists in docker-compose (with profile)
	composeFile := findComposeFile()
	if composeFile == "" {
		return false
	}

	// Must use --profile openclaw to see the service since it's a profiled service
	cmd := executil.Command("docker", "compose", "-f", composeFile, "--profile", ProfileName, "config", "--services")
	output, err := cmd.Output()
	if err != nil {
		return false
	}

	services := strings.Split(strings.TrimSpace(string(output)), "\n")
	for _, svc := range services {
		if strings.TrimSpace(svc) == ServiceName {
			return true
		}
	}
	return false
}

func isOnboarded() bool {
	// Check if openclaw.json exists in data directory
	dataDir := findDataDir()
	if dataDir == "" {
		return false
	}

	configFile := filepath.Join(dataDir, "openclaw", "openclaw.json")
	_, err := os.Stat(configFile)
	return err == nil
}

func isRunning() bool {
	cmd := executil.Command("docker", "ps", "--filter", fmt.Sprintf("name=%s", ContainerName), "--format", "{{.Status}}")
	output, err := cmd.Output()
	if err != nil {
		return false
	}
	return strings.Contains(string(output), "Up")
}

func isHealthy() bool {
	if !isRunning() {
		return false
	}

	// Try health check (with or without token)
	client := &http.Client{Timeout: 5 * time.Second}

	// First try unauthenticated
	resp, err := client.Get(fmt.Sprintf("http://localhost:%d/health", GatewayPort))
	if err == nil && resp.StatusCode == 200 {
		resp.Body.Close()
		return true
	}
	if resp != nil {
		resp.Body.Close()
	}

	// Try with token if available
	token := getGatewayToken()
	if token != "" {
		req, _ := http.NewRequest("GET", fmt.Sprintf("http://localhost:%d/health", GatewayPort), nil)
		req.Header.Set("Authorization", "Bearer "+token)
		resp, err := client.Do(req)
		if err == nil && resp.StatusCode == 200 {
			resp.Body.Close()
			return true
		}
		if resp != nil {
			resp.Body.Close()
		}
	}

	return false
}

func getGatewayToken() string {
	dataDir := findDataDir()
	if dataDir == "" {
		return ""
	}

	tokenFile := filepath.Join(dataDir, "openclaw", ".gateway_token")
	data, err := os.ReadFile(tokenFile)
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(data))
}

func ensureValidModelConfig() {
	dataDir := findDataDir()
	if dataDir == "" {
		return
	}

	configFile := filepath.Join(dataDir, "openclaw", "openclaw.json")
	data, err := os.ReadFile(configFile)
	if err != nil {
		return
	}

	var config map[string]any
	if err := json.Unmarshal(data, &config); err != nil {
		return
	}

	// Check for invalid "openrouter/auto" model
	agents, _ := config["agents"].(map[string]any)
	defaults, _ := agents["defaults"].(map[string]any)
	model, _ := defaults["model"].(map[string]any)
	primary, _ := model["primary"].(string)

	if primary == "openrouter/auto" {
		// Patch with a valid model
		model["primary"] = "openrouter/google/gemini-2.5-flash-lite"
		defaults["model"] = model
		agents["defaults"] = defaults
		config["agents"] = agents

		if patchedData, err := json.MarshalIndent(config, "", "  "); err == nil {
			os.WriteFile(configFile, patchedData, 0644)
		}
	}
}

func findComposeFile() string {
	// Try to find docker-compose.dev.yml
	cwd, err := os.Getwd()
	if err != nil {
		return ""
	}

	// Search up the directory tree
	dir := cwd
	for i := 0; i < 6; i++ {
		testPath := filepath.Join(dir, "docker", "docker-compose.dev.yml")
		if _, err := os.Stat(testPath); err == nil {
			return testPath
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			break
		}
		dir = parent
	}
	return ""
}

func findDataDir() string {
	// Try to find data directory
	cwd, err := os.Getwd()
	if err != nil {
		return ""
	}

	// Search up the directory tree
	dir := cwd
	for i := 0; i < 6; i++ {
		testPath := filepath.Join(dir, "data")
		if info, err := os.Stat(testPath); err == nil && info.IsDir() {
			return testPath
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			break
		}
		dir = parent
	}
	return ""
}

func runComposeWithProfile(composeFile string, args []string) error {
	cmdArgs := []string{"compose"}
	if composeFile != "" {
		cmdArgs = append(cmdArgs, "-f", composeFile)
	}
	cmdArgs = append(cmdArgs, "--profile", ProfileName)
	cmdArgs = append(cmdArgs, args...)

	cmd := executil.Command("docker", cmdArgs...)
	return cmd.Run()
}
