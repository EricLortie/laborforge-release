package detect

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/winproc"
)

// command builds an exec.Cmd with no console window on Windows. All detection
// probes (docker/wmic/df/…) go through it so the GUI shell never flashes a
// console while inspecting the host.
func command(ctx context.Context, name string, args ...string) *exec.Cmd {
	cmd := executil.CommandContext(ctx, name, args...)
	winproc.Hide(cmd)
	return cmd
}

// Detector performs system state detection
type Detector struct {
	timeout     time.Duration
	apiURL      string
	frontendURL string
}

// NewDetector creates a new detector with defaults
func NewDetector() *Detector {
	return &Detector{
		timeout:     5 * time.Second,
		apiURL:      "http://localhost:17000", // Default dev port
		frontendURL: "http://localhost:17003", // Default dev port
	}
}

// NewDetectorWithPorts creates a detector with custom ports
func NewDetectorWithPorts(apiPort, frontendPort int) *Detector {
	return &Detector{
		timeout:     5 * time.Second,
		apiURL:      fmt.Sprintf("http://localhost:%d", apiPort),
		frontendURL: fmt.Sprintf("http://localhost:%d", frontendPort),
	}
}

// WithTimeout sets the detection timeout
func (d *Detector) WithTimeout(t time.Duration) *Detector {
	d.timeout = t
	return d
}

// WithAPIURL sets a custom API URL
func (d *Detector) WithAPIURL(url string) *Detector {
	d.apiURL = url
	return d
}

// DetectAll performs comprehensive detection
func (d *Detector) DetectAll() *SystemState {
	state := &SystemState{
		DetectedAt: time.Now(),
		Issues:     []string{},
	}

	// Run all detections
	state.Prerequisites = d.detectPrerequisites()
	state.Docker = d.detectDocker()
	state.Config = d.detectConfig()
	state.API = d.detectAPI()

	// Determine overall state and mode
	state.State, state.Mode = d.determineState(state)
	state.Summary = d.buildSummary(state)

	return state
}

// Quick performs fast detection (skips slow checks)
func (d *Detector) Quick() *SystemState {
	state := &SystemState{
		DetectedAt: time.Now(),
		Issues:     []string{},
	}

	// Only check essentials
	state.Docker = d.detectDockerQuick()
	state.Config = d.detectConfig()

	// Quick API check
	if state.Docker.ContainersUp > 0 {
		state.API = d.detectAPIQuick()
	}

	state.State, state.Mode = d.determineState(state)
	state.Summary = d.buildSummary(state)

	return state
}

// detectPrerequisites checks system prerequisites
func (d *Detector) detectPrerequisites() PrerequisiteState {
	prereqs := PrerequisiteState{}

	// Docker installed
	if _, err := exec.LookPath("docker"); err == nil {
		prereqs.DockerInstalled = true
	} else if healDockerPATH() {
		prereqs.DockerInstalled = true
	}

	// Docker running.
	// Discard stdout/stderr explicitly: in a console-less GUI process (e.g. the
	// Wails desktop app) the child would otherwise inherit invalid handles and
	// `docker info` fails on its output write, falsely reporting "not running".
	// The timeout is generous to absorb the docker CLI's cold-start.
	//
	// A genuinely-stopped daemon fails FAST (named pipe / socket missing); a
	// timeout means the daemon answered the connection but is slow to respond
	// (cold start / heavy load) — alive, not down. We distinguish the two so a
	// healthy-but-loaded stack doesn't read as "Docker not running".
	if prereqs.DockerInstalled {
		ctx, cancel := context.WithTimeout(context.Background(), 12*time.Second)
		defer cancel()
		cmd := command(ctx, "docker", "info")
		cmd.Stdout = io.Discard
		cmd.Stderr = io.Discard
		if err := cmd.Run(); err == nil {
			prereqs.DockerRunning = true
		} else if ctx.Err() == context.DeadlineExceeded {
			prereqs.DockerSlow = true
		}
	}

	// Docker Compose
	if d.checkDockerComposeV2() {
		prereqs.ComposeAvailable = true
	} else if _, err := exec.LookPath("docker-compose"); err == nil {
		prereqs.ComposeAvailable = true
	}

	// Git
	if _, err := exec.LookPath("git"); err == nil {
		prereqs.GitInstalled = true
	}

	// Port availability - extract ports from URLs
	apiPort := d.extractPort(d.apiURL, 17000)
	frontendPort := d.extractPort(d.frontendURL, 17003)
	prereqs.PortsAvailable = d.checkPort(apiPort) && d.checkPort(frontendPort)

	// Disk space (simplified - just check if we can write)
	prereqs.DiskSpaceOK = true // TODO: actual check

	// Memory (simplified)
	prereqs.MemoryOK = true // TODO: actual check

	return prereqs
}

