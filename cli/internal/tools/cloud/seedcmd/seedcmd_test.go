package seedcmd

import (
	"strings"
	"testing"
)

func TestBuildUsesGatedEntrypointAndFlagOrder(t *testing.T) {
	cmd := Build(map[string]string{
		"SEED_ECOSYSTEM_SLUGS": "admin,hipster-energy",
		"SEED_PROFILE":         "prod_launch",
	})

	// Canonical gated entrypoint, never the legacy module.
	if !strings.Contains(cmd, RemoteSeedEntrypoint) {
		t.Fatalf("missing canonical entrypoint %q: %s", RemoteSeedEntrypoint, cmd)
	}
	if strings.Contains(cmd, "seed_complete_database") {
		t.Fatalf("must not use the legacy seed_complete_database entrypoint: %s", cmd)
	}

	// -e flags must precede the `api` service token (docker compose exec
	// semantics: flags after the service name go to the in-container process).
	apiIdx := strings.Index(cmd, " api ")
	slugIdx := strings.Index(cmd, "-e SEED_ECOSYSTEM_SLUGS=")
	if apiIdx < 0 || slugIdx < 0 {
		t.Fatalf("expected both ` api ` token and -e flag in: %s", cmd)
	}
	if slugIdx > apiIdx {
		t.Fatalf("-e flags must precede the api token: %s", cmd)
	}

	// Deterministic key-sorted order: SEED_ECOSYSTEM_SLUGS before SEED_PROFILE.
	if strings.Index(cmd, "SEED_ECOSYSTEM_SLUGS") > strings.Index(cmd, "SEED_PROFILE") {
		t.Fatalf("env flags should be key-sorted: %s", cmd)
	}
}

func TestBuildEmptyEnvHasNoFlags(t *testing.T) {
	cmd := Build(nil)
	if strings.Contains(cmd, "-e ") {
		t.Fatalf("empty env should produce no -e flags: %s", cmd)
	}
	if !strings.Contains(cmd, "exec -T api "+RemoteSeedEntrypoint) {
		t.Fatalf("empty-env command should be `exec -T api <entrypoint>`: %s", cmd)
	}
}

func TestShellQuoteEscapesSingleQuote(t *testing.T) {
	if got, want := ShellQuote("a'b"), `'a'\''b'`; got != want {
		t.Fatalf("ShellQuote(\"a'b\") = %q, want %q", got, want)
	}
}

func TestExecEnvArgsQuotesCommaValue(t *testing.T) {
	if got, want := ExecEnvArgs(map[string]string{"K": "v1,v2"}), "-e K='v1,v2'"; got != want {
		t.Fatalf("ExecEnvArgs = %q, want %q", got, want)
	}
}
