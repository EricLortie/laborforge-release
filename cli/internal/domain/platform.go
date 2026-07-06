package domain

// PlatformState represents the installation state of the platform
type PlatformState string

const (
	StateFresh        PlatformState = "fresh"         // Nothing installed
	StatePrereqFailed PlatformState = "prereq_failed" // Prerequisites not met
	StateCloned       PlatformState = "cloned"        // Repository cloned
	StateConfigured   PlatformState = "configured"    // Configuration complete
	StateBuilt        PlatformState = "built"         // Containers built
	StateRunning      PlatformState = "running"       // Containers running
	StateSeeded       PlatformState = "seeded"        // Database seeded
	StateOperational  PlatformState = "operational"   // Fully operational
	StateDegraded     PlatformState = "degraded"      // Running with issues
	StateStopped      PlatformState = "stopped"       // Containers stopped
)

// String returns the string representation
func (s PlatformState) String() string {
	return string(s)
}

// IsRunning returns true if the platform is in a running state
func (s PlatformState) IsRunning() bool {
	return s == StateRunning || s == StateSeeded || s == StateOperational || s == StateDegraded
}

// IsHealthy returns true if the platform is healthy
func (s PlatformState) IsHealthy() bool {
	return s == StateOperational
}

// PlatformStatus contains detailed platform status
type PlatformStatus struct {
	State             PlatformState `json:"state"`
	DockerInstalled   bool          `json:"docker_installed"`
	DockerRunning     bool          `json:"docker_running"`
	ComposeAvailable  bool          `json:"compose_available"`
	ContainersTotal   int           `json:"containers_total"`
	ContainersRunning int           `json:"containers_running"`
	DatabaseReady     bool          `json:"database_ready"`
	DatabaseSeeded    bool          `json:"database_seeded"`
	LLMConfigured     bool          `json:"llm_configured"`
	HealthyServices   []string      `json:"healthy_services"`
	UnhealthyServices []string      `json:"unhealthy_services"`
	Recommendations   []string      `json:"recommendations"`
}

// ServiceHealth represents the health of a service
type ServiceHealth struct {
	Name      string `json:"name"`
	Status    string `json:"status"`
	Healthy   bool   `json:"healthy"`
	Message   string `json:"message,omitempty"`
	LatencyMs int64  `json:"latency_ms,omitempty"`
}

// HealthReport contains overall health status
type HealthReport struct {
	Overall   string          `json:"overall"`
	Timestamp string          `json:"timestamp"`
	Services  []ServiceHealth `json:"services"`
	Healthy   int             `json:"healthy_count"`
	Unhealthy int             `json:"unhealthy_count"`
	Unknown   int             `json:"unknown_count"`
	Warnings  []string        `json:"warnings,omitempty"`
}

// Bundle represents an installation bundle
type Bundle struct {
	ID          string   `json:"id" yaml:"id"`
	Name        string   `json:"name" yaml:"name"`
	Description string   `json:"description" yaml:"description"`
	Services    []string `json:"services" yaml:"services"`
	MinMemoryGB int      `json:"min_memory_gb" yaml:"min_memory_gb"`
	MinDiskGB   int      `json:"min_disk_gb" yaml:"min_disk_gb"`
	Default     bool     `json:"default,omitempty" yaml:"default,omitempty"`
}

// DeployTarget represents a deployment target
type DeployTarget string

const (
	TargetDocker     DeployTarget = "docker"
	TargetKubernetes DeployTarget = "kubernetes"
	TargetGCP        DeployTarget = "gcp"
	TargetAWS        DeployTarget = "aws"
	TargetAzure      DeployTarget = "azure"
)

// DeploymentProfile contains deployment configuration
type DeploymentProfile struct {
	Name        string            `json:"name" yaml:"name"`
	Target      DeployTarget      `json:"target" yaml:"target"`
	BundleID    string            `json:"bundle_id" yaml:"bundle_id"`
	Environment string            `json:"environment" yaml:"environment"`
	Options     map[string]string `json:"options,omitempty" yaml:"options,omitempty"`
}