// detectDocker checks Docker container state
func (d *Detector) detectDocker() DockerState {
	state := DockerState{}

	// Check Docker availability
	if _, err := exec.LookPath("docker"); err != nil {
		return state
	}
	state.Available = true
	state.ComposeV2 = d.checkDockerComposeV2()

	// Find compose file
	state.ComposeFile = d.findComposeFile()
	state.ProjectName = "laborforge-dev" // default

	// Get container list
	ctx, cancel := context.WithTimeout(context.Background(), d.timeout)
	defer cancel()

	cmd := command(ctx, "docker", "ps", "-a",
		"--filter", "name=laborforge",
		"--format", "{{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}")
	output, err := cmd.Output()
	if err != nil {
		return state
	}

	lines := strings.Split(strings.TrimSpace(string(output)), "\n")
	for _, line := range lines {
		if line == "" {
			continue
		}
		parts := strings.Split(line, "\t")
		if len(parts) >= 3 {
			container := ContainerInfo{
				Name:   parts[0],
				Status: parts[2],
			}
			if len(parts) >= 2 {
				container.Image = parts[1]
			}
			if len(parts) >= 4 {
				container.Ports = parts[3]
			}

			// Parse health from status
			container.Health = "none"
			if strings.Contains(container.Status, "(healthy)") {
				container.Health = "healthy"
			} else if strings.Contains(container.Status, "(unhealthy)") {
				container.Health = "unhealthy"
			} else if strings.Contains(container.Status, "(health:") {
				container.Health = "starting"
			}

			state.Containers = append(state.Containers, container)
			state.ContainersTotal++

			if strings.HasPrefix(container.Status, "Up") {
				state.ContainersUp++
			}
		}
	}

	return state
}

// detectDockerQuick does a fast container check
func (d *Detector) detectDockerQuick() DockerState {
	state := DockerState{}

	if _, err := exec.LookPath("docker"); err != nil {
		return state
	}
	state.Available = true
	state.ComposeV2 = d.checkDockerComposeV2()

	// Just count running containers
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()

	cmd := command(ctx, "docker", "ps",
		"--filter", "name=laborforge",
		"--format", "{{.Names}}")
	output, err := cmd.Output()
	if err != nil {
		return state
	}

	lines := strings.Split(strings.TrimSpace(string(output)), "\n")
	for _, line := range lines {
		if line != "" {
			state.ContainersUp++
			state.ContainersTotal++
		}
	}

	return state
}

// detectConfig checks configuration state
func (d *Detector) detectConfig() ConfigState {
	state := ConfigState{}

	// Find config file
	configPath := d.findConfigFile()
	if configPath == "" {
		return state
	}

	state.ConfigFileExists = true
	state.ConfigFilePath = configPath

	// Parse config to find providers
	data, err := os.ReadFile(configPath)
	if err != nil {
		return state
	}

	// Simple YAML parsing for provider detection
	lines := strings.Split(string(data), "\n")
	var currentProvider string
	inEcosystems := false

	for _, line := range lines {
		trimmed := strings.TrimSpace(line)

		// Skip comments and empty
		if trimmed == "" || strings.HasPrefix(trimmed, "#") {
			continue
		}

		// Track if we're in ecosystems section
		if strings.HasPrefix(line, "ecosystems:") {
			inEcosystems = true
			continue
		}

		// Top-level providers (not indented, not special keys)
		if !strings.HasPrefix(line, " ") && !strings.HasPrefix(line, "\t") {
			if strings.HasSuffix(trimmed, ":") {
				provider := strings.TrimSuffix(trimmed, ":")
				if provider != "seed_policy" && provider != "ecosystems" {
					currentProvider = provider
					state.ProvidersTotal++
					inEcosystems = false
				}
			}
		}

		// Check for api_key
		if currentProvider != "" && !inEcosystems && strings.Contains(trimmed, "api_key:") {
			// Extract value
			parts := strings.SplitN(trimmed, ":", 2)
			if len(parts) == 2 {
				value := strings.TrimSpace(parts[1])
				value = strings.Trim(value, "\"'")

				if value != "" && value != "placeholder" {
					state.ProvidersActive++
					state.ActiveProviders = append(state.ActiveProviders, currentProvider)
					if state.PrimaryProvider == "" {
						state.PrimaryProvider = currentProvider
					}
				}
			}
			currentProvider = "" // Reset after checking
		}
	}

	return state
}

