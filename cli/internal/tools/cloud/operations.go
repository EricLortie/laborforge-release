package cloud

import (
	"context"
	"fmt"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/tools/cloud/seedcmd"
)

// DefaultTimeout returns the default operation timeout
func DefaultTimeout() time.Duration {
	return 120 * time.Second
}

// GetInstances lists instances using the appropriate provider
func GetInstances(ctx context.Context, cfg *CloudConfig) ([]Instance, error) {
	provider, err := GetProvider(cfg.Provider)
	if err != nil {
		return nil, err
	}
	return provider.ListInstances(ctx, cfg)
}

// GetStatus retrieves status of a specific instance
func GetStatus(ctx context.Context, cfg *CloudConfig) (*InstanceStatus, error) {
	if cfg.InstanceName == "" {
		return nil, fmt.Errorf("instance_name is required")
	}

	provider, err := GetProvider(cfg.Provider)
	if err != nil {
		return nil, err
	}
	return provider.GetInstanceStatus(ctx, cfg, cfg.InstanceName)
}

// ControlVM performs start/stop/restart on the VM itself
func ControlVM(ctx context.Context, cfg *CloudConfig, op InstanceOperation) error {
	if cfg.InstanceName == "" {
		return fmt.Errorf("instance_name is required")
	}

	provider, err := GetProvider(cfg.Provider)
	if err != nil {
		return err
	}
	return provider.ControlInstance(ctx, cfg, cfg.InstanceName, op)
}

// RunCommand executes a command on the remote instance
func RunCommand(ctx context.Context, cfg *CloudConfig, command string, timeout int) (*SSHResult, error) {
	if cfg.InstanceName == "" {
		return nil, fmt.Errorf("instance_name is required")
	}

	provider, err := GetProvider(cfg.Provider)
	if err != nil {
		return nil, err
	}
	return provider.RunSSHCommand(ctx, cfg, cfg.InstanceName, command, timeout)
}

// ContainerControl performs container operations via SSH
func ContainerControl(ctx context.Context, cfg *CloudConfig, op ContainerOperation, service string) (*SSHResult, error) {
	if cfg.InstanceName == "" {
		return nil, fmt.Errorf("instance_name is required")
	}

	var cmd string
	base := "set -euo pipefail; cd /opt/laborforge;"

	switch op {
	case ContainerUp:
		if service != "" {
			cmd = fmt.Sprintf("%s docker compose -f docker/docker-compose.yml up -d %s", base, service)
		} else {
			cmd = fmt.Sprintf("%s docker compose -f docker/docker-compose.yml up -d", base)
		}
	case ContainerDown:
		if service != "" {
			cmd = fmt.Sprintf("%s docker compose -f docker/docker-compose.yml stop %s", base, service)
		} else {
			cmd = fmt.Sprintf("%s docker compose -f docker/docker-compose.yml down", base)
		}
	case ContainerRestart:
		if service != "" {
			cmd = fmt.Sprintf("%s docker compose -f docker/docker-compose.yml restart %s", base, service)
		} else {
			cmd = fmt.Sprintf("%s docker compose -f docker/docker-compose.yml restart", base)
		}
	case ContainerPs:
		cmd = fmt.Sprintf("%s docker compose -f docker/docker-compose.yml ps", base)
	case ContainerLogs:
		if service != "" {
			cmd = fmt.Sprintf("%s docker compose -f docker/docker-compose.yml logs --tail 100 %s", base, service)
		} else {
			cmd = fmt.Sprintf("%s docker compose -f docker/docker-compose.yml logs --tail 100", base)
		}
	default:
		return nil, fmt.Errorf("unsupported container operation: %s", op)
	}

	provider, err := GetProvider(cfg.Provider)
	if err != nil {
		return nil, err
	}

	timeout := 60
	if op == ContainerUp || op == ContainerDown {
		timeout = 120
	}

	return provider.RunSSHCommand(ctx, cfg, cfg.InstanceName, cmd, timeout)
}

