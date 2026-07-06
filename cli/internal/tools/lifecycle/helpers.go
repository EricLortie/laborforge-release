// Package lifecycle provides platform lifecycle management tools for the LaborForge CLI.
package lifecycle

import (
	"bufio"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"time"

	"github.com/laborforge/cli/internal/executil"
)

// ContainerPrefix is the default prefix for LaborForge container names.
// This matches the docker compose project name pattern.
const ContainerPrefix = "laborforge-dev-"

// ContainerPrefixProd is the prefix for production container names.
const ContainerPrefixProd = "laborforge-"

// GetContainerPrefix returns the appropriate container prefix based on the compose file.
// If composeFile is empty or cannot determine, returns the dev prefix.
func GetContainerPrefix(composeFile string) string {
	if composeFile == "" {
		return ContainerPrefix
	}

	// Check if it's the production compose file
	if strings.HasSuffix(composeFile, "docker-compose.yml") &&
		!strings.Contains(composeFile, ".dev.") {
		// Could be prod - read the file to check project name
		content, err := os.ReadFile(composeFile)
		if err == nil {
			// Look for "name: laborforge" (prod) vs "name: laborforge-dev"
			nameRegex := regexp.MustCompile(`(?m)^name:\s*(\S+)`)
			matches := nameRegex.FindSubmatch(content)
			if len(matches) > 1 {
				projectName := string(matches[1])
				if projectName == "laborforge" {
					return ContainerPrefixProd
				} else if projectName == "laborforge-dev" {
					return ContainerPrefix
				}
				// Custom project name - append dash
				return projectName + "-"
			}
		}
	}

	return ContainerPrefix
}

// GetContainerName returns the full container name for a service given the compose file.
func GetContainerName(composeFile, serviceName string) string {
	prefix := GetContainerPrefix(composeFile)
	return fmt.Sprintf("%s%s-1", prefix, serviceName)
}

// dockerComposeV2Exists checks if docker compose v2 is available
func dockerComposeV2Exists() bool {
	cmd := executil.Command("docker", "compose", "version")
	return cmd.Run() == nil
}

// findComposeFile looks for docker-compose file in common locations
// Priority: dev compose file first for local development
// Searches up parent directories to handle running from subdirectories like cli/
func findComposeFile() string {
	candidates := []string{
		"docker/docker-compose.dev.yml",
		"docker/docker-compose.yml",
		"docker-compose.dev.yml",
		"docker-compose.yml",
	}

	// Get current working directory
	cwd, err := os.Getwd()
	if err != nil {
		return ""
	}

	// Search current directory and up to 5 parent directories
	dir := cwd
	for i := 0; i < 6; i++ {
		for _, candidate := range candidates {
			testPath := filepath.Join(dir, candidate)
			if _, err := os.Stat(testPath); err == nil {
				absPath, _ := filepath.Abs(testPath)
				return absPath
			}
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			break // Reached root
		}
		dir = parent
	}

	return ""
}

// waitForContainers waits for containers to be ready
func waitForContainers(timeoutSeconds int) bool {
	containerName := ContainerPrefix + "api-1"
	for i := 0; i < timeoutSeconds; i++ {
		cmd := executil.Command("docker", "exec", containerName, "echo", "ready")
		if cmd.Run() == nil {
			return true
		}
		time.Sleep(time.Second)
	}
	return false
}

// getRunningMCPServers returns a list of currently running MCP server container names
func getRunningMCPServers() ([]string, error) {
	// Get all running containers with names matching mcp-*
	cmd := executil.Command("docker", "ps", "--filter", "name="+ContainerPrefix+"mcp-", "--format", "{{.Names}}")
	output, err := cmd.Output()
	if err != nil {
		return nil, fmt.Errorf("failed to list running containers: %w", err)
	}

	var running []string
	scanner := bufio.NewScanner(strings.NewReader(string(output)))
	for scanner.Scan() {
		name := strings.TrimSpace(scanner.Text())
		if name != "" {
			// Extract service name from container name (e.g., "laborforge-dev-mcp-admin-1" -> "mcp-admin")
			serviceName := extractMCPServiceName(name)
			if serviceName != "" {
				running = append(running, serviceName)
			}
		}
	}

	return running, nil
}

// extractMCPServiceName extracts the MCP service name from a container name
// e.g., "laborforge-dev-mcp-admin-1" -> "mcp-admin"
// e.g., "laborforge-mcp-admin-1" -> "mcp-admin" (prod)
func extractMCPServiceName(containerName string) string {
	// Remove prefix (try dev first, then prod)
	name := containerName
	if strings.HasPrefix(name, ContainerPrefix) {
		name = strings.TrimPrefix(name, ContainerPrefix)
	} else if strings.HasPrefix(name, ContainerPrefixProd) {
		name = strings.TrimPrefix(name, ContainerPrefixProd)
	}

	// Remove trailing instance number (e.g., "-1")
	if idx := strings.LastIndex(name, "-"); idx > 0 {
		// Check if the part after the last dash is a number
		suffix := name[idx+1:]
		if len(suffix) > 0 && suffix[0] >= '0' && suffix[0] <= '9' {
			name = name[:idx]
		}
	}
	// Only return if it's an MCP service
	if strings.HasPrefix(name, "mcp-") {
		return name
	}
	return ""
}

