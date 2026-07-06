package healthtools

import (
	"bytes"
	"fmt"
	"strings"

	"github.com/laborforge/cli/internal/executil"
)

// runDockerCapture runs “docker <args...>“ and returns stdout.
//
// On success: stderr is discarded.  Healthtools probes are intentionally
// noisy-tolerant — “docker inspect <nonexistent>“ produces
// “Error: No such container“ on stderr which would just clutter the
// doctor output.
//
// On failure: stderr is folded into the returned error so the operator
// sees the actual upstream message instead of a bare “exit status N“.
// Falls back to stdout when stderr is empty (some psql failures route
// diagnostics there in “-tA“ quiet mode).  Returns the raw error
// untouched when both buffers are empty (OOM-kill etc.).
//
// Preserves “errors.Is(returned, original)“ so any caller doing typed
// handling keeps working.
//
// Mirrors the “runDockerCapture“ in
// “cli/internal/tools/database/migrate.go“ so both subsystems share a
// uniform error-surfacing pattern.  The two cannot share an import
// because both live under “internal/“ and importing across sibling
// packages would create a dependency cycle for no real benefit at this
// scale (~30 LOC).
func runDockerCapture(args ...string) (string, error) {
	cmd := executil.Command("docker", args...)
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	err := cmd.Run()
	return stdout.String(), formatExecError(stdout.String(), stderr.String(), err)
}

// formatExecError folds stderr into the error returned by “cmd.Run()“
// so the operator sees the actual upstream message instead of an opaque
// exit status.  See “runDockerCapture“ for the fold rules.
func formatExecError(stdout, stderr string, err error) error {
	if err == nil {
		return nil
	}
	msg := strings.TrimSpace(stderr)
	if msg == "" {
		msg = strings.TrimSpace(stdout)
	}
	if msg == "" {
		return err
	}
	return fmt.Errorf("%w: %s", err, msg)
}
