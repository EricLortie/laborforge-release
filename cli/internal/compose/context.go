package compose

import (
	"bytes"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"

	"github.com/laborforge/cli/internal/executil"
	"github.com/laborforge/cli/internal/reporoot"
)

// Environment represents the deployment environment
type Environment string

const (
	EnvDev  Environment = "dev"
	EnvProd Environment = "prod"
)

// Context holds Docker Compose configuration
type Context struct {
	ProjectRoot  string
	Environment  Environment
	ComposeFile  string
	ProjectName  string
	UseComposeV2 bool

	// EnvOverride, when non-empty, is merged onto the process environment for
	// every compose subprocess this context spawns (overrides win). It carries
	// per-instance compose-interpolation values — LF_PORT_* offsets, BASE_URL,
	// required secrets — so a second stack publishes on offset host ports while
	// the primary keeps its defaults.
	EnvOverride map[string]string
}

// NewInstanceContext builds a Context targeting an explicit compose project with
// per-instance env overrides. It reuses the normal compose-file resolution under
// projectRoot, then pins the project name (the -p value that isolates the stack)
// and the interpolation env. Pass projectName="" to keep the env default.
func NewInstanceContext(projectRoot string, env Environment, projectName string, envOverride map[string]string) (*Context, error) {
	ctx, err := NewContext(projectRoot, env)
	if err != nil {
		return nil, err
	}
	if projectName != "" {
		ctx.ProjectName = projectName
	}
	ctx.EnvOverride = envOverride
	return ctx, nil
}

// NewContext creates a new compose context.
//
// When projectRoot is empty:
//  1. “LABORFORGE_ROOT“ env var wins if set (explicit operator override).
//  2. Otherwise walk UP from “os.Getwd()“ looking for the compose file
//     under either “docker/“ or the directory root.  This means “lf“
//     can be invoked from any subdirectory of the checkout, not just the
//     repo root.
//
// The walk-up matches git's behaviour and is bounded at 16 levels so a
// stray invocation from “/“ doesn't sit and stat() forever.
func NewContext(projectRoot string, env Environment) (*Context, error) {
	if projectRoot == "" {
		var err error
		projectRoot, err = resolveProjectRoot(env)
		if err != nil {
			return nil, err
		}
	}

	ctx := &Context{
		ProjectRoot:  projectRoot,
		Environment:  env,
		ProjectName:  "laborforge-" + string(env),
		UseComposeV2: detectComposeV2(),
	}

	// Determine compose file
	ctx.ComposeFile = ctx.findComposeFile()
	if ctx.ComposeFile == "" {
		return nil, fmt.Errorf(
			"no docker-compose file found under %q (looked for %s). "+
				"Set "+reporoot.EnvHint()+" or run ``lf`` from the repo checkout",
			projectRoot,
			strings.Join(composeFileCandidates(env), ", "),
		)
	}

	return ctx, nil
}

// maxProjectRootWalk caps how many parent directories “resolveProjectRoot“
// inspects.  16 is well above any realistic “cli/foo/bar/...“ depth and
// prevents the function from sitting and stat()ing forever if invoked from
// a fileystem root.
const maxProjectRootWalk = 16

// resolveProjectRoot finds the project root for the given environment.
//
// Resolution order:
//  1. “LABORFORGE_ROOT“ env var (or an accepted alias — see the
//     “reporoot“ package) — explicit operator override.  No stat
//     is performed; if the operator set it, that's the answer.
//  2. Walk up from “os.Getwd()“ looking for a directory that contains
//     the compose file (either under “docker/“ or directly).  Returns
//     the first match.
//  3. Fall back to “os.Getwd()“ so the caller's error message points
//     at the place they actually invoked “lf“ from.
func resolveProjectRoot(env Environment) (string, error) {
	if override := reporoot.FromEnv(); override != "" {
		return override, nil
	}

	cwd, err := os.Getwd()
	if err != nil {
		return "", fmt.Errorf("failed to get working directory: %w", err)
	}

	dir := cwd
	for i := 0; i < maxProjectRootWalk; i++ {
		if hasComposeFile(dir, env) {
			return dir, nil
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			break // hit the filesystem root
		}
		dir = parent
	}

	return cwd, nil
}

