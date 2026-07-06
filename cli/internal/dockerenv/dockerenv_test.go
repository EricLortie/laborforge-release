package dockerenv

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func readBack(t *testing.T, root string) map[string]string {
	t.Helper()
	vals, _ := readEnv(filepath.Join(root, "docker", ".env"))
	return vals
}

func TestEnsureSecrets_FreshClone_GeneratesAllThree(t *testing.T) {
	root := t.TempDir()

	gen, err := EnsureSecrets(root)
	if err != nil {
		t.Fatalf("EnsureSecrets: %v", err)
	}
	if len(gen) != len(ManagedSecrets) {
		t.Fatalf("expected %d generated, got %d (%v)", len(ManagedSecrets), len(gen), gen)
	}

	vals := readBack(t, root)
	seen := map[string]bool{}
	for _, k := range ManagedSecrets {
		v := vals[k]
		if strings.TrimSpace(v) == "" {
			t.Errorf("%s not written", k)
		}
		if seen[v] {
			t.Errorf("%s reuses another secret's value — trust domains must differ", k)
		}
		seen[v] = true
	}

	// File must be 0600 (best-effort on Windows, where perms are coarser).
	info, err := os.Stat(filepath.Join(root, "docker", ".env"))
	if err != nil {
		t.Fatalf("stat: %v", err)
	}
	if mode := info.Mode().Perm(); mode&0o077 != 0 && os.PathSeparator == '/' {
		t.Errorf("docker/.env is group/world accessible: %v", mode)
	}
}

func TestEnsureSecrets_Idempotent_NeverRotates(t *testing.T) {
	root := t.TempDir()
	if _, err := EnsureSecrets(root); err != nil {
		t.Fatalf("first EnsureSecrets: %v", err)
	}
	before := readBack(t, root)

	gen, err := EnsureSecrets(root)
	if err != nil {
		t.Fatalf("second EnsureSecrets: %v", err)
	}
	if len(gen) != 0 {
		t.Fatalf("second run rotated secrets: %v", gen)
	}
	after := readBack(t, root)
	for _, k := range ManagedSecrets {
		if before[k] != after[k] {
			t.Errorf("%s changed across runs: %q -> %q", k, before[k], after[k])
		}
	}
}

func TestEnsureSecrets_PreservesExistingValuesAndOtherLines(t *testing.T) {
	root := t.TempDir()
	if err := os.MkdirAll(filepath.Join(root, "docker"), 0o755); err != nil {
		t.Fatal(err)
	}
	// An operator-authored .env: a real APP_SECRET, an unrelated key, an EMPTY
	// AUTH_SECRET line, and no INTERNAL_SERVICE_JWT_SECRET at all.
	seed := "# my notes\nAPP_SECRET=operator-provided-value\nSOME_OTHER_KEY=keepme\nAUTH_SECRET=\n"
	path := filepath.Join(root, "docker", ".env")
	if err := os.WriteFile(path, []byte(seed), 0o600); err != nil {
		t.Fatal(err)
	}

	gen, err := EnsureSecrets(root)
	if err != nil {
		t.Fatalf("EnsureSecrets: %v", err)
	}
	// AUTH_SECRET (empty) and INTERNAL_SERVICE_JWT_SECRET (absent) should be
	// generated; APP_SECRET (set) should not.
	if got := strings.Join(gen, ","); got != "AUTH_SECRET,INTERNAL_SERVICE_JWT_SECRET" {
		t.Fatalf("unexpected generated set: %q", got)
	}

	vals := readBack(t, root)
	if vals["APP_SECRET"] != "operator-provided-value" {
		t.Errorf("APP_SECRET overwritten: %q", vals["APP_SECRET"])
	}
	if vals["SOME_OTHER_KEY"] != "keepme" {
		t.Errorf("unrelated key lost: %q", vals["SOME_OTHER_KEY"])
	}
	if strings.TrimSpace(vals["AUTH_SECRET"]) == "" {
		t.Error("empty AUTH_SECRET not filled")
	}
	if strings.TrimSpace(vals["INTERNAL_SERVICE_JWT_SECRET"]) == "" {
		t.Error("missing INTERNAL_SERVICE_JWT_SECRET not added")
	}

	raw, _ := os.ReadFile(path)
	if !strings.Contains(string(raw), "# my notes") {
		t.Error("operator comment lost")
	}
}

func TestEnsureSecrets_EmptyRoot(t *testing.T) {
	if _, err := EnsureSecrets("  "); err == nil {
		t.Fatal("expected error for empty root")
	}
}
