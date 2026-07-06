//go:build windows

package main

import (
	"os/exec"
	"syscall"
)

// openPath opens a file/folder with its default handler (e.g. the log in Notepad),
// without flashing a console.
func openPath(path string) error {
	cmd := exec.Command("cmd", "/c", "start", "", path)
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000} // CREATE_NO_WINDOW
	return cmd.Start()
}

// openTerminal launches the command in a NEW, VISIBLE console window that stays
// open (`cmd /k`) — the native terminal experience, where the OS owns streaming.
func openTerminal(title, command string) error {
	return exec.Command("cmd", "/c", "start", title, "cmd", "/k", command).Start()
}