// detectAPI checks API server state
func (d *Detector) detectAPI() APIState {
	state := APIState{
		URL: d.apiURL,
	}

	ctx, cancel := context.WithTimeout(context.Background(), d.timeout)
	defer cancel()

	// Try health endpoint
	req, err := http.NewRequestWithContext(ctx, "GET", d.apiURL+"/health", nil)
	if err != nil {
		state.Error = err.Error()
		return state
	}

	start := time.Now()
	client := &http.Client{Timeout: d.timeout}
	resp, err := client.Do(req)
	state.ResponseMs = time.Since(start).Milliseconds()

	if err != nil {
		state.Error = err.Error()
		return state
	}
	defer resp.Body.Close()

	state.Reachable = true
	state.HealthOK = resp.StatusCode == 200

	// Try to parse response for version info
	var healthResp struct {
		Status      string `json:"status"`
		Version     string `json:"version"`
		Environment string `json:"environment"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&healthResp); err == nil {
		state.Version = healthResp.Version
		state.Environment = healthResp.Environment
	}

	return state
}

// detectAPIQuick does a fast API check
func (d *Detector) detectAPIQuick() APIState {
	state := APIState{
		URL: d.apiURL,
	}

	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()

	req, err := http.NewRequestWithContext(ctx, "HEAD", d.apiURL+"/health", nil)
	if err != nil {
		return state
	}

	client := &http.Client{Timeout: 2 * time.Second}
	resp, err := client.Do(req)
	if err != nil {
		return state
	}
	defer resp.Body.Close()

	state.Reachable = true
	state.HealthOK = resp.StatusCode == 200

	return state
}

// determineState calculates overall state from components
func (d *Detector) determineState(s *SystemState) (InstallState, DeploymentMode) {
	mode := ModeUnknown

	// Determine deployment mode
	if s.Docker.ComposeFile != "" {
		if strings.Contains(s.Docker.ComposeFile, "dev") {
			mode = ModeDockerDev
		} else {
			mode = ModeDockerProd
		}
	}

	// No Docker containers and no config = not installed
	if s.Docker.ContainersTotal == 0 && !s.Config.ConfigFileExists {
		return StateNotInstalled, mode
	}

	// Config exists but no containers = partial or installed
	if s.Config.ConfigFileExists && s.Docker.ContainersTotal == 0 {
		if s.Config.ProvidersActive > 0 {
			return StateInstalled, mode
		}
		return StatePartialInstall, mode
	}

	// Containers exist but none running = installed but stopped
	if s.Docker.ContainersTotal > 0 && s.Docker.ContainersUp == 0 {
		return StateInstalled, mode
	}

	// Containers running
	if s.Docker.ContainersUp > 0 {
		// Check for issues
		if !s.API.Reachable || !s.API.HealthOK {
			s.Issues = append(s.Issues, "API not responding")
			return StateDegraded, mode
		}

		// Check container health
		unhealthyCount := 0
		for _, c := range s.Docker.Containers {
			if c.Health == "unhealthy" {
				unhealthyCount++
				s.Issues = append(s.Issues, fmt.Sprintf("Container %s unhealthy", c.Name))
			}
		}

		if unhealthyCount > 0 {
			return StateDegraded, mode
		}

		// Check for missing providers
		if s.Config.ProvidersActive == 0 {
			s.Issues = append(s.Issues, "No LLM provider configured")
		}

		return StateRunning, mode
	}

	return StateUnknown, mode
}

// buildSummary creates a human-readable summary
func (d *Detector) buildSummary(s *SystemState) string {
	switch s.State {
	case StateNotInstalled:
		return "LaborForge is not installed"
	case StatePartialInstall:
		return "Partial installation detected - setup incomplete"
	case StateInstalled:
		return fmt.Sprintf("LaborForge installed but not running (%d containers stopped)", s.Docker.ContainersTotal)
	case StateRunning:
		if s.Config.ProvidersActive > 0 {
			return fmt.Sprintf("LaborForge running (%d containers, %s provider)",
				s.Docker.ContainersUp, s.Config.PrimaryProvider)
		}
		return fmt.Sprintf("LaborForge running (%d containers, no provider configured)",
			s.Docker.ContainersUp)
	case StateDegraded:
		return fmt.Sprintf("LaborForge running with issues: %s", strings.Join(s.Issues, ", "))
	default:
		return "Unknown state"
	}
}

// Helper functions

func (d *Detector) checkDockerComposeV2() bool {
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	cmd := command(ctx, "docker", "compose", "version")
	// Discard output so the check works in a console-less GUI process (see the
	// docker-info note in detectPrerequisites).
	cmd.Stdout = io.Discard
	cmd.Stderr = io.Discard
	return cmd.Run() == nil
}

func (d *Detector) findComposeFile() string {
	candidates := []string{
		"docker/docker-compose.dev.yml",
		"docker/docker-compose.yml",
		"docker-compose.dev.yml",
		"docker-compose.yml",
	}

	// Try from current directory and parents
	cwd, _ := os.Getwd()
	dirs := []string{cwd}

	for i := 0; i < 3; i++ {
		parent := filepath.Dir(dirs[len(dirs)-1])
		if parent != dirs[len(dirs)-1] {
			dirs = append(dirs, parent)
		}
	}

	for _, dir := range dirs {
		for _, candidate := range candidates {
			path := filepath.Join(dir, candidate)
			if _, err := os.Stat(path); err == nil {
				return path
			}
		}
	}

	return ""
}

func (d *Detector) findConfigFile() string {
	candidates := []string{
		"config/api_keys.yaml",
	}

	cwd, _ := os.Getwd()
	dirs := []string{cwd}

	for i := 0; i < 5; i++ {
		parent := filepath.Dir(dirs[len(dirs)-1])
		if parent != dirs[len(dirs)-1] {
			dirs = append(dirs, parent)
		}
	}

	for _, dir := range dirs {
		for _, candidate := range candidates {
			path := filepath.Join(dir, candidate)
			if _, err := os.Stat(path); err == nil {
				return path
			}
		}
	}

	return ""
}

func (d *Detector) checkPort(port int) bool {
	// Try to connect to the port - if connection succeeds, port is in use
	// If connection fails, port is available
	conn, err := net.DialTimeout("tcp", fmt.Sprintf("localhost:%d", port), 500*time.Millisecond)
	if err != nil {
		// Connection failed - port is available (not in use)
		return true
	}
	conn.Close()
	// Connection succeeded - port is in use (which is what we want for LaborForge)
	return true
}

func (d *Detector) extractPort(url string, defaultPort int) int {
	// Extract port from URL like "http://localhost:17000"
	if idx := strings.LastIndex(url, ":"); idx != -1 {
		portStr := url[idx+1:]
		// Remove any path suffix
		if slashIdx := strings.Index(portStr, "/"); slashIdx != -1 {
			portStr = portStr[:slashIdx]
		}
		if port, err := strconv.Atoi(portStr); err == nil {
			return port
		}
	}
	return defaultPort
}

// detectHardware detects system hardware capabilities
func (d *Detector) detectHardware() HardwareState {
	state := HardwareState{
		Platform:     runtime.GOOS,
		Architecture: runtime.GOARCH,
		CPUCores:     runtime.NumCPU(),
	}

	// Detect memory based on platform
	switch runtime.GOOS {
	case "windows":
		state.TotalMemoryMB, state.AvailableMemoryMB = d.detectWindowsMemory()
		state.DiskFreeMB = d.detectWindowsDisk()
	case "darwin":
		state.TotalMemoryMB, state.AvailableMemoryMB = d.detectDarwinMemory()
		state.DiskFreeMB = d.detectUnixDisk()
	default: // linux and others
		state.TotalMemoryMB, state.AvailableMemoryMB = d.detectLinuxMemory()
		state.DiskFreeMB = d.detectUnixDisk()
	}

	return state
}

func (d *Detector) detectWindowsMemory() (total, available int64) {
	// Use wmic to get memory info
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()

	// Total memory
	cmd := command(ctx, "wmic", "OS", "get", "TotalVisibleMemorySize", "/value")
	output, err := cmd.Output()
	if err == nil {
		lines := strings.Split(string(output), "\n")
		for _, line := range lines {
			if strings.HasPrefix(line, "TotalVisibleMemorySize=") {
				valStr := strings.TrimPrefix(line, "TotalVisibleMemorySize=")
				valStr = strings.TrimSpace(valStr)
				if val, err := strconv.ParseInt(valStr, 10, 64); err == nil {
					total = val / 1024 // KB to MB
				}
			}
		}
	}

	// Available memory
	cmd = command(ctx, "wmic", "OS", "get", "FreePhysicalMemory", "/value")
	output, err = cmd.Output()
	if err == nil {
		lines := strings.Split(string(output), "\n")
		for _, line := range lines {
			if strings.HasPrefix(line, "FreePhysicalMemory=") {
				valStr := strings.TrimPrefix(line, "FreePhysicalMemory=")
				valStr = strings.TrimSpace(valStr)
				if val, err := strconv.ParseInt(valStr, 10, 64); err == nil {
					available = val / 1024 // KB to MB
				}
			}
		}
	}

	return total, available
}

func (d *Detector) detectDarwinMemory() (total, available int64) {
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()

	// Total memory via sysctl
	cmd := command(ctx, "sysctl", "-n", "hw.memsize")
	output, err := cmd.Output()
	if err == nil {
		if val, err := strconv.ParseInt(strings.TrimSpace(string(output)), 10, 64); err == nil {
			total = val / (1024 * 1024) // bytes to MB
		}
	}

	// Available memory via vm_stat (approximate)
	cmd = command(ctx, "vm_stat")
	output, err = cmd.Output()
	if err == nil {
		lines := strings.Split(string(output), "\n")
		var freePages, inactivePages int64
		pageSize := int64(4096) // default page size

		for _, line := range lines {
			if strings.Contains(line, "page size") {
				parts := strings.Fields(line)
				for _, p := range parts {
					if val, err := strconv.ParseInt(p, 10, 64); err == nil && val > 0 {
						pageSize = val
						break
					}
				}
			}
			if strings.HasPrefix(line, "Pages free:") {
				parts := strings.Fields(line)
				if len(parts) >= 3 {
					valStr := strings.TrimSuffix(parts[2], ".")
					if val, err := strconv.ParseInt(valStr, 10, 64); err == nil {
						freePages = val
					}
				}
			}
			if strings.HasPrefix(line, "Pages inactive:") {
				parts := strings.Fields(line)
				if len(parts) >= 3 {
					valStr := strings.TrimSuffix(parts[2], ".")
					if val, err := strconv.ParseInt(valStr, 10, 64); err == nil {
						inactivePages = val
					}
				}
			}
		}
		available = (freePages + inactivePages) * pageSize / (1024 * 1024)
	}

	return total, available
}

func (d *Detector) detectLinuxMemory() (total, available int64) {
	data, err := os.ReadFile("/proc/meminfo")
	if err != nil {
		return 0, 0
	}

	lines := strings.Split(string(data), "\n")
	for _, line := range lines {
		fields := strings.Fields(line)
		if len(fields) < 2 {
			continue
		}
		val, err := strconv.ParseInt(fields[1], 10, 64)
		if err != nil {
			continue
		}

		switch fields[0] {
		case "MemTotal:":
			total = val / 1024 // KB to MB
		case "MemAvailable:":
			available = val / 1024 // KB to MB
		}
	}

	return total, available
}

func (d *Detector) detectWindowsDisk() int64 {
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()

	// Get free space on current drive
	cwd, _ := os.Getwd()
	drive := "C:"
	if len(cwd) >= 2 && cwd[1] == ':' {
		drive = cwd[:2]
	}

	cmd := command(ctx, "wmic", "logicaldisk", "where", fmt.Sprintf("DeviceID='%s'", drive), "get", "FreeSpace", "/value")
	output, err := cmd.Output()
	if err != nil {
		return 0
	}

	lines := strings.Split(string(output), "\n")
	for _, line := range lines {
		if strings.HasPrefix(line, "FreeSpace=") {
			valStr := strings.TrimPrefix(line, "FreeSpace=")
			valStr = strings.TrimSpace(valStr)
			if val, err := strconv.ParseInt(valStr, 10, 64); err == nil {
				return val / (1024 * 1024) // bytes to MB
			}
		}
	}

	return 0
}

func (d *Detector) detectUnixDisk() int64 {
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()

	cwd, _ := os.Getwd()
	cmd := command(ctx, "df", "-m", cwd)
	output, err := cmd.Output()
	if err != nil {
		return 0
	}

	lines := strings.Split(string(output), "\n")
	if len(lines) >= 2 {
		fields := strings.Fields(lines[1])
		if len(fields) >= 4 {
			if val, err := strconv.ParseInt(fields[3], 10, 64); err == nil {
				return val // already in MB
			}
		}
	}

	return 0
}

// detectOllama checks if Ollama is available and configured
func (d *Detector) detectOllama() OllamaState {
	state := OllamaState{
		URL: "http://localhost:11434",
	}

	// Also check Docker host.docker.internal for containers
	ollamaURLs := []string{
		"http://localhost:11434",
		"http://127.0.0.1:11434",
	}

	var client = &http.Client{Timeout: 2 * time.Second}

	for _, url := range ollamaURLs {
		// Check if Ollama is running
		resp, err := client.Get(url + "/api/version")
		if err != nil {
			continue
		}
		defer resp.Body.Close()

		if resp.StatusCode == 200 {
			state.Available = true
			state.URL = url

			// Parse version
			var versionResp struct {
				Version string `json:"version"`
			}
			if err := json.NewDecoder(resp.Body).Decode(&versionResp); err == nil {
				state.Version = versionResp.Version
			}
			break
		}
	}

	if !state.Available {
		state.Error = "Ollama not running on localhost:11434"
		return state
	}

	// Get available models
	resp, err := client.Get(state.URL + "/api/tags")
	if err != nil {
		return state
	}
	defer resp.Body.Close()

	var tagsResp struct {
		Models []struct {
			Name string `json:"name"`
			Size int64  `json:"size"`
		} `json:"models"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&tagsResp); err == nil {
		state.ModelsTotal = len(tagsResp.Models)
		for _, m := range tagsResp.Models {
			state.ModelsLoaded = append(state.ModelsLoaded, m.Name)
		}

		// Suggest a default model based on what's available
		preferredModels := []string{
			"llama3.2:latest", "llama3.2", "llama3.1:latest", "llama3.1",
			"llama3:latest", "llama3", "mistral:latest", "mistral",
			"qwen2.5:latest", "qwen2.5", "phi3:latest", "phi3",
		}
		for _, preferred := range preferredModels {
			for _, loaded := range state.ModelsLoaded {
				if strings.HasPrefix(loaded, strings.TrimSuffix(preferred, ":latest")) {
					state.DefaultModel = loaded
					break
				}
			}
			if state.DefaultModel != "" {
				break
			}
		}
		// Fall back to first model if no preferred found
		if state.DefaultModel == "" && len(state.ModelsLoaded) > 0 {
			state.DefaultModel = state.ModelsLoaded[0]
		}
	}

	return state
}

