package docker

import (
	"fmt"

	"github.com/laborforge/cli/internal/tools"
)

// ComposeUpTool starts containers using docker-compose
type ComposeUpTool struct{}

func (t *ComposeUpTool) Name() string { return "docker_compose_up" }

func (t *ComposeUpTool) Description() string {
	return "Start LaborForge containers using docker-compose"
}

func (t *ComposeUpTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"detach": map[string]any{
				"type":        "boolean",
				"description": "Run containers in background",
				"default":     true,
			},
			"compose_file": map[string]any{
				"type":        "string",
				"description": "Path to docker-compose file (single file)",
			},
			"compose_files": map[string]any{
				"type":        "array",
				"items":       map[string]any{"type": "string"},
				"description": "Multiple compose files to use (for overlays like lowmem profiles)",
			},
			"build": map[string]any{
				"type":        "boolean",
				"description": "Build images before starting",
				"default":     false,
			},
		},
	}
}

func (t *ComposeUpTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryDocker,
		RequiresDocker: true,
	}
}

func (t *ComposeUpTool) Execute(args map[string]any) (*tools.Result, error) {
	// Fresh-clone safety net: make sure docker/.env carries the required
	// trust-domain secrets before compose interpolates them. Idempotent.
	ensureDockerEnvSecrets()

	detach, _ := args["detach"].(bool)
	composeFile, _ := args["compose_file"].(string)
	build, _ := args["build"].(bool)

	// Support both single file and multiple files
	var composeFiles []string
	if filesRaw, ok := args["compose_files"].([]any); ok && len(filesRaw) > 0 {
		for _, f := range filesRaw {
			if s, ok := f.(string); ok && s != "" {
				composeFiles = append(composeFiles, s)
			}
		}
	} else if filesStr, ok := args["compose_files"].([]string); ok && len(filesStr) > 0 {
		composeFiles = filesStr
	}

	var cmdArgs []string
	var useV2 bool

	if len(composeFiles) > 0 {
		// Use multiple compose files
		cmdArgs, useV2 = buildComposeArgsMulti(composeFiles)
	} else {
		// Fall back to single file
		if composeFile == "" {
			composeFile = findComposeFile()
		}
		cmdArgs, useV2 = buildComposeArgs(composeFile)
	}

	cmdArgs = append(cmdArgs, "up")

	if detach {
		cmdArgs = append(cmdArgs, "-d")
	}
	if build {
		cmdArgs = append(cmdArgs, "--build")
	}

	if err := runComposeCommand(cmdArgs, useV2); err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to start containers: " + err.Error(),
		}, nil
	}

	resultFiles := composeFile
	if len(composeFiles) > 0 {
		resultFiles = ""
		for i, f := range composeFiles {
			if i > 0 {
				resultFiles += ", "
			}
			resultFiles += f
		}
	}

	return &tools.Result{
		Success: true,
		Message: "Containers started successfully",
		Data: map[string]any{
			"compose_files": resultFiles,
			"detached":      detach,
		},
	}, nil
}

// ComposeDownTool stops containers using docker-compose
type ComposeDownTool struct{}

func (t *ComposeDownTool) Name() string { return "docker_compose_down" }

func (t *ComposeDownTool) Description() string {
	return "Stop LaborForge containers using docker-compose"
}

func (t *ComposeDownTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"volumes": map[string]any{
				"type":        "boolean",
				"description": "Remove volumes as well (WARNING: destroys data)",
				"default":     false,
			},
			"compose_file": map[string]any{
				"type":        "string",
				"description": "Path to docker-compose file",
			},
		},
	}
}

func (t *ComposeDownTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryDocker,
		RequiresDocker: true,
		Dangerous:      true,
	}
}

func (t *ComposeDownTool) Execute(args map[string]any) (*tools.Result, error) {
	volumes, _ := args["volumes"].(bool)
	composeFile, _ := args["compose_file"].(string)

	if composeFile == "" {
		composeFile = findComposeFile()
	}

	cmdArgs, useV2 := buildComposeArgs(composeFile)
	cmdArgs = append(cmdArgs, "down")

	if volumes {
		cmdArgs = append(cmdArgs, "-v")
	}

	if err := runComposeCommand(cmdArgs, useV2); err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to stop containers: " + err.Error(),
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: "Containers stopped successfully",
		Data: map[string]any{
			"volumes_removed": volumes,
		},
	}, nil
}

// ComposeBuildTool builds container images
type ComposeBuildTool struct{}

func (t *ComposeBuildTool) Name() string { return "docker_compose_build" }

func (t *ComposeBuildTool) Description() string {
	return "Build LaborForge container images"
}

func (t *ComposeBuildTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"service": map[string]any{
				"type":        "string",
				"description": "Specific service to build (leave empty for all)",
			},
			"no_cache": map[string]any{
				"type":        "boolean",
				"description": "Build without using cache",
				"default":     false,
			},
			"compose_file": map[string]any{
				"type":        "string",
				"description": "Path to docker-compose file",
			},
		},
	}
}

func (t *ComposeBuildTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryDocker,
		RequiresDocker: true,
	}
}

func (t *ComposeBuildTool) Execute(args map[string]any) (*tools.Result, error) {
	service, _ := args["service"].(string)
	noCache, _ := args["no_cache"].(bool)
	composeFile, _ := args["compose_file"].(string)

	if composeFile == "" {
		composeFile = findComposeFile()
	}

	cmdArgs, useV2 := buildComposeArgs(composeFile)
	cmdArgs = append(cmdArgs, "build")

	if noCache {
		cmdArgs = append(cmdArgs, "--no-cache")
	}
	if service != "" {
		cmdArgs = append(cmdArgs, service)
	}

	if err := runComposeCommand(cmdArgs, useV2); err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to build: " + err.Error(),
		}, nil
	}

	msg := "All services built successfully"
	if service != "" {
		msg = fmt.Sprintf("Service '%s' built successfully", service)
	}

	return &tools.Result{
		Success: true,
		Message: msg,
	}, nil
}
