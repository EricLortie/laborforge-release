package rebuildtools

import (
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/tools"
)

// SmartRebuildPlanTool analyzes changes and creates a deployment plan
type SmartRebuildPlanTool struct{}

func (t *SmartRebuildPlanTool) Name() string {
	return "smart_rebuild_plan"
}

func (t *SmartRebuildPlanTool) Description() string {
	return "Analyze git changes and create a smart deployment plan. Dynamically discovers services from docker-compose.yml and infers dependencies from Dockerfiles."
}

func (t *SmartRebuildPlanTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"from_commit": map[string]any{
				"type":        "string",
				"description": "Base commit to compare from. If empty, uses last deployed commit from state file.",
			},
			"force_all": map[string]any{
				"type":        "boolean",
				"description": "Force rebuild all services regardless of changes",
				"default":     false,
			},
			"exclude_services": map[string]any{
				"type":        "array",
				"description": "Services to exclude from the plan",
				"items":       map[string]any{"type": "string"},
			},
			"include_mcp": map[string]any{
				"type":        "boolean",
				"description": "Include MCP servers in the plan (default: true)",
				"default":     true,
			},
		},
		"required": []string{},
	}
}

func (t *SmartRebuildPlanTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category: tools.CategoryDocker,
	}
}

func (t *SmartRebuildPlanTool) Execute(args map[string]any) (*tools.Result, error) {
	projectRoot, err := findProjectRoot()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to find project root: " + err.Error(),
		}, nil
	}

	fromCommit := ""
	if v, ok := args["from_commit"].(string); ok {
		fromCommit = v
	}

	forceAll := false
	if v, ok := args["force_all"].(bool); ok {
		forceAll = v
	}

	includeMCP := true
	if v, ok := args["include_mcp"].(bool); ok {
		includeMCP = v
	}

	var excludeServices []string
	if v, ok := args["exclude_services"].([]any); ok {
		for _, s := range v {
			if str, ok := s.(string); ok {
				excludeServices = append(excludeServices, str)
			}
		}
	}

	// If no from_commit specified, try to load from state
	if fromCommit == "" && !forceAll {
		state, err := LoadDeploymentState(projectRoot)
		if err == nil && state.LastDeployedCommit != "" {
			fromCommit = state.LastDeployedCommit
		}
	}

	// Dynamically discover services
	services, err := DiscoverServices(projectRoot)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to discover services: " + err.Error(),
		}, nil
	}

	plan, err := CreateDeploymentPlanDynamic(projectRoot, services, fromCommit, forceAll, excludeServices, includeMCP)
	if err != nil {
		return &tools.Result{
			Success: false,
			Message: "Failed to create deployment plan",
			Error:   err.Error(),
		}, nil
	}

	// Format output
	var sb strings.Builder
	sb.WriteString("Smart Rebuild Plan\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")

	sb.WriteString(fmt.Sprintf("Services discovered: %d\n", len(services)))
	sb.WriteString(fmt.Sprintf("  Buildable: %d\n", countBuildable(services)))
	sb.WriteString(fmt.Sprintf("  MCP servers: %d\n", countMCP(services)))
	sb.WriteString("\n")

	if plan.FromCommit != "" {
		shortFrom := plan.FromCommit
		if len(shortFrom) > 8 {
			shortFrom = shortFrom[:8]
		}
		sb.WriteString(fmt.Sprintf("From: %s\n", shortFrom))
	} else {
		sb.WriteString("From: (none - full rebuild)\n")
	}

	shortTo := plan.ToCommit
	if len(shortTo) > 8 {
		shortTo = shortTo[:8]
	}
	sb.WriteString(fmt.Sprintf("To:   %s\n", shortTo))
	sb.WriteString(fmt.Sprintf("Reason: %s\n\n", plan.Reason))

	if len(plan.ChangedFiles) > 0 && len(plan.ChangedFiles) <= 20 {
		sb.WriteString("Changed files:\n")
		for _, f := range plan.ChangedFiles {
			sb.WriteString(fmt.Sprintf("  - %s\n", f))
		}
		sb.WriteString("\n")
	} else if len(plan.ChangedFiles) > 20 {
		sb.WriteString(fmt.Sprintf("Changed files: %d (too many to list)\n\n", len(plan.ChangedFiles)))
	}

	sb.WriteString(fmt.Sprintf("BUILD (%d):\n", len(plan.ServicesToBuild)))
	if len(plan.ServicesToBuild) > 0 {
		for _, s := range plan.ServicesToBuild {
			sb.WriteString(fmt.Sprintf("  [BUILD] %s\n", s))
		}
	} else {
		sb.WriteString("  (none)\n")
	}

	sb.WriteString(fmt.Sprintf("\nRESTART (%d):\n", len(plan.ServicesToRestart)))
	if len(plan.ServicesToRestart) > 0 {
		for _, s := range plan.ServicesToRestart {
			sb.WriteString(fmt.Sprintf("  [RESTART] %s\n", s))
		}
	} else {
		sb.WriteString("  (none)\n")
	}

	sb.WriteString(fmt.Sprintf("\nUNCHANGED (%d):\n", len(plan.ServicesUnchanged)))
	if len(plan.ServicesUnchanged) > 0 && len(plan.ServicesUnchanged) <= 10 {
		for _, s := range plan.ServicesUnchanged {
			sb.WriteString(fmt.Sprintf("  [SKIP] %s\n", s))
		}
	} else if len(plan.ServicesUnchanged) > 10 {
		sb.WriteString(fmt.Sprintf("  (%d services unchanged)\n", len(plan.ServicesUnchanged)))
	} else {
		sb.WriteString("  (none)\n")
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data: map[string]any{
			"plan":                plan,
			"build_count":         len(plan.ServicesToBuild),
			"restart_count":       len(plan.ServicesToRestart),
			"unchanged_count":     len(plan.ServicesUnchanged),
			"changed_files_count": len(plan.ChangedFiles),
			"total_services":      len(services),
		},
	}, nil
}

