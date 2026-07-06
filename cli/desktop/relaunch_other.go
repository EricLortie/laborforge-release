//go:build !windows

package main

import "os/exec"

// spawnRelaunch (non-Windows) launches a fresh copy directly.
func spawnRelaunch(exe string) error {
	return exec.Command(exe).Start()
}
