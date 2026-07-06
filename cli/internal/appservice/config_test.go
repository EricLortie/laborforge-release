package appservice

import (
	"testing"
)

func TestConfigDefaultsToShell(t *testing.T) {
	// Point HOME at an empty dir so no config file exists.
	t.Setenv("HOME", t.TempDir())
	t.Setenv("USERPROFILE", t.TempDir())
	if got := LoadConfig().DefaultMode; got != ModeShell {
		t.Errorf("default mode = %q, want shell", got)
	}
}

func TestConfigRoundTrip(t *testing.T) {
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("USERPROFILE", home)

	s := &Service{}
	if err := s.SetDefaultMode("site"); err != nil {
		t.Fatalf("SetDefaultMode: %v", err)
	}
	if got := s.GetDefaultMode(); got != "site" {
		t.Errorf("after set, GetDefaultMode = %q, want site", got)
	}

	// An invalid mode falls back to shell.
	if err := s.SetDefaultMode("bogus"); err != nil {
		t.Fatalf("SetDefaultMode bogus: %v", err)
	}
	if got := s.GetDefaultMode(); got != "shell" {
		t.Errorf("invalid mode should persist as shell, got %q", got)
	}
}
