package cloud

import (
	"context"
	"fmt"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/tools"
)

// ListInstancesTool lists cloud instances
type ListInstancesTool struct{}

func (t *ListInstancesTool) Name() string { return "cloud_list_instances" }
func (t *ListInstancesTool) Description() string {
	return "List compute instances in the cloud environment"
}
func (t *ListInstancesTool) Parameters() map[string]any {
	return map[string]any{
		"provider": map[string]any{
			"type":        "string",
			"description": "Cloud provider (gcp, aws, azure)",
			"default":     "gcp",
		},
		"project_id": map[string]any{
			"type":        "string",
			"description": "Project/Account ID",
		},
		"zone": map[string]any{
			"type":        "string",
			"description": "Zone/Region to list instances from",
		},
	}
}

func (t *ListInstancesTool) Execute(args map[string]any) (*tools.Result, error) {
	provider := ProviderType(getStringArg(args, "provider", "gcp"))
	projectID := getStringArg(args, "project_id", "")
	zone := getStringArg(args, "zone", "")

	if projectID == "" || zone == "" {
		return &tools.Result{
			Success: false,
			Error:   "project_id and zone are required",
		}, nil
	}

	cfg := &CloudConfig{
		Provider:  provider,
		ProjectID: projectID,
		Zone:      zone,
	}

	ctx, cancel := context.WithTimeout(context.Background(), 60*time.Second)
	defer cancel()

	instances, err := GetInstances(ctx, cfg)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	var sb strings.Builder
	sb.WriteString(fmt.Sprintf("INSTANCES (%s - %s)\n", projectID, zone))
	sb.WriteString(strings.Repeat("=", 50) + "\n")

	if len(instances) == 0 {
		sb.WriteString("No instances found\n")
	} else {
		for _, inst := range instances {
			ip := inst.PublicIP
			if ip == "" {
				ip = "no public IP"
			}
			sb.WriteString(fmt.Sprintf("  %-30s %-12s %s\n", inst.Name, inst.Status, ip))
		}
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data:    instances,
	}, nil
}

// GetStatusTool gets instance status
type GetStatusTool struct{}

func (t *GetStatusTool) Name() string { return "cloud_status" }
func (t *GetStatusTool) Description() string {
	return "Get status of a cloud instance and its containers"
}
func (t *GetStatusTool) Parameters() map[string]any {
	return map[string]any{
		"provider": map[string]any{
			"type":        "string",
			"description": "Cloud provider (gcp, aws, azure)",
			"default":     "gcp",
		},
		"project_id": map[string]any{
			"type":        "string",
			"description": "Project/Account ID",
		},
		"zone": map[string]any{
			"type":        "string",
			"description": "Zone where instance is located",
		},
		"instance_name": map[string]any{
			"type":        "string",
			"description": "Name of the instance",
		},
	}
}

func (t *GetStatusTool) Execute(args map[string]any) (*tools.Result, error) {
	cfg := buildConfig(args)
	if cfg.InstanceName == "" {
		return &tools.Result{
			Success: false,
			Error:   "instance_name is required",
		}, nil
	}

	ctx, cancel := context.WithTimeout(context.Background(), 60*time.Second)
	defer cancel()

	status, err := GetStatus(ctx, cfg)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	var sb strings.Builder
	sb.WriteString(fmt.Sprintf("INSTANCE: %s\n", status.Instance.Name))
	sb.WriteString(strings.Repeat("=", 50) + "\n")
	sb.WriteString(fmt.Sprintf("Status: %s\n", status.Instance.Status))
	if status.Instance.PublicIP != "" {
		sb.WriteString(fmt.Sprintf("IP:     %s\n", status.Instance.PublicIP))
	}
	sb.WriteString("\n")

	if status.Error != "" {
		sb.WriteString(fmt.Sprintf("Error: %s\n", status.Error))
	} else if len(status.Containers) > 0 {
		sb.WriteString(FormatContainerStatus(status.Containers))
	}

	return &tools.Result{
		Success: status.Error == "",
		Message: sb.String(),
		Data:    status,
	}, nil
}

// TriageTool performs quick triage
type TriageTool struct{}

func (t *TriageTool) Name() string { return "cloud_triage" }
func (t *TriageTool) Description() string {
	return "Run quick triage on a cloud instance (status, health, logs)"
}
func (t *TriageTool) Parameters() map[string]any {
	return map[string]any{
		"provider": map[string]any{
			"type":        "string",
			"description": "Cloud provider (gcp, aws, azure)",
			"default":     "gcp",
		},
		"project_id": map[string]any{
			"type":        "string",
			"description": "Project/Account ID",
		},
		"zone": map[string]any{
			"type":        "string",
			"description": "Zone where instance is located",
		},
		"instance_name": map[string]any{
			"type":        "string",
			"description": "Name of the instance",
		},
	}
}

