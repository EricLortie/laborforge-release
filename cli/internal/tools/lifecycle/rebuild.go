package lifecycle

import (
	"fmt"
	"os"
	"os/exec"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/tools"
)

// RebuildTool rebuilds containers (smart or full)
type RebuildTool struct{}

func (t *RebuildTool) Name() string { return "rebuild" }

func (t *RebuildTool) Description() string {
	return "Rebuild LaborForge containers. Can do smart rebuild (only changed services) or full rebuild."
}

func (t *RebuildTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"service": map[string]any{
				"type":        "string",
				"description": "Specific service to rebuild (api, frontend, worker). Leave empty for default set.",
			},
			"no_cache": map[string]any{
				"type":        "boolean",
				"description": "Force rebuild without using cache (default: false)",
				"default":     false,
			},
			"full": map[string]any{
				"type":        "boolean",
				"description": "Rebuild ALL services including MCP servers (default: false)",
				"default":     false,
			},
			"skip_mcp_recovery": map[string]any{
				"type":        "boolean",
				"description": "Skip automatic MCP server restart after rebuild (default: false)",
				"default":     false,
			},
		},
	}
}

func (t *RebuildTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryLifecycle,
		RequiresDocker: true,
	}
}

func (t *RebuildTool) Execute(args map[string]any) (*tools.Result, error) {
	service, _ := args["service"].(string)
	noCache, _ := args["no_cache"].(bool)
	fullRebuild, _ := args["full"].(bool)
	skipMCPRecovery, _ := args["skip_mcp_recovery"].(bool)

	composeFile := findComposeFile()
	if composeFile == "" {
		return &tools.Result{
			Success: false,
			Error:   "Could not find docker-compose file",
		}, nil
	}

	useV2 := dockerComposeV2Exists()

	// STEP 1: Track which MCP servers are currently running BEFORE rebuild
	// This ensures we restore the same set of MCP servers that were active
	var runningMCP []string
	var err error
	if !skipMCPRecovery && !fullRebuild {
		runningMCP, err = getRunningMCPServers()
		if err != nil {
			fmt.Printf("Warning: Could not get running MCP servers: %v\n", err)
		} else if len(runningMCP) > 0 {
			fmt.Printf("Tracking %d running MCP servers for recovery: %s\n", len(runningMCP), strings.Join(runningMCP, ", "))
		}
	}

	// Determine which services to rebuild
	var services []string
	if service != "" {
		// Specific service requested
		services = []string{service}
	} else if fullRebuild {
		// Full rebuild: core services + all MCP servers + other buildable services
		services = []string{
			"api", "frontend", "worker", "worker-low", "celery-beat",
			"nginx", "livekit-agents", "voice",
		}
		// Add all MCP servers
		services = append(services, AllMCPServiceNames()...)
		// Add infrastructure gateways (mcp-runtime) — buildable but absent from
		// the manifest registry, so AllMCPServiceNames() never lists them.
		services = append(services, InfraGatewayServices()...)
	} else {
		// Default: just core application services
		services = []string{"api", "frontend", "worker", "worker-low", "celery-beat"}
	}

	// Sibling-repo MCP integrations (e.g. liminal-mcp builds from ../hovergame)
	// build from a repo laborforge doesn't own; `docker compose build` against
	// them fails (missing context, or unrelated base-image registry flakes).
	// They're built by their own repo's tooling and by the launch up-step when
	// their tenant ecosystem is seeded — never by laborforge's bulk rebuild. An
	// explicit single-service request (service != "") is honored as-is.
	if service == "" {
		services = excludeSiblingRepoBuilds(services)
	}

	fmt.Printf("Rebuilding %d services: %s\n", len(services), strings.Join(services, ", "))

	// STEP 2: Build the services
	cmdArgs := []string{}
	if useV2 {
		cmdArgs = append(cmdArgs, "compose")
	}
	cmdArgs = append(cmdArgs, "-f", composeFile, "build", "--parallel")

	if noCache {
		cmdArgs = append(cmdArgs, "--no-cache")
	}

	// Add services to build
	cmdArgs = append(cmdArgs, services...)

	// Run build
	var cmd *exec.Cmd
	if useV2 {
		cmd = executil.Command("docker", cmdArgs...)
	} else {
		cmd = executil.Command("docker-compose", cmdArgs...)
	}
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr

	if err := cmd.Run(); err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Build failed: " + err.Error(),
		}, nil
	}

	// STEP 3: Start the core services that were rebuilt (not all services!)
	// This avoids starting MCP servers that weren't running before
	fmt.Println("\nStarting rebuilt services...")

	// Core non-MCP services to always start.
	//
	// phoenix is included so the OTLP receiver is healthy whenever the API is
	// rebuilt — otherwise spans get exported into the void and the UI at
	// http://localhost:17006 is mysteriously empty. The arizephoenix image
	// itself isn't rebuilt by `docker compose build` (it's pulled, not built),
	// so listing it here is purely about the `up -d` step bringing it back.
	coreServices := []string{"api", "frontend", "worker", "worker-low", "celery-beat", "phoenix"}
	if fullRebuild {
		// For full rebuild, also include voice/livekit services
		coreServices = append(coreServices, "nginx", "livekit", "livekit-agents", "voice")
		// …and the infrastructure gateways we just rebuilt (mcp-runtime), so the
		// stdio MCP gateway is healthy again after a full rebuild.
		coreServices = append(coreServices, InfraGatewayServices()...)
	}

	restartArgs := []string{}
	if useV2 {
		restartArgs = append(restartArgs, "compose")
	}
	restartArgs = append(restartArgs, "-f", composeFile, "up", "-d", "--no-deps")
	restartArgs = append(restartArgs, coreServices...)

	if useV2 {
		cmd = executil.Command("docker", restartArgs...)
	} else {
		cmd = executil.Command("docker-compose", restartArgs...)
	}
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr

	if err := cmd.Run(); err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to start core services: " + err.Error(),
		}, nil
	}

	// STEP 4: Wait for API to be healthy before restarting MCP servers
	fmt.Println("Waiting for API to become healthy...")
	if !waitForContainers(60) {
		fmt.Println("Warning: API may not be fully ready")
	}

	// STEP 5: Restart MCP servers that were running before rebuild
	var mcpRecoveryResult map[string]any
	if !skipMCPRecovery && len(runningMCP) > 0 {
		fmt.Printf("\nRestarting %d MCP servers...\n", len(runningMCP))

		if err := restartMCPServers(composeFile, runningMCP); err != nil {
			fmt.Printf("Warning: Failed to restart some MCP servers: %v\n", err)
		}

		// STEP 6: Wait for MCP servers to become healthy
		fmt.Println("Waiting for MCP servers to become healthy...")
		healthy, unhealthy := waitForMCPHealth(runningMCP, 60)

		mcpRecoveryResult = map[string]any{
			"tracked":   runningMCP,
			"healthy":   healthy,
			"unhealthy": unhealthy,
		}

		if len(unhealthy) > 0 {
			fmt.Printf("Warning: %d MCP servers did not become healthy: %s\n", len(unhealthy), strings.Join(unhealthy, ", "))
		} else {
			fmt.Printf("All %d MCP servers recovered successfully\n", len(healthy))
		}
	} else if fullRebuild {
		// For full rebuild, start all MCP servers
		fmt.Println("\nStarting all MCP servers (full rebuild)...")
		allMCP := AllMCPServiceNames()
		if err := restartMCPServers(composeFile, allMCP); err != nil {
			fmt.Printf("Warning: Failed to start MCP servers: %v\n", err)
		}
		mcpRecoveryResult = map[string]any{
			"tracked": allMCP,
			"mode":    "full_rebuild",
		}
	}

	resultData := map[string]any{
		"services_rebuilt": services,
		"no_cache":         noCache,
		"full":             fullRebuild,
	}
	if mcpRecoveryResult != nil {
		resultData["mcp_recovery"] = mcpRecoveryResult
	}

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("Rebuilt %d services with MCP recovery", len(services)),
		Data:    resultData,
	}, nil
}

