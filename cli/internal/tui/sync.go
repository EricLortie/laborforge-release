package tui

// Screen models for the `lf sync` wizard (Detect → Branch → Dirty → Confirm),
// run by the orchestrator in cli/sync.go in the same sequence-of-programs style
// as the launcher. They reuse screenOutcome (Done/Back/Cancelled) from
// launcher.go. ListSelectModel is a reusable filterable single-select list (the
// branch picker and the dirty 3-choice both use it).

import (
	"fmt"
	"strings"

	tea "github.com/charmbracelet/bubbletea"
	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/ui"
)

// =============================================================================
// Reusable single-select list (with live filter)
// =============================================================================

// ListItem is one selectable row.
type ListItem struct {
	Key   string
	Label string
	Desc  string
}

// ListSelectModel is a single-select list with a live substring filter (typing
// filters; Backspace edits; Esc clears the filter or backs out). Quit is Ctrl+C
// only — printable keys feed the filter, so there's no `q` shortcut here.
type ListSelectModel struct {
	title    string
	subtitle string
	items    []ListItem
	cursor   int
	filter   string
	width    int
	height   int
	outcome  screenOutcome
	selected ListItem
}

// NewListSelect builds a list. cursorKey pre-positions the cursor on a matching
// item key (e.g. the current branch) when non-empty.
func NewListSelect(title, subtitle string, items []ListItem, cursorKey string) *ListSelectModel {
	cursor := 0
	for i, it := range items {
		if it.Key == cursorKey {
			cursor = i
			break
		}
	}
	return &ListSelectModel{title: title, subtitle: subtitle, items: items, cursor: cursor}
}

func (m *ListSelectModel) Init() tea.Cmd { return nil }

func (m *ListSelectModel) visible() []ListItem {
	if m.filter == "" {
		return m.items
	}
	f := strings.ToLower(m.filter)
	out := make([]ListItem, 0, len(m.items))
	for _, it := range m.items {
		if strings.Contains(strings.ToLower(it.Label), f) || strings.Contains(strings.ToLower(it.Key), f) {
			out = append(out, it)
		}
	}
	return out
}

func (m *ListSelectModel) clamp(n int) {
	if m.cursor < 0 {
		m.cursor = 0
	}
	if n == 0 {
		m.cursor = 0
	} else if m.cursor >= n {
		m.cursor = n - 1
	}
}

func (m *ListSelectModel) Update(msg tea.Msg) (tea.Model, tea.Cmd) {
	switch msg := msg.(type) {
	case tea.WindowSizeMsg:
		m.width, m.height = msg.Width, msg.Height
	case tea.KeyMsg:
		switch msg.Type {
		case tea.KeyCtrlC:
			m.outcome.cancelled = true
			return m, tea.Quit
		case tea.KeyEsc:
			if m.filter != "" {
				m.filter = ""
				m.cursor = 0
			} else {
				m.outcome.back = true
				return m, tea.Quit
			}
		case tea.KeyUp:
			m.cursor--
		case tea.KeyDown:
			m.cursor++
		case tea.KeyEnter:
			vis := m.visible()
			m.clamp(len(vis))
			if len(vis) > 0 {
				m.selected = vis[m.cursor]
				m.outcome.done = true
				return m, tea.Quit
			}
		case tea.KeyBackspace:
			if m.filter != "" {
				m.filter = m.filter[:len(m.filter)-1]
				m.cursor = 0
			}
		case tea.KeyRunes:
			m.filter += string(msg.Runes)
			m.cursor = 0
		}
		m.clamp(len(m.visible()))
	}
	return m, nil
}

