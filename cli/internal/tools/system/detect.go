package system

import (
	"runtime"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/tools"
)

// DetectOSTool detects the operating system
type DetectOSTool struct{}

func (t *DetectOSTool) Name() string { return "detect_os" }

func (t *DetectOSTool) Description() string {
	return "Detect the current operating system and architecture"
}

func (t *DetectOSTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
	}
}

func (t *DetectOSTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category: tools.CategorySystem,
	}
}

func (t *DetectOSTool) Execute(args map[string]any) (*tools.Result, error) {
	return &tools.Result{
		Success: true,
		Message: runtime.GOOS + "/" + runtime.GOARCH,
		Data: map[string]any{
			"os":   runtime.GOOS,
			"arch": runtime.GOARCH,
		},
	}, nil
}

// CheckDockerTool checks if Docker is installed and running
type CheckDockerTool struct{}

func (t *CheckDockerTool) Name() string { return "check_docker" }

func (t *CheckDockerTool) Description() string {
	return "Check if Docker is installed and running"
}

func (t *CheckDockerTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
	}
}

func (t *CheckDockerTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category: tools.CategorySystem,
	}
}

func (t *CheckDockerTool) Execute(args map[string]any) (*tools.Result, error) {
	if !commandExists("docker") {
		return &tools.Result{
			Success: false,
			Error:   "Docker is not installed",
			Data: map[string]any{
				"installed": false,
				"running":   false,
			},
		}, nil
	}

	// Check if Docker daemon is running
	cmd := executil.Command("docker", "info")
	if err := cmd.Run(); err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Docker is installed but not running",
			Data: map[string]any{
				"installed": true,
				"running":   false,
			},
		}, nil
	}

	// Get Docker version
	versionCmd := executil.Command("docker", "version", "--format", "{{.Server.Version}}")
	versionOut, _ := versionCmd.Output()
	version := strings.TrimSpace(string(versionOut))

	return &tools.Result{
		Success: true,
		Message: "Docker is installed and running (version " + version + ")",
		Data: map[string]any{
			"installed": true,
			"running":   true,
			"version":   version,
		},
	}, nil
}

// CheckKubectlTool checks if kubectl is installed and configured
type CheckKubectlTool struct{}

func (t *CheckKubectlTool) Name() string { return "check_kubectl" }

func (t *CheckKubectlTool) Description() string {
	return "Check if kubectl is installed and configured"
}

func (t *CheckKubectlTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
	}
}

func (t *CheckKubectlTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category: tools.CategorySystem,
	}
}

func (t *CheckKubectlTool) Execute(args map[string]any) (*tools.Result, error) {
	if !commandExists("kubectl") {
		return &tools.Result{
			Success: false,
			Error:   "kubectl is not installed",
			Data: map[string]any{
				"installed":  false,
				"configured": false,
			},
		}, nil
	}

	// Check if kubectl can connect to a cluster
	cmd := executil.Command("kubectl", "cluster-info")
	if err := cmd.Run(); err != nil {
		return &tools.Result{
			Success: false,
			Error:   "kubectl is installed but not configured or cluster unreachable",
			Data: map[string]any{
				"installed":  true,
				"configured": false,
			},
		}, nil
	}

	// Get current context
	ctxCmd := executil.Command("kubectl", "config", "current-context")
	ctxOut, _ := ctxCmd.Output()
	context := strings.TrimSpace(string(ctxOut))

	return &tools.Result{
		Success: true,
		Message: "kubectl is configured (context: " + context + ")",
		Data: map[string]any{
			"installed":  true,
			"configured": true,
			"context":    context,
		},
	}, nil
}

// CheckGcloudTool checks if gcloud is installed and configured
type CheckGcloudTool struct{}

func (t *CheckGcloudTool) Name() string { return "check_gcloud" }

func (t *CheckGcloudTool) Description() string {
	return "Check if gcloud CLI is installed and configured"
}

func (t *CheckGcloudTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
	}
}

func (t *CheckGcloudTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category: tools.CategorySystem,
	}
}

func (t *CheckGcloudTool) Execute(args map[string]any) (*tools.Result, error) {
	if !commandExists("gcloud") {
		return &tools.Result{
			Success: false,
			Error:   "gcloud CLI is not installed",
			Data: map[string]any{
				"installed":  false,
				"configured": false,
			},
		}, nil
	}

	// Check if gcloud is configured
	cmd := executil.Command("gcloud", "config", "get-value", "project")
	out, err := cmd.Output()
	if err != nil || strings.TrimSpace(string(out)) == "" {
		return &tools.Result{
			Success: false,
			Error:   "gcloud is installed but no project is configured",
			Data: map[string]any{
				"installed":  true,
				"configured": false,
			},
		}, nil
	}

	project := strings.TrimSpace(string(out))

	return &tools.Result{
		Success: true,
		Message: "gcloud is configured (project: " + project + ")",
		Data: map[string]any{
			"installed":  true,
			"configured": true,
			"project":    project,
		},
	}, nil
}
