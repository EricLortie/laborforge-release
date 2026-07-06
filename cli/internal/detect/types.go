package detect

import "time"

// InstallState represents the overall installation state
type InstallState int

const (
	StateUnknown        InstallState = iota
	StateNotInstalled                // No installation detected
	StatePartialInstall              // Some components present but incomplete
	StateInstalled                   // Fully installed but not running
	StateRunning                     // Installed and running
	StateDegraded                    // Running but with issues
	StateRemote                      // Connected to remote instance
)

func (s InstallState) String() string {
	switch s {
	case StateNotInstalled:
		return "not_installed"
	case StatePartialInstall:
		return "partial"
	case StateInstalled:
		return "installed"
	case StateRunning:
		return "running"
	case StateDegraded:
		return "degraded"
	case StateRemote:
		return "remote"
	default:
		return "unknown"
	}
}

// DeploymentMode represents how LaborForge is deployed
type DeploymentMode int

const (
	ModeUnknown    DeploymentMode = iota
	ModeDockerDev                 // docker-compose.dev.yml
	ModeDockerProd                // docker-compose.yml (production)
	ModeKubernetes                // Kubernetes deployment
	ModeRemote                    // Connecting to remote instance
	ModeHybrid                    // Mix of local and remote
)

func (m DeploymentMode) String() string {
	switch m {
	case ModeDockerDev:
		return "docker_dev"
	case ModeDockerProd:
		return "docker_prod"
	case ModeKubernetes:
		return "kubernetes"
	case ModeRemote:
		return "remote"
	case ModeHybrid:
		return "hybrid"
	default:
		return "unknown"
	}
}

// SystemState holds the complete detected state
type SystemState struct {
	// Overall state
	State      InstallState
	Mode       DeploymentMode
	DetectedAt time.Time

	// Docker state
	Docker DockerState

	// API state
	API APIState

	// Configuration state
	Config ConfigState

	// Prerequisites
	Prerequisites PrerequisiteState

	// Hardware capabilities (for local install)
	Hardware HardwareState

	// Ollama state (for local LLM)
	Ollama OllamaState

	// Recommended local install profile
	LocalProfile LocalInstallProfile

	// Summary for display
	Summary string
	Issues  []string
}

// DockerState represents Docker-related state
type DockerState struct {
	Available       bool
	ComposeV2       bool
	ContainersTotal int
	ContainersUp    int
	Containers      []ContainerInfo
	ComposeFile     string // Which compose file is in use
	ProjectName     string
}

// ContainerInfo represents a single container
type ContainerInfo struct {
	Name    string
	Image   string
	Status  string // running, exited, etc.
	Health  string // healthy, unhealthy, starting, none
	Ports   string
	Created string
}

// APIState represents the API server state
type APIState struct {
	Reachable   bool
	URL         string
	Version     string
	Environment string // development, production
	HealthOK    bool
	ResponseMs  int64
	Error       string
}

// ConfigState represents configuration file state
type ConfigState struct {
	ConfigFileExists bool
	ConfigFilePath   string
	ProvidersTotal   int
	ProvidersActive  int // Non-placeholder
	ActiveProviders  []string
	PrimaryProvider  string // First configured provider
}

// PrerequisiteState represents system prerequisites
type PrerequisiteState struct {
	DockerInstalled bool
	DockerRunning   bool
	// DockerSlow is set when the daemon liveness probe TIMED OUT (as opposed to
	// failing fast): the daemon accepted the call but didn't answer in time, so
	// it's alive-but-slow (cold start / heavy load), NOT confirmed down. Lets the
	// UI show "starting/busy, verifying" instead of "not running / install".
	DockerSlow       bool
	ComposeAvailable bool
	GitInstalled     bool
	PortsAvailable   bool
	DiskSpaceOK      bool
	MemoryOK         bool
}

// HardwareState represents system hardware capabilities
type HardwareState struct {
	TotalMemoryMB     int64  // Total system RAM in MB
	AvailableMemoryMB int64  // Available RAM in MB
	CPUCores          int    // Number of CPU cores
	DiskFreeMB        int64  // Free disk space in MB
	Platform          string // windows, darwin, linux
	Architecture      string // amd64, arm64
}

// OllamaState represents Ollama availability and configuration
type OllamaState struct {
	Available    bool     // Ollama is reachable
	URL          string   // Ollama API URL
	Version      string   // Ollama version
	ModelsLoaded []string // Currently loaded models
	ModelsTotal  int      // Total models available
	GPUAvailable bool     // GPU acceleration available
	DefaultModel string   // Suggested default model
	Error        string   // Error if not available
}

// LocalInstallProfile represents recommended local install settings
type LocalInstallProfile struct {
	Profile        string   // ultra-low, low, standard, full
	ComposeFiles   []string // Compose files to use
	Reason         string   // Why this profile was chosen
	OllamaReady    bool     // Can use Ollama as LLM provider
	SuggestedLLM   string   // Suggested LLM provider
	SuggestedModel string   // Suggested model
	Warnings       []string // Any warnings about the configuration
}

// IsHealthy returns true if the system is in a healthy running state
func (s *SystemState) IsHealthy() bool {
	return s.State == StateRunning && len(s.Issues) == 0
}

// NeedsSetup returns true if initial setup is required
func (s *SystemState) NeedsSetup() bool {
	return s.State == StateNotInstalled || s.State == StateUnknown
}

// CanStart returns true if the system can be started
func (s *SystemState) CanStart() bool {
	return s.State == StateInstalled && s.Prerequisites.DockerRunning
}

// HasConfiguredProvider returns true if at least one LLM provider is configured
func (s *SystemState) HasConfiguredProvider() bool {
	return s.Config.ProvidersActive > 0
}

// CanUseOllama returns true if Ollama is available as LLM provider
func (s *SystemState) CanUseOllama() bool {
	return s.Ollama.Available && s.Ollama.ModelsTotal > 0
}

// SuggestedMemoryProfile returns the recommended memory profile
func (s *SystemState) SuggestedMemoryProfile() string {
	ram := s.Hardware.TotalMemoryMB
	switch {
	case ram < 4096:
		return "ultra-low"
	case ram < 8192:
		return "low"
	case ram < 16384:
		return "standard"
	default:
		return "full"
	}
}
