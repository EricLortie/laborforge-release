package docker

import (
	"github.com/laborforge/cli/internal/tools"
)

// StatusTool shows status of containers
type StatusTool struct{}

func (t *StatusTool) Name() string { return "docker_status" }

func (t *StatusTool) Description() string {
	return "Show status of LaborForge Docker containers"
}

func (t *StatusTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
	}
}

func (t *StatusTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryDocker,
		RequiresDocker: true,
	}
}

func (t *StatusTool) Execute(args map[string]any) (*tools.Result, error) {
	composeFile := findComposeFile()
	cmdArgs, useV2 := buildComposeArgs(composeFile)
	cmdArgs = append(cmdArgs, "ps")

	output, err := runComposeCommandWithOutput(cmdArgs, useV2)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to get status: " + err.Error(),
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: string(output),
		Data: map[string]any{
			"output": string(output),
		},
	}, nil
}
