package appservice

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// upsertEnvFile edits the file that holds the dev stack's secrets, so its
// load-bearing contract is: update only the managed keys, never lose anything
// else (secrets, comments, ordering).
func TestUpsertEnvFile_PreservesSecretsAndComments(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, ".env")
	original := strings.Join([]string{
		"# LaborForge dev env",
		"APP_SECRET=super-secret-do-not-lose",
		"INTERNAL_SERVICE_JWT_SECRET=jwt-keep-me",
		"CONCURRENCY_PROFILE=cloud", // existing managed key — should be updated in place
		"",
		"# trailing comment",
		"STRIPE_SECRET_KEY=sk_test_keepme",
	}, "\n") + "\n"
	if err := os.WriteFile(path, []byte(original), 0o644); err != nil {
		t.Fatal(err)
	}

	err := upsertEnvFile(path, map[string]string{
		envConcurrencyProfile: "aggressive", // update existing
		envWorkerConcurrency:  "8",          // append new
		envWorkerPool:         "",           // append empty (falls back to compose default)
	})
	if err != nil {
		t.Fatalf("upsertEnvFile: %v", err)
	}

	got := readEnvFile(path)
	// Secrets + unrelated keys preserved verbatim.
	for k, want := range map[string]string{
		"APP_SECRET":                  "super-secret-do-not-lose",
		"INTERNAL_SERVICE_JWT_SECRET": "jwt-keep-me",
		"STRIPE_SECRET_KEY":           "sk_test_keepme",
	} {
		if got[k] != want {
			t.Errorf("secret %s = %q, want %q (must be preserved)", k, got[k], want)
		}
	}
	// Managed key updated in place.
	if got[envConcurrencyProfile] != "aggressive" {
		t.Errorf("%s = %q, want aggressive", envConcurrencyProfile, got[envConcurrencyProfile])
	}
	// New key appended.
	if got[envWorkerConcurrency] != "8" {
		t.Errorf("%s = %q, want 8", envWorkerConcurrency, got[envWorkerConcurrency])
	}
	// Comment preserved.
	raw, _ := os.ReadFile(path)
	if !strings.Contains(string(raw), "# trailing comment") {
		t.Error("comment line was lost")
	}
	// CONCURRENCY_PROFILE must appear exactly once (updated in place, not duplicated).
	if n := strings.Count(string(raw), "CONCURRENCY_PROFILE="); n != 1 {
		t.Errorf("CONCURRENCY_PROFILE appears %d times, want 1", n)
	}
}

func TestUpsertEnvFile_CreatesWhenAbsent(t *testing.T) {
	path := filepath.Join(t.TempDir(), "sub", ".env")
	if err := upsertEnvFile(path, map[string]string{envConcurrencyProfile: "balanced"}); err != nil {
		t.Fatalf("upsertEnvFile (create): %v", err)
	}
	if readEnvFile(path)[envConcurrencyProfile] != "balanced" {
		t.Error("created .env missing the key")
	}
}

func TestValidateTuning(t *testing.T) {
	ok := []TuningInput{
		{},
		{Profile: "aggressive", WorkerPool: "threads", WorkerConcurrency: "8"},
		{OllamaMaxLoaded: "2", OllamaKeepAlive: "5m"},
		{OllamaKeepAlive: "-1"},
		{OllamaKeepAlive: "300"},
	}
	for _, in := range ok {
		if err := validateTuning(in); err != nil {
			t.Errorf("validateTuning(%+v) = %v, want nil", in, err)
		}
	}
	bad := []TuningInput{
		{Profile: "turbo"},
		{WorkerPool: "fork"},
		{WorkerConcurrency: "0"},
		{WorkerConcurrency: "abc"},
		{OllamaKeepAlive: "soon"},
	}
	for _, in := range bad {
		if err := validateTuning(in); err == nil {
			t.Errorf("validateTuning(%+v) = nil, want error", in)
		}
	}
}
