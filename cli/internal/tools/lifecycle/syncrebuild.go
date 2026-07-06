package lifecycle

// Execution primitives for the `lf sync` wizard. These live in package lifecycle
// so they can reuse the package-private compose/MCP helpers (findComposeFile,
// dockerComposeV2Exists, getRunningMCPServers, restartMCPServers, waitForMCPHealth)
// rather than re-exporting a pile of them. The cli orchestrator sequences these
// (build → up → wait api healthy → migrate → recover MCP), interleaving the
// migration step which lives in another package.

import (
	"fmt"
	"os"
	"os/exec"
	"strings"

	"github.com/laborforge/cli/internal/executil"
)

// ResolveComposeFile returns the active docker-compose file (dev preferred),
// resolved by walking up from the current directory. Exported wrapper over the
// internal resolver so the cli layer can locate the stack's compose file — and,
// from its directory, the checkout the stack is bind-mounted from.
func ResolveComposeFile() string { return findComposeFile() }

// IsMCPService reports whether a compose service is an MCP server. All mcp-*
// share the image laborforge-mcp:latest, so they rebuild as a group and the
// running ones are recovered together.
func IsMCPService(name string) bool { return strings.HasPrefix(name, "mcp-") }

// SplitSyncServices partitions service names into non-MCP and MCP (mcp-*),
// deduped and order-preserving.
func SplitSyncServices(services []string) (nonMCP, mcp []string) {
	seen := make(map[string]bool, len(services))
	for _, s := range services {
		if s == "" || seen[s] {
			continue
		}
		seen[s] = true
		if IsMCPService(s) {
			mcp = append(mcp, s)
		} else {
			nonMCP = append(nonMCP, s)
		}
	}
	return nonMCP, mcp
}

// composeCmd builds a streaming `docker compose -f <file> ...` command (or
// docker-compose v1), mirroring the construction in rebuild.go.
func composeCmd(composeFile string, args ...string) *exec.Cmd {
	useV2 := dockerComposeV2Exists()
	var full []string
	if useV2 {
		full = append(full, "compose")
	}
	full = append(full, "-f", composeFile)
	full = append(full, args...)

	var cmd *exec.Cmd
	if useV2 {
		cmd = executil.Command("docker", full...)
	} else {
		cmd = executil.Command("docker-compose", full...)
	}
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	return cmd
}

// BuildServices runs `docker compose build --parallel [--no-cache] <services>`.
// No-op when services is empty.
func BuildServices(composeFile string, services []string, noCache bool) error {
	if len(services) == 0 {
		return nil
	}
	args := []string{"build", "--parallel"}
	if noCache {
		args = append(args, "--no-cache")
	}
	args = append(args, services...)
	if err := composeCmd(composeFile, args...).Run(); err != nil {
		return fmt.Errorf("build %s: %w", strings.Join(services, ","), err)
	}
	return nil
}

// UpServices runs `docker compose up -d --no-deps <services>` (datastores are
// assumed already running). No-op when services is empty.
func UpServices(composeFile string, services []string) error {
	if len(services) == 0 {
		return nil
	}
	args := append([]string{"up", "-d", "--no-deps"}, services...)
	if err := composeCmd(composeFile, args...).Run(); err != nil {
		return fmt.Errorf("up %s: %w", strings.Join(services, ","), err)
	}
	return nil
}

// SnapshotRunningMCPServers returns the mcp-* services currently running, so the
// wizard can recover exactly that set after a rebuild. Exported wrapper.
func SnapshotRunningMCPServers() ([]string, error) { return getRunningMCPServers() }

// RecoverMCPServers force-recreates the given MCP servers (picking up a rebuilt
// shared image) and waits for them to become healthy. No-op for an empty set.
func RecoverMCPServers(composeFile string, servers []string, timeoutSeconds int) (healthy, unhealthy []string, err error) {
	if len(servers) == 0 {
		return nil, nil, nil
	}
	if rerr := restartMCPServers(composeFile, servers); rerr != nil {
		return nil, nil, rerr
	}
	healthy, unhealthy = waitForMCPHealth(servers, timeoutSeconds)
	return healthy, unhealthy, nil
}
