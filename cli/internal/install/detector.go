package install

import (
	"os"
	"os/exec"
	"path/filepath"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/compose"
)

// PlatformState represents the current state of the platform installation
type PlatformState int

const (
	// StateFresh - Nothing installed, fresh system
	StateFresh PlatformState = iota
	// StatePrerequisitesMissing - Missing required tools (Docker, etc.)
	StatePrerequisitesMissing
	// StateCloned - Repository cloned but not configured
	StateCloned
	// StateConfigured - Configuration exists but containers not built
	StateConfigured
	// StateBuilt - Containers built but not running
	StateBuilt
	// StateRunning - Containers running but not seeded
	StateRunning
	// StateSeeded - Database seeded but may need LLM config
	StateSeeded
	// StateOperational - Fully operational
	StateOperational
	// StateDegraded - Running but with issues
	StateDegraded
	// StateStopped - Was running, now stopped
	StateStopped
)

func (s PlatformState) String() string {
	switch s {
	case StateFresh:
		return "fresh"
	case StatePrerequisitesMissing:
		return "prerequisites_missing"
	case StateCloned:
		return "cloned"
	case StateConfigured:
		return "configured"
	case StateBuilt:
		return "built"
	case StateRunning:
		return "running"
	case StateSeeded:
		return "seeded"
	case StateOperational:
		return "operational"
	case StateDegraded:
		return "degraded"
	case StateStopped:
		return "stopped"
	default:
		return "unknown"
	}
}

// StateDetails provides additional context about the detected state
type StateDetails struct {
	State             PlatformState
	DockerInstalled   bool
	DockerRunning     bool
	ComposeAvailable  bool
	ProjectFound      bool
	ComposeFileExists bool
	ContainersExist   bool
	ContainersRunning int
	ContainersTotal   int
	DatabaseReady     bool
	DatabaseSeeded    bool
	LLMConfigured     bool
	HealthyServices   []string
	UnhealthyServices []string
	MissingPrereqs    []string
	Recommendations   []string
}

// StateDetector detects the current platform state
type StateDetector struct {
	projectRoot string
}

// NewStateDetector creates a new state detector
func NewStateDetector(projectRoot string) *StateDetector {
	if projectRoot == "" {
		projectRoot, _ = os.Getwd()
	}
	return &StateDetector{projectRoot: projectRoot}
}

// Detect analyzes the system and returns the current platform state
func (d *StateDetector) Detect() (*StateDetails, error) {
	details := &StateDetails{
		State:             StateFresh,
		HealthyServices:   []string{},
		UnhealthyServices: []string{},
		MissingPrereqs:    []string{},
		Recommendations:   []string{},
	}

	// Check prerequisites
	d.checkPrerequisites(details)
	if len(details.MissingPrereqs) > 0 {
		details.State = StatePrerequisitesMissing
		return details, nil
	}

	// Check if project exists
	d.checkProjectStructure(details)
	if !details.ProjectFound {
		details.State = StateFresh
		details.Recommendations = append(details.Recommendations,
			"Clone the LaborForge repository or run 'laborforge install'")
		return details, nil
	}

	// Check compose file
	if !details.ComposeFileExists {
		details.State = StateCloned
		details.Recommendations = append(details.Recommendations,
			"Docker compose file not found - repository may be incomplete")
		return details, nil
	}

	// Check containers
	d.checkContainers(details)

	// Determine state based on container status
	if !details.ContainersExist {
		details.State = StateConfigured
		details.Recommendations = append(details.Recommendations,
			"Run 'laborforge install' to build and start containers")
		return details, nil
	}

	if details.ContainersRunning == 0 {
		details.State = StateStopped
		details.Recommendations = append(details.Recommendations,
			"Run 'laborforge start' to start the platform")
		return details, nil
	}

	// Check if database is ready and seeded
	d.checkDatabase(details)

	if !details.DatabaseReady {
		details.State = StateRunning
		details.Recommendations = append(details.Recommendations,
			"Run 'laborforge db migrate' to initialize the database")
		return details, nil
	}

	if !details.DatabaseSeeded {
		details.State = StateRunning
		details.Recommendations = append(details.Recommendations,
			"Run 'laborforge db seed' to seed initial data")
		return details, nil
	}

	// Check LLM configuration
	d.checkLLMConfig(details)

	if !details.LLMConfigured {
		details.State = StateSeeded
		details.Recommendations = append(details.Recommendations,
			"Run 'laborforge config' to configure an LLM provider")
		return details, nil
	}

	// Check service health
	d.checkHealth(details)

	if len(details.UnhealthyServices) > 0 {
		details.State = StateDegraded
		details.Recommendations = append(details.Recommendations,
			"Some services are unhealthy - run 'laborforge health diagnose'")
		return details, nil
	}

	details.State = StateOperational
	return details, nil
}

func (d *StateDetector) checkPrerequisites(details *StateDetails) {
	// Check Docker
	if _, err := exec.LookPath("docker"); err != nil {
		details.MissingPrereqs = append(details.MissingPrereqs, "docker")
	} else {
		details.DockerInstalled = true

		// Check if Docker daemon is running
		cmd := executil.Command("docker", "info")
		if err := cmd.Run(); err == nil {
			details.DockerRunning = true
		} else {
			details.MissingPrereqs = append(details.MissingPrereqs, "docker (not running)")
		}
	}

	// Check docker-compose (v1 or v2)
	if _, err := exec.LookPath("docker-compose"); err == nil {
		details.ComposeAvailable = true
	} else {
		// Check for docker compose v2
		cmd := executil.Command("docker", "compose", "version")
		if err := cmd.Run(); err == nil {
			details.ComposeAvailable = true
		} else {
			details.MissingPrereqs = append(details.MissingPrereqs, "docker-compose")
		}
	}
}

