//go:build !windows

package winproc

import "os/exec"

// Hide is a no-op off Windows, which has no detached-console-window concept.
func Hide(_ *exec.Cmd) {}
