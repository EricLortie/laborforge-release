//go:build !windows

package main

import "os/exec"

func openPath(path string) error { return exec.Command("xdg-open", path).Start() }

func openTerminal(_ , command string) error {
	return exec.Command("x-terminal-emulator", "-e", "bash", "-lc", command).Start()
}