// CreateDeploymentPlanDynamic creates a plan using dynamically discovered services
func CreateDeploymentPlanDynamic(projectRoot string, services map[string]*DynamicServiceDef, fromCommit string, forceAll bool, excludeServices []string, includeMCP bool) (*DeploymentPlan, error) {
	plan := &DeploymentPlan{
		FromCommit: fromCommit,
	}

	// Get current commit
	currentCommit, err := GetCurrentCommit(projectRoot)
	if err != nil {
		currentCommit = "HEAD"
	}
	plan.ToCommit = currentCommit

	excludeSet := make(map[string]bool)
	for _, s := range excludeServices {
		excludeSet[s] = true
	}

	// Filter out MCP if not included
	if !includeMCP {
		for name, def := range services {
			if def.IsMCP {
				excludeSet[name] = true
			}
		}
	}

	if forceAll || fromCommit == "" {
		plan.Reason = "Full rebuild (no previous commit or force_all=true)"
		for serviceName, def := range services {
			// ExternalContext services (sibling-repo builds like liminal-mcp's
			// ../hovergame) are never built by laborforge's own rebuild — their
			// owning repo / the launch up-step builds them when their tenant is
			// seeded. Treat them like data stores: leave them untouched.
			if def.IsDataStore || excludeSet[serviceName] || def.ExternalContext {
				plan.ServicesUnchanged = append(plan.ServicesUnchanged, serviceName)
			} else if def.IsBuildable {
				plan.ServicesToBuild = append(plan.ServicesToBuild, serviceName)
			} else {
				plan.ServicesToRestart = append(plan.ServicesToRestart, serviceName)
			}
		}
	} else {
		changedFiles, err := GetChangedFiles(projectRoot, fromCommit, "HEAD")
		if err != nil {
			return nil, err
		}
		plan.ChangedFiles = changedFiles

		if len(changedFiles) == 0 {
			plan.Reason = "No files changed"
			for serviceName := range services {
				plan.ServicesUnchanged = append(plan.ServicesUnchanged, serviceName)
			}
		} else {
			plan.Reason = formatFilesChanged(len(changedFiles))

			toBuild, toRestart := GetAffectedServicesDynamic(services, changedFiles)

			for serviceName, def := range services {
				if def.IsDataStore || excludeSet[serviceName] || def.ExternalContext {
					plan.ServicesUnchanged = append(plan.ServicesUnchanged, serviceName)
				} else if toBuild[serviceName] {
					plan.ServicesToBuild = append(plan.ServicesToBuild, serviceName)
				} else if toRestart[serviceName] {
					plan.ServicesToRestart = append(plan.ServicesToRestart, serviceName)
				} else {
					plan.ServicesUnchanged = append(plan.ServicesUnchanged, serviceName)
				}
			}
		}
	}

	// Sort by priority
	sortByPriorityDynamic := func(serviceNames []string) {
		sort.Slice(serviceNames, func(i, j int) bool {
			pi, pj := 50, 50
			if s, ok := services[serviceNames[i]]; ok {
				pi = s.Priority
			}
			if s, ok := services[serviceNames[j]]; ok {
				pj = s.Priority
			}
			return pi < pj
		})
	}

	sortByPriorityDynamic(plan.ServicesToBuild)
	sortByPriorityDynamic(plan.ServicesToRestart)
	sort.Strings(plan.ServicesUnchanged)

	return plan, nil
}

