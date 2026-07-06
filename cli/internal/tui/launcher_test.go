package tui

import (
	"testing"

	tea "github.com/charmbracelet/bubbletea"
)

// runeKey builds a KeyMsg for a rune key (its String() is the rune text, which
// is what the models switch on, e.g. "q", "y").
func runeKey(s string) tea.KeyMsg { return tea.KeyMsg{Type: tea.KeyRunes, Runes: []rune(s)} }

var (
	enterKey = tea.KeyMsg{Type: tea.KeyEnter}
	escKey   = tea.KeyMsg{Type: tea.KeyEsc}
	downKey  = tea.KeyMsg{Type: tea.KeyDown}
	rightKey = tea.KeyMsg{Type: tea.KeyRight}
	spaceKey = tea.KeyMsg{Type: tea.KeyRunes, Runes: []rune{' '}}
)

func TestEnvSelectEnterChoosesTarget(t *testing.T) {
	m := NewEnvSelectModel(TargetLocal, nil)
	m.Update(downKey) // move to GCP (second option)
	m.Update(enterKey)
	if !m.Outcome().Done() {
		t.Fatal("expected done after enter")
	}
	if m.Target() != TargetGCP {
		t.Fatalf("target = %v, want gcp", m.Target())
	}
}

func TestEnvSelectReplaysSavedProfile(t *testing.T) {
	saved := []SavedLaunchProfile{{ID: "launch-gcp:proj", Label: "GCP — proj", Target: TargetGCP}}
	m := NewEnvSelectModel(TargetLocal, saved)
	m.Update(downKey) // Local -> GCP
	m.Update(downKey) // GCP -> saved profile (third option)
	m.Update(enterKey)
	if !m.Outcome().Done() {
		t.Fatal("expected done")
	}
	if m.SelectedProfileID() != "launch-gcp:proj" {
		t.Fatalf("SelectedProfileID = %q, want launch-gcp:proj", m.SelectedProfileID())
	}
	if m.Target() != TargetGCP {
		t.Fatalf("saved profile target = %v, want gcp", m.Target())
	}
}

func TestEnvSelectQuitCancels(t *testing.T) {
	m := NewEnvSelectModel(TargetLocal, nil)
	m.Update(runeKey("q"))
	if !m.Outcome().Cancelled() {
		t.Fatal("q should cancel")
	}
}

func TestCheckboxToggleAndDone(t *testing.T) {
	items := []CheckItem{{Key: "a", Label: "A"}, {Key: "b", Label: "B"}}
	m := NewCheckboxScreen("T", "", items, false)
	m.Update(spaceKey) // toggle item 0
	m.Update(downKey)  // cursor → 1
	m.Update(spaceKey) // toggle item 1
	m.Update(enterKey)
	if !m.Outcome().Done() {
		t.Fatal("expected done")
	}
	if keys := m.CheckedKeys(); len(keys) != 2 || keys[0] != "a" || keys[1] != "b" {
		t.Fatalf("CheckedKeys = %v, want [a b]", keys)
	}
}

func TestCheckboxRequireOneBlocksEmpty(t *testing.T) {
	m := NewCheckboxScreen("T", "", []CheckItem{{Key: "a", Label: "A"}}, true)
	m.Update(enterKey) // nothing checked → blocked
	if m.Outcome().Done() {
		t.Fatal("enter with nothing checked must be blocked when requireOne")
	}
	if m.warn == "" {
		t.Fatal("expected a warning message")
	}
	m.Update(spaceKey) // check it
	m.Update(enterKey)
	if !m.Outcome().Done() {
		t.Fatal("should advance once one item is checked")
	}
}

func TestCheckboxDisabledItemStaysChecked(t *testing.T) {
	m := NewCheckboxScreen("T", "", []CheckItem{{Key: "admin", Label: "Admin", Checked: true, Disabled: true}}, true)
	m.Update(spaceKey) // attempt to toggle the disabled (mandatory) item
	if !m.items[0].Checked {
		t.Fatal("disabled item must remain checked")
	}
}

func TestCheckboxEscBacks(t *testing.T) {
	m := NewCheckboxScreen("T", "", []CheckItem{{Key: "a"}}, false)
	m.Update(escKey)
	if !m.Outcome().Back() {
		t.Fatal("esc should signal back")
	}
}

func TestConfirmYesAndNo(t *testing.T) {
	yes := NewLaunchConfirmModel(LaunchSummary{})
	yes.Update(runeKey("y"))
	if !yes.Outcome().Done() {
		t.Fatal("y should confirm")
	}
	no := NewLaunchConfirmModel(LaunchSummary{})
	no.Update(runeKey("n"))
	if !no.Outcome().Cancelled() {
		t.Fatal("n should cancel")
	}
}

func TestConfirmCancelButton(t *testing.T) {
	m := NewLaunchConfirmModel(LaunchSummary{})
	m.Update(rightKey) // move to CANCEL
	m.Update(enterKey)
	if !m.Outcome().Cancelled() {
		t.Fatal("right + enter should select CANCEL")
	}
}
