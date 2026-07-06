package installtools

import (
	"fmt"
	"os/exec"
	"runtime"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/tools"
)

// Prerequisite represents a required system component
type Prerequisite struct {
	Name        string
	Description string
	CheckCmd    string
	InstallCmd  map[string]string // OS -> install command
	Required    bool
}

var prerequisites = []Prerequisite{
	{
		Name:        "docker",
		Description: "Container runtime",
		CheckCmd:    "docker --version",
		InstallCmd: map[string]string{
			"darwin":  "brew install --cask docker",
			"linux":   "curl -fsSL https://get.docker.com | sh",
			"windows": "winget install Docker.DockerDesktop",
		},
		Required: true,
	},
	{
		Name:        "git",
		Description: "Version control",
		CheckCmd:    "git --version",
		InstallCmd: map[string]string{
			"darwin":  "brew install git",
			"linux":   "apt-get install -y git || yum install -y git",
			"windows": "winget install Git.Git",
		},
		Required: true,
	},
	{
		Name:        "curl",
		Description: "HTTP client",
		CheckCmd:    "curl --version",
		InstallCmd: map[string]string{
			"darwin":  "brew install curl",
			"linux":   "apt-get install -y curl || yum install -y curl",
			"windows": "winget install cURL.cURL",
		},
		Required: false,
	},
}

// PrerequisiteCheckTool checks all system prerequisites
type PrerequisiteCheckTool struct{}

func (t *PrerequisiteCheckTool) Name() string {
	return "prerequisite_check"
}

func (t *PrerequisiteCheckTool) Description() string {
	return "Check system prerequisites for LaborForge installation. Returns status of Docker, Git, and other required tools."
}

func (t *PrerequisiteCheckTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
		"required":   []string{},
	}
}

func (t *PrerequisiteCheckTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategorySystem,
		RequiresDocker: false,
	}
}

func (t *PrerequisiteCheckTool) Execute(args map[string]any) (*tools.Result, error) {
	var sb strings.Builder
	sb.WriteString("Prerequisite Check\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")
	sb.WriteString(fmt.Sprintf("Operating System: %s/%s\n\n", runtime.GOOS, runtime.GOARCH))

	results := make([]map[string]any, 0, len(prerequisites))
	allPassed := true
	requiredMissing := []string{}

	for _, prereq := range prerequisites {
		status := checkPrerequisite(prereq)
		results = append(results, map[string]any{
			"name":        prereq.Name,
			"description": prereq.Description,
			"installed":   status.Installed,
			"version":     status.Version,
			"required":    prereq.Required,
		})

		icon := "[OK]"
		if !status.Installed {
			if prereq.Required {
				icon = "[MISSING]"
				allPassed = false
				requiredMissing = append(requiredMissing, prereq.Name)
			} else {
				icon = "[OPTIONAL]"
			}
		}

		reqLabel := ""
		if prereq.Required {
			reqLabel = " (required)"
		}

		sb.WriteString(fmt.Sprintf("%s %s%s\n", icon, prereq.Name, reqLabel))
		if status.Installed && status.Version != "" {
			sb.WriteString(fmt.Sprintf("    Version: %s\n", status.Version))
		}
		if !status.Installed {
			if installCmd, ok := prereq.InstallCmd[runtime.GOOS]; ok {
				sb.WriteString(fmt.Sprintf("    Install: %s\n", installCmd))
			}
		}
	}

	// Check Docker daemon
	sb.WriteString("\nDocker Daemon:\n")
	dockerRunning := checkDockerRunning()
	if dockerRunning {
		sb.WriteString("  [OK] Docker daemon is running\n")
	} else {
		sb.WriteString("  [X] Docker daemon is not running\n")
		sb.WriteString("      Start Docker Desktop or run: sudo systemctl start docker\n")
		allPassed = false
	}

	// Check docker-compose
	sb.WriteString("\nDocker Compose:\n")
	composeVersion := checkDockerCompose()
	if composeVersion != "" {
		sb.WriteString(fmt.Sprintf("  [OK] %s\n", composeVersion))
	} else {
		sb.WriteString("  [X] Docker Compose not found\n")
		allPassed = false
	}

	sb.WriteString("\n")
	if allPassed {
		sb.WriteString("[OK] All prerequisites met! Ready to install.\n")
	} else {
		sb.WriteString("[!] Some prerequisites are missing.\n")
		if len(requiredMissing) > 0 {
			sb.WriteString(fmt.Sprintf("    Missing required: %s\n", strings.Join(requiredMissing, ", ")))
		}
	}

	return &tools.Result{
		Success: allPassed,
		Message: sb.String(),
		Data: map[string]any{
			"prerequisites":    results,
			"docker_running":   dockerRunning,
			"compose_version":  composeVersion,
			"all_passed":       allPassed,
			"required_missing": requiredMissing,
			"os":               runtime.GOOS,
			"arch":             runtime.GOARCH,
		},
	}, nil
}

