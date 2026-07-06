package lifecycle

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// The host-side fallback is what guarantees a reset's forensics survive even
// when the api container is mid-recreate and the DB-enriched in-container
// writer can't run (the failure mode that dropped artifacts on 2026-06-15).
func TestWriteRawResetArtifactFallback(t *testing.T) {
	root := findRepoRoot()
	if root == "" {
		t.Skip("repo root not found from test cwd; skipping host-side fallback test")
	}

	runID := "test_fallback_artifact_unique"
	dir := filepath.Join(root, "logs", "reset_results", runID)
	defer os.RemoveAll(dir)

	payload, _ := json.Marshal(map[string]any{
		"run_id":      runID,
		"seed_output": "captured seed stdout",
		"steps":       []string{"seed", "verify"},
	})

	path, err := writeRawResetArtifactFallback(runID, payload)
	if err != nil {
		t.Fatalf("writeRawResetArtifactFallback returned error: %v", err)
	}
	if !strings.HasSuffix(filepath.ToSlash(path), "logs/reset_results/"+runID+"/reset_input.json") {
		t.Fatalf("unexpected fallback path: %s", path)
	}

	got, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("could not read back the fallback artifact: %v", err)
	}
	if string(got) != string(payload) {
		t.Fatalf("fallback content mismatch:\n got: %s\nwant: %s", got, payload)
	}
}
