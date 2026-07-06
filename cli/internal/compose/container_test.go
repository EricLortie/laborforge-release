package compose

import (
	"os"
	"path/filepath"
	"testing"
)

func TestDefaultContainerName_FallbackWhenNoCompose(t *testing.T) {
	// CWD has no compose file and no marker anywhere up the tree → falls
	// back to the dev project name pattern.  This is the
	// "operator ran ``lf`` from outside the checkout" path.
	bareDir := t.TempDir()
	t.Setenv("LABORFORGE_ROOT", "")
	orig, _ := os.Getwd()
	t.Cleanup(func() { _ = os.Chdir(orig) })
	if err := os.Chdir(bareDir); err != nil {
		t.Fatal(err)
	}

	if got := DefaultContainerName("api"); got != "laborforge-dev-api-1" {
		t.Errorf("fallback container name = %q, want laborforge-dev-api-1", got)
	}
	if got := DefaultContainerName("postgres"); got != "laborforge-dev-postgres-1" {
		t.Errorf("fallback container name = %q, want laborforge-dev-postgres-1", got)
	}
}

func TestDefaultContainerName_UsesComposeWhenAvailable(t *testing.T) {
	// Lay out a fake project root with the dev compose file present.
	// Compose context succeeds, GetContainerName resolves through the
	// EnvDev project name (``laborforge-dev``).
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
	t.Setenv("LABORFORGE_ROOT", root)

	// Either path gives the same answer for dev — the test is that it
	// doesn't panic and the shape is right.
	if got := DefaultContainerName("api"); got != "laborforge-dev-api-1" {
		t.Errorf("compose-resolved container name = %q, want laborforge-dev-api-1", got)
	}
}

func TestDefaultContainerName_ArbitraryService(t *testing.T) {
	// The helper should handle any compose-service name without surprise,
	// since tools like healthtools iterate over an MCP-server list.
	t.Setenv("LABORFORGE_ROOT", "")
	bareDir := t.TempDir()
	orig, _ := os.Getwd()
	t.Cleanup(func() { _ = os.Chdir(orig) })
	if err := os.Chdir(bareDir); err != nil {
		t.Fatal(err)
	}

	for _, name := range []string{
		"api", "postgres", "frontend", "redis", "chroma",
		"worker", "worker-low", "celery-beat",
		"mcp-admin", "mcp-memory", "mcp-content",
	} {
		got := DefaultContainerName(name)
		want := "laborforge-dev-" + name + "-1"
		if got != want {
			t.Errorf("DefaultContainerName(%q) = %q, want %q", name, got, want)
		}
	}
}
