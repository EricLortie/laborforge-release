package bootstrap

import (
	"context"
	"os/exec"

	"github.com/laborforge/cli/internal/executil"
)

// Runner abstracts process execution so executors can be unit-tested without
// mutating the host. The real implementation shells out; tests inject a fake
// that records the commands it was asked to run.
type Runner interface {
	// Look reports the resolved path of a command on PATH, or an error if absent.
	Look(name string) (string, error)
	// Run executes name+args and returns the combined stdout+stderr.
	Run(ctx context.Context, name string, args ...string) ([]byte, error)
}

type execRunner struct{}

func (execRunner) Look(name string) (string, error) { return exec.LookPath(name) }

func (execRunner) Run(ctx context.Context, name string, args ...string) ([]byte, error) {
	cmd := executil.CommandContext(ctx, name, args...)
	return cmd.CombinedOutput()
}

// DefaultRunner shells out to the real host.
func DefaultRunner() Runner { return execRunner{} }
