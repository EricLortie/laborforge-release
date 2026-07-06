//go:build windows

package appservice

import (
	"context"
	"fmt"
	"strings"
)

// hostUserEnv reads a persistent User-scope environment variable from the
// registry (where Ollama picks it up at launch) — not this process's env, which
// is a stale snapshot. Empty string when unset or on error.
func (s *Service) hostUserEnv(ctx context.Context, key string) string {
	out, err := s.runner.Run(ctx, "powershell", "-NoProfile", "-Command",
		fmt.Sprintf("[Environment]::GetEnvironmentVariable('%s','User')", key))
	if err != nil {
		return ""
	}
	v := strings.TrimSpace(string(out))
	if strings.EqualFold(v, "null") {
		return ""
	}
	return v
}

// setHostUserEnv persists (or clears, when val is empty) a User-scope env var.
// Returns true when the value actually changed, so the caller knows whether an
// Ollama restart is warranted. The val is validated upstream (digits / known
// duration), so single-quoting it is safe.
func (s *Service) setHostUserEnv(ctx context.Context, key, val string) bool {
	if s.hostUserEnv(ctx, key) == val {
		return false
	}
	var cmd string
	if val == "" {
		cmd = fmt.Sprintf("[Environment]::SetEnvironmentVariable('%s',$null,'User')", key)
	} else {
		cmd = fmt.Sprintf("[Environment]::SetEnvironmentVariable('%s','%s','User')", key, val)
	}
	if _, err := s.runner.Run(ctx, "powershell", "-NoProfile", "-Command", cmd); err != nil {
		return false
	}
	return true
}

// restartOllama stops the host Ollama processes and relaunches the server so a
// fresh process inherits the just-updated User env. Best-effort; the operator
// owns this engine, so this only runs when they opt in via the Apply dialog.
func (s *Service) restartOllama(ctx context.Context) error {
	script := strings.Join([]string{
		"$ErrorActionPreference='SilentlyContinue'",
		"Stop-Process -Name 'ollama app','ollama' -Force",
		"Start-Sleep -Seconds 2",
		"$exe=(Get-Command ollama -ErrorAction SilentlyContinue).Source",
		"if (-not $exe) { throw 'ollama not found on PATH' }",
		"Start-Process -FilePath $exe -ArgumentList 'serve' -WindowStyle Hidden",
	}, "; ")
	if _, err := s.runner.Run(ctx, "powershell", "-NoProfile", "-Command", script); err != nil {
		return fmt.Errorf("relaunch ollama: %w", err)
	}
	return nil
}