// RunMigrations executes database migrations on the remote instance
func RunMigrations(ctx context.Context, cfg *CloudConfig) (*SSHResult, error) {
	cmd := "set -euo pipefail; cd /opt/laborforge; docker compose -f docker/docker-compose.yml exec -T api alembic upgrade head"

	provider, err := GetProvider(cfg.Provider)
	if err != nil {
		return nil, err
	}

	return provider.RunSSHCommand(ctx, cfg, cfg.InstanceName, cmd, 120)
}

// RunSeed executes database seeding on the remote instance with the given
// granular env (e.g. SEED_ECOSYSTEM_SLUGS, SEED_PROFILE, SKIP_*). Pass a nil/
// empty map for a default full seed. The command shape (canonical entrypoint,
// -e flags before the `api` token, shell-quoting) is shared via seedcmd so the
// provider path and the GCP deploy tool can't drift.
func RunSeed(ctx context.Context, cfg *CloudConfig, env map[string]string) (*SSHResult, error) {
	cmd := seedcmd.Build(env)

	provider, err := GetProvider(cfg.Provider)
	if err != nil {
		return nil, err
	}

	// 1800s: a launch seed that vectorizes content can exceed the old 600s; the
	// seeder's own audit timeouts (~900s) fire first, so this just needs headroom.
	return provider.RunSSHCommand(ctx, cfg, cfg.InstanceName, cmd, 1800)
}

// GetTriage performs a quick triage of the remote instance
func GetTriage(ctx context.Context, cfg *CloudConfig) (*TriageResult, error) {
	startTime := time.Now()

	provider, err := GetProvider(cfg.Provider)
	if err != nil {
		return nil, err
	}

	// Get instance status
	status, err := provider.GetInstanceStatus(ctx, cfg, cfg.InstanceName)
	if err != nil {
		return nil, err
	}

	result := &TriageResult{
		Timestamp:  time.Now(),
		Instance:   status.Instance,
		Containers: status.Containers,
		RecentLogs: make(map[string][]string),
	}

	// Get container status and logs if running
	if status.Instance.Status == "RUNNING" {
		// Get logs from key services
		services := []string{"api", "web", "worker"}
		for _, svc := range services {
			cmd := fmt.Sprintf(
				"cd /opt/laborforge && docker compose -f docker/docker-compose.yml logs --tail 50 --no-color %s 2>&1 | tail -50",
				svc,
			)
			logResult, err := provider.RunSSHCommand(ctx, cfg, cfg.InstanceName, cmd, 30)
			if err == nil && logResult.Success {
				lines := strings.Split(logResult.Stdout, "\n")
				result.RecentLogs[svc] = lines
			}
		}

		// Try health check
		healthCmd := "curl -s http://localhost:8000/health 2>/dev/null || echo '{\"status\":\"unreachable\"}'"
		healthResult, err := provider.RunSSHCommand(ctx, cfg, cfg.InstanceName, healthCmd, 10)
		if err == nil && healthResult.Success {
			result.Health = parseHealthResponse(healthResult.Stdout)
		}
	}

	result.DurationMs = time.Since(startTime).Milliseconds()
	return result, nil
}

// parseHealthResponse parses the health endpoint JSON
func parseHealthResponse(raw string) *HealthStatus {
	// Simple parsing - in production would use proper JSON
	health := &HealthStatus{
		Healthy: strings.Contains(raw, `"status":"healthy"`) || strings.Contains(raw, `"status": "healthy"`),
	}
	health.Database = strings.Contains(raw, `"database":true`) || strings.Contains(raw, `"database": true`)
	health.Redis = strings.Contains(raw, `"redis":true`) || strings.Contains(raw, `"redis": true`)
	health.Workers = strings.Contains(raw, `"workers":true`) || strings.Contains(raw, `"workers": true`)
	return health
}

// CopyFile copies a file to/from the remote instance
func CopyFile(ctx context.Context, cfg *CloudConfig, localPath, remotePath string, toRemote bool) error {
	provider, err := GetProvider(cfg.Provider)
	if err != nil {
		return err
	}

	if toRemote {
		return provider.CopyToInstance(ctx, cfg, cfg.InstanceName, localPath, remotePath)
	}
	return provider.CopyFromInstance(ctx, cfg, cfg.InstanceName, remotePath, localPath)
}

