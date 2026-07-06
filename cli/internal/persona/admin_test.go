package persona

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// writeAdminPackage writes a minimal admin/agent.yaml under
// <root>/imports/packages/agents/admin/agent.yaml with the given content.
func writeAdminPackage(t *testing.T, root, persona, instructions string) string {
	t.Helper()
	dir := filepath.Join(root, "imports", "packages", "agents", "admin")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatalf("mkdir: %v", err)
	}
	path := filepath.Join(dir, "agent.yaml")
	body := "name: Admin\nslug: admin\npersona: " + yamlBlock(persona) + "\ninstructions: " + yamlBlock(instructions) + "\n"
	if err := os.WriteFile(path, []byte(body), 0o644); err != nil {
		t.Fatalf("write: %v", err)
	}
	return path
}

func yamlBlock(s string) string {
	// Always use literal block scalar so embedded newlines & quotes survive.
	lines := strings.Split(s, "\n")
	var b strings.Builder
	b.WriteString("|\n")
	for _, l := range lines {
		b.WriteString("  ")
		b.WriteString(l)
		b.WriteString("\n")
	}
	return strings.TrimRight(b.String(), "\n")
}

// ---- happy path -------------------------------------------------------------

func Test_LoadAdmin_finds_yaml_in_current_directory(t *testing.T) {
	tmp := t.TempDir()
	want := writeAdminPackage(t, tmp, "I am Admin.", "Do admin things.")
	got, err := LoadAdmin(tmp)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if got.SourcePath != want {
		t.Fatalf("loaded from %q, want %q", got.SourcePath, want)
	}
	if got.Persona != "I am Admin." {
		t.Errorf("persona=%q, want 'I am Admin.'", got.Persona)
	}
	if got.Instructions != "Do admin things." {
		t.Errorf("instructions=%q, want 'Do admin things.'", got.Instructions)
	}
}

func Test_LoadAdmin_walks_up_to_find_yaml(t *testing.T) {
	tmp := t.TempDir()
	writeAdminPackage(t, tmp, "I am Admin.", "Do admin things.")
	// Pretend we're three levels deep — the CLI binary might be at
	// repo/cli/cmd/laborforge or similar.
	deep := filepath.Join(tmp, "a", "b", "c")
	if err := os.MkdirAll(deep, 0o755); err != nil {
		t.Fatalf("mkdir deep: %v", err)
	}
	got, err := LoadAdmin(deep)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if !strings.Contains(got.SourcePath, tmp) {
		t.Errorf("loaded from %q, expected path under %q", got.SourcePath, tmp)
	}
}

func Test_LoadAdmin_respects_LABORFORGE_REPO_ROOT(t *testing.T) {
	override := t.TempDir()
	writeAdminPackage(t, override, "Override persona.", "Override instructions.")
	t.Setenv("LABORFORGE_REPO_ROOT", override)

	// startDir is somewhere else with NO admin package. Without the env
	// override the loader would fail; with it set, the override wins.
	other := t.TempDir()
	got, err := LoadAdmin(other)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if got.Persona != "Override persona." {
		t.Errorf("persona=%q, want 'Override persona.'", got.Persona)
	}
}

// ---- failure modes ---------------------------------------------------------

func Test_LoadAdmin_returns_error_when_package_missing(t *testing.T) {
	tmp := t.TempDir()
	_, err := LoadAdmin(tmp)
	if err == nil {
		t.Fatal("expected error for missing package, got nil")
	}
	if !strings.Contains(err.Error(), "not found") {
		t.Errorf("error %q should mention 'not found' to be actionable", err.Error())
	}
}

func Test_LoadAdmin_returns_error_when_both_persona_and_instructions_empty(t *testing.T) {
	tmp := t.TempDir()
	writeAdminPackage(t, tmp, "", "")
	_, err := LoadAdmin(tmp)
	if err == nil {
		t.Fatal("expected error for empty persona+instructions, got nil")
	}
}

// ---- system prompt assembly -----------------------------------------------

func Test_BuildSystemPrompt_includes_persona_instructions_and_mode(t *testing.T) {
	a := &AdminPersona{
		Name:         "Admin",
		Persona:      "I am Admin, ops director.",
		Instructions: "Always investigate before reporting.",
	}
	prompt := a.BuildSystemPrompt("")
	for _, want := range []string{
		"I am Admin, ops director.",
		"Always investigate before reporting.",
		"# Mode",
		"without an active connection to the platform API",
	} {
		if !strings.Contains(prompt, want) {
			t.Errorf("prompt missing %q\nfull prompt:\n%s", want, prompt)
		}
	}
}

func Test_BuildSystemPrompt_appends_extra_context_when_present(t *testing.T) {
	a := &AdminPersona{Persona: "p", Instructions: "i"}
	prompt := a.BuildSystemPrompt("reset just finished, summarize.")
	if !strings.Contains(prompt, "# Session context") {
		t.Error("expected 'Session context' header when extraContext supplied")
	}
	if !strings.Contains(prompt, "reset just finished, summarize.") {
		t.Error("extra context body missing from prompt")
	}
}

func Test_BuildSystemPrompt_omits_session_context_section_when_empty(t *testing.T) {
	a := &AdminPersona{Persona: "p", Instructions: "i"}
	prompt := a.BuildSystemPrompt("   ")
	if strings.Contains(prompt, "# Session context") {
		t.Error("Session context header should be omitted when extraContext is whitespace")
	}
}

// ---- candidate-path ordering pin ------------------------------------------

func Test_candidatePaths_env_var_first(t *testing.T) {
	t.Setenv("LABORFORGE_REPO_ROOT", "/repo/root")
	paths := candidatePaths("/work/dir")
	if len(paths) == 0 {
		t.Fatal("no candidate paths returned")
	}
	if !strings.HasPrefix(paths[0], "/repo/root") &&
		!strings.HasPrefix(paths[0], filepath.FromSlash("/repo/root")) {
		t.Errorf("expected env-var path first, got %q", paths[0])
	}
}

func Test_candidatePaths_walks_up_when_no_env_var(t *testing.T) {
	t.Setenv("LABORFORGE_REPO_ROOT", "")
	paths := candidatePaths(filepath.Join("a", "b", "c"))
	if len(paths) < 2 {
		t.Fatalf("expected multiple walked candidates, got %d", len(paths))
	}
	// First should anchor at the start dir; subsequent should climb.
	if !strings.Contains(paths[0], filepath.Join("a", "b", "c")) {
		t.Errorf("first candidate %q does not contain start dir", paths[0])
	}
}
