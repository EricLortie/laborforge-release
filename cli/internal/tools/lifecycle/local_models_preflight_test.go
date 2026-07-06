package lifecycle

import (
	"strings"
	"testing"
)

func TestOllamaConcurrencyWarning(t *testing.T) {
	cases := []struct {
		name     string
		env      string // "" means unset
		wantWarn bool
	}{
		{"unset warns", "", true},
		{"one warns", "1", true},
		{"zero warns", "0", true},
		{"junk warns", "not-a-number", true},
		{"two is fine", "2", false},
		{"three is fine", "3", false},
		{"padded two is fine", " 2 ", false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if tc.env == "" {
				t.Setenv("OLLAMA_MAX_LOADED_MODELS", "x")
				// t.Setenv can't unset; emulate unset by clearing via the empty-string path.
				t.Setenv("OLLAMA_MAX_LOADED_MODELS", "")
			} else {
				t.Setenv("OLLAMA_MAX_LOADED_MODELS", tc.env)
			}
			got := OllamaConcurrencyWarning()
			if tc.wantWarn && got == "" {
				t.Errorf("env=%q: expected a warning, got none", tc.env)
			}
			if !tc.wantWarn && got != "" {
				t.Errorf("env=%q: expected no warning, got %q", tc.env, got)
			}
			if tc.wantWarn && !strings.Contains(got, "OLLAMA_MAX_LOADED_MODELS=2") {
				t.Errorf("env=%q: warning should name the fix, got %q", tc.env, got)
			}
		})
	}
}