type prerequisiteStatus struct {
	Installed bool
	Version   string
}

func checkPrerequisite(prereq Prerequisite) prerequisiteStatus {
	parts := strings.Fields(prereq.CheckCmd)
	if len(parts) == 0 {
		return prerequisiteStatus{Installed: false}
	}

	cmd := executil.Command(parts[0], parts[1:]...)
	output, err := cmd.Output()
	if err != nil {
		return prerequisiteStatus{Installed: false}
	}

	// Extract version from first line
	version := strings.TrimSpace(strings.Split(string(output), "\n")[0])

	return prerequisiteStatus{
		Installed: true,
		Version:   version,
	}
}

func checkDockerRunning() bool {
	cmd := executil.Command("docker", "info")
	return cmd.Run() == nil
}

func checkDockerCompose() string {
	// Try docker compose v2
	cmd := executil.Command("docker", "compose", "version")
	output, err := cmd.Output()
	if err == nil {
		return strings.TrimSpace(string(output))
	}

	// Try docker-compose v1
	cmd = executil.Command("docker-compose", "--version")
	output, err = cmd.Output()
	if err == nil {
		return strings.TrimSpace(string(output))
	}

	return ""
}

// PrerequisiteInstallTool attempts to install missing prerequisites
type PrerequisiteInstallTool struct{}

func (t *PrerequisiteInstallTool) Name() string {
	return "prerequisite_install"
}

func (t *PrerequisiteInstallTool) Description() string {
	return "Attempt to install missing prerequisites. Requires appropriate system permissions."
}

func (t *PrerequisiteInstallTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"component": map[string]any{
				"type":        "string",
				"description": "Specific component to install (docker, git, curl). If empty, installs all missing.",
			},
			"dry_run": map[string]any{
				"type":        "boolean",
				"description": "Show commands without executing them",
				"default":     false,
			},
		},
		"required": []string{},
	}
}

func (t *PrerequisiteInstallTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategorySystem,
		RequiresDocker: false,
		Dangerous:      true,
	}
}