// GitDeploy performs a git pull and rebuild on the remote instance
func GitDeploy(ctx context.Context, cfg *CloudConfig) (*SSHResult, error) {
	cmd := `set -euo pipefail
cd /opt/laborforge
echo '== git pull =='
git pull --ff-only
echo ''
echo '== docker compose build =='
docker compose -f docker/docker-compose.yml build
echo ''
echo '== docker compose up -d =='
docker compose -f docker/docker-compose.yml up -d --remove-orphans
echo ''
echo '== migrations =='
docker compose -f docker/docker-compose.yml exec -T api alembic upgrade head
echo ''
echo '== mcp fleet verify =='
docker compose -f docker/docker-compose.yml exec -T api python scripts/deploy/verify_mcp_fleet.py
echo ''
echo '== status =='
docker compose -f docker/docker-compose.yml ps`

	provider, err := GetProvider(cfg.Provider)
	if err != nil {
		return nil, err
	}

	return provider.RunSSHCommand(ctx, cfg, cfg.InstanceName, cmd, 900)
}

// FormatContainerStatus formats container statuses for display
func FormatContainerStatus(containers []ContainerStatus) string {
	if len(containers) == 0 {
		return "No containers found"
	}

	var sb strings.Builder
	sb.WriteString("CONTAINERS:\n")
	for _, c := range containers {
		status := c.Status
		if c.Health != "" {
			status = fmt.Sprintf("%s (%s)", status, c.Health)
		}
		sb.WriteString(fmt.Sprintf("  %-30s %s\n", c.Name, status))
	}
	return sb.String()
}

// FormatTriageResult formats triage results for display
func FormatTriageResult(result *TriageResult) string {
	var sb strings.Builder

	sb.WriteString("TRIAGE RESULT\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")

	// Instance info
	sb.WriteString(fmt.Sprintf("Instance: %s\n", result.Instance.Name))
	sb.WriteString(fmt.Sprintf("Status:   %s\n", result.Instance.Status))
	if result.Instance.PublicIP != "" {
		sb.WriteString(fmt.Sprintf("IP:       %s\n", result.Instance.PublicIP))
	}
	sb.WriteString("\n")

	// Containers
	sb.WriteString(FormatContainerStatus(result.Containers))
	sb.WriteString("\n")

	// Health
	if result.Health != nil {
		sb.WriteString("HEALTH:\n")
		healthIcon := "[X]"
		if result.Health.Healthy {
			healthIcon = "[OK]"
		}
		sb.WriteString(fmt.Sprintf("  Overall:  %s\n", healthIcon))
		sb.WriteString(fmt.Sprintf("  Database: %v\n", result.Health.Database))
		sb.WriteString(fmt.Sprintf("  Redis:    %v\n", result.Health.Redis))
		sb.WriteString(fmt.Sprintf("  Workers:  %v\n", result.Health.Workers))
		sb.WriteString("\n")
	}

	// Recent errors from logs
	errorCount := 0
	for svc, lines := range result.RecentLogs {
		for _, line := range lines {
			if strings.Contains(strings.ToLower(line), "error") ||
				strings.Contains(strings.ToLower(line), "exception") ||
				strings.Contains(strings.ToLower(line), "failed") {
				if errorCount == 0 {
					sb.WriteString("RECENT ERRORS:\n")
				}
				sb.WriteString(fmt.Sprintf("  [%s] %s\n", svc, truncateString(line, 100)))
				errorCount++
				if errorCount >= 10 {
					sb.WriteString("  ... (more errors in logs)\n")
					break
				}
			}
		}
		if errorCount >= 10 {
			break
		}
	}

	sb.WriteString(fmt.Sprintf("\nDuration: %dms\n", result.DurationMs))

	return sb.String()
}

func truncateString(s string, maxLen int) string {
	if len(s) <= maxLen {
		return s
	}
	return s[:maxLen-3] + "..."
}