func countBuildable(services map[string]*DynamicServiceDef) int {
	count := 0
	for _, def := range services {
		if def.IsBuildable && !def.IsDataStore {
			count++
		}
	}
	return count
}

func countMCP(services map[string]*DynamicServiceDef) int {
	count := 0
	for _, def := range services {
		if def.IsMCP {
			count++
		}
	}
	return count
}

// SmartRebuildStatusTool shows current deployment state
type SmartRebuildStatusTool struct{}

func (t *SmartRebuildStatusTool) Name() string {
	return "smart_rebuild_status"
}

func (t *SmartRebuildStatusTool) Description() string {
	return "Show current deployment state including last deployed commit, discovered services, and version info."
}

func (t *SmartRebuildStatusTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
		"required":   []string{},
	}
}

func (t *SmartRebuildStatusTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category: tools.CategoryDocker,
	}
}

func (t *SmartRebuildStatusTool) Execute(args map[string]any) (*tools.Result, error) {
	projectRoot, err := findProjectRoot()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to find project root: " + err.Error(),
		}, nil
	}

	state, err := LoadDeploymentState(projectRoot)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to load deployment state: " + err.Error(),
		}, nil
	}

	currentCommit, _ := GetCurrentCommitShort(projectRoot)
	currentBranch, _ := GetCurrentBranch(projectRoot)

	// Discover services
	services, _ := DiscoverServices(projectRoot)

	var sb strings.Builder
	sb.WriteString("Deployment State\n")
	sb.WriteString(strings.Repeat("=", 40) + "\n\n")

	sb.WriteString(fmt.Sprintf("Branch:         %s\n", currentBranch))
	sb.WriteString(fmt.Sprintf("Current commit: %s\n", currentCommit))
	if state.LastDeployedCommit != "" {
		lastShort := state.LastDeployedCommit
		if len(lastShort) > 8 {
			lastShort = lastShort[:8]
		}
		sb.WriteString(fmt.Sprintf("Last deployed:  %s\n", lastShort))
	} else {
		sb.WriteString("Last deployed:  (none)\n")
	}

	if state.LastDeployTime != "" {
		sb.WriteString(fmt.Sprintf("Deploy time:    %s\n", state.LastDeployTime))
	}

	if services != nil {
		sb.WriteString(fmt.Sprintf("\nDiscovered services: %d\n", len(services)))
		sb.WriteString(fmt.Sprintf("  Buildable: %d\n", countBuildable(services)))
		sb.WriteString(fmt.Sprintf("  MCP servers: %d\n", countMCP(services)))
	}

	if len(state.ServiceVersions) > 0 {
		sb.WriteString("\nService versions:\n")
		for service, version := range state.ServiceVersions {
			shortVersion := version
			if len(shortVersion) > 8 {
				shortVersion = shortVersion[:8]
			}
			sb.WriteString(fmt.Sprintf("  %s: %s\n", service, shortVersion))
		}
	}

	// Check if rebuild is needed
	if state.LastDeployedCommit != "" && currentCommit != "" {
		fullCurrent, _ := GetCurrentCommit(projectRoot)
		if state.LastDeployedCommit != fullCurrent {
			sb.WriteString("\n⚠️  Current commit differs from last deployed - rebuild may be needed\n")

			// Show what changed
			changedFiles, _ := GetChangedFiles(projectRoot, state.LastDeployedCommit, "HEAD")
			if len(changedFiles) > 0 {
				sb.WriteString(fmt.Sprintf("   %d files changed since last deploy\n", len(changedFiles)))
			}
		} else {
			sb.WriteString("\n✓ Current commit matches last deployed\n")
		}
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data: map[string]any{
			"state":          state,
			"current_commit": currentCommit,
			"current_branch": currentBranch,
			"total_services": len(services),
		},
	}, nil
}