// healDockerPATH probes well-known Docker Desktop install locations on
// Windows and, if found, prepends them to this process's PATH in memory.
//
// Windows processes inherit PATH at launch and never see later changes — so
// a long-running GUI process (the Console) that was already open when Docker
// Desktop was installed (by its own installer, or manually by the operator
// outside the Console) keeps reporting "Docker not installed" and re-runs the
// full first-time bootstrap plan (WSL enable + winget install) against an
// already-installed engine, instead of just starting the daemon. This is a
// same-process, in-memory fix only (no registry/profile changes) — it makes
// the CURRENT Console session see reality; a genuinely fresh shell would
// already have the right PATH from Windows.
func healDockerPATH() bool {
	if runtime.GOOS != "windows" {
		return false
	}
	var dirs []string
	for _, envVar := range []string{"ProgramFiles", "ProgramW6432"} {
		if pf := os.Getenv(envVar); pf != "" {
			dirs = append(dirs, filepath.Join(pf, "Docker", "Docker", "resources", "bin"))
		}
	}
	for _, dir := range dirs {
		if _, err := os.Stat(filepath.Join(dir, "docker.exe")); err != nil {
			continue
		}
		path := os.Getenv("PATH")
		if !strings.Contains(strings.ToLower(path), strings.ToLower(dir)) {
			_ = os.Setenv("PATH", dir+string(os.PathListSeparator)+path)
		}
		if _, err := exec.LookPath("docker"); err == nil {
			return true
		}
	}
	return false
}

