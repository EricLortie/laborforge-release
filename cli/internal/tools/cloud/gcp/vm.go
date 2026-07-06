// Package gcp provides GCP-specific cloud infrastructure tools.
package gcp

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/tools"
	"github.com/laborforge/cli/internal/tools/cloud/seedcmd"
)

// VMDeployTool deploys a new GCP VM or updates an existing one
type VMDeployTool struct{}

func (t *VMDeployTool) Name() string {
	return "gcp_vm_deploy"
}

func (t *VMDeployTool) Description() string {
	return "Deploy LaborForge to a GCP Compute Engine VM. Creates or updates a VM with Docker and the full stack."
}

func (t *VMDeployTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"project_id": map[string]any{
				"type":        "string",
				"description": "GCP Project ID",
			},
			"zone": map[string]any{
				"type": "string",
				"description": "GCP zone. Default is Canadian (Toronto) per the " +
					"data-residency objective; the legacy VM lives in us-central1-a.",
				"default": "northamerica-northeast2-a",
			},
			"instance_name": map[string]any{
				"type":        "string",
				"description": "VM instance name (matches the existing prod VM 'laborforge')",
				"default":     "laborforge",
			},
			"machine_type": map[string]any{
				"type": "string",
				"description": "Machine type. e2-standard-8 (32GB) fits the measured " +
					"~16GB stack working set; e2-standard-4 does not.",
				"default": "e2-standard-8",
			},
			"network_tag": map[string]any{
				"type":        "string",
				"description": "Network tag for firewall rules",
				"default":     "laborforge-prod",
			},
			"run_update": map[string]any{
				"type": "boolean",
				"description": "Sync code (git pull --ff-only) and rebuild/restart the " +
					"compose stack before migrations. Requires the repo to already " +
					"exist at /opt/laborforge (fresh VMs need a one-time bootstrap).",
				"default": true,
			},
			"run_migrations": map[string]any{
				"type":        "boolean",
				"description": "Run database migrations after deploy",
				"default":     true,
			},
			"run_seed": map[string]any{
				"type":        "boolean",
				"description": "Seed database after migrations",
				"default":     false,
			},
			"configure_secrets": map[string]any{
				"type": "string",
				"description": "Production-secret handling: " +
					"'auto' (default) verifies first and only configures when missing/weak — safe for fresh and repeat deploys; " +
					"'always' force-regenerates every secret (use for deliberate rotation); " +
					"'never' skips secret configuration entirely (for operators managing secrets out-of-band).",
				"enum":    []string{"auto", "always", "never"},
				"default": "auto",
			},
			"seed_ecosystem_slugs": map[string]any{
				"type": "string",
				"description": "When run_seed=true, restrict the prod seed to these ecosystem " +
					"slugs (comma-separated, e.g. \"admin,hipster-energy\"). Passed as " +
					"SEED_ECOSYSTEM_SLUGS; the launch integrity gates scope to this subset. " +
					"Empty = the active seed profile's full ecosystem set.",
			},
			"seed_profile": map[string]any{
				"type": "string",
				"description": "When run_seed=true, the seed contract profile (e.g. prod_launch, " +
					"local_launch_dev, oss_minimal). Passed as SEED_PROFILE. Empty = resolved " +
					"from the VM's environment (prod_launch under ENVIRONMENT=production).",
			},
			"seeding_strategy": map[string]any{
				"type": "string",
				"description": "When run_seed=true, the seeding strategy (minimal, standard, " +
					"development, full, production, dev-federated). Passed as SEEDING_STRATEGY; " +
					"an alternative to seed_profile.",
			},
			"compose_profiles": map[string]any{
				"type": "string",
				"description": "Optional Docker Compose profiles to enable on the VM " +
					"(comma-separated, e.g. \"voice,ops_ui\"). Merged into " +
					"/opt/laborforge/docker/.env as COMPOSE_PROFILES before the compose up, so " +
					"the selected optional services start. Empty = unchanged.",
			},
		},
		"required": []string{"project_id"},
	}
}

func (t *VMDeployTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryCloud,
		RequiresDocker: true,
	}
}

