// Package diskcleanup reports and reclaims the disk the local Docker stack eats:
// build cache, dangling images, dormant stacks, and the WSL2 data disk that
// grows but never auto-shrinks on Windows. It is the maintenance counterpart to
// internal/bootstrap (install) — see
// docs/plans/DESKTOP_APP_AND_DEPENDENCY_BOOTSTRAP.md.
//
// Subprocess calls go through bootstrap.Runner so the orchestration is
// unit-testable with a fake and never mutates the host in tests.
package diskcleanup

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"sort"
	"strconv"
	"strings"

	"github.com/laborforge/cli/internal/bootstrap"
)

// Runner is the exec abstraction (reused from bootstrap so we don't duplicate it).
type Runner = bootstrap.Runner

// DefaultRunner shells out to the real host.
func DefaultRunner() Runner { return bootstrap.DefaultRunner() }

// Report is a combined disk-usage snapshot: Docker's own accounting plus the
// WSL2 vhdx size and host free space that Docker doesn't surface.
type Report struct {
	DockerDf        string   // raw `docker system df` table
	DormantProjects []string // compose projects with no running containers
	VhdxPath        string   // Windows only
	VhdxSizeGB      float64  // Windows only (0 elsewhere)
	DriveFreeGB     float64  // Windows only (0 elsewhere)
	Windows         bool
}

// GenerateReport collects the disk picture without changing anything.
func GenerateReport(ctx context.Context, r Runner) (*Report, error) {
	rep := &Report{Windows: runtime.GOOS == "windows"}

	out, err := r.Run(ctx, "docker", "system", "df")
	if err != nil {
		return nil, fmt.Errorf("docker system df: %w (%s)", err, strings.TrimSpace(string(out)))
	}
	rep.DockerDf = strings.TrimRight(string(out), "\r\n")
	rep.DormantProjects = DormantProjects(ctx, r)

	if rep.Windows {
		rep.VhdxPath = VhdxPath()
		if rep.VhdxPath != "" {
			if fi, err := os.Stat(rep.VhdxPath); err == nil {
				rep.VhdxSizeGB = bytesToGB(fi.Size())
			}
		}
		rep.DriveFreeGB = driveFreeGB(ctx, r, "C")
	}
	return rep, nil
}

// DormantProjects returns compose projects that exist but have zero running
// containers — prime candidates for reclaim (e.g. a forgotten second stack).
func DormantProjects(ctx context.Context, r Runner) []string {
	all := projectSet(ctx, r, "ps", "-a")
	running := projectSet(ctx, r, "ps")
	var dormant []string
	for p := range all {
		if p != "" && !running[p] {
			dormant = append(dormant, p)
		}
	}
	sort.Strings(dormant)
	return dormant
}

func projectSet(ctx context.Context, r Runner, psArgs ...string) map[string]bool {
	args := append(psArgs, "--format", `{{.Label "com.docker.compose.project"}}`)
	set := map[string]bool{}
	out, err := r.Run(ctx, "docker", args...)
	if err != nil {
		return set
	}
	for _, line := range strings.Split(string(out), "\n") {
		if line = strings.TrimSpace(line); line != "" {
			set[line] = true
		}
	}
	return set
}

// PruneOptions selects which reclaim passes run. BuildCache + Dangling are the
// safe defaults; Containers also removes stopped one-shot containers.
type PruneOptions struct {
	BuildCache bool
	Dangling   bool
	Containers bool
}

// DefaultPruneOptions is the safe set: cache + dangling images.
func DefaultPruneOptions() PruneOptions {
	return PruneOptions{BuildCache: true, Dangling: true}
}

// PruneStep is the outcome of one reclaim pass.
type PruneStep struct {
	Name      string
	Reclaimed string // the "Total reclaimed space: X" line, if any
	Err       error
}

// Prune runs the selected reclaim passes and returns per-step results.
func Prune(ctx context.Context, r Runner, opts PruneOptions) []PruneStep {
	var steps []PruneStep
	if opts.BuildCache {
		steps = append(steps, prunePass(ctx, r, "build cache", "builder", "prune", "-af"))
	}
	if opts.Dangling {
		steps = append(steps, prunePass(ctx, r, "dangling images", "image", "prune", "-f"))
	}
	if opts.Containers {
		steps = append(steps, prunePass(ctx, r, "stopped containers", "container", "prune", "-f"))
	}
	return steps
}

func prunePass(ctx context.Context, r Runner, name string, args ...string) PruneStep {
	out, err := r.Run(ctx, "docker", args...)
	return PruneStep{Name: name, Reclaimed: extractReclaimed(string(out)), Err: err}
}

func extractReclaimed(out string) string {
	for _, line := range strings.Split(out, "\n") {
		if strings.Contains(line, "reclaimed space") {
			return strings.TrimSpace(line)
		}
	}
	return ""
}