// RestartTool restarts specific services
type RestartTool struct{}

func (t *RestartTool) Name() string { return "restart" }

func (t *RestartTool) Description() string {
	return "Restart LaborForge services without rebuilding. Includes MCP server recovery."
}

func (t *RestartTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"service": map[string]any{
				"type":        "string",
				"description": "Specific service to restart (api, frontend, worker, etc.). Leave empty for core services.",
			},
			"include_mcp": map[string]any{
				"type":        "boolean",
				"description": "Also restart all currently running MCP servers (default: false)",
				"default":     false,
			},
			"mcp_only": map[string]any{
				"type":        "boolean",
				"description": "Only restart MCP servers, not core services (default: false)",
				"default":     false,
			},
		},
	}
}

func (t *RestartTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryLifecycle,
		RequiresDocker: true,
	}
}

func (t *RestartTool) Execute(args map[string]any) (*tools.Result, error) {
	service, _ := args["service"].(string)
	includeMCP, _ := args["include_mcp"].(bool)
	mcpOnly, _ := args["mcp_only"].(bool)

	composeFile := findComposeFile()
	if composeFile == "" {
		return &tools.Result{
			Success: false,
			Error:   "Could not find docker-compose file",
		}, nil
	}

	useV2 := dockerComposeV2Exists()
	var restartedServices []string
	var mcpResult map[string]any

	// Handle MCP-only restart
	if mcpOnly {
		runningMCP, err := getRunningMCPServers()
		if err != nil {
			return &tools.Result{
				Success: false,
				Error:   "Failed to get running MCP servers: " + err.Error(),
			}, nil
		}

		if len(runningMCP) == 0 {
			return &tools.Result{
				Success: true,
				Message: "No MCP servers currently running",
				Data:    map[string]any{"mcp_servers": []string{}},
			}, nil
		}

		fmt.Printf("Restarting %d MCP servers: %s\n", len(runningMCP), strings.Join(runningMCP, ", "))
		if err := restartMCPServers(composeFile, runningMCP); err != nil {
			return &tools.Result{
				Success: false,
				Error:   "Failed to restart MCP servers: " + err.Error(),
			}, nil
		}

		// Wait for health
		fmt.Println("Waiting for MCP servers to become healthy...")
		healthy, unhealthy := waitForMCPHealth(runningMCP, 60)

		return &tools.Result{
			Success: len(unhealthy) == 0,
			Message: fmt.Sprintf("Restarted %d MCP servers (%d healthy, %d unhealthy)", len(runningMCP), len(healthy), len(unhealthy)),
			Data: map[string]any{
				"mcp_servers": runningMCP,
				"healthy":     healthy,
				"unhealthy":   unhealthy,
			},
		}, nil
	}

	// Restart core services
	if service != "" {
		// Specific service
		restartedServices = []string{service}
	} else {
		// Default: core services
		restartedServices = []string{"api", "worker", "worker-low", "celery-beat"}
	}

	cmdArgs := []string{}
	if useV2 {
		cmdArgs = append(cmdArgs, "compose")
	}
	cmdArgs = append(cmdArgs, "-f", composeFile, "restart")
	cmdArgs = append(cmdArgs, restartedServices...)

	var cmd *exec.Cmd
	if useV2 {
		cmd = executil.Command("docker", cmdArgs...)
	} else {
		cmd = executil.Command("docker-compose", cmdArgs...)
	}
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr

	if err := cmd.Run(); err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Restart failed: " + err.Error(),
		}, nil
	}

	// Handle MCP recovery if requested
	if includeMCP {
		runningMCP, err := getRunningMCPServers()
		if err != nil {
			fmt.Printf("Warning: Could not get running MCP servers: %v\n", err)
		} else if len(runningMCP) > 0 {
			fmt.Printf("\nRestarting %d MCP servers...\n", len(runningMCP))

			// Wait for API to be ready first
			fmt.Println("Waiting for API to be ready...")
			waitForContainers(30)

			if err := restartMCPServers(composeFile, runningMCP); err != nil {
				fmt.Printf("Warning: Failed to restart MCP servers: %v\n", err)
			}

			fmt.Println("Waiting for MCP servers to become healthy...")
			healthy, unhealthy := waitForMCPHealth(runningMCP, 60)

			mcpResult = map[string]any{
				"restarted": runningMCP,
				"healthy":   healthy,
				"unhealthy": unhealthy,
			}
		}
	}

	target := strings.Join(restartedServices, ", ")
	resultData := map[string]any{
		"services": restartedServices,
	}
	if mcpResult != nil {
		resultData["mcp"] = mcpResult
	}

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("Restarted %s", target),
		Data:    resultData,
	}, nil
}