func (t *VMDeployTool) Execute(args map[string]any) (*tools.Result, error) {
	projectID := getStringArg(args, "project_id", "")
	zone := getStringArg(args, "zone", "northamerica-northeast2-a")
	instanceName := getStringArg(args, "instance_name", "laborforge")
	machineType := getStringArg(args, "machine_type", "e2-standard-8")
	networkTag := getStringArg(args, "network_tag", "laborforge-prod")
	runUpdate := getBoolArg(args, "run_update", true)
	runMigrations := getBoolArg(args, "run_migrations", true)
	runSeed := getBoolArg(args, "run_seed", false)
	configureSecrets := getStringArg(args, "configure_secrets", "auto")
	seedEcosystemSlugs := getStringArg(args, "seed_ecosystem_slugs", "")
	seedProfile := getStringArg(args, "seed_profile", "")
	seedingStrategy := getStringArg(args, "seeding_strategy", "")
	composeProfiles := getStringArg(args, "compose_profiles", "")

	// Note: getStringArg treats an explicitly-empty string as "use the default",
	// so zone always resolves to a concrete value here; only project_id (whose
	// default is empty) can fail this validation.
	if projectID == "" {
		return &tools.Result{
			Success: false,
			Error:   "project_id is required",
		}, nil
	}

	gcloudDir, err := DefaultGCloudConfigDir()
	if err != nil {
		return &tools.Result{
			Success: false,
			Message: "GCloud credentials not found",
			Error:   "Run 'gcloud auth login' and 'gcloud auth application-default login' first",
		}, nil
	}

	projectRoot, _ := os.Getwd()

	var sb strings.Builder
	sb.WriteString("GCP VM Deployment\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")

	// Check if instance exists
	sb.WriteString("Checking instance status...\n")
	exists, status := checkInstanceExists(projectRoot, gcloudDir, projectID, zone, instanceName)

	if exists {
		sb.WriteString(fmt.Sprintf("Instance %s exists (%s)\n", instanceName, status))
		if status != "RUNNING" {
			sb.WriteString("Starting instance...\n")
			if err := startInstance(projectRoot, gcloudDir, projectID, zone, instanceName); err != nil {
				return &tools.Result{
					Success: false,
					Message: sb.String(),
					Error:   fmt.Sprintf("Failed to start instance: %v", err),
				}, nil
			}
			sb.WriteString("Instance started\n")
		}
	} else {
		sb.WriteString(fmt.Sprintf("Creating new instance %s...\n", instanceName))
		if err := createInstance(projectRoot, gcloudDir, projectID, zone, instanceName, machineType, networkTag); err != nil {
			return &tools.Result{
				Success: false,
				Message: sb.String(),
				Error:   fmt.Sprintf("Failed to create instance: %v", err),
			}, nil
		}
		sb.WriteString("Instance created\n")
	}

	// Get instance IP
	ip, err := getInstanceIP(projectRoot, gcloudDir, projectID, zone, instanceName)
	if err != nil {
		sb.WriteString(fmt.Sprintf("Warning: Could not get instance IP: %v\n", err))
	} else {
		sb.WriteString(fmt.Sprintf("Instance IP: %s\n", ip))
	}

	// Configure production secrets BEFORE migrations. Compose services declare
	// DB/Redis/JWT secrets with ${VAR:?REQUIRED} so `docker compose up` fails
	// fast if they're unset — and migrations need the stack running. This
	// block ensures the .env is populated (and the DB roles exist with the
	// right BYPASSRLS flag) before anything downstream tries to connect.
	//
	// Orchestrated via the tool registry: gcp_verify_secrets to check, then
	// gcp_configure_secrets if anything is missing or weak. This is the same
	// SSH path the operator would use manually — the deploy tool just skips
	// the "remember to also run the other command" step.
	secretArgs := map[string]any{
		"project_id":    projectID,
		"zone":          zone,
		"instance_name": instanceName,
	}
	switch configureSecrets {
	case "never":
		sb.WriteString("\nSecret configuration: SKIPPED (configure_secrets=never)\n")
	case "always":
		sb.WriteString("\nSecret configuration: FORCE-REGENERATING all production secrets...\n")
		configRes, cfgErr := tools.Global().Execute("gcp_configure_secrets", secretArgs)
		if cfgErr != nil || (configRes != nil && !configRes.Success) {
			msg := "configure_secrets failed"
			if configRes != nil && configRes.Error != "" {
				msg = configRes.Error
			} else if cfgErr != nil {
				msg = cfgErr.Error()
			}
			return &tools.Result{
				Success: false,
				Message: sb.String(),
				Error:   fmt.Sprintf("Cannot proceed without secrets: %s", msg),
			}, nil
		}
		sb.WriteString(configRes.Message)
	case "auto":
		sb.WriteString("\nSecret configuration: verifying existing secrets...\n")
		verifyRes, vErr := tools.Global().Execute("gcp_verify_secrets", secretArgs)
		if vErr == nil && verifyRes != nil && verifyRes.Success {
			sb.WriteString("✓ Secrets already configured and valid — skipping gcp_configure_secrets.\n")
		} else {
			reason := "verify failed"
			if verifyRes != nil && verifyRes.Message != "" {
				// Indent the verify output under the deploy log.
				for _, line := range strings.Split(strings.TrimSpace(verifyRes.Message), "\n") {
					sb.WriteString("  " + line + "\n")
				}
			}
			sb.WriteString(fmt.Sprintf("Secrets missing or weak (%s) — running gcp_configure_secrets...\n", reason))
			configRes, cfgErr := tools.Global().Execute("gcp_configure_secrets", secretArgs)
			if cfgErr != nil || (configRes != nil && !configRes.Success) {
				msg := "configure_secrets failed"
				if configRes != nil && configRes.Error != "" {
					msg = configRes.Error
				} else if cfgErr != nil {
					msg = cfgErr.Error()
				}
				return &tools.Result{
					Success: false,
					Message: sb.String(),
					Error:   fmt.Sprintf("Cannot proceed without secrets: %s", msg),
				}, nil
			}
			sb.WriteString(configRes.Message)
		}
	default:
		sb.WriteString(fmt.Sprintf("\nWarning: unknown configure_secrets=%q; skipping.\n", configureSecrets))
	}

	// Persist operator-selected optional services to the VM's docker/.env BEFORE
	// the compose up. The remote `up` passes no --profile flags, so it relies on
	// COMPOSE_PROFILES in docker/.env to start optional services (voice, ops_ui,
	// etc.). Idempotent replace-or-append; leaves every other .env var intact.
	if composeProfiles != "" {
		sb.WriteString(fmt.Sprintf("\nSetting COMPOSE_PROFILES=%s on the VM...\n", composeProfiles))
		envResult, envErr := runSSHCommand(projectRoot, gcloudDir, projectID, zone, instanceName,
			buildComposeProfilesEnvCmd(composeProfiles), 60)
		if envErr != nil || (envResult != nil && !envResult.Success) {
			sb.WriteString("Warning: failed to set COMPOSE_PROFILES on the VM; optional services may not start.\n")
		} else {
			sb.WriteString("COMPOSE_PROFILES written to docker/.env\n")
		}
	}

	// Sync code + rebuild images BEFORE migrations so alembic runs against the
	// freshly deployed revision set. This was the missing step in the deploy
	// flow: previously migrations/seed ran against whatever code happened to be
	// on the VM. A failed build ABORTS (running migrations on stale code after
	// a half-applied update is worse than stopping).
	if runUpdate {
		sb.WriteString("\nSyncing code + rebuilding images (the long step — full source build)...\n")
		updateCmd := "set -e; " +
			"if [ ! -d /opt/laborforge/.git ]; then " +
			"echo 'ERROR: /opt/laborforge is not a git checkout. Bootstrap the VM once " +
			"(install docker, clone the repo) or rerun with run_update=false.'; exit 9; fi; " +
			"cd /opt/laborforge && git pull --ff-only && " +
			"docker compose -f docker/docker-compose.yml build && " +
			"docker compose -f docker/docker-compose.yml up -d --remove-orphans"
		result, err := runSSHCommand(projectRoot, gcloudDir, projectID, zone, instanceName, updateCmd, 3600)
		if err != nil {
			return &tools.Result{
				Success: false,
				Message: sb.String(),
				Error:   fmt.Sprintf("Code sync/build failed: %v", err),
			}, nil
		}
		if !result.Success || result.ExitCode != 0 {
			return &tools.Result{
				Success: false,
				Message: sb.String() + result.Stdout,
				Error:   fmt.Sprintf("Code sync/build failed: %s", result.Stderr),
			}, nil
		}
		sb.WriteString("Code synced, images rebuilt, stack restarted\n")
	}

	// Run migrations if requested
	if runMigrations {
		sb.WriteString("\nRunning migrations...\n")
		result, err := runSSHCommand(projectRoot, gcloudDir, projectID, zone, instanceName,
			"cd /opt/laborforge && docker compose -f docker/docker-compose.yml exec -T api alembic upgrade head", 120)
		if err != nil {
			sb.WriteString(fmt.Sprintf("Warning: Migration may have failed: %v\n", err))
		} else if !result.Success {
			sb.WriteString(fmt.Sprintf("Migration output: %s\n", result.Stdout))
		} else {
			sb.WriteString("Migrations completed\n")
		}
	}

	// Run seed if requested. Uses the canonical, gated entrypoint
	// (scripts/seed/run_seed.py) — NOT the legacy modules.seed_complete_database
	// — so a prod seed enforces the launch contract (and can now fail a deploy on
	// a contract breach, intended hardening). Granular env (ecosystem subset,
	// profile/strategy) is forwarded the same way the local reset does.
	if runSeed {
		sb.WriteString("Running database seed (gated run_seed.py)...\n")
		seedEnv := map[string]string{}
		if seedEcosystemSlugs != "" {
			seedEnv["SEED_ECOSYSTEM_SLUGS"] = seedEcosystemSlugs
		}
		if seedProfile != "" {
			seedEnv["SEED_PROFILE"] = seedProfile
		}
		if seedingStrategy != "" {
			seedEnv["SEEDING_STRATEGY"] = seedingStrategy
		}
		result, err := runSSHCommand(projectRoot, gcloudDir, projectID, zone, instanceName,
			seedcmd.Build(seedEnv), 1800)
		if err != nil {
			sb.WriteString(fmt.Sprintf("Warning: Seed may have failed: %v\n", err))
		} else if !result.Success {
			sb.WriteString(fmt.Sprintf("Seed output: %s\n", result.Stdout))
		} else {
			sb.WriteString("Seed completed\n")
		}
	}

	if runUpdate {
		sb.WriteString("\nVerifying MCP fleet health (post-deploy gate)...\n")
		verifyCmd := "cd /opt/laborforge && docker compose -f docker/docker-compose.yml exec -T api python scripts/deploy/verify_mcp_fleet.py"
		verifyResult, verifyErr := runSSHCommand(projectRoot, gcloudDir, projectID, zone, instanceName, verifyCmd, 180)
		if verifyErr != nil {
			return &tools.Result{
				Success: false,
				Message: sb.String(),
				Error:   fmt.Sprintf("MCP fleet verification failed: %v", verifyErr),
			}, nil
		}
		if verifyResult != nil {
			sb.WriteString(verifyResult.Stdout)
			if verifyResult.Stderr != "" {
				sb.WriteString(verifyResult.Stderr)
			}
		}
		if verifyResult == nil || !verifyResult.Success || verifyResult.ExitCode != 0 {
			return &tools.Result{
				Success: false,
				Message: sb.String(),
				Error:   "MCP fleet post-deploy verification failed — see output above",
			}, nil
		}
		sb.WriteString("MCP fleet verification passed\n")
	}

	sb.WriteString("\n" + strings.Repeat("=", 50) + "\n")
	sb.WriteString("Deployment Summary:\n")
	sb.WriteString(fmt.Sprintf("  Project:  %s\n", projectID))
	sb.WriteString(fmt.Sprintf("  Zone:     %s\n", zone))
	sb.WriteString(fmt.Sprintf("  Instance: %s\n", instanceName))
	if ip != "" {
		sb.WriteString(fmt.Sprintf("  IP:       %s\n", ip))
		sb.WriteString(fmt.Sprintf("  URL:      http://%s\n", ip))
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data: map[string]any{
			"project_id":        projectID,
			"zone":              zone,
			"instance_name":     instanceName,
			"ip":                ip,
			"configure_secrets": configureSecrets,
		},
	}, nil
}

