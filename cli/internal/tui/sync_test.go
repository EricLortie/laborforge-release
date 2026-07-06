package tui

import (
	"testing"

	tea "github.com/charmbracelet/bubbletea"
)

// runeKey/enterKey/escKey/downKey/rightKey are defined in launcher_test.go
// (same package) and reused here.

func TestListSelectFilterAndSelect(t *testing.T) {
	items := []ListItem{
		{Key: "main", Label: "main"},
		{Key: "feature-a", Label: "feature-a"},
		{Key: "feature-b", Label: "feature-b"},
	}
	m := NewListSelect("Branch", "", items, "main")
	for _, r := range "feature" { // live filter → feature-a, feature-b
		m.Update(runeKey(string(r)))
	}
	m.Update(downKey) // cursor → feature-b
	m.Update(enterKey)
	if !m.Outcome().Done() {
		t.Fatal("expected done")
	}
	if m.Selected().Key != "feature-b" {
		t.Fatalf("selected = %q, want feature-b", m.Selected().Key)
	}
}

func TestListSelectEscClearsFilterThenBacks(t *testing.T) {
	m := NewListSelect("Branch", "", []ListItem{{Key: "main", Label: "main"}}, "")
	m.Update(runeKey("x")) // filter "x" → no matches
	m.Update(escKey)       // first esc clears the filter
	if m.Outcome().Back() {
		t.Fatal("first esc should clear filter, not back out")
	}
	m.Update(escKey) // second esc backs out
	if !m.Outcome().Back() {
		t.Fatal("second esc should back out")
	}
}

func TestListSelectCtrlCCancels(t *testing.T) {
	m := NewListSelect("Branch", "", []ListItem{{Key: "main", Label: "main"}}, "")
	m.Update(tea.KeyMsg{Type: tea.KeyCtrlC})
	if !m.Outcome().Cancelled() {
		t.Fatal("ctrl+c should cancel")
	}
}

func TestSyncDetectContinueAndQuit(t *testing.T) {
	cont := NewSyncDetectModel([]string{"branch: main"}, "")
	cont.Update(enterKey)
	if !cont.Outcome().Done() {
		t.Fatal("enter should continue")
	}
	q := NewSyncDetectModel([]string{"branch: main"}, "worktree warning")
	q.Update(runeKey("q"))
	if !q.Outcome().Cancelled() {
		t.Fatal("q should cancel")
	}
}

func TestSyncConfirmChoices(t *testing.T) {
	yes := NewSyncConfirmModel("Confirm", "  REBUILD  ", []string{"line"})
	yes.Update(runeKey("y"))
	if !yes.Outcome().Done() {
		t.Fatal("y should confirm")
	}
	back := NewSyncConfirmModel("Confirm", "", []string{"line"})
	back.Update(escKey)
	if !back.Outcome().Back() {
		t.Fatal("esc should back")
	}
	cancel := NewSyncConfirmModel("Confirm", "", []string{"line"})
	cancel.Update(rightKey)
	cancel.Update(enterKey)
	if !cancel.Outcome().Cancelled() {
		t.Fatal("right + enter should cancel")
	}
}
