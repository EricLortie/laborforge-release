package cloud

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/executil"
)

// GCPProvider implements CloudProvider for Google Cloud Platform
type GCPProvider struct{}

// Ensure GCPProvider implements CloudProvider
var _ CloudProvider = (*GCPProvider)(nil)

func init() {
	RegisterProvider(&GCPProvider{})
}

// Name returns the provider identifier
func (p *GCPProvider) Name() ProviderType {
	return ProviderGCP
}

// ValidateConfig checks if the GCP configuration is valid
func (p *GCPProvider) ValidateConfig(cfg *CloudConfig) error {
	if cfg.ProjectID == "" {
		return fmt.Errorf("project_id is required for GCP")
	}
	if cfg.Zone == "" {
		return fmt.Errorf("zone is required for GCP")
	}
	return nil
}

// ListInstances returns GCP compute instances in the specified zone
func (p *GCPProvider) ListInstances(ctx context.Context, cfg *CloudConfig) ([]Instance, error) {
	if err := p.ValidateConfig(cfg); err != nil {
		return nil, err
	}

	gcloudDir, err := defaultGCloudConfigDir()
	if err != nil {
		return nil, fmt.Errorf("gcloud credentials not found: %w", err)
	}

	args := []string{
		"compute", "instances", "list",
		"--project", cfg.ProjectID,
		"--filter", fmt.Sprintf("zone:(%s)", cfg.Zone),
		"--format", "json",
	}

	result, err := runGCloudCommand(ctx, gcloudDir, args, 30)
	if err != nil {
		return nil, err
	}

	if result.ExitCode != 0 {
		return nil, fmt.Errorf("gcloud failed: %s", result.Stderr)
	}

	var rawInstances []struct {
		Name              string `json:"name"`
		Status            string `json:"status"`
		Zone              string `json:"zone"`
		NetworkInterfaces []struct {
			AccessConfigs []struct {
				NatIP string `json:"natIP"`
			} `json:"accessConfigs"`
		} `json:"networkInterfaces"`
	}

	if err := json.Unmarshal([]byte(result.Stdout), &rawInstances); err != nil {
		return nil, fmt.Errorf("failed to parse instances: %w", err)
	}

	instances := make([]Instance, len(rawInstances))
	for i, raw := range rawInstances {
		inst := Instance{
			ID:     raw.Name,
			Name:   raw.Name,
			Status: raw.Status,
			Zone:   raw.Zone,
		}
		// Extract public IP if available
		if len(raw.NetworkInterfaces) > 0 && len(raw.NetworkInterfaces[0].AccessConfigs) > 0 {
			inst.PublicIP = raw.NetworkInterfaces[0].AccessConfigs[0].NatIP
		}
		instances[i] = inst
	}

	return instances, nil
}

// GetInstanceStatus returns detailed status of a specific instance
func (p *GCPProvider) GetInstanceStatus(ctx context.Context, cfg *CloudConfig, instanceID string) (*InstanceStatus, error) {
	if err := p.ValidateConfig(cfg); err != nil {
		return nil, err
	}

	gcloudDir, err := defaultGCloudConfigDir()
	if err != nil {
		return nil, fmt.Errorf("gcloud credentials not found: %w", err)
	}

	// Get instance details
	args := []string{
		"compute", "instances", "describe", instanceID,
		"--project", cfg.ProjectID,
		"--zone", cfg.Zone,
		"--format", "json",
	}

	result, err := runGCloudCommand(ctx, gcloudDir, args, 30)
	if err != nil {
		return nil, err
	}

	if result.ExitCode != 0 {
		return &InstanceStatus{
			Instance: Instance{Name: instanceID},
			Error:    result.Stderr,
		}, nil
	}

	var raw struct {
		Name              string `json:"name"`
		Status            string `json:"status"`
		Zone              string `json:"zone"`
		NetworkInterfaces []struct {
			AccessConfigs []struct {
				NatIP string `json:"natIP"`
			} `json:"accessConfigs"`
		} `json:"networkInterfaces"`
	}

	if err := json.Unmarshal([]byte(result.Stdout), &raw); err != nil {
		return nil, fmt.Errorf("failed to parse instance: %w", err)
	}

	status := &InstanceStatus{
		Instance: Instance{
			ID:     raw.Name,
			Name:   raw.Name,
			Status: raw.Status,
			Zone:   raw.Zone,
		},
	}

	if len(raw.NetworkInterfaces) > 0 && len(raw.NetworkInterfaces[0].AccessConfigs) > 0 {
		status.Instance.PublicIP = raw.NetworkInterfaces[0].AccessConfigs[0].NatIP
	}

	// If instance is running, get container status
	if raw.Status == "RUNNING" {
		containers, err := p.getContainerStatus(ctx, cfg, instanceID)
		if err == nil {
			status.Containers = containers
			status.ContainerCount = len(containers)
		}
	}

	return status, nil
}

