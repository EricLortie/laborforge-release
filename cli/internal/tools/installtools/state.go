// Package installtools provides tools for installation and state management
package installtools

import (
	"fmt"
	"strings"

	"github.com/laborforge/cli/internal/install"
	"github.com/laborforge/cli/internal/tools"
)

// PlatformStateTool detects and reports the current platform state
type PlatformStateTool struct{}

func (t *PlatformStateTool) Name() string {
	return "platform_state"
}

func (t *PlatformStateTool) Description() string {
	return "Detect the current platform installation state. Returns detailed information about what's installed, running, and configured."
}

func (t *PlatformStateTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"project_root": map[string]any{
				"type":        "string",
				"description": "Project root directory (defaults to current directory)",
			},
		},
		"required": []string{},
	}
}

func (t *PlatformStateTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategorySystem,
		RequiresDocker: false,
	}
}

func (t *PlatformStateTool) Execute(args map[string]any) (*tools.Result, error) {
	projectRoot := ""
	if v, ok := args["project_root"].(string); ok {
		projectRoot = v
	}

	detector := install.NewStateDetector(projectRoot)
	details, err := detector.Detect()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("State detection failed: %v", err),
		}, nil
	}

	// Build human-readable output
	var sb strings.Builder
	sb.WriteString("Platform State Detection\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")

	// State summary with emoji indicators
	stateEmoji := getStateEmoji(details.State)
	sb.WriteString(fmt.Sprintf("State: %s %s\n\n", stateEmoji, details.State.String()))

	// Prerequisites
	sb.WriteString("Prerequisites:\n")
	sb.WriteString(fmt.Sprintf("  Docker installed: %s\n", boolIcon(details.DockerInstalled)))
	sb.WriteString(fmt.Sprintf("  Docker running:   %s\n", boolIcon(details.DockerRunning)))
	sb.WriteString(fmt.Sprintf("  Compose available: %s\n", boolIcon(details.ComposeAvailable)))

	if len(details.MissingPrereqs) > 0 {
		sb.WriteString(fmt.Sprintf("  Missing: %s\n", strings.Join(details.MissingPrereqs, ", ")))
	}
	sb.WriteString("\n")

	// Project
	sb.WriteString("Project:\n")
	sb.WriteString(fmt.Sprintf("  Found: %s\n", boolIcon(details.ProjectFound)))
	sb.WriteString(fmt.Sprintf("  Compose file: %s\n", boolIcon(details.ComposeFileExists)))
	sb.WriteString("\n")

	// Containers
	sb.WriteString("Containers:\n")
	sb.WriteString(fmt.Sprintf("  Exist: %s\n", boolIcon(details.ContainersExist)))
	sb.WriteString(fmt.Sprintf("  Running: %d / %d\n", details.ContainersRunning, details.ContainersTotal))
	sb.WriteString("\n")

	// Database
	sb.WriteString("Database:\n")
	sb.WriteString(fmt.Sprintf("  Ready: %s\n", boolIcon(details.DatabaseReady)))
	sb.WriteString(fmt.Sprintf("  Seeded: %s\n", boolIcon(details.DatabaseSeeded)))
	sb.WriteString("\n")

	// LLM
	sb.WriteString("LLM:\n")
	sb.WriteString(fmt.Sprintf("  Configured: %s\n", boolIcon(details.LLMConfigured)))
	sb.WriteString("\n")

	// Recommendations
	if len(details.Recommendations) > 0 {
		sb.WriteString("Recommendations:\n")
		for _, rec := range details.Recommendations {
			sb.WriteString(fmt.Sprintf("  - %s\n", rec))
		}
		sb.WriteString("\n")
	}

	// Next action
	action := details.GetRecommendedAction()
	if action != "" {
		sb.WriteString(fmt.Sprintf("Next step: %s\n", action))
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data: map[string]any{
			"state":               details.State.String(),
			"docker_installed":    details.DockerInstalled,
			"docker_running":      details.DockerRunning,
			"compose_available":   details.ComposeAvailable,
			"project_found":       details.ProjectFound,
			"compose_file_exists": details.ComposeFileExists,
			"containers_exist":    details.ContainersExist,
			"containers_running":  details.ContainersRunning,
			"containers_total":    details.ContainersTotal,
			"database_ready":      details.DatabaseReady,
			"database_seeded":     details.DatabaseSeeded,
			"llm_configured":      details.LLMConfigured,
			"missing_prereqs":     details.MissingPrereqs,
			"recommendations":     details.Recommendations,
			"recommended_action":  action,
			"needs_installation":  details.NeedsInstallation(),
			"is_operational":      details.IsOperational(),
			"can_start":           details.CanStart(),
		},
	}, nil
}

func getStateEmoji(state install.PlatformState) string {
	switch state {
	case install.StateFresh:
		return "[NEW]"
	case install.StatePrerequisitesMissing:
		return "[!]"
	case install.StateCloned:
		return "[CLONED]"
	case install.StateConfigured:
		return "[CONFIG]"
	case install.StateBuilt:
		return "[BUILT]"
	case install.StateRunning:
		return "[RUNNING]"
	case install.StateSeeded:
		return "[SEEDED]"
	case install.StateOperational:
		return "[OK]"
	case install.StateDegraded:
		return "[WARN]"
	case install.StateStopped:
		return "[STOPPED]"
	default:
		return "[?]"
	}
}

func boolIcon(v bool) string {
	if v {
		return "[OK]"
	}
	return "[X]"
}

// QuickStateTool provides a quick summary of platform state
type QuickStateTool struct{}

func (t *QuickStateTool) Name() string {
	return "platform_state_quick"
}

func (t *QuickStateTool) Description() string {
	return "Get a quick one-line summary of platform state with recommended action."
}

func (t *QuickStateTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
		"required":   []string{},
	}
}

func (t *QuickStateTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategorySystem,
		RequiresDocker: false,
	}
}

func (t *QuickStateTool) Execute(args map[string]any) (*tools.Result, error) {
	detector := install.NewStateDetector("")
	details, err := detector.Detect()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("State detection failed: %v", err),
		}, nil
	}

	stateEmoji := getStateEmoji(details.State)
	action := details.GetRecommendedAction()

	message := fmt.Sprintf("%s %s", stateEmoji, details.State.String())
	if action != "" {
		message += fmt.Sprintf(" - Next: %s", action)
	}

	return &tools.Result{
		Success: true,
		Message: message,
		Data: map[string]any{
			"state":              details.State.String(),
			"recommended_action": action,
			"needs_installation": details.NeedsInstallation(),
			"is_operational":     details.IsOperational(),
		},
	}, nil
}

func init() {
	tools.Register(&PlatformStateTool{})
	tools.Register(&QuickStateTool{})
}
