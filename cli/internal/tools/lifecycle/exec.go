package lifecycle

import (
	"fmt"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/compose"
	"github.com/laborforge/cli/internal/tools"
)

// ExecTool executes a command in a container
type ExecTool struct{}

func (t *ExecTool) Name() string { return "exec" }

func (t *ExecTool) Description() string {
	return "Execute a command inside a LaborForge container"
}

func (t *ExecTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"service": map[string]any{
				"type":        "string",
				"description": "Service/container name (api, frontend, postgres, etc.)",
			},
			"command": map[string]any{
				"type":        "string",
				"description": "Command to execute",
			},
		},
		"required": []string{"service", "command"},
	}
}

func (t *ExecTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryLifecycle,
		RequiresDocker: true,
	}
}

func (t *ExecTool) Execute(args map[string]any) (*tools.Result, error) {
	service, _ := args["service"].(string)
	command, _ := args["command"].(string)

	if service == "" || command == "" {
		return &tools.Result{
			Success: false,
			Error:   "Both service and command are required",
		}, nil
	}

	// Build container name (compose context first, dev fallback)
	containerName := compose.DefaultContainerName(service)

	// Parse command
	cmdParts := strings.Fields(command)
	if len(cmdParts) == 0 {
		return &tools.Result{
			Success: false,
			Error:   "Invalid command",
		}, nil
	}

	execArgs := append([]string{"exec", containerName}, cmdParts...)
	cmd := executil.Command("docker", execArgs...)

	output, err := cmd.CombinedOutput()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Exec failed: %s\nOutput: %s", err.Error(), string(output)),
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: string(output),
		Data: map[string]any{
			"service": service,
			"command": command,
			"output":  string(output),
		},
	}, nil
}