// ControlInstance performs start/stop/restart operations
func (p *GCPProvider) ControlInstance(ctx context.Context, cfg *CloudConfig, instanceID string, op InstanceOperation) error {
	if err := p.ValidateConfig(cfg); err != nil {
		return err
	}

	gcloudDir, err := defaultGCloudConfigDir()
	if err != nil {
		return fmt.Errorf("gcloud credentials not found: %w", err)
	}

	var gcpOp string
	switch op {
	case OperationStart:
		gcpOp = "start"
	case OperationStop:
		gcpOp = "stop"
	case OperationRestart:
		gcpOp = "reset" // GCP uses "reset" for hard restart
	default:
		return fmt.Errorf("unsupported operation: %s", op)
	}

	args := []string{
		"compute", "instances", gcpOp, instanceID,
		"--project", cfg.ProjectID,
		"--zone", cfg.Zone,
		"--quiet",
	}

	result, err := runGCloudCommand(ctx, gcloudDir, args, 120)
	if err != nil {
		return err
	}

	if result.ExitCode != 0 {
		return fmt.Errorf("operation failed: %s", result.Stderr)
	}

	return nil
}

// RunSSHCommand executes a command on the instance via SSH
func (p *GCPProvider) RunSSHCommand(ctx context.Context, cfg *CloudConfig, instanceID string, command string, timeout int) (*SSHResult, error) {
	if err := p.ValidateConfig(cfg); err != nil {
		return nil, err
	}

	gcloudDir, err := defaultGCloudConfigDir()
	if err != nil {
		return nil, fmt.Errorf("gcloud credentials not found: %w", err)
	}

	startTime := time.Now()

	args := []string{
		"--project", cfg.ProjectID,
		"compute", "ssh", instanceID,
		"--zone", cfg.Zone,
		"--command", command,
		"--quiet",
	}

	result, err := runGCloudCommand(ctx, gcloudDir, args, timeout)
	if err != nil {
		return &SSHResult{
			Success:    false,
			ExitCode:   -1,
			Stderr:     err.Error(),
			DurationMs: time.Since(startTime).Milliseconds(),
		}, nil
	}

	return &SSHResult{
		Success:    result.ExitCode == 0,
		ExitCode:   result.ExitCode,
		Stdout:     result.Stdout,
		Stderr:     result.Stderr,
		DurationMs: time.Since(startTime).Milliseconds(),
	}, nil
}

// CopyToInstance copies a file to the instance
func (p *GCPProvider) CopyToInstance(ctx context.Context, cfg *CloudConfig, instanceID string, localPath, remotePath string) error {
	if err := p.ValidateConfig(cfg); err != nil {
		return err
	}

	gcloudDir, err := defaultGCloudConfigDir()
	if err != nil {
		return fmt.Errorf("gcloud credentials not found: %w", err)
	}

	args := []string{
		"--project", cfg.ProjectID,
		"compute", "scp",
		localPath,
		fmt.Sprintf("%s:%s", instanceID, remotePath),
		"--zone", cfg.Zone,
		"--quiet",
	}

	result, err := runGCloudCommand(ctx, gcloudDir, args, 120)
	if err != nil {
		return err
	}

	if result.ExitCode != 0 {
		return fmt.Errorf("scp failed: %s", result.Stderr)
	}

	return nil
}

