//go:build windows

package main

import (
	"os/exec"
	"syscall"
)

// spawnRelaunch starts a detached helper that waits ~1s for this instance to
// exit (releasing the single-instance lock), then launches a fresh copy. The
// running exe can't overwrite itself, so a self-update rebuilds out-of-band and
// this just brings the new binary up cleanly.
func spawnRelaunch(exe string) error {
	cmd := exec.Command("cmd", "/c", `timeout /t 1 /nobreak >nul & start "" "`+exe+`"`)
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000} // CREATE_NO_WINDOW
	return cmd.Start()
}
