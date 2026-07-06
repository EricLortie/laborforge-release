package system

import (
	"strings"

	"github.com/laborforge/cli/internal/tools"
)

// CheckPrerequisitesTool checks if prerequisites are met for a target
type CheckPrerequisitesTool struct{}

func (t *CheckPrerequisitesTool) Name() string { return "check_prerequisites" }

func (t *CheckPrerequisitesTool) Description() string {
	return "Check if prerequisites are met for the specified deployment target (docker, kubernetes, gcp, aws, azure)"
}

func (t *CheckPrerequisitesTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"target": map[string]any{
				"type":        "string",
				"description": "Deployment target: docker, kubernetes, gcp, aws, azure",
				"enum":        []string{"docker", "kubernetes", "gcp", "aws", "azure"},
			},
		},
		"required": []string{"target"},
	}
}

func (t *CheckPrerequisitesTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category: tools.CategorySystem,
	}
}

func (t *CheckPrerequisitesTool) Execute(args map[string]any) (*tools.Result, error) {
	target, _ := args["target"].(string)
	if target == "" {
		target = "docker"
	}

	var missing []string

	switch target {
	case "docker":
		if !commandExists("docker") {
			missing = append(missing, "docker")
		}
		if !commandExists("docker-compose") && !dockerComposeV2Exists() {
			missing = append(missing, "docker-compose")
		}
	case "kubernetes":
		if !commandExists("kubectl") {
			missing = append(missing, "kubectl")
		}
		if !commandExists("helm") {
			missing = append(missing, "helm")
		}
	case "gcp":
		if !commandExists("gcloud") {
			missing = append(missing, "gcloud")
		}
		if !commandExists("docker") {
			missing = append(missing, "docker")
		}
	case "aws":
		if !commandExists("aws") {
			missing = append(missing, "aws")
		}
		if !commandExists("docker") {
			missing = append(missing, "docker")
		}
	case "azure":
		if !commandExists("az") {
			missing = append(missing, "az")
		}
		if !commandExists("docker") {
			missing = append(missing, "docker")
		}
	}

	if len(missing) > 0 {
		return &tools.Result{
			Success: false,
			Error:   "Missing prerequisites: " + strings.Join(missing, ", "),
			Data: map[string]any{
				"missing": missing,
			},
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: "All prerequisites met for " + target,
		Data: map[string]any{
			"target": target,
		},
	}, nil
}
