package compose

import (
	"os"
	"path/filepath"
	"testing"
)

// withCwd temporarily chdirs to dir for the duration of fn, restoring the
// original CWD on return.  Test helpers shouldn't leak state between cases.
func withCwd(t *testing.T, dir string, fn func()) {
	t.Helper()
	orig, err := os.Getwd()
	if err != nil {
		t.Fatalf("getwd: %v", err)
	}
	t.Cleanup(func() { _ = os.Chdir(orig) })
	if err := os.Chdir(dir); err != nil {
		t.Fatalf("chdir %q: %v", dir, err)
	}
	fn()
}

func TestComposeFileCandidates(t *testing.T) {
	devCands := composeFileCandidates(EnvDev)
	if len(devCands) != 2 {
		t.Fatalf("dev expected 2 candidates, got %d: %v", len(devCands), devCands)
	}
	if devCands[0] != filepath.Join("docker", "docker-compose.dev.yml") {
		t.Errorf("dev first candidate = %q, want docker/docker-compose.dev.yml", devCands[0])
	}
	if devCands[1] != "docker-compose.dev.yml" {
		t.Errorf("dev second candidate = %q, want docker-compose.dev.yml", devCands[1])
	}

	prodCands := composeFileCandidates(EnvProd)
	if prodCands[0] != filepath.Join("docker", "docker-compose.yml") {
		t.Errorf("prod first candidate = %q, want docker/docker-compose.yml", prodCands[0])
	}
}

func TestHasComposeFile_DockerSubdir(t *testing.T) {
	dir := t.TempDir()
	dockerDir := filepath.Join(dir, "docker")
	if err := os.Mkdir(dockerDir, 0755); err != nil {
		t.Fatal(err)
	}
	composeFile := filepath.Join(dockerDir, "docker-compose.dev.yml")
	if err := os.WriteFile(composeFile, []byte("version: '3'"), 0644); err != nil {
		t.Fatal(err)
	}

	if !hasComposeFile(dir, EnvDev) {
		t.Errorf("expected hasComposeFile=true for dir with docker/docker-compose.dev.yml")
	}
	// Wrong env → no match.
	if hasComposeFile(dir, EnvProd) {
		t.Errorf("expected hasComposeFile=false for prod (only dev file present)")
	}
}

func TestHasComposeFile_RootFallback(t *testing.T) {
	// docker-compose.dev.yml at root instead of under docker/.
	dir := t.TempDir()
	composeFile := filepath.Join(dir, "docker-compose.dev.yml")
	if err := os.WriteFile(composeFile, []byte("x"), 0644); err != nil {
		t.Fatal(err)
	}
	if !hasComposeFile(dir, EnvDev) {
		t.Errorf("expected hasComposeFile=true for root-level compose file")
	}
}

func TestHasComposeFile_None(t *testing.T) {
	dir := t.TempDir()
	if hasComposeFile(dir, EnvDev) {
		t.Errorf("expected hasComposeFile=false for empty dir")
	}
}

func TestResolveProjectRoot_LaborForgeRootOverride(t *testing.T) {
	override := t.TempDir()
	t.Setenv("LABORFORGE_ROOT", override)

	got, err := resolveProjectRoot(EnvDev)
	if err != nil {
		t.Fatalf("resolveProjectRoot: %v", err)
	}
	if got != override {
		t.Errorf("got %q, want LABORFORGE_ROOT value %q", got, override)
	}
}

func TestResolveProjectRoot_WalksUpFromSubdir(t *testing.T) {
	// Lay out a fake project: root has docker/docker-compose.dev.yml,
	// and we'll cd into a nested subdir.
	root := t.TempDir()
	dockerDir := filepath.Join(root, "docker")
	if err := os.Mkdir(dockerDir, 0755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(
		filepath.Join(dockerDir, "docker-compose.dev.yml"),
		[]byte("x"), 0644,
	); err != nil {
		t.Fatal(err)
	}

	nested := filepath.Join(root, "cli", "internal", "tools", "database")
	if err := os.MkdirAll(nested, 0755); err != nil {
		t.Fatal(err)
	}

	t.Setenv("LABORFORGE_ROOT", "") // make sure override is unset

	withCwd(t, nested, func() {
		got, err := resolveProjectRoot(EnvDev)
		if err != nil {
			t.Fatalf("resolveProjectRoot: %v", err)
		}
		// On macOS the temp dir lives under /private/var; resolve symlinks
		// for the comparison so the test isn't brittle to OS-specific path
		// normalization.
		gotResolved, _ := filepath.EvalSymlinks(got)
		rootResolved, _ := filepath.EvalSymlinks(root)
		if gotResolved != rootResolved {
			t.Errorf("got %q (%q), want project root %q (%q)", got, gotResolved, root, rootResolved)
		}
	})
}

func TestResolveProjectRoot_FallsBackToCwdWhenNoMarker(t *testing.T) {
	// CWD has no compose file anywhere in the chain → returns CWD so the
	// caller's error message points at the right place.
	bareDir := t.TempDir()
	t.Setenv("LABORFORGE_ROOT", "")

	withCwd(t, bareDir, func() {
		got, err := resolveProjectRoot(EnvDev)
		if err != nil {
			t.Fatalf("resolveProjectRoot: %v", err)
		}
		gotResolved, _ := filepath.EvalSymlinks(got)
		bareResolved, _ := filepath.EvalSymlinks(bareDir)
		if gotResolved != bareResolved {
			t.Errorf("got %q, want CWD fallback %q", gotResolved, bareResolved)
		}
	})
}

func TestNewContext_ErrorMessageIncludesPathAndSuffix(t *testing.T) {
	bareDir := t.TempDir()
	t.Setenv("LABORFORGE_ROOT", "")

	withCwd(t, bareDir, func() {
		_, err := NewContext("", EnvDev)
		if err == nil {
			t.Fatal("expected error, got nil")
		}
		msg := err.Error()
		// Path should be in the error so the operator knows where the CLI
		// looked.  Note: error text contains the path that was walked,
		// which may be bareDir (fallback) — just check the env-specific
		// filename suffix is mentioned.
		if !contains(msg, "docker-compose.dev.yml") {
			t.Errorf("error %q should mention docker-compose.dev.yml", msg)
		}
		if !contains(msg, "LABORFORGE_ROOT") {
			t.Errorf("error %q should mention LABORFORGE_ROOT", msg)
		}
	})
}

func contains(s, sub string) bool {
	for i := 0; i+len(sub) <= len(s); i++ {
		if s[i:i+len(sub)] == sub {
			return true
		}
	}
	return false
}
