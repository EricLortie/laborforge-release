//go:build windows

// Package winproc hides the console windows that Windows would otherwise pop for
// every child process a GUI app spawns. Without CREATE_NO_WINDOW, each
// docker/git/wmic/powershell call from the desktop shell flashes a console
// window — a visible artifact for end users, not just developers.
package winproc

import (
	"os/exec"
	"syscall"
)

// Hide configures cmd so its child process is created without a console window.
func Hide(cmd *exec.Cmd) {
	if cmd == nil {
		return
	}
	cmd.SysProcAttr = &syscall.SysProcAttr{
		HideWindow:    true,
		CreationFlags: 0x08000000, // CREATE_NO_WINDOW
	}
}