func (m *ListSelectModel) View() string {
	var b strings.Builder
	b.WriteString(ui.Banner("dev"))
	b.WriteString("\n")
	b.WriteString(lipgloss.NewStyle().Foreground(ui.Primary).Bold(true).MarginLeft(2).Render("▸ "+m.title) + "\n\n")
	if m.subtitle != "" {
		b.WriteString(lipgloss.NewStyle().Foreground(ui.TextMuted).MarginLeft(4).Render(m.subtitle) + "\n\n")
	}

	vis := m.visible()
	m.clamp(len(vis))

	// Viewport window over the (filtered) list — same math as reset_menu.go.
	const chromeReserved = 18
	const minVisible = 6
	termHeight := m.height
	if termHeight <= 0 {
		termHeight = 30
	}
	window := termHeight - chromeReserved
	if window < minVisible {
		window = minVisible
	}
	start := 0
	if m.cursor >= window {
		start = m.cursor - window + 1
	}
	end := start + window
	if end > len(vis) {
		end = len(vis)
	}

	if len(vis) == 0 {
		b.WriteString(lipgloss.NewStyle().Foreground(ui.TextMuted).MarginLeft(4).Render("  (no matches)") + "\n")
	}
	if start > 0 {
		b.WriteString(lipgloss.NewStyle().Foreground(ui.TextDim).MarginLeft(2).Render("↑ more above") + "\n")
	}
	for i := start; i < end; i++ {
		it := vis[i]
		cursor := "  "
		labelStyle := lipgloss.NewStyle().Foreground(ui.Text)
		if i == m.cursor {
			cursor = lipgloss.NewStyle().Foreground(ui.Primary).Render("▸ ")
			labelStyle = lipgloss.NewStyle().Foreground(ui.Primary).Bold(true)
		}
		row := fmt.Sprintf("  %s%s", cursor, labelStyle.Render(it.Label))
		if it.Desc != "" {
			row += lipgloss.NewStyle().Foreground(ui.TextDim).Render("  — " + it.Desc)
		}
		b.WriteString(row + "\n")
	}
	if end < len(vis) {
		b.WriteString(lipgloss.NewStyle().Foreground(ui.TextDim).MarginLeft(2).Render("↓ more below") + "\n")
	}

	b.WriteString("\n")
	if m.filter != "" {
		b.WriteString(lipgloss.NewStyle().Foreground(ui.Secondary).MarginLeft(2).Render(fmt.Sprintf("  filter: %s_", m.filter)) + "\n")
	}
	b.WriteString(lipgloss.NewStyle().Foreground(ui.TextDim).Render("  ↑/↓ Navigate  •  type to filter  •  Enter Select  •  Esc Back/Clear  •  Ctrl+C Quit") + "\n")
	return b.String()
}

func (m *ListSelectModel) Outcome() screenOutcome { return m.outcome }

// Selected returns the chosen item (valid only when Outcome().Done()).
func (m *ListSelectModel) Selected() ListItem { return m.selected }

// =============================================================================
// Detect (info) screen
// =============================================================================

// SyncDetectModel shows the current branch / commit / stack state before the
// wizard mutates anything. The orchestrator does the I/O and passes rendered
// lines so the model stays pure (headless-testable).
type SyncDetectModel struct {
	lines   []string // info lines (branch, commit, stack state, api health)
	warning string   // worktree / mismatch warning, or ""
	outcome screenOutcome
}

func NewSyncDetectModel(lines []string, warning string) *SyncDetectModel {
	return &SyncDetectModel{lines: lines, warning: warning}
}

func (m *SyncDetectModel) Init() tea.Cmd { return nil }

func (m *SyncDetectModel) Update(msg tea.Msg) (tea.Model, tea.Cmd) {
	if key, ok := msg.(tea.KeyMsg); ok {
		switch key.String() {
		case "ctrl+c", "q", "esc":
			m.outcome.cancelled = true
			return m, tea.Quit
		case "enter", " ":
			m.outcome.done = true
			return m, tea.Quit
		}
	}
	return m, nil
}