// VMListTool lists available machine types
type VMListMachineTypesTool struct{}

func (t *VMListMachineTypesTool) Name() string {
	return "gcp_machine_types"
}

func (t *VMListMachineTypesTool) Description() string {
	return "List common GCP machine types available in a zone."
}

func (t *VMListMachineTypesTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"project_id": map[string]any{
				"type":        "string",
				"description": "GCP Project ID",
			},
			"zone": map[string]any{
				"type":        "string",
				"description": "GCP zone",
			},
		},
		"required": []string{"project_id", "zone"},
	}
}

func (t *VMListMachineTypesTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryCloud,
		RequiresDocker: true,
	}
}

func (t *VMListMachineTypesTool) Execute(args map[string]any) (*tools.Result, error) {
	projectID := getStringArg(args, "project_id", "")
	zone := getStringArg(args, "zone", "")

	if projectID == "" || zone == "" {
		return &tools.Result{
			Success: false,
			Error:   "project_id and zone are required",
		}, nil
	}

	gcloudDir, err := DefaultGCloudConfigDir()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "GCloud credentials not found",
		}, nil
	}

	projectRoot, _ := os.Getwd()

	// Filter to common machine types
	nameRegex := `^(e2|n2)-standard-(2|4|8|16)$`
	result, err := runGCloudCommand(context.Background(), projectRoot, gcloudDir, []string{
		"compute", "machine-types", "list",
		"--project", projectID,
		"--zones", zone,
		"--filter", fmt.Sprintf("name~'%s'", nameRegex),
		"--format", "json",
	}, 30)

	if err != nil || result.ExitCode != 0 {
		return &tools.Result{
			Success: false,
			Error:   "Failed to list machine types",
		}, nil
	}

	var machineTypes []struct {
		Name      string `json:"name"`
		GuestCpus int    `json:"guestCpus"`
		MemoryMb  int    `json:"memoryMb"`
	}

	if err := json.Unmarshal([]byte(result.Stdout), &machineTypes); err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to parse machine types",
		}, nil
	}

	var sb strings.Builder
	sb.WriteString(fmt.Sprintf("Machine Types in %s\n", zone))
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")
	sb.WriteString("| Machine Type     | vCPUs | Memory (GB) |\n")
	sb.WriteString("|------------------|-------|-------------|\n")

	for _, mt := range machineTypes {
		memGB := mt.MemoryMb / 1024
		sb.WriteString(fmt.Sprintf("| %-16s | %5d | %11d |\n", mt.Name, mt.GuestCpus, memGB))
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data:    machineTypes,
	}, nil
}