// SmartRebuildMarkDeployedTool marks the current commit as deployed
type SmartRebuildMarkDeployedTool struct{}

func (t *SmartRebuildMarkDeployedTool) Name() string {
	return "smart_rebuild_mark_deployed"
}

func (t *SmartRebuildMarkDeployedTool) Description() string {
	return "Mark the current commit as deployed. Updates deployment state for future smart rebuild comparisons."
}

func (t *SmartRebuildMarkDeployedTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"services": map[string]any{
				"type":        "array",
				"description": "Services that were deployed (optional, for tracking)",
				"items":       map[string]any{"type": "string"},
			},
		},
		"required": []string{},
	}
}

func (t *SmartRebuildMarkDeployedTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category: tools.CategoryDocker,
	}
}

func (t *SmartRebuildMarkDeployedTool) Execute(args map[string]any) (*tools.Result, error) {
	projectRoot, err := findProjectRoot()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to find project root: " + err.Error(),
		}, nil
	}

	currentCommit, err := GetCurrentCommit(projectRoot)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to get current commit: " + err.Error(),
		}, nil
	}

	state, _ := LoadDeploymentState(projectRoot)
	state.LastDeployedCommit = currentCommit
	state.LastDeployTime = time.Now().UTC().Format(time.RFC3339)

	// Track service versions if provided
	if services, ok := args["services"].([]any); ok {
		if state.ServiceVersions == nil {
			state.ServiceVersions = make(map[string]string)
		}
		for _, s := range services {
			if str, ok := s.(string); ok {
				state.ServiceVersions[str] = currentCommit
			}
		}
	}

	if err := SaveDeploymentState(projectRoot, state); err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to save deployment state: " + err.Error(),
		}, nil
	}

	shortCommit := currentCommit
	if len(shortCommit) > 8 {
		shortCommit = shortCommit[:8]
	}

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("Marked commit %s as deployed at %s", shortCommit, state.LastDeployTime),
		Data: map[string]any{
			"commit":    currentCommit,
			"timestamp": state.LastDeployTime,
		},
	}, nil
}

// AnalyzeUncommittedTool analyzes uncommitted changes
type AnalyzeUncommittedTool struct{}

func (t *AnalyzeUncommittedTool) Name() string {
	return "smart_rebuild_uncommitted"
}

func (t *AnalyzeUncommittedTool) Description() string {
	return "Analyze uncommitted changes to see which services would need rebuilding. Useful for preview before committing."
}

func (t *AnalyzeUncommittedTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
		"required":   []string{},
	}
}

func (t *AnalyzeUncommittedTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category: tools.CategoryDocker,
	}
}