func (t *PrerequisiteInstallTool) Execute(args map[string]any) (*tools.Result, error) {
	component, _ := args["component"].(string)
	dryRun, _ := args["dry_run"].(bool)

	var sb strings.Builder
	sb.WriteString("Prerequisite Installation\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")
	sb.WriteString(fmt.Sprintf("Platform: %s/%s\n", runtime.GOOS, runtime.GOARCH))
	if dryRun {
		sb.WriteString("Mode: DRY RUN (no changes will be made)\n")
	}
	sb.WriteString("\n")

	toInstall := []Prerequisite{}

	for _, prereq := range prerequisites {
		if component != "" && prereq.Name != component {
			continue
		}

		status := checkPrerequisite(prereq)
		if !status.Installed {
			toInstall = append(toInstall, prereq)
		}
	}

	if len(toInstall) == 0 {
		if component != "" {
			return &tools.Result{
				Success: true,
				Message: fmt.Sprintf("%s is already installed.", component),
			}, nil
		}
		return &tools.Result{
			Success: true,
			Message: "All prerequisites are already installed.",
		}, nil
	}

	installed := []string{}
	failed := []string{}

	for _, prereq := range toInstall {
		installCmd, ok := prereq.InstallCmd[runtime.GOOS]
		if !ok {
			sb.WriteString(fmt.Sprintf("[SKIP] %s: No install command for %s\n", prereq.Name, runtime.GOOS))
			failed = append(failed, prereq.Name)
			continue
		}

		sb.WriteString(fmt.Sprintf("Installing %s...\n", prereq.Name))
		sb.WriteString(fmt.Sprintf("  Command: %s\n", installCmd))

		if dryRun {
			sb.WriteString("  [DRY RUN] Would execute above command\n")
			installed = append(installed, prereq.Name)
			continue
		}

		// Execute install command
		var cmd *exec.Cmd
		if runtime.GOOS == "windows" {
			cmd = executil.Command("cmd", "/c", installCmd)
		} else {
			cmd = executil.Command("sh", "-c", installCmd)
		}

		output, err := cmd.CombinedOutput()
		if err != nil {
			sb.WriteString(fmt.Sprintf("  [FAILED] %v\n", err))
			sb.WriteString(fmt.Sprintf("  Output: %s\n", string(output)))
			failed = append(failed, prereq.Name)
		} else {
			sb.WriteString("  [OK] Installed successfully\n")
			installed = append(installed, prereq.Name)
		}
		sb.WriteString("\n")
	}

	success := len(failed) == 0

	if success {
		sb.WriteString("[OK] All components installed successfully.\n")
	} else {
		sb.WriteString(fmt.Sprintf("[!] Failed to install: %s\n", strings.Join(failed, ", ")))
	}

	return &tools.Result{
		Success: success,
		Message: sb.String(),
		Data: map[string]any{
			"installed": installed,
			"failed":    failed,
			"dry_run":   dryRun,
		},
	}, nil
}

// DockerStartTool helps start Docker daemon
type DockerStartTool struct{}

func (t *DockerStartTool) Name() string {
	return "docker_daemon_start"
}

func (t *DockerStartTool) Description() string {
	return "Provide instructions or attempt to start the Docker daemon."
}

func (t *DockerStartTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
		"required":   []string{},
	}
}

func (t *DockerStartTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryDocker,
		RequiresDocker: false,
	}
}

func (t *DockerStartTool) Execute(args map[string]any) (*tools.Result, error) {
	// Check if already running
	if checkDockerRunning() {
		return &tools.Result{
			Success: true,
			Message: "Docker daemon is already running.",
		}, nil
	}

	var sb strings.Builder
	sb.WriteString("Docker Daemon Not Running\n")
	sb.WriteString(strings.Repeat("=", 40) + "\n\n")

	switch runtime.GOOS {
	case "darwin":
		sb.WriteString("macOS: Start Docker Desktop from Applications\n")
		sb.WriteString("  Or run: open -a Docker\n")

	case "linux":
		sb.WriteString("Linux: Start Docker service\n")
		sb.WriteString("  sudo systemctl start docker\n")
		sb.WriteString("  sudo systemctl enable docker  # Start on boot\n")
		sb.WriteString("\n")
		sb.WriteString("Or if using Docker Desktop:\n")
		sb.WriteString("  systemctl --user start docker-desktop\n")

	case "windows":
		sb.WriteString("Windows: Start Docker Desktop from Start Menu\n")
		sb.WriteString("  Or run: start \"\" \"C:\\Program Files\\Docker\\Docker\\Docker Desktop.exe\"\n")

	default:
		sb.WriteString(fmt.Sprintf("Unknown OS: %s\n", runtime.GOOS))
		sb.WriteString("Please start Docker manually.\n")
	}

	sb.WriteString("\nAfter starting Docker, run 'laborforge doctor' to verify.\n")

	return &tools.Result{
		Success: false,
		Message: sb.String(),
		Error:   "Docker daemon is not running",
		Data: map[string]any{
			"os":             runtime.GOOS,
			"docker_running": false,
		},
	}, nil
}

func init() {
	tools.Register(&PrerequisiteCheckTool{})
	tools.Register(&PrerequisiteInstallTool{})
	tools.Register(&DockerStartTool{})
}