func (d *StateDetector) checkProjectStructure(details *StateDetails) {
	// Check for key project files
	indicators := []string{
		"docker/docker-compose.dev.yml",
		"docker/docker-compose.yml",
		"modules/models.py",
		"runtime/api.py",
	}

	found := 0
	for _, indicator := range indicators {
		path := filepath.Join(d.projectRoot, indicator)
		if _, err := os.Stat(path); err == nil {
			found++
		}
	}

	details.ProjectFound = found >= 2

	// Check for compose file
	composePaths := []string{
		filepath.Join(d.projectRoot, "docker/docker-compose.dev.yml"),
		filepath.Join(d.projectRoot, "docker/docker-compose.yml"),
		filepath.Join(d.projectRoot, "docker-compose.yml"),
	}

	for _, path := range composePaths {
		if _, err := os.Stat(path); err == nil {
			details.ComposeFileExists = true
			break
		}
	}
}

func (d *StateDetector) checkContainers(details *StateDetails) {
	// List containers with laborforge prefix
	cmd := executil.Command("docker", "ps", "-a", "--filter", "name=laborforge", "--format", "{{.Names}}\t{{.State}}")
	output, err := cmd.Output()
	if err != nil {
		return
	}

	lines := strings.Split(strings.TrimSpace(string(output)), "\n")
	if len(lines) == 1 && lines[0] == "" {
		return
	}

	details.ContainersExist = true
	details.ContainersTotal = len(lines)

	for _, line := range lines {
		parts := strings.Split(line, "\t")
		if len(parts) >= 2 {
			name := parts[0]
			state := parts[1]

			if state == "running" {
				details.ContainersRunning++
				details.HealthyServices = append(details.HealthyServices, name)
			} else {
				details.UnhealthyServices = append(details.UnhealthyServices, name)
			}
		}
	}
}

func (d *StateDetector) checkDatabase(details *StateDetails) {
	api := compose.DefaultContainerName("api")
	// Try to check migration status via docker exec
	cmd := executil.Command("docker", "exec", api, "alembic", "current")
	output, err := cmd.Output()
	if err != nil {
		return
	}

	// If we get output with a revision, database is ready
	if strings.Contains(string(output), "(head)") {
		details.DatabaseReady = true
	}

	// Check if seeded by looking for ecosystems
	seedCmd := executil.Command("docker", "exec", api,
		"python", "-c", "from modules.database import SessionLocal; from modules.models import Ecosystem; db = SessionLocal(); print(db.query(Ecosystem).count()); db.close()")
	seedOutput, err := seedCmd.Output()
	if err == nil {
		count := strings.TrimSpace(string(seedOutput))
		if count != "" && count != "0" {
			details.DatabaseSeeded = true
		}
	}
}

func (d *StateDetector) checkLLMConfig(details *StateDetails) {
	// Check for API key configuration
	// Look in environment, config files, or database

	// Check environment variables
	envVars := []string{
		"OPENROUTER_API_KEY",
		"ANTHROPIC_API_KEY",
		"OPENAI_API_KEY",
		"LABORFORGE_LLM_API_KEY",
	}

	for _, envVar := range envVars {
		if os.Getenv(envVar) != "" {
			details.LLMConfigured = true
			return
		}
	}

	// Check config file
	configPath := filepath.Join(d.projectRoot, "config/api_keys.yaml")
	if content, err := os.ReadFile(configPath); err == nil {
		// Simple check - if file has content beyond comments
		lines := strings.Split(string(content), "\n")
		for _, line := range lines {
			line = strings.TrimSpace(line)
			if line != "" && !strings.HasPrefix(line, "#") && !strings.Contains(line, "placeholder") {
				details.LLMConfigured = true
				return
			}
		}
	}
}

func (d *StateDetector) checkHealth(details *StateDetails) {
	// Quick health check via API endpoint
	cmd := executil.Command("docker", "exec", compose.DefaultContainerName("api"),
		"curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "http://localhost:8000/health")
	output, err := cmd.Output()
	if err != nil {
		details.UnhealthyServices = append(details.UnhealthyServices, "api (health check failed)")
		return
	}

	statusCode := strings.TrimSpace(string(output))
	if statusCode != "200" {
		details.UnhealthyServices = append(details.UnhealthyServices, "api (status: "+statusCode+")")
	}
}

// GetRecommendedAction returns the primary recommended action based on state
func (details *StateDetails) GetRecommendedAction() string {
	switch details.State {
	case StateFresh:
		return "laborforge install"
	case StatePrerequisitesMissing:
		return "laborforge doctor"
	case StateCloned:
		return "laborforge install"
	case StateConfigured:
		return "laborforge install"
	case StateBuilt:
		return "laborforge start"
	case StateRunning:
		return "laborforge db migrate && laborforge db seed"
	case StateSeeded:
		return "laborforge config"
	case StateOperational:
		return "" // No action needed
	case StateDegraded:
		return "laborforge health diagnose"
	case StateStopped:
		return "laborforge start"
	default:
		return "laborforge status"
	}
}

// NeedsInstallation returns true if the platform needs initial installation
func (details *StateDetails) NeedsInstallation() bool {
	return details.State == StateFresh ||
		details.State == StatePrerequisitesMissing ||
		details.State == StateCloned ||
		details.State == StateConfigured
}

// IsOperational returns true if the platform is fully operational
func (details *StateDetails) IsOperational() bool {
	return details.State == StateOperational
}

// CanStart returns true if services can be started
func (details *StateDetails) CanStart() bool {
	return details.State == StateStopped ||
		details.State == StateBuilt
}