func (t *AnalyzeUncommittedTool) Execute(args map[string]any) (*tools.Result, error) {
	projectRoot, err := findProjectRoot()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to find project root: " + err.Error(),
		}, nil
	}

	// Discover services dynamically
	services, err := DiscoverServices(projectRoot)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to discover services: " + err.Error(),
		}, nil
	}

	changedFiles, err := GetUncommittedChanges(projectRoot)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to get uncommitted changes: " + err.Error(),
		}, nil
	}

	var sb strings.Builder
	sb.WriteString("Uncommitted Changes Analysis\n")
	sb.WriteString(strings.Repeat("=", 40) + "\n\n")

	if len(changedFiles) == 0 {
		sb.WriteString("No uncommitted changes detected.\n")
		return &tools.Result{
			Success: true,
			Message: sb.String(),
			Data: map[string]any{
				"changed_files": 0,
				"build_count":   0,
				"restart_count": 0,
			},
		}, nil
	}

	sb.WriteString(fmt.Sprintf("Changed files (%d):\n", len(changedFiles)))
	for _, f := range changedFiles {
		sb.WriteString(fmt.Sprintf("  - %s\n", f))
	}
	sb.WriteString("\n")

	toBuild, toRestart := GetAffectedServicesDynamic(services, changedFiles)

	if len(toBuild) > 0 {
		sb.WriteString(fmt.Sprintf("Services needing BUILD (%d):\n", len(toBuild)))
		for s := range toBuild {
			sb.WriteString(fmt.Sprintf("  - %s\n", s))
		}
		sb.WriteString("\n")
	}

	if len(toRestart) > 0 {
		sb.WriteString(fmt.Sprintf("Services needing RESTART (%d):\n", len(toRestart)))
		for s := range toRestart {
			sb.WriteString(fmt.Sprintf("  - %s\n", s))
		}
		sb.WriteString("\n")
	}

	if len(toBuild) == 0 && len(toRestart) == 0 {
		sb.WriteString("No services affected by these changes.\n")
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data: map[string]any{
			"changed_files":    changedFiles,
			"build_services":   mapToSlice(toBuild),
			"restart_services": mapToSlice(toRestart),
		},
	}, nil
}

func mapToSlice(m map[string]bool) []string {
	result := make([]string, 0, len(m))
	for k := range m {
		result = append(result, k)
	}
	return result
}

// ServiceDependenciesTool shows service dependency information
type ServiceDependenciesTool struct{}

func (t *ServiceDependenciesTool) Name() string {
	return "smart_rebuild_services"
}

func (t *ServiceDependenciesTool) Description() string {
	return "List all discovered services and their file dependencies. Dynamically reads from docker-compose.yml."
}

func (t *ServiceDependenciesTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"service": map[string]any{
				"type":        "string",
				"description": "Show details for a specific service (optional)",
			},
		},
		"required": []string{},
	}
}

func (t *ServiceDependenciesTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category: tools.CategoryDocker,
	}
}