func (t *TriageTool) Execute(args map[string]any) (*tools.Result, error) {
	cfg := buildConfig(args)
	if cfg.InstanceName == "" {
		return &tools.Result{
			Success: false,
			Error:   "instance_name is required",
		}, nil
	}

	ctx, cancel := context.WithTimeout(context.Background(), 120*time.Second)
	defer cancel()

	result, err := GetTriage(ctx, cfg)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: FormatTriageResult(result),
		Data:    result,
	}, nil
}

// ContainerControlTool controls containers on the instance
type ContainerControlTool struct{}

func (t *ContainerControlTool) Name() string { return "cloud_containers" }
func (t *ContainerControlTool) Description() string {
	return "Control Docker containers on a cloud instance"
}
func (t *ContainerControlTool) Parameters() map[string]any {
	return map[string]any{
		"provider": map[string]any{
			"type":        "string",
			"description": "Cloud provider (gcp, aws, azure)",
			"default":     "gcp",
		},
		"project_id": map[string]any{
			"type":        "string",
			"description": "Project/Account ID",
		},
		"zone": map[string]any{
			"type":        "string",
			"description": "Zone where instance is located",
		},
		"instance_name": map[string]any{
			"type":        "string",
			"description": "Name of the instance",
		},
		"operation": map[string]any{
			"type":        "string",
			"description": "Operation: up, down, restart, ps, logs",
		},
		"service": map[string]any{
			"type":        "string",
			"description": "Specific service (optional, e.g., api, web, worker)",
		},
	}
}

func (t *ContainerControlTool) Execute(args map[string]any) (*tools.Result, error) {
	cfg := buildConfig(args)
	if cfg.InstanceName == "" {
		return &tools.Result{
			Success: false,
			Error:   "instance_name is required",
		}, nil
	}

	opStr := getStringArg(args, "operation", "")
	service := getStringArg(args, "service", "")

	op := ContainerOperation(opStr)
	switch op {
	case ContainerUp, ContainerDown, ContainerRestart, ContainerPs, ContainerLogs:
		// valid
	default:
		return &tools.Result{
			Success: false,
			Error:   "operation must be: up, down, restart, ps, or logs",
		}, nil
	}

	ctx, cancel := context.WithTimeout(context.Background(), 180*time.Second)
	defer cancel()

	result, err := ContainerControl(ctx, cfg, op, service)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	message := result.Stdout
	if result.Stderr != "" {
		message += "\n" + result.Stderr
	}

	return &tools.Result{
		Success: result.Success,
		Message: message,
		Data:    result,
	}, nil
}

// SSHCommandTool runs an SSH command on the instance
type SSHCommandTool struct{}

func (t *SSHCommandTool) Name() string { return "cloud_ssh" }
func (t *SSHCommandTool) Description() string {
	return "Execute a shell command on a cloud instance via SSH"
}
func (t *SSHCommandTool) Parameters() map[string]any {
	return map[string]any{
		"provider": map[string]any{
			"type":        "string",
			"description": "Cloud provider (gcp, aws, azure)",
			"default":     "gcp",
		},
		"project_id": map[string]any{
			"type":        "string",
			"description": "Project/Account ID",
		},
		"zone": map[string]any{
			"type":        "string",
			"description": "Zone where instance is located",
		},
		"instance_name": map[string]any{
			"type":        "string",
			"description": "Name of the instance",
		},
		"command": map[string]any{
			"type":        "string",
			"description": "Shell command to execute",
		},
		"timeout": map[string]any{
			"type":        "integer",
			"description": "Timeout in seconds",
			"default":     60,
		},
	}
}

func (t *SSHCommandTool) Execute(args map[string]any) (*tools.Result, error) {
	cfg := buildConfig(args)
	if cfg.InstanceName == "" {
		return &tools.Result{
			Success: false,
			Error:   "instance_name is required",
		}, nil
	}

	command := getStringArg(args, "command", "")
	if command == "" {
		return &tools.Result{
			Success: false,
			Error:   "command is required",
		}, nil
	}

	timeout := getIntArg(args, "timeout", 60)
	if timeout < 1 || timeout > 600 {
		timeout = 60
	}

	ctx, cancel := context.WithTimeout(context.Background(), time.Duration(timeout+30)*time.Second)
	defer cancel()

	result, err := RunCommand(ctx, cfg, command, timeout)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	message := result.Stdout
	if result.Stderr != "" {
		if message != "" {
			message += "\n"
		}
		message += result.Stderr
	}

	return &tools.Result{
		Success: result.Success,
		Message: message,
		Data:    result,
	}, nil
}

