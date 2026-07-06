//go:build !windows

package main

// setAppUserModelID is a no-op off Windows.
func setAppUserModelID() {}