func (t *ServiceDependenciesTool) Execute(args map[string]any) (*tools.Result, error) {
	projectRoot, err := findProjectRoot()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to find project root: " + err.Error(),
		}, nil
	}

	services, err := DiscoverServices(projectRoot)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to discover services: " + err.Error(),
		}, nil
	}

	specificService := ""
	if v, ok := args["service"].(string); ok {
		specificService = v
	}

	var sb strings.Builder

	if specificService != "" {
		// Show details for specific service
		svc, ok := services[specificService]
		if !ok {
			return &tools.Result{
				Success: false,
				Error:   fmt.Sprintf("Service '%s' not found", specificService),
			}, nil
		}

		sb.WriteString(fmt.Sprintf("Service: %s\n", svc.Name))
		sb.WriteString(strings.Repeat("=", 40) + "\n\n")
		sb.WriteString(fmt.Sprintf("Buildable:  %v\n", svc.IsBuildable))
		sb.WriteString(fmt.Sprintf("MCP Server: %v\n", svc.IsMCP))
		sb.WriteString(fmt.Sprintf("Data Store: %v\n", svc.IsDataStore))
		sb.WriteString(fmt.Sprintf("Priority:   %d\n", svc.Priority))

		if svc.Build != nil {
			sb.WriteString(fmt.Sprintf("\nBuild context: %s\n", svc.Build.Context))
			if svc.Build.Dockerfile != "" {
				sb.WriteString(fmt.Sprintf("Dockerfile:    %s\n", svc.Build.Dockerfile))
			}
		}

		if len(svc.DependsOnPaths) > 0 {
			sb.WriteString("\nFile dependencies (inferred from Dockerfile):\n")
			for _, p := range svc.DependsOnPaths {
				sb.WriteString(fmt.Sprintf("  - %s\n", p))
			}
		}

		if len(svc.DependsOn) > 0 {
			sb.WriteString("\nDepends on services:\n")
			for _, s := range svc.DependsOn {
				sb.WriteString(fmt.Sprintf("  - %s\n", s))
			}
		}

		return &tools.Result{
			Success: true,
			Message: sb.String(),
			Data:    svc,
		}, nil
	}

	// List all services
	sb.WriteString("Discovered Services\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")

	// Group by type
	var buildable, mcpServices, dataStores, other []string
	for name, svc := range services {
		if svc.IsDataStore {
			dataStores = append(dataStores, name)
		} else if svc.IsMCP {
			mcpServices = append(mcpServices, name)
		} else if svc.IsBuildable {
			buildable = append(buildable, name)
		} else {
			other = append(other, name)
		}
	}

	sort.Strings(buildable)
	sort.Strings(mcpServices)
	sort.Strings(dataStores)
	sort.Strings(other)

	sb.WriteString(fmt.Sprintf("Core buildable services (%d):\n", len(buildable)))
	for _, name := range buildable {
		svc := services[name]
		deps := ""
		if len(svc.DependsOnPaths) > 0 {
			deps = fmt.Sprintf(" (%d path patterns)", len(svc.DependsOnPaths))
		}
		sb.WriteString(fmt.Sprintf("  [%d] %s%s\n", svc.Priority, name, deps))
	}

	sb.WriteString(fmt.Sprintf("\nMCP servers (%d):\n", len(mcpServices)))
	for _, name := range mcpServices {
		svc := services[name]
		sb.WriteString(fmt.Sprintf("  [%d] %s\n", svc.Priority, name))
	}

	sb.WriteString(fmt.Sprintf("\nData stores (%d, never rebuilt):\n", len(dataStores)))
	for _, name := range dataStores {
		sb.WriteString(fmt.Sprintf("  - %s\n", name))
	}

	if len(other) > 0 {
		sb.WriteString(fmt.Sprintf("\nOther services (%d):\n", len(other)))
		for _, name := range other {
			svc := services[name]
			sb.WriteString(fmt.Sprintf("  [%d] %s\n", svc.Priority, name))
		}
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data: map[string]any{
			"total_services": len(services),
			"buildable":      len(buildable),
			"mcp_servers":    len(mcpServices),
			"data_stores":    len(dataStores),
			"other":          len(other),
		},
	}, nil
}

// Helper to find project root
func findProjectRoot() (string, error) {
	cwd, err := os.Getwd()
	if err != nil {
		return "", err
	}

	// Look for docker-compose.yml or .git
	dir := cwd
	for {
		if _, err := os.Stat(filepath.Join(dir, "docker", "docker-compose.yml")); err == nil {
			return dir, nil
		}
		if _, err := os.Stat(filepath.Join(dir, "docker", "docker-compose.dev.yml")); err == nil {
			return dir, nil
		}
		if _, err := os.Stat(filepath.Join(dir, ".git")); err == nil {
			return dir, nil
		}

		parent := filepath.Dir(dir)
		if parent == dir {
			break
		}
		dir = parent
	}

	return cwd, nil
}

func init() {
	tools.Register(&SmartRebuildPlanTool{})
	tools.Register(&SmartRebuildStatusTool{})
	tools.Register(&SmartRebuildMarkDeployedTool{})
	tools.Register(&AnalyzeUncommittedTool{})
	tools.Register(&ServiceDependenciesTool{})
}