// MigrationsTool runs database migrations
type MigrationsTool struct{}

func (t *MigrationsTool) Name() string        { return "cloud_migrations" }
func (t *MigrationsTool) Description() string { return "Run database migrations on a cloud instance" }
func (t *MigrationsTool) Parameters() map[string]any {
	return map[string]any{
		"provider": map[string]any{
			"type":        "string",
			"description": "Cloud provider (gcp, aws, azure)",
			"default":     "gcp",
		},
		"project_id": map[string]any{
			"type":        "string",
			"description": "Project/Account ID",
		},
		"zone": map[string]any{
			"type":        "string",
			"description": "Zone where instance is located",
		},
		"instance_name": map[string]any{
			"type":        "string",
			"description": "Name of the instance",
		},
	}
}

func (t *MigrationsTool) Execute(args map[string]any) (*tools.Result, error) {
	cfg := buildConfig(args)
	if cfg.InstanceName == "" {
		return &tools.Result{
			Success: false,
			Error:   "instance_name is required",
		}, nil
	}

	ctx, cancel := context.WithTimeout(context.Background(), 180*time.Second)
	defer cancel()

	result, err := RunMigrations(ctx, cfg)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	message := result.Stdout
	if result.Stderr != "" {
		message += "\n" + result.Stderr
	}

	return &tools.Result{
		Success: result.Success,
		Message: message,
		Data:    result,
	}, nil
}

// GitDeployTool performs git pull + rebuild + restart
type GitDeployTool struct{}

func (t *GitDeployTool) Name() string { return "cloud_deploy" }
func (t *GitDeployTool) Description() string {
	return "Deploy latest code via git pull, rebuild, and restart"
}
func (t *GitDeployTool) Parameters() map[string]any {
	return map[string]any{
		"provider": map[string]any{
			"type":        "string",
			"description": "Cloud provider (gcp, aws, azure)",
			"default":     "gcp",
		},
		"project_id": map[string]any{
			"type":        "string",
			"description": "Project/Account ID",
		},
		"zone": map[string]any{
			"type":        "string",
			"description": "Zone where instance is located",
		},
		"instance_name": map[string]any{
			"type":        "string",
			"description": "Name of the instance",
		},
	}
}

func (t *GitDeployTool) Execute(args map[string]any) (*tools.Result, error) {
	cfg := buildConfig(args)
	if cfg.InstanceName == "" {
		return &tools.Result{
			Success: false,
			Error:   "instance_name is required",
		}, nil
	}

	ctx, cancel := context.WithTimeout(context.Background(), 600*time.Second)
	defer cancel()

	result, err := GitDeploy(ctx, cfg)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	message := result.Stdout
	if result.Stderr != "" {
		message += "\n" + result.Stderr
	}

	return &tools.Result{
		Success: result.Success,
		Message: message,
		Data:    result,
	}, nil
}

// ProvidersListTool lists available cloud providers
type ProvidersListTool struct{}

func (t *ProvidersListTool) Name() string        { return "cloud_providers" }
func (t *ProvidersListTool) Description() string { return "List available cloud providers" }
func (t *ProvidersListTool) Parameters() map[string]any {
	return map[string]any{}
}

func (t *ProvidersListTool) Execute(args map[string]any) (*tools.Result, error) {
	providers := ListProviders()

	var sb strings.Builder
	sb.WriteString("AVAILABLE CLOUD PROVIDERS\n")
	sb.WriteString(strings.Repeat("=", 30) + "\n")

	for _, p := range providers {
		sb.WriteString(fmt.Sprintf("  - %s\n", p))
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data:    providers,
	}, nil
}

// Helper functions

func buildConfig(args map[string]any) *CloudConfig {
	return &CloudConfig{
		Provider:     ProviderType(getStringArg(args, "provider", "gcp")),
		ProjectID:    getStringArg(args, "project_id", ""),
		Zone:         getStringArg(args, "zone", ""),
		InstanceName: getStringArg(args, "instance_name", ""),
	}
}

func getStringArg(args map[string]any, key, defaultVal string) string {
	if v, ok := args[key].(string); ok && v != "" {
		return v
	}
	return defaultVal
}

func getIntArg(args map[string]any, key string, defaultVal int) int {
	if v, ok := args[key].(float64); ok {
		return int(v)
	}
	if v, ok := args[key].(int); ok {
		return v
	}
	return defaultVal
}