// hasComposeFile reports whether “dir“ contains the environment's
// compose file at either of the two well-known locations.
func hasComposeFile(dir string, env Environment) bool {
	for _, rel := range composeFileCandidates(env) {
		if _, err := os.Stat(filepath.Join(dir, rel)); err == nil {
			return true
		}
	}
	return false
}

// composeFileCandidates returns the relative paths within a project root
// where the environment's compose file might live, in priority order.
func composeFileCandidates(env Environment) []string {
	suffix := composeFileSuffix(env)
	fileName := "docker-compose" + suffix + ".yml"
	return []string{
		filepath.Join("docker", fileName),
		fileName,
	}
}

// composeFileSuffix returns the env-specific suffix used in compose file
// names (“.dev“ for development, “""“ for production).
func composeFileSuffix(env Environment) string {
	if env == EnvDev {
		return ".dev"
	}
	return ""
}

// findComposeFile locates the appropriate compose file
func (c *Context) findComposeFile() string {
	for _, rel := range composeFileCandidates(c.Environment) {
		path := filepath.Join(c.ProjectRoot, rel)
		if _, err := os.Stat(path); err == nil {
			return path
		}
	}
	return ""
}

// Run executes a compose command
func (c *Context) Run(args ...string) error {
	cmd := c.buildCommand(args...)
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	cmd.Dir = c.ProjectRoot
	return cmd.Run()
}

// RunCapture executes a compose command and captures output
func (c *Context) RunCapture(args ...string) (string, string, error) {
	cmd := c.buildCommand(args...)
	cmd.Dir = c.ProjectRoot

	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr

	err := cmd.Run()
	return stdout.String(), stderr.String(), err
}

// Exec runs a command in a container
func (c *Context) Exec(service string, command ...string) error {
	args := append([]string{"exec", "-T", service}, command...)
	return c.Run(args...)
}

// ExecCapture runs a command in a container and captures output
func (c *Context) ExecCapture(service string, command ...string) (string, string, error) {
	args := append([]string{"exec", "-T", service}, command...)
	return c.RunCapture(args...)
}

// ExecInteractive runs an interactive command in a container
func (c *Context) ExecInteractive(service string, command ...string) error {
	args := append([]string{"exec", service}, command...)
	cmd := c.buildCommand(args...)
	cmd.Stdin = os.Stdin
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	cmd.Dir = c.ProjectRoot
	return cmd.Run()
}

// Up starts containers
func (c *Context) Up(detach bool, services ...string) error {
	args := []string{"up"}
	if detach {
		args = append(args, "-d")
	}
	args = append(args, services...)
	return c.Run(args...)
}

// Down stops and removes containers
func (c *Context) Down(removeVolumes bool) error {
	args := []string{"down"}
	if removeVolumes {
		args = append(args, "-v")
	}
	return c.Run(args...)
}

// Start starts existing containers
func (c *Context) Start(services ...string) error {
	args := append([]string{"start"}, services...)
	return c.Run(args...)
}

// Stop stops containers without removing
func (c *Context) Stop(services ...string) error {
	args := append([]string{"stop"}, services...)
	return c.Run(args...)
}

// Restart restarts containers
func (c *Context) Restart(services ...string) error {
	args := append([]string{"restart"}, services...)
	return c.Run(args...)
}

// Build builds or rebuilds services
func (c *Context) Build(noCache bool, services ...string) error {
	args := []string{"build"}
	if noCache {
		args = append(args, "--no-cache")
	}
	args = append(args, services...)
	return c.Run(args...)
}

// Pull pulls service images
func (c *Context) Pull(services ...string) error {
	args := append([]string{"pull"}, services...)
	return c.Run(args...)
}

// Logs shows container logs
func (c *Context) Logs(follow bool, tail int, services ...string) error {
	args := []string{"logs"}
	if follow {
		args = append(args, "-f")
	}
	if tail > 0 {
		args = append(args, "--tail", fmt.Sprintf("%d", tail))
	}
	args = append(args, services...)
	return c.Run(args...)
}

// PS lists containers
func (c *Context) PS() (string, error) {
	stdout, _, err := c.RunCapture("ps")
	return stdout, err
}

// ServiceStatus represents a service's status
type ServiceStatus struct {
	Name    string
	State   string
	Health  string
	Ports   string
	Running bool
}

