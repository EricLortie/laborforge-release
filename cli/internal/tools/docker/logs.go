package docker

import (
	"fmt"

	"github.com/laborforge/cli/internal/tools"
)

// LogsTool shows logs from a container
type LogsTool struct{}

func (t *LogsTool) Name() string { return "docker_logs" }

func (t *LogsTool) Description() string {
	return "Show logs from LaborForge containers"
}

func (t *LogsTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"service": map[string]any{
				"type":        "string",
				"description": "Service name (api, frontend, worker, postgres, redis, chroma)",
			},
			"follow": map[string]any{
				"type":        "boolean",
				"description": "Follow log output",
				"default":     false,
			},
			"tail": map[string]any{
				"type":        "integer",
				"description": "Number of lines to show",
				"default":     100,
			},
		},
	}
}

func (t *LogsTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryDocker,
		RequiresDocker: true,
	}
}

func (t *LogsTool) Execute(args map[string]any) (*tools.Result, error) {
	service, _ := args["service"].(string)
	follow, _ := args["follow"].(bool)
	tail, _ := args["tail"].(float64)
	if tail == 0 {
		tail = 100
	}

	composeFile := findComposeFile()
	cmdArgs, useV2 := buildComposeArgs(composeFile)

	cmdArgs = append(cmdArgs, "logs")
	cmdArgs = append(cmdArgs, "--tail", fmt.Sprintf("%d", int(tail)))

	if follow {
		cmdArgs = append(cmdArgs, "-f")
	}

	if service != "" {
		cmdArgs = append(cmdArgs, service)
	}

	if err := runComposeCommand(cmdArgs, useV2); err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to get logs: " + err.Error(),
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: "Logs displayed",
	}, nil
}
