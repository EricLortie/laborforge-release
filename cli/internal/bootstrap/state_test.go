package bootstrap

import (
	"path/filepath"
	"testing"
)

func TestResumeMarkAndIsDone(t *testing.T) {
	r := &ResumeState{}
	if r.IsDone(StepEnableWSL2) {
		t.Fatal("fresh state should have nothing done")
	}
	r.Mark(StepEnableWSL2)
	r.Mark(StepEnableWSL2) // idempotent
	if !r.IsDone(StepEnableWSL2) {
		t.Error("marked step should be done")
	}
	if len(r.Completed) != 1 {
		t.Errorf("Mark should be idempotent, got %v", r.Completed)
	}
	if r.UpdatedAt == "" {
		t.Error("Mark should stamp UpdatedAt")
	}
}

func TestResumeRoundTrip(t *testing.T) {
	path := filepath.Join(t.TempDir(), "nested", "bootstrap-progress.json")

	// Missing file → empty state, no error.
	loaded, err := LoadResume(path)
	if err != nil {
		t.Fatalf("LoadResume(missing): %v", err)
	}
	if len(loaded.Completed) != 0 {
		t.Fatalf("missing file should load empty, got %v", loaded)
	}

	loaded.OS = OSWindows
	loaded.Mark(StepEnableWSL2)
	loaded.Mark(StepInstallDocker)
	if err := SaveResume(path, loaded); err != nil { // also creates the dir
		t.Fatalf("SaveResume: %v", err)
	}

	again, err := LoadResume(path)
	if err != nil {
		t.Fatalf("LoadResume: %v", err)
	}
	if again.OS != OSWindows || !again.IsDone(StepEnableWSL2) || !again.IsDone(StepInstallDocker) {
		t.Errorf("round trip lost data: %+v", again)
	}
}

func TestClearResume(t *testing.T) {
	path := filepath.Join(t.TempDir(), "bootstrap-progress.json")
	// Clearing a non-existent file is a no-op.
	if err := ClearResume(path); err != nil {
		t.Fatalf("ClearResume(missing): %v", err)
	}
	r := &ResumeState{OS: OSLinux}
	r.Mark(StepStartDocker)
	if err := SaveResume(path, r); err != nil {
		t.Fatalf("SaveResume: %v", err)
	}
	if err := ClearResume(path); err != nil {
		t.Fatalf("ClearResume: %v", err)
	}
	after, _ := LoadResume(path)
	if len(after.Completed) != 0 {
		t.Errorf("cleared marker should load empty, got %+v", after)
	}
}