// DetectForLocalInstall performs detection optimized for local installation
func (d *Detector) DetectForLocalInstall() *SystemState {
	state := d.DetectAll()

	// Add hardware detection
	state.Hardware = d.detectHardware()

	// Add Ollama detection
	state.Ollama = d.detectOllama()

	// Calculate recommended local profile
	state.LocalProfile = d.calculateLocalProfile(state)

	return state
}

func (d *Detector) calculateLocalProfile(state *SystemState) LocalInstallProfile {
	profile := LocalInstallProfile{
		Warnings: []string{},
	}

	ram := state.Hardware.TotalMemoryMB

	// Determine compose profile based on RAM
	switch {
	case ram < 3072: // < 3GB
		profile.Profile = "ultra-low"
		profile.ComposeFiles = []string{"docker/docker-compose.dev.yml", "docker/docker-compose.ultra-lowmem.yml"}
		profile.Reason = fmt.Sprintf("System has %d MB RAM - using ultra-low memory profile", ram)
		profile.Warnings = append(profile.Warnings, "Very limited RAM may cause performance issues")
	case ram < 6144: // < 6GB
		profile.Profile = "low"
		profile.ComposeFiles = []string{"docker/docker-compose.dev.yml", "docker/docker-compose.lowmem.yml"}
		profile.Reason = fmt.Sprintf("System has %d MB RAM - using low memory profile", ram)
	case ram < 12288: // < 12GB
		profile.Profile = "standard"
		profile.ComposeFiles = []string{"docker/docker-compose.dev.yml"}
		profile.Reason = fmt.Sprintf("System has %d MB RAM - using standard profile", ram)
	default: // >= 12GB
		profile.Profile = "full"
		profile.ComposeFiles = []string{"docker/docker-compose.dev.yml"}
		profile.Reason = fmt.Sprintf("System has %d MB RAM - can run full profile", ram)
	}

	// Determine LLM provider
	if state.Ollama.Available && state.Ollama.ModelsTotal > 0 {
		profile.OllamaReady = true
		profile.SuggestedLLM = "ollama"
		profile.SuggestedModel = state.Ollama.DefaultModel
	} else if state.Ollama.Available && state.Ollama.ModelsTotal == 0 {
		profile.OllamaReady = false
		profile.SuggestedLLM = "ollama"
		profile.Warnings = append(profile.Warnings, "Ollama running but no models installed - run 'ollama pull qwen3:8b'")
	} else if state.Config.ProvidersActive > 0 {
		profile.SuggestedLLM = state.Config.PrimaryProvider
		profile.Warnings = append(profile.Warnings, "No local Ollama detected - will use cloud LLM provider")
	} else {
		profile.SuggestedLLM = "ollama"
		profile.Warnings = append(profile.Warnings, "No LLM provider available - install Ollama for local AI")
	}

	// Check disk space
	if state.Hardware.DiskFreeMB < 10240 { // < 10GB
		profile.Warnings = append(profile.Warnings, fmt.Sprintf("Low disk space (%d MB free) - Docker images need ~5GB", state.Hardware.DiskFreeMB))
	}

	return profile
}