// GetServiceStatus returns status of all services
func (c *Context) GetServiceStatus() ([]ServiceStatus, error) {
	stdout, _, err := c.RunCapture("ps", "--format", "{{.Name}}\t{{.State}}\t{{.Health}}\t{{.Ports}}")
	if err != nil {
		return nil, err
	}

	var services []ServiceStatus
	lines := strings.Split(strings.TrimSpace(stdout), "\n")
	for _, line := range lines {
		if line == "" {
			continue
		}
		parts := strings.Split(line, "\t")
		if len(parts) < 2 {
			continue
		}

		status := ServiceStatus{
			Name:    parts[0],
			State:   parts[1],
			Running: strings.Contains(strings.ToLower(parts[1]), "running") || strings.Contains(strings.ToLower(parts[1]), "up"),
		}
		if len(parts) > 2 {
			status.Health = parts[2]
		}
		if len(parts) > 3 {
			status.Ports = parts[3]
		}
		services = append(services, status)
	}

	return services, nil
}

// GetServices returns list of all defined services
func (c *Context) GetServices() ([]string, error) {
	stdout, _, err := c.RunCapture("config", "--services")
	if err != nil {
		return nil, err
	}

	services := strings.Split(strings.TrimSpace(stdout), "\n")
	return services, nil
}

// GetContainerName returns the container name for a service
func (c *Context) GetContainerName(service string) string {
	return fmt.Sprintf("%s-%s-1", c.ProjectName, service)
}

// buildCommand constructs the docker compose command
func (c *Context) buildCommand(args ...string) *exec.Cmd {
	var cmdArgs []string

	if c.UseComposeV2 {
		cmdArgs = append(cmdArgs, "compose")
	}

	cmdArgs = append(cmdArgs, "-f", c.ComposeFile)
	cmdArgs = append(cmdArgs, "-p", c.ProjectName)
	cmdArgs = append(cmdArgs, args...)

	var cmd *exec.Cmd
	if c.UseComposeV2 {
		cmd = executil.Command("docker", cmdArgs...)
	} else {
		cmd = executil.Command("docker-compose", cmdArgs...)
	}
	if len(c.EnvOverride) > 0 {
		cmd.Env = applyEnvOverride(os.Environ(), c.EnvOverride)
	}
	return cmd
}

// applyEnvOverride returns base with the key=value overrides applied (overrides
// win). base is typically os.Environ(). Used to inject per-instance compose
// interpolation values without mutating the parent process environment.
func applyEnvOverride(base []string, overrides map[string]string) []string {
	out := make([]string, 0, len(base)+len(overrides))
	for _, kv := range base {
		key := kv
		if i := strings.IndexByte(kv, '='); i >= 0 {
			key = kv[:i]
		}
		if _, ok := overrides[key]; ok {
			continue // replaced below
		}
		out = append(out, kv)
	}
	for k, v := range overrides {
		out = append(out, k+"="+v)
	}
	return out
}

// ExecWithEnv runs a command in a service container, passing extra environment
// to the in-container process via `-e KEY=VAL` (compose exec). Used for the
// migrate/seed steps whose behavior rides env vars.
func (c *Context) ExecWithEnv(service string, env map[string]string, command ...string) error {
	args := []string{"exec", "-T"}
	for k, v := range env {
		args = append(args, "-e", k+"="+v)
	}
	args = append(args, service)
	args = append(args, command...)
	return c.Run(args...)
}

// detectComposeV2 checks if docker compose v2 is available
func detectComposeV2() bool {
	cmd := executil.Command("docker", "compose", "version")
	return cmd.Run() == nil
}

// CoreServices returns the list of core services that should always be managed together
func CoreServices() []string {
	return []string{
		"api",
		"frontend",
		"postgres",
		"redis",
		"chroma",
		"worker",
		"celery-beat",
	}
}

// OptionalServices returns services that can be optionally included
func OptionalServices() []string {
	return []string{
		"worker-low",
		"mcp-gateway",
		"qdrant",
		"milvus",
		"minio",
	}
}

// ExcludedFromRebuild returns services that shouldn't be automatically rebuilt
func ExcludedFromRebuild() []string {
	return []string{
		"postgres",
		"redis",
		"chroma",
		"qdrant",
		"milvus",
		"minio",
	}
}