// restartMCPServers restarts the specified MCP servers using docker compose
func restartMCPServers(composeFile string, servers []string) error {
	if len(servers) == 0 {
		return nil
	}

	useV2 := dockerComposeV2Exists()

	// Build the command to restart services
	cmdArgs := []string{}
	if useV2 {
		cmdArgs = append(cmdArgs, "compose")
	}
	cmdArgs = append(cmdArgs, "-f", composeFile, "up", "-d", "--force-recreate")
	cmdArgs = append(cmdArgs, servers...)

	var cmd *exec.Cmd
	if useV2 {
		cmd = executil.Command("docker", cmdArgs...)
	} else {
		cmd = executil.Command("docker-compose", cmdArgs...)
	}
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr

	return cmd.Run()
}

// waitForMCPHealth waits for MCP servers to become healthy using concurrent checks
func waitForMCPHealth(servers []string, timeoutSeconds int) (healthy []string, unhealthy []string) {
	if len(servers) == 0 {
		return nil, nil
	}

	deadline := time.Now().Add(time.Duration(timeoutSeconds) * time.Second)

	// Track which servers are still pending (protected by mutex)
	var mu sync.Mutex
	pending := make(map[string]bool)
	for _, s := range servers {
		pending[s] = true
	}

	for time.Now().Before(deadline) && len(pending) > 0 {
		// Check all pending servers concurrently
		var wg sync.WaitGroup
		serverList := make([]string, 0, len(pending))
		mu.Lock()
		for s := range pending {
			serverList = append(serverList, s)
		}
		mu.Unlock()

		for _, server := range serverList {
			wg.Add(1)
			go func(srv string) {
				defer wg.Done()
				containerName := fmt.Sprintf("%s%s-1", ContainerPrefix, srv)
				if isContainerHealthy(containerName) {
					mu.Lock()
					if pending[srv] { // Double-check still pending
						healthy = append(healthy, srv)
						delete(pending, srv)
					}
					mu.Unlock()
				}
			}(server)
		}
		wg.Wait()

		mu.Lock()
		stillPending := len(pending)
		mu.Unlock()

		if stillPending > 0 {
			time.Sleep(2 * time.Second)
		}
	}

	// Any remaining pending servers are unhealthy
	mu.Lock()
	for server := range pending {
		unhealthy = append(unhealthy, server)
	}
	mu.Unlock()

	return healthy, unhealthy
}

// isContainerHealthy checks if a container is in healthy state
func isContainerHealthy(containerName string) bool {
	cmd := executil.Command("docker", "inspect", "--format", "{{.State.Health.Status}}", containerName)
	output, err := cmd.Output()
	if err != nil {
		return false
	}
	status := strings.TrimSpace(string(output))
	return status == "healthy"
}

// waitForDockerHealthy waits for a container to be marked as "healthy" by Docker's
// internal health check system. This is different from just checking HTTP availability -
// Docker's healthcheck has a start_period, interval, and retries that must pass before
// a container is marked healthy. This is critical for containers that have
// depends_on: condition: service_healthy dependencies.
//
// Parameters:
//   - containerName: The full container name (e.g., "laborforge-dev-api-1")
//   - timeoutSeconds: Maximum time to wait for healthy status
//
// Returns true if container becomes healthy within timeout, false otherwise.
func waitForDockerHealthy(containerName string, timeoutSeconds int) bool {
	startTime := time.Now()
	checkInterval := time.Second

	for i := 0; i < timeoutSeconds; i++ {
		// First check if container exists and is running
		runCmd := executil.Command("docker", "inspect", "--format", "{{.State.Running}}", containerName)
		runOutput, runErr := runCmd.Output()
		if runErr != nil {
			// Container doesn't exist yet, wait
			time.Sleep(checkInterval)
			continue
		}

		isRunning := strings.TrimSpace(string(runOutput)) == "true"
		if !isRunning {
			// Container exists but not running
			time.Sleep(checkInterval)
			continue
		}

		// Check if container has healthcheck defined
		healthCmd := executil.Command("docker", "inspect", "--format", "{{if .State.Health}}{{.State.Health.Status}}{{else}}no-healthcheck{{end}}", containerName)
		healthOutput, healthErr := healthCmd.Output()
		if healthErr != nil {
			time.Sleep(checkInterval)
			continue
		}

		status := strings.TrimSpace(string(healthOutput))

		switch status {
		case "healthy":
			return true
		case "no-healthcheck":
			// Container has no healthcheck defined - consider running as healthy
			// This handles containers without healthchecks
			return true
		case "starting":
			// Health check is in progress, keep waiting
			time.Sleep(checkInterval)
			continue
		case "unhealthy":
			// Container is unhealthy - but might recover, keep trying within timeout
			time.Sleep(checkInterval)
			continue
		default:
			// Unknown status, keep trying
			time.Sleep(checkInterval)
			continue
		}
	}

	// Log timeout for debugging
	elapsed := time.Since(startTime)
	fmt.Printf("waitForDockerHealthy: %s did not become healthy within %v\n", containerName, elapsed)
	return false
}

// WaitForServiceHealthy waits for a service to be marked healthy by Docker.
// This is a convenience wrapper that builds the container name from compose file and service name.
func WaitForServiceHealthy(composeFile, serviceName string, timeoutSeconds int) bool {
	containerName := GetContainerName(composeFile, serviceName)
	return waitForDockerHealthy(containerName, timeoutSeconds)
}

// isContainerRunning checks if a container is running
func isContainerRunning(containerName string) bool {
	cmd := executil.Command("docker", "inspect", "--format", "{{.State.Running}}", containerName)
	output, err := cmd.Output()
	if err != nil {
		return false
	}
	return strings.TrimSpace(string(output)) == "true"
}