// CopyFromInstance copies a file from the instance
func (p *GCPProvider) CopyFromInstance(ctx context.Context, cfg *CloudConfig, instanceID string, remotePath, localPath string) error {
	if err := p.ValidateConfig(cfg); err != nil {
		return err
	}

	gcloudDir, err := defaultGCloudConfigDir()
	if err != nil {
		return fmt.Errorf("gcloud credentials not found: %w", err)
	}

	args := []string{
		"--project", cfg.ProjectID,
		"compute", "scp",
		fmt.Sprintf("%s:%s", instanceID, remotePath),
		localPath,
		"--zone", cfg.Zone,
		"--quiet",
	}

	result, err := runGCloudCommand(ctx, gcloudDir, args, 120)
	if err != nil {
		return err
	}

	if result.ExitCode != 0 {
		return fmt.Errorf("scp failed: %s", result.Stderr)
	}

	return nil
}

// getContainerStatus retrieves Docker container status from the instance
func (p *GCPProvider) getContainerStatus(ctx context.Context, cfg *CloudConfig, instanceID string) ([]ContainerStatus, error) {
	cmd := `docker ps --format '{{.Names}}\t{{.Status}}'`
	result, err := p.RunSSHCommand(ctx, cfg, instanceID, cmd, 30)
	if err != nil || !result.Success {
		return nil, fmt.Errorf("failed to get containers: %v", err)
	}

	var containers []ContainerStatus
	for _, line := range strings.Split(result.Stdout, "\n") {
		line = strings.TrimSpace(line)
		if line == "" {
			continue
		}
		parts := strings.SplitN(line, "\t", 2)
		if len(parts) < 2 {
			continue
		}
		containers = append(containers, ContainerStatus{
			Name:   parts[0],
			Status: parts[1],
		})
	}

	return containers, nil
}

// defaultGCloudConfigDir locates the local gcloud config directory
func defaultGCloudConfigDir() (string, error) {
	if runtime.GOOS == "windows" {
		appdata := os.Getenv("APPDATA")
		if appdata != "" {
			p := filepath.Join(appdata, "gcloud")
			if _, err := os.Stat(p); err == nil {
				return p, nil
			}
		}
		return "", fmt.Errorf("gcloud config not found in APPDATA")
	}

	home, err := os.UserHomeDir()
	if err != nil {
		return "", err
	}

	p := filepath.Join(home, ".config", "gcloud")
	if _, err := os.Stat(p); err == nil {
		return p, nil
	}

	return "", fmt.Errorf("gcloud config not found in ~/.config/gcloud")
}

// runGCloudCommand executes gcloud via Docker (google/cloud-sdk)
func runGCloudCommand(ctx context.Context, gcloudDir string, gcloudArgs []string, timeout int) (*CommandResult, error) {
	// Get project root (for workspace mount)
	wd, err := os.Getwd()
	if err != nil {
		wd = "."
	}

	// Build docker command
	args := []string{
		"run", "--rm",
		"-v", fmt.Sprintf("%s:/root/.config/gcloud", gcloudDir),
		"-v", fmt.Sprintf("%s:/workspace", wd),
		"-w", "/workspace",
		"google/cloud-sdk:slim",
		"gcloud",
	}
	args = append(args, gcloudArgs...)

	ctx, cancel := context.WithTimeout(ctx, time.Duration(timeout)*time.Second)
	defer cancel()

	cmd := executil.CommandContext(ctx, "docker", args...)
	var stdout, stderr strings.Builder
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr

	err = cmd.Run()
	exitCode := 0
	if err != nil {
		if exitErr, ok := err.(*exec.ExitError); ok {
			exitCode = exitErr.ExitCode()
		} else if ctx.Err() != nil {
			return nil, fmt.Errorf("command timed out after %ds", timeout)
		} else {
			return nil, err
		}
	}

	return &CommandResult{
		ExitCode: exitCode,
		Stdout:   strings.TrimSpace(stdout.String()),
		Stderr:   strings.TrimSpace(stderr.String()),
	}, nil
}

// GCP-specific helper functions

// ZoneToRegion extracts region from zone (e.g., us-central1-a -> us-central1)
func ZoneToRegion(zone string) string {
	parts := strings.Split(zone, "-")
	if len(parts) >= 3 {
		return strings.Join(parts[:len(parts)-1], "-")
	}
	return zone
}