// Helper functions

// DefaultGCloudConfigDir returns the gcloud config directory path
func DefaultGCloudConfigDir() (string, error) {
	if runtime.GOOS == "windows" {
		appdata := os.Getenv("APPDATA")
		if appdata != "" {
			p := filepath.Join(appdata, "gcloud")
			if _, err := os.Stat(p); err == nil {
				return p, nil
			}
		}
		return "", fmt.Errorf("gcloud config not found")
	}

	home, err := os.UserHomeDir()
	if err != nil {
		return "", err
	}

	p := filepath.Join(home, ".config", "gcloud")
	if _, err := os.Stat(p); err == nil {
		return p, nil
	}

	return "", fmt.Errorf("gcloud config not found")
}

// CommandResult holds command execution results
type CommandResult struct {
	ExitCode int
	Stdout   string
	Stderr   string
	Success  bool
}

func runGCloudCommand(ctx context.Context, projectRoot, gcloudDir string, gcloudArgs []string, timeout int) (*CommandResult, error) {
	args := []string{
		"run", "--rm",
		"-v", fmt.Sprintf("%s:/root/.config/gcloud", gcloudDir),
		"-v", fmt.Sprintf("%s:/workspace", projectRoot),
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

	err := cmd.Run()
	exitCode := 0
	if err != nil {
		if exitErr, ok := err.(*exec.ExitError); ok {
			exitCode = exitErr.ExitCode()
		} else if ctx.Err() != nil {
			return nil, fmt.Errorf("command timed out")
		} else {
			return nil, err
		}
	}

	return &CommandResult{
		ExitCode: exitCode,
		Stdout:   strings.TrimSpace(stdout.String()),
		Stderr:   strings.TrimSpace(stderr.String()),
		Success:  exitCode == 0,
	}, nil
}

func checkInstanceExists(projectRoot, gcloudDir, projectID, zone, instanceName string) (bool, string) {
	result, err := runGCloudCommand(context.Background(), projectRoot, gcloudDir, []string{
		"compute", "instances", "describe", instanceName,
		"--project", projectID,
		"--zone", zone,
		"--format", "value(status)",
	}, 30)

	if err != nil || result.ExitCode != 0 {
		return false, ""
	}

	return true, strings.TrimSpace(result.Stdout)
}

func startInstance(projectRoot, gcloudDir, projectID, zone, instanceName string) error {
	result, err := runGCloudCommand(context.Background(), projectRoot, gcloudDir, []string{
		"compute", "instances", "start", instanceName,
		"--project", projectID,
		"--zone", zone,
		"--quiet",
	}, 120)

	if err != nil {
		return err
	}
	if result.ExitCode != 0 {
		return fmt.Errorf("start failed: %s", result.Stderr)
	}
	return nil
}

func createInstance(projectRoot, gcloudDir, projectID, zone, instanceName, machineType, networkTag string) error {
	result, err := runGCloudCommand(context.Background(), projectRoot, gcloudDir, []string{
		"compute", "instances", "create", instanceName,
		"--project", projectID,
		"--zone", zone,
		"--machine-type", machineType,
		"--image-family", "debian-12",
		"--image-project", "debian-cloud",
		// 150GB: the source-built image set alone is ~41GB and a rebuild holds
		// old+new images plus build cache simultaneously; 50GB ran out mid-build.
		// pd-balanced: SSD-class latency at ~half pd-ssd cost.
		"--boot-disk-size", "150GB",
		"--boot-disk-type", "pd-balanced",
		"--tags", networkTag,
		"--scopes", "cloud-platform",
		"--quiet",
	}, 180)

	if err != nil {
		return err
	}
	if result.ExitCode != 0 {
		return fmt.Errorf("create failed: %s", result.Stderr)
	}
	return nil
}

func getInstanceIP(projectRoot, gcloudDir, projectID, zone, instanceName string) (string, error) {
	result, err := runGCloudCommand(context.Background(), projectRoot, gcloudDir, []string{
		"compute", "instances", "describe", instanceName,
		"--project", projectID,
		"--zone", zone,
		"--format", "value(networkInterfaces[0].accessConfigs[0].natIP)",
	}, 30)

	if err != nil {
		return "", err
	}
	if result.ExitCode != 0 {
		return "", fmt.Errorf("failed to get IP: %s", result.Stderr)
	}
	return strings.TrimSpace(result.Stdout), nil
}

// buildComposeProfilesEnvCmd returns a remote bash command that idempotently
// sets COMPOSE_PROFILES in /opt/laborforge/docker/.env: it strips any existing
// COMPOSE_PROFILES line and appends the new (shell-quoted) value, atomically
// replacing the file so every other variable is preserved.
func buildComposeProfilesEnvCmd(profiles string) string {
	return fmt.Sprintf(
		"set -euo pipefail; cd /opt/laborforge/docker; touch .env; "+
			"grep -v '^COMPOSE_PROFILES=' .env > .env.lf.tmp || true; "+
			"printf 'COMPOSE_PROFILES=%%s\\n' %s >> .env.lf.tmp; "+
			"mv .env.lf.tmp .env",
		seedcmd.ShellQuote(profiles),
	)
}

// sshLoginUser returns the host operator's username for `gcloud compute ssh`.
// gcloud runs inside the cloud-sdk container as root, so without an explicit
// user `compute ssh` logs in as root@VM — which GCE refuses (publickey denied).
// Using the operator's own username (the account gcloud already authorizes on
// the VM, and which owns the deploy dir) makes the login match a real,
// sudo-capable user. Returns "" when undeterminable, leaving gcloud's default.
func sshLoginUser() string {
	for _, k := range []string{"USER", "USERNAME"} {
		if v := strings.TrimSpace(os.Getenv(k)); v != "" && v != "root" {
			return v
		}
	}
	return ""
}

func runSSHCommand(projectRoot, gcloudDir, projectID, zone, instanceName, command string, timeout int) (*CommandResult, error) {
	target := instanceName
	if u := sshLoginUser(); u != "" {
		target = u + "@" + instanceName
	}
	return runGCloudCommand(context.Background(), projectRoot, gcloudDir, []string{
		"--project", projectID,
		"compute", "ssh", target,
		"--zone", zone,
		"--command", command,
		"--quiet",
	}, timeout)
}

// TryDetectPublicIP attempts to detect the user's public IP
func TryDetectPublicIP() string {
	client := &http.Client{Timeout: 5 * time.Second}
	resp, err := client.Get("https://api.ipify.org")
	if err != nil {
		return ""
	}
	defer resp.Body.Close()

	buf := make([]byte, 64)
	n, _ := resp.Body.Read(buf)
	return strings.TrimSpace(string(buf[:n]))
}

// ZoneToRegion extracts region from zone (e.g., us-central1-a -> us-central1)
func ZoneToRegion(zone string) string {
	parts := strings.Split(zone, "-")
	if len(parts) >= 3 {
		return strings.Join(parts[:len(parts)-1], "-")
	}
	return zone
}

func getStringArg(args map[string]any, key, defaultVal string) string {
	if v, ok := args[key].(string); ok && v != "" {
		return v
	}
	return defaultVal
}

func getBoolArg(args map[string]any, key string, defaultVal bool) bool {
	if v, ok := args[key].(bool); ok {
		return v
	}
	return defaultVal
}

func init() {
	tools.Register(&VMDeployTool{})
	tools.Register(&VMListMachineTypesTool{})
}
