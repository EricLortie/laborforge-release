package docker

import (
	"fmt"
	"os"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/tools"
)

// PullTool pulls Docker images for a bundle
type PullTool struct{}

func (t *PullTool) Name() string { return "docker_pull" }

func (t *PullTool) Description() string {
	return "Pull Docker images for LaborForge. Optionally specify a bundle (minimal, standard, full)"
}

func (t *PullTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"bundle": map[string]any{
				"type":        "string",
				"description": "Bundle to pull images for",
				"enum":        []string{"minimal", "standard", "full"},
				"default":     "standard",
			},
		},
	}
}

func (t *PullTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryDocker,
		RequiresDocker: true,
	}
}

func (t *PullTool) Execute(args map[string]any) (*tools.Result, error) {
	bundle, _ := args["bundle"].(string)
	if bundle == "" {
		bundle = "standard"
	}

	// Core images always needed
	images := []string{
		"postgres:15-alpine",
		"redis:7-alpine",
		"chromadb/chroma:latest",
	}

	// Add bundle-specific images
	switch bundle {
	case "minimal":
		images = append(images, "laborforge/api:latest")
	case "standard":
		images = append(images,
			"laborforge/api:latest",
			"laborforge/frontend:latest",
			"laborforge/worker:latest",
		)
	case "full":
		images = append(images,
			"laborforge/api:latest",
			"laborforge/frontend:latest",
			"laborforge/worker:latest",
			"laborforge/mcp-gateway:latest",
		)
	}

	var pulled []string
	var failed []string

	for _, image := range images {
		cmd := executil.Command("docker", "pull", image)
		cmd.Stdout = os.Stdout
		cmd.Stderr = os.Stderr
		if err := cmd.Run(); err != nil {
			failed = append(failed, image)
		} else {
			pulled = append(pulled, image)
		}
	}

	if len(failed) > 0 {
		return &tools.Result{
			Success: false,
			Error:   "Failed to pull some images: " + strings.Join(failed, ", "),
			Data: map[string]any{
				"pulled": pulled,
				"failed": failed,
			},
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("Pulled %d images for %s bundle", len(pulled), bundle),
		Data: map[string]any{
			"pulled": pulled,
			"bundle": bundle,
		},
	}, nil
}
