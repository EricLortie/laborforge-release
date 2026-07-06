// Package executil wraps os/exec so every subprocess gets winproc.Hide on
// Windows. GUI apps and lf children (docker, git, powershell …) must not
// flash transient console windows — the desktop Console and polled Overview
// actions were especially noisy without this.
package executil

import (
	"context"
	"os/exec"

	"github.com/laborforge/cli/internal/winproc"
)

// Command is exec.Command with Hide applied (no console window on Windows).
func Command(name string, arg ...string) *exec.Cmd {
	cmd := exec.Command(name, arg...)
	winproc.Hide(cmd)
	return cmd
}

// CommandContext is exec.CommandContext with Hide applied.
func CommandContext(ctx context.Context, name string, arg ...string) *exec.Cmd {
	cmd := exec.CommandContext(ctx, name, arg...)
	winproc.Hide(cmd)
	return cmd
}