func (m *SyncDetectModel) View() string {
	var b strings.Builder
	b.WriteString(ui.Banner("dev"))
	b.WriteString("\n")
	b.WriteString(lipgloss.NewStyle().Foreground(ui.Primary).Bold(true).MarginLeft(2).Render("▸ SYNC & REBUILD") + "\n\n")
	for _, line := range m.lines {
		b.WriteString(lipgloss.NewStyle().Foreground(ui.Text).MarginLeft(4).Render("  "+line) + "\n")
	}
	if m.warning != "" {
		b.WriteString("\n")
		b.WriteString(lipgloss.NewStyle().Foreground(ui.Warning).MarginLeft(4).Render("  ⚠ "+m.warning) + "\n")
	}
	b.WriteString("\n")
	b.WriteString(lipgloss.NewStyle().Foreground(ui.TextDim).Render("  Enter Continue  •  q Quit") + "\n")
	return b.String()
}

func (m *SyncDetectModel) Outcome() screenOutcome { return m.outcome }

// =============================================================================
// Confirm screen
// =============================================================================

// SyncConfirmModel renders a summary and a GO / CANCEL choice.
type SyncConfirmModel struct {
	title        string
	goLabel      string
	summaryLines []string
	cursor       int // 0 = go, 1 = cancel
	outcome      screenOutcome
}

func NewSyncConfirmModel(title, goLabel string, summaryLines []string) *SyncConfirmModel {
	return &SyncConfirmModel{title: title, goLabel: goLabel, summaryLines: summaryLines}
}

func (m *SyncConfirmModel) Init() tea.Cmd { return nil }

func (m *SyncConfirmModel) Update(msg tea.Msg) (tea.Model, tea.Cmd) {
	if key, ok := msg.(tea.KeyMsg); ok {
		switch key.String() {
		case "ctrl+c", "q":
			m.outcome.cancelled = true
			return m, tea.Quit
		case "esc":
			m.outcome.back = true
			return m, tea.Quit
		case "left", "h":
			m.cursor = 0
		case "right", "l":
			m.cursor = 1
		case "enter", " ":
			if m.cursor == 0 {
				m.outcome.done = true
			} else {
				m.outcome.cancelled = true
			}
			return m, tea.Quit
		case "y", "Y":
			m.outcome.done = true
			return m, tea.Quit
		case "n", "N":
			m.outcome.cancelled = true
			return m, tea.Quit
		}
	}
	return m, nil
}

func (m *SyncConfirmModel) View() string {
	var b strings.Builder
	b.WriteString(ui.Banner("dev"))
	b.WriteString("\n")
	b.WriteString(lipgloss.NewStyle().Foreground(ui.Primary).Bold(true).MarginLeft(2).Render("▸ "+m.title) + "\n\n")

	box := lipgloss.NewStyle().Border(lipgloss.RoundedBorder()).BorderForeground(ui.TextDim).Padding(1, 2).MarginLeft(4)
	b.WriteString(box.Render(strings.Join(m.summaryLines, "\n")) + "\n\n")

	goStyle := lipgloss.NewStyle().Foreground(ui.Success).Bold(true).Padding(0, 2)
	cancelStyle := lipgloss.NewStyle().Foreground(ui.Error).Bold(true).Padding(0, 2)
	if m.cursor == 0 {
		goStyle = goStyle.Background(ui.Success).Foreground(lipgloss.Color("#000000"))
	} else {
		cancelStyle = cancelStyle.Background(ui.Error).Foreground(lipgloss.Color("#000000"))
	}
	label := m.goLabel
	if label == "" {
		label = "  GO  "
	}
	b.WriteString("    " + goStyle.Render(label) + "    " + cancelStyle.Render(" CANCEL ") + "\n\n")
	b.WriteString(lipgloss.NewStyle().Foreground(ui.TextDim).Render("  ←/→ Select  •  Enter Confirm  •  y/n  •  Esc Back") + "\n")
	return b.String()
}

func (m *SyncConfirmModel) Outcome() screenOutcome { return m.outcome }
