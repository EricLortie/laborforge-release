package appservice

import (
	"encoding/json"
	"os"
	"path/filepath"
)

// DesktopConfig persists the desktop shell's preferences.
type DesktopConfig struct {
	// DefaultMode is the surface the app lands on at startup (shell | site).
	DefaultMode Mode `json:"default_mode"`
}

func desktopConfigPath() (string, error) {
	home, err := os.UserHomeDir()
	if err != nil {
		return "", err
	}
	return filepath.Join(home, ".laborforge", "desktop.json"), nil
}

// LoadConfig reads the desktop config, defaulting to shell mode. A missing or
// unreadable file is not an error — it yields the default.
func LoadConfig() DesktopConfig {
	cfg := DesktopConfig{DefaultMode: ModeShell}
	path, err := desktopConfigPath()
	if err != nil {
		return cfg
	}
	data, err := os.ReadFile(path)
	if err != nil {
		return cfg
	}
	_ = json.Unmarshal(data, &cfg)
	if cfg.DefaultMode != ModeShell && cfg.DefaultMode != ModeSite {
		cfg.DefaultMode = ModeShell
	}
	return cfg
}

// SaveConfig persists the desktop config.
func SaveConfig(cfg DesktopConfig) error {
	path, err := desktopConfigPath()
	if err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	data, err := json.MarshalIndent(cfg, "", "  ")
	if err != nil {
		return err
	}
	return os.WriteFile(path, data, 0o644)
}

// GetDefaultMode returns the configured landing surface.
func (s *Service) GetDefaultMode() string {
	return string(LoadConfig().DefaultMode)
}

// SetDefaultMode persists the landing surface ("shell" or "site").
func (s *Service) SetDefaultMode(mode string) error {
	m := Mode(mode)
	if m != ModeShell && m != ModeSite {
		m = ModeShell
	}
	return SaveConfig(DesktopConfig{DefaultMode: m})
}
