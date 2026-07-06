package lifecycle

import (
	"context"
	"fmt"
	"os"
	"os/exec"
	"time"

	"github.com/laborforge/cli/internal/executil"
)

// CheckDockerDaemonReady verifies the Docker daemon is responsive BEFORE the
// reset's destructive `down -v`. Without it a stopped Docker Desktop surfaces
// three steps later as an opaque compose failure — the cleanup `down` is only a
// warning, so the reset marches on and dies deep in the bring-up, after the DB
// is already gone. A fast upfront `docker info` turns that into one actionable
// message before anything is wiped.
func CheckDockerDaemonReady() error {
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	cmd := executil.CommandContext(ctx, "docker", "info")
	if err := cmd.Run(); err != nil {
		return fmt.Errorf(
			"Docker daemon is not responding — start Docker Desktop (or `dockerd`) and wait for it to be ready, then re-run. (`docker info` failed: %v)",
			err,
		)
	}
	return nil
}

// streamComposeBuild builds the given services with output streamed LIVE to the
// terminal (docker's own progress renderer), instead of buffering the whole log
// like the `up -d` path does via CombinedOutput. The first reset builds ~40
// images; without this the build ran silently for 10–30 min under "Starting all
// services", indistinguishable from a hang. `docker compose build` is
// idempotent — a fast no-op once images are current — so re-runs are unaffected,
// and services without a build directive (postgres, redis, external images) are
// simply skipped by compose.
func streamComposeBuild(composeFile string, composeEnv []string, useV2 bool, services []string) error {
	args := buildComposeArgs(useV2, composeFile)
	args = append(args, "build")
	args = append(args, services...)

	var cmd *exec.Cmd
	if useV2 {
		cmd = executil.Command("docker", args...)
	} else {
		cmd = executil.Command("docker-compose", args...)
	}
	cmd.Env = composeEnv
	// Inherit the CLI's stdout/stderr so docker's build progress renders live in
	// the operator's terminal (no scanner, no 64KB line cap — the OS streams it).
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	return cmd.Run()
}
