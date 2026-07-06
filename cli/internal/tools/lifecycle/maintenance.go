package lifecycle

import (
	"fmt"
	"runtime"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/tools"
)

// MaintenanceModeTool enables/disables maintenance mode via nginx
type MaintenanceModeTool struct{}

func (t *MaintenanceModeTool) Name() string { return "maintenance_mode" }

func (t *MaintenanceModeTool) Description() string {
	return "Enable or disable maintenance mode. When enabled, users see a maintenance page and API returns 503. Health endpoints remain accessible for monitoring."
}

func (t *MaintenanceModeTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"mode": map[string]any{
				"type":        "string",
				"enum":        []string{"enable", "disable", "status"},
				"description": "Action to perform: enable maintenance mode, disable it, or check current status",
			},
			"container": map[string]any{
				"type":        "string",
				"description": "Override the nginx/web container name. Defaults to laborforge-web-1 (prod) or laborforge-dev-nginx-1 (dev)",
			},
		},
		"required": []string{"mode"},
	}
}

func (t *MaintenanceModeTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryLifecycle,
		RequiresDocker: true,
	}
}

func (t *MaintenanceModeTool) Execute(args map[string]any) (*tools.Result, error) {
	mode, _ := args["mode"].(string)
	if mode == "" {
		return &tools.Result{
			Success: false,
			Error:   "mode is required (enable, disable, or status)",
		}, nil
	}

	// Determine container name
	container, _ := args["container"].(string)
	if container == "" {
		container = detectWebContainer()
	}

	// Check if container exists and is running
	if !isContainerRunning(container) {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Container '%s' is not running. Start the environment first.", container),
		}, nil
	}

	flagFile := "/etc/nginx/maintenance_state/maintenance_enabled"

	switch mode {
	case "enable":
		return enableMaintenance(container, flagFile)
	case "disable":
		return disableMaintenance(container, flagFile)
	case "status":
		return checkMaintenanceStatus(container, flagFile)
	default:
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Invalid mode '%s'. Use enable, disable, or status.", mode),
		}, nil
	}
}

func detectWebContainer() string {
	// Try production container first
	prodContainers := []string{"laborforge-web-1", "laborforge-nginx-1"}
	for _, c := range prodContainers {
		if isContainerRunning(c) {
			return c
		}
	}

	// Try dev container
	devContainers := []string{"laborforge-dev-nginx-1", "laborforge-dev-web-1"}
	for _, c := range devContainers {
		if isContainerRunning(c) {
			return c
		}
	}

	// Default to prod
	return "laborforge-web-1"
}

func enableMaintenance(container, flagFile string) (*tools.Result, error) {
	// Create the flag file
	cmd := executil.Command("docker", "exec", container, "touch", flagFile)
	if err := cmd.Run(); err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to enable maintenance mode: %v", err),
		}, nil
	}

	// Reload nginx
	reloadNginx(container)

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("Maintenance mode ENABLED on %s\n\nUsers will now see the maintenance page.\nAPI calls will receive 503 responses.\nHealth endpoints (/health, /healthz) remain accessible.\n\nTo disable: maintenance_mode mode=disable", container),
		Data: map[string]any{
			"status":    "enabled",
			"container": container,
		},
	}, nil
}

func disableMaintenance(container, flagFile string) (*tools.Result, error) {
	// Remove the flag file
	cmd := executil.Command("docker", "exec", container, "rm", "-f", flagFile)
	if err := cmd.Run(); err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to disable maintenance mode: %v", err),
		}, nil
	}

	// Reload nginx
	reloadNginx(container)

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("Maintenance mode DISABLED on %s\n\nNormal operation resumed.", container),
		Data: map[string]any{
			"status":    "disabled",
			"container": container,
		},
	}, nil
}

func checkMaintenanceStatus(container, flagFile string) (*tools.Result, error) {
	cmd := executil.Command("docker", "exec", container, "test", "-f", flagFile)
	err := cmd.Run()

	if err == nil {
		// File exists = maintenance enabled
		return &tools.Result{
			Success: true,
			Message: fmt.Sprintf("Maintenance mode: ENABLED on %s\n\nUsers are seeing the maintenance page.\nAPI calls are receiving 503 responses.", container),
			Data: map[string]any{
				"status":    "enabled",
				"container": container,
			},
		}, nil
	}

	// File doesn't exist = maintenance disabled
	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("Maintenance mode: DISABLED on %s\n\nNormal operation is active.", container),
		Data: map[string]any{
			"status":    "disabled",
			"container": container,
		},
	}, nil
}

func reloadNginx(container string) {
	// Attempt to reload nginx config, ignore errors (container might not have nginx -s reload)
	cmd := executil.Command("docker", "exec", container, "nginx", "-s", "reload")
	_ = cmd.Run()

	// On Windows, we might need to handle this differently
	if runtime.GOOS == "windows" {
		// Give nginx a moment to reload
		// The flag file check happens on each request, so no reload is strictly necessary
	}
}