// RemoveProject tears down a dormant compose project (containers, its
// project-named images, and its volumes). It refuses if any of the project's
// containers are still running, so it can't nuke an active stack.
func RemoveProject(ctx context.Context, r Runner, project string) (string, error) {
	if strings.TrimSpace(project) == "" {
		return "", fmt.Errorf("empty project name")
	}
	if projectSet(ctx, r, "ps")[project] {
		return "", fmt.Errorf("project %q has running containers — stop it first", project)
	}

	var log strings.Builder
	label := "label=com.docker.compose.project=" + project

	if ids := outLines(r.Run(ctx, "docker", "ps", "-aq", "--filter", label)); len(ids) > 0 {
		_, _ = r.Run(ctx, "docker", append([]string{"rm", "-f"}, ids...)...)
		fmt.Fprintf(&log, "removed %d container(s)\n", len(ids))
	}
	if imgs := dedupe(outLines(r.Run(ctx, "docker", "images", project+"-*", "-q"))); len(imgs) > 0 {
		_, _ = r.Run(ctx, "docker", append([]string{"rmi", "-f"}, imgs...)...)
		fmt.Fprintf(&log, "removed %d image(s)\n", len(imgs))
	}
	if vols := outLines(r.Run(ctx, "docker", "volume", "ls", "-q", "--filter", "name="+project)); len(vols) > 0 {
		for _, v := range vols {
			_, _ = r.Run(ctx, "docker", "volume", "rm", v)
		}
		fmt.Fprintf(&log, "removed %d volume(s)\n", len(vols))
	}
	if log.Len() == 0 {
		return "nothing to remove\n", nil
	}
	return log.String(), nil
}

// --- Windows vhdx compact ---

// VhdxPath returns the Docker Desktop WSL2 data-disk path, or "" off Windows.
func VhdxPath() string {
	local := os.Getenv("LOCALAPPDATA")
	if local == "" {
		return ""
	}
	candidates := []string{
		filepath.Join(local, "Docker", "wsl", "disk", "docker_data.vhdx"),
		filepath.Join(local, "Docker", "wsl", "data", "ext4.vhdx"),
	}
	for _, c := range candidates {
		if _, err := os.Stat(c); err == nil {
			return c
		}
	}
	return candidates[0]
}

// DiskpartScript builds the (safe, non-destructive) diskpart commands that
// compact a vhdx — it reclaims empty blocks only, no format change.
func DiskpartScript(vhdx string) string {
	// Quote with literal double-quotes (NOT %q, which would Go-escape the
	// backslashes into \\, a path diskpart rejects).
	return fmt.Sprintf("select vdisk file=\"%s\"\nattach vdisk readonly\ncompact vdisk\ndetach vdisk\nexit\n", vhdx)
}

// CompactScript builds the self-elevating PowerShell that quits Docker, shuts
// down WSL, compacts the vhdx via diskpart, and restarts Docker. It is written
// to disk and launched because the compact needs administrator rights.
func CompactScript(vhdx string) string {
	return fmt.Sprintf(`# Auto-generated by 'lf cleanup --compact'. Reclaims the Docker WSL2 disk to C:.
# SAFE: diskpart 'compact vdisk' frees empty blocks only — data is untouched.
$ErrorActionPreference = 'Stop'
$vhdx = '%s'
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    Start-Process powershell -Verb RunAs -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File',$PSCommandPath)
    exit
}
"Free on C: BEFORE: {0:N1} GB" -f ((Get-PSDrive C).Free/1GB)
Get-Process "Docker Desktop","com.docker.backend","com.docker.proxy" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 4
wsl --shutdown
Start-Sleep -Seconds 6
@"
select vdisk file="$vhdx"
attach vdisk readonly
compact vdisk
detach vdisk
exit
"@ | diskpart | Out-Host
"Free on C: AFTER:  {0:N1} GB" -f ((Get-PSDrive C).Free/1GB)
Start-Process "C:\Program Files\Docker\Docker\Docker Desktop.exe"
Write-Host "Done. Dev containers (unless-stopped) auto-recover in ~1-2 min."
Read-Host "Press Enter to close"
`, vhdx)
}

// WriteCompactScript writes the compact script to dir and returns its path.
func WriteCompactScript(dir, vhdx string) (string, error) {
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return "", err
	}
	path := filepath.Join(dir, "compact-docker-disk.ps1")
	if err := os.WriteFile(path, []byte(CompactScript(vhdx)), 0o644); err != nil {
		return "", err
	}
	return path, nil
}

// --- helpers ---

func bytesToGB(b int64) float64 { return float64(b) / (1024 * 1024 * 1024) }

func driveFreeGB(ctx context.Context, r Runner, letter string) float64 {
	out, err := r.Run(ctx, "powershell", "-NoProfile", "-Command",
		fmt.Sprintf("[math]::Round((Get-PSDrive %s).Free/1GB,2)", letter))
	if err != nil {
		return 0
	}
	f, _ := strconv.ParseFloat(strings.TrimSpace(string(out)), 64)
	return f
}

func outLines(out []byte, _ error) []string {
	var lines []string
	for _, l := range strings.Split(string(out), "\n") {
		if l = strings.TrimSpace(l); l != "" {
			lines = append(lines, l)
		}
	}
	return lines
}

func dedupe(in []string) []string {
	seen := map[string]bool{}
	var out []string
	for _, s := range in {
		if !seen[s] {
			seen[s] = true
			out = append(out, s)
		}
	}
	return out
}
