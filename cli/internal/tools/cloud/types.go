package cloud

import (
	"context"
	"time"
)

// ProviderType represents supported cloud providers
type ProviderType string

const (
	ProviderGCP   ProviderType = "gcp"
	ProviderAWS   ProviderType = "aws"
	ProviderAzure ProviderType = "azure"
)

// CloudProvider defines the interface all cloud providers must implement
type CloudProvider interface {
	// Name returns the provider identifier
	Name() ProviderType

	// ValidateConfig checks if the provider configuration is valid
	ValidateConfig(cfg *CloudConfig) error

	// ListInstances returns available compute instances
	ListInstances(ctx context.Context, cfg *CloudConfig) ([]Instance, error)

	// GetInstanceStatus returns the status of a specific instance
	GetInstanceStatus(ctx context.Context, cfg *CloudConfig, instanceID string) (*InstanceStatus, error)

	// ControlInstance performs start/stop/restart operations
	ControlInstance(ctx context.Context, cfg *CloudConfig, instanceID string, op InstanceOperation) error

	// RunSSHCommand executes a command on the instance via SSH
	RunSSHCommand(ctx context.Context, cfg *CloudConfig, instanceID string, command string, timeout int) (*SSHResult, error)

	// CopyToInstance copies a file to the instance
	CopyToInstance(ctx context.Context, cfg *CloudConfig, instanceID string, localPath, remotePath string) error

	// CopyFromInstance copies a file from the instance
	CopyFromInstance(ctx context.Context, cfg *CloudConfig, instanceID string, remotePath, localPath string) error
}

// CloudConfig holds provider-agnostic cloud configuration
type CloudConfig struct {
	Provider     ProviderType `json:"provider"`
	ProjectID    string       `json:"project_id"`          // GCP project, AWS account, Azure subscription
	Region       string       `json:"region"`              // Region for the resources
	Zone         string       `json:"zone,omitempty"`      // Zone (if applicable)
	InstanceName string       `json:"instance_name"`       // Target instance name
	CredPath     string       `json:"cred_path,omitempty"` // Path to credentials (provider-specific)
}

// Instance represents a cloud compute instance (VM/EC2/etc.)
type Instance struct {
	ID       string            `json:"id"`
	Name     string            `json:"name"`
	Status   string            `json:"status"`
	Zone     string            `json:"zone,omitempty"`
	Region   string            `json:"region,omitempty"`
	PublicIP string            `json:"public_ip,omitempty"`
	Tags     map[string]string `json:"tags,omitempty"`
}

// InstanceStatus represents detailed instance status
type InstanceStatus struct {
	Instance       Instance          `json:"instance"`
	ContainerCount int               `json:"container_count,omitempty"`
	Containers     []ContainerStatus `json:"containers,omitempty"`
	Health         *HealthStatus     `json:"health,omitempty"`
	Error          string            `json:"error,omitempty"`
}

// ContainerStatus represents a Docker container's status
type ContainerStatus struct {
	Name   string `json:"name"`
	Status string `json:"status"`
	Health string `json:"health,omitempty"`
	Ports  string `json:"ports,omitempty"`
}

// HealthStatus represents application health
type HealthStatus struct {
	Healthy  bool   `json:"healthy"`
	Database bool   `json:"database"`
	Redis    bool   `json:"redis"`
	Workers  bool   `json:"workers"`
	Message  string `json:"message,omitempty"`
}

// InstanceOperation represents available instance operations
type InstanceOperation string

const (
	OperationStart   InstanceOperation = "start"
	OperationStop    InstanceOperation = "stop"
	OperationRestart InstanceOperation = "restart"
)

// SSHResult represents the result of an SSH command execution
type SSHResult struct {
	Success    bool   `json:"success"`
	ExitCode   int    `json:"exit_code"`
	Stdout     string `json:"stdout"`
	Stderr     string `json:"stderr"`
	DurationMs int64  `json:"duration_ms"`
}

// CommandResult represents a generic command result
type CommandResult struct {
	ExitCode int    `json:"exit_code"`
	Stdout   string `json:"stdout"`
	Stderr   string `json:"stderr"`
}

// ContainerOperation represents available container operations
type ContainerOperation string

const (
	ContainerUp      ContainerOperation = "up"
	ContainerDown    ContainerOperation = "down"
	ContainerRestart ContainerOperation = "restart"
	ContainerPs      ContainerOperation = "ps"
	ContainerLogs    ContainerOperation = "logs"
)

// TriageResult holds remote triage information
type TriageResult struct {
	Timestamp  time.Time           `json:"timestamp"`
	Instance   Instance            `json:"instance"`
	Containers []ContainerStatus   `json:"containers"`
	Health     *HealthStatus       `json:"health,omitempty"`
	RecentLogs map[string][]string `json:"recent_logs,omitempty"`
	DurationMs int64               `json:"duration_ms"`
}

// LoadBalancerConfig holds LB configuration (provider-agnostic)
type LoadBalancerConfig struct {
	Name        string `json:"name"`
	Domain      string `json:"domain"`
	IPAddress   string `json:"ip_address,omitempty"`
	CertName    string `json:"cert_name,omitempty"`
	CertStatus  string `json:"cert_status,omitempty"`
	BackendTag  string `json:"backend_tag,omitempty"`
	HTTPEnabled bool   `json:"http_enabled"`
}

// DeploymentProfile stores deployment configuration
type DeploymentProfile struct {
	ID         string                 `json:"id"`
	Provider   ProviderType           `json:"provider"`
	TargetType string                 `json:"target_type"`
	Config     *CloudConfig           `json:"config,omitempty"`
	Public     *PublicConfig          `json:"public,omitempty"`
	LB         *LoadBalancerConfig    `json:"load_balancer,omitempty"`
	Metadata   map[string]interface{} `json:"metadata,omitempty"`
	CreatedAt  time.Time              `json:"created_at"`
	UpdatedAt  time.Time              `json:"updated_at"`
}

// PublicConfig holds public-facing configuration
type PublicConfig struct {
	Domain           string   `json:"domain"`
	BaseURL          string   `json:"base_url"`
	CORSAllowOrigins []string `json:"cors_allow_origins,omitempty"`
}

// SecretManagerConfig holds secret manager configuration (provider-agnostic)
type SecretManagerConfig struct {
	Enabled       bool         `json:"enabled"`
	Provider      ProviderType `json:"provider"`
	ProjectID     string       `json:"project_id,omitempty"`
	Region        string       `json:"region,omitempty"`
	SecretsPrefix string       `json:"secrets_prefix,omitempty"`
}
