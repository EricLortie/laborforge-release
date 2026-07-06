package lifecycle

import (
	"fmt"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/compose"
	"github.com/laborforge/cli/internal/tools"
)

// FrontendTool manages frontend container state and caches
type FrontendTool struct{}

func (t *FrontendTool) Name() string { return "frontend" }

func (t *FrontendTool) Description() string {
	return "Manage frontend container: clear Vite cache, npm cache, or restart with fresh state. Use when site shows white screen or stale chunks."
}

func (t *FrontendTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"action": map[string]any{
				"type":        "string",
				"description": "Action to perform: clear-vite (clear Vite dep cache), clear-npm (clear npm cache), clear-all (both caches), restart (restart container), fresh (clear all + restart)",
				"enum":        []string{"clear-vite", "clear-npm", "clear-all", "restart", "fresh"},
				"default":     "fresh",
			},
		},
	}
}

func (t *FrontendTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryLifecycle,
		RequiresDocker: true,
	}
}

func (t *FrontendTool) Execute(args map[string]any) (*tools.Result, error) {
	action, _ := args["action"].(string)
	if action == "" {
		action = "fresh"
	}

	containerName := compose.DefaultContainerName("frontend")
	var cleared []string
	var errors []string

	// Check if container is running
	if !isContainerRunning(containerName) {
		return &tools.Result{
			Success: false,
			Error:   "Frontend container is not running. Start it first with: docker compose -f docker/docker-compose.dev.yml up -d frontend",
		}, nil
	}

	// Clear Vite cache
	if action == "clear-vite" || action == "clear-all" || action == "fresh" {
		fmt.Println("Clearing Vite dependency cache...")
		cmd := executil.Command("docker", "exec", containerName, "rm", "-rf", "/app/node_modules/.vite")
		if err := cmd.Run(); err != nil {
			errors = append(errors, fmt.Sprintf("Vite cache: %v", err))
		} else {
			cleared = append(cleared, "vite")
			fmt.Println("  ✓ Vite cache cleared")
		}
	}

	// Clear npm cache
	if action == "clear-npm" || action == "clear-all" || action == "fresh" {
		fmt.Println("Clearing npm cache...")
		cmd := executil.Command("docker", "exec", containerName, "npm", "cache", "clean", "--force")
		if err := cmd.Run(); err != nil {
			errors = append(errors, fmt.Sprintf("npm cache: %v", err))
		} else {
			cleared = append(cleared, "npm")
			fmt.Println("  ✓ npm cache cleared")
		}
	}

	// Restart container
	if action == "restart" || action == "fresh" {
		fmt.Println("Restarting frontend container...")
		cmd := executil.Command("docker", "restart", containerName)
		if err := cmd.Run(); err != nil {
			return &tools.Result{
				Success: false,
				Error:   "Failed to restart frontend: " + err.Error(),
			}, nil
		}
		fmt.Println("  ✓ Frontend container restarted")

		// Wait for container to be ready
		fmt.Println("Waiting for Vite dev server...")
		if waitForFrontendReady(30) {
			fmt.Println("  ✓ Vite dev server ready")
		} else {
			errors = append(errors, "Vite dev server slow to start")
		}
	}

	// Build result message
	var message string
	if len(cleared) > 0 {
		message = fmt.Sprintf("Cleared: %s", strings.Join(cleared, ", "))
	}
	if action == "restart" || action == "fresh" {
		if message != "" {
			message += "; "
		}
		message += "container restarted"
	}

	success := len(errors) == 0
	resultData := map[string]any{
		"action":  action,
		"cleared": cleared,
	}
	if len(errors) > 0 {
		resultData["warnings"] = errors
	}

	// Add browser refresh reminder
	if action == "fresh" || action == "clear-vite" || action == "clear-all" {
		message += ". Hard refresh browser (Ctrl+Shift+R) to load new chunks"
	}

	return &tools.Result{
		Success: success,
		Message: message,
		Data:    resultData,
	}, nil
}

// waitForFrontendReady waits for the frontend container to be ready
func waitForFrontendReady(timeoutSeconds int) bool {
	frontendName := compose.DefaultContainerName("frontend")
	// Check if Vite dev server is responding
	for i := 0; i < timeoutSeconds; i++ {
		cmd := executil.Command("docker", "exec", frontendName,
			"curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "http://localhost:3000/")
		output, err := cmd.Output()
		if err == nil && strings.TrimSpace(string(output)) == "200" {
			return true
		}

		// Also check container logs for "ready" message
		logCmd := executil.Command("docker", "logs", "--tail", "5", frontendName)
		logOutput, _ := logCmd.Output()
		if strings.Contains(string(logOutput), "ready in") {
			return true
		}

		// Wait 1 second before retrying
		time.Sleep(time.Second)
	}
	return false
}
