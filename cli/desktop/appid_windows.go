//go:build windows

package main

import (
	"unsafe"

	"golang.org/x/sys/windows"
)

// setAppUserModelID gives the process a stable taskbar identity. Without it
// Windows derives identity from the exe path, so a rebuilt/dev/installed copy
// each look like a different app and the running window may not group under a
// pinned shortcut. A fixed AppUserModelID makes pinning + window grouping
// behave consistently across builds.
func setAppUserModelID() {
	id, err := windows.UTF16PtrFromString("LaborForge.Desktop")
	if err != nil {
		return
	}
	proc := windows.NewLazySystemDLL("shell32.dll").NewProc("SetCurrentProcessExplicitAppUserModelID")
	_, _, _ = proc.Call(uintptr(unsafe.Pointer(id)))
}
