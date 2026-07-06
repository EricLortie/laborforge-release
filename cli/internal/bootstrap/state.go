package bootstrap

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"time"
)

// ResumeState records bootstrap progress so a reboot (e.g. after enabling WSL2)
// can resume instead of restarting. v1 resume is user-initiated: the user
// re-runs the command/app after restarting, and completed steps are skipped.
type ResumeState struct {
	OS        OS       `json:"os"`
	Completed []StepID `json:"completed"`
	UpdatedAt string   `json:"updated_at"`
}

// IsDone reports whether a step has already completed.
func (r *ResumeState) IsDone(id StepID) bool {
	for _, c := range r.Completed {
		if c == id {
			return true
		}
	}
	return false
}

// Mark records a step as completed (idempotent) and stamps the update time.
func (r *ResumeState) Mark(id StepID) {
	if r.IsDone(id) {
		return
	}
	r.Completed = append(r.Completed, id)
	r.UpdatedAt = time.Now().UTC().Format(time.RFC3339)
}

// DefaultResumePath is where progress is persisted between runs/reboots.
func DefaultResumePath() (string, error) {
	home, err := os.UserHomeDir()
	if err != nil {
		return "", err
	}
	return filepath.Join(home, ".laborforge", "bootstrap-progress.json"), nil
}

// LoadResume reads progress from path. A missing file is not an error — it
// yields an empty state, so first runs and resumed runs share one code path.
func LoadResume(path string) (*ResumeState, error) {
	data, err := os.ReadFile(path)
	if errors.Is(err, os.ErrNotExist) {
		return &ResumeState{}, nil
	}
	if err != nil {
		return nil, err
	}
	var r ResumeState
	if err := json.Unmarshal(data, &r); err != nil {
		return nil, err
	}
	return &r, nil
}

// SaveResume persists progress, creating the parent directory if needed.
func SaveResume(path string, r *ResumeState) error {
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	data, err := json.MarshalIndent(r, "", "  ")
	if err != nil {
		return err
	}
	return os.WriteFile(path, data, 0o644)
}

// ClearResume removes the progress marker. A missing file is a no-op.
func ClearResume(path string) error {
	if err := os.Remove(path); err != nil && !errors.Is(err, os.ErrNotExist) {
		return err
	}
	return nil
}
