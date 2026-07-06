package tui

// Screen models for the multi-screen `lf launch` installer. Each screen is its
// own small Bubbletea model, run in sequence by the orchestrator in
// cli/launch.go. This avoids embedding the existing ResetMenuModel (which calls
// tea.Quit on its own transitions) — the features screen reuses ResetMenuModel
// verbatim, and the orchestrator advances/retreats between screens based on each
// model's done/back/cancelled outcome. Selections live in the orchestrator, so
// re-entering a screen (back then forward) preserves prior choices.

import (
	"fmt"
	"sort"
	"strings"

	"github.com/charmbracelet/bubbles/textinput"
	tea "github.com/charmbracelet/bubbletea"
	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/ui"
)

// LaunchTarget is the deployment environment chosen on the first screen.
type LaunchTarget string

const (
	TargetLocal LaunchTarget = "local"
	TargetGCP   LaunchTarget = "gcp"
)

// screenOutcome is the shared result vocabulary every launcher screen exposes,
// so the orchestrator can advance (done), retreat (back), or abort (cancelled).
// Exported accessors let the cli package read it across the package boundary.
type screenOutcome struct {
	done      bool
	back      bool
	cancelled bool
}

// Done reports the user advanced (Enter / confirm).
func (o screenOutcome) Done() bool { return o.done }

// Back reports the user stepped back (Esc).
func (o screenOutcome) Back() bool { return o.back }

// Cancelled reports the user aborted the launcher (q / ctrl+c).
func (o screenOutcome) Cancelled() bool { return o.cancelled }

func launcherControls(extra string) string {
	style := lipgloss.NewStyle().Foreground(ui.TextDim)
	base := "↑/↓ Navigate  •  "
	if extra != "" {
		base += extra + "  •  "
	}
	return style.Render("  " + base + "Esc Back  •  q Quit")
}

// =============================================================================
// Screen 1 — Environment / target selection
// =============================================================================

type envOption struct {
	target      LaunchTarget
	profileID   string // non-empty when this option replays a saved profile
	label       string
	description string
}

// SavedLaunchProfile is the launcher's view of a persisted deployment profile,
// surfaced as a one-click replay option on the environment screen. Kept as a
// tui-local type so the tui package needn't import config.
type SavedLaunchProfile struct {
	ID          string
	Label       string
	Description string
	Target      LaunchTarget
}

// EnvSelectModel is the first launcher screen: pick the deployment environment.
type EnvSelectModel struct {
	options  []envOption
	cursor   int
	outcome  screenOutcome
	selected envOption
}

// NewEnvSelectModel builds the environment picker: the two built-in targets
// plus any saved profiles (rendered as "⟳ replay" options). cursor starts at
// the previously-selected target when re-entered (back-nav), else at Local.
func NewEnvSelectModel(prev LaunchTarget, saved []SavedLaunchProfile) *EnvSelectModel {
	opts := []envOption{
		{target: TargetLocal, label: "Local Docker", description: "Reset + seed the local dev stack (docker compose)"},
		{target: TargetGCP, label: "GCP (production)", description: "Deploy + seed the production VM over SSH"},
	}
	for _, s := range saved {
		opts = append(opts, envOption{
			target:      s.Target,
			profileID:   s.ID,
			label:       "⟳ " + s.Label,
			description: s.Description,
		})
	}
	cursor := 0
	for i, o := range opts {
		if o.profileID == "" && o.target == prev {
			cursor = i
		}
	}
	return &EnvSelectModel{options: opts, cursor: cursor}
}

func (m *EnvSelectModel) Init() tea.Cmd { return nil }

func (m *EnvSelectModel) Update(msg tea.Msg) (tea.Model, tea.Cmd) {
	if key, ok := msg.(tea.KeyMsg); ok {
		switch key.String() {
		case "ctrl+c", "q":
			m.outcome.cancelled = true
			return m, tea.Quit
		case "esc":
			// First screen: Esc backs out of the whole launcher.
			m.outcome.cancelled = true
			return m, tea.Quit
		case "up", "k":
			if m.cursor > 0 {
				m.cursor--
			}
		case "down", "j":
			if m.cursor < len(m.options)-1 {
				m.cursor++
			}
		case "enter", " ":
			m.selected = m.options[m.cursor]
			m.outcome.done = true
			return m, tea.Quit
		}
	}
	return m, nil
}

func (m *EnvSelectModel) View() string {
	var b strings.Builder
	b.WriteString(ui.Banner("dev"))
	b.WriteString("\n")
	title := lipgloss.NewStyle().Foreground(ui.Primary).Bold(true).MarginLeft(2)
	b.WriteString(title.Render("▸ SELECT ENVIRONMENT") + "\n\n")
	desc := lipgloss.NewStyle().Foreground(ui.TextMuted).MarginLeft(4)
	b.WriteString(desc.Render("Where should this deployment run?") + "\n\n")

	for i, opt := range m.options {
		cursor := "  "
		labelStyle := lipgloss.NewStyle().Foreground(ui.Text)
		descStyle := lipgloss.NewStyle().Foreground(ui.TextMuted)
		if m.cursor == i {
			cursor = lipgloss.NewStyle().Foreground(ui.Primary).Render("▸ ")
			labelStyle = lipgloss.NewStyle().Foreground(ui.Primary).Bold(true)
		}
		b.WriteString(fmt.Sprintf("  %s%s%s\n", cursor, labelStyle.Render(opt.label), descStyle.Render(" - "+opt.description)))
	}
	b.WriteString("\n")
	b.WriteString(lipgloss.NewStyle().Foreground(ui.TextDim).Render("  ↑/↓ Navigate  •  Enter Select  •  q Quit") + "\n")
	return b.String()
}

func (m *EnvSelectModel) Outcome() screenOutcome { return m.outcome }
func (m *EnvSelectModel) Target() LaunchTarget   { return m.selected.target }

// SelectedProfileID returns the saved-profile id when the chosen option is a
// replay of a saved profile, or "" for the built-in Local/GCP targets.
func (m *EnvSelectModel) SelectedProfileID() string { return m.selected.profileID }

// =============================================================================
// Reusable checkbox screen — used for both Services and Ecosystems
// =============================================================================

// CheckItem is one row in a checkbox screen.
type CheckItem struct {
	Key      string // value returned when checked
	Label    string
	Desc     string
	Checked  bool
	Disabled bool // can't be toggled (e.g. the mandatory admin ecosystem)
}

// CheckboxScreenModel renders a scrollable checkbox list using the same viewport
// math as reset_menu.go's custom-config screen, for visual consistency.
type CheckboxScreenModel struct {
	title    string
	subtitle string
	items    []CheckItem
	cursor   int
	scroll   int
	width    int
	height   int
	// requireOne blocks "done" when nothing is checked (e.g. ecosystems).
	requireOne bool
	warn       string
	outcome    screenOutcome
}

func NewCheckboxScreen(title, subtitle string, items []CheckItem, requireOne bool) *CheckboxScreenModel {
	return &CheckboxScreenModel{title: title, subtitle: subtitle, items: items, requireOne: requireOne}
}

func (m *CheckboxScreenModel) Init() tea.Cmd { return nil }

func (m *CheckboxScreenModel) checkedCount() int {
	n := 0
	for _, it := range m.items {
		if it.Checked {
			n++
		}
	}
	return n
}

func (m *CheckboxScreenModel) Update(msg tea.Msg) (tea.Model, tea.Cmd) {
	switch msg := msg.(type) {
	case tea.WindowSizeMsg:
		m.width = msg.Width
		m.height = msg.Height
	case tea.KeyMsg:
		switch msg.String() {
		case "ctrl+c", "q":
			m.outcome.cancelled = true
			return m, tea.Quit
		case "esc":
			m.outcome.back = true
			return m, tea.Quit
		case "up", "k":
			if m.cursor > 0 {
				m.cursor--
			}
		case "down", "j":
			if m.cursor < len(m.items)-1 {
				m.cursor++
			}
		case " ":
			if m.cursor >= 0 && m.cursor < len(m.items) && !m.items[m.cursor].Disabled {
				m.items[m.cursor].Checked = !m.items[m.cursor].Checked
				m.warn = ""
			}
		case "enter":
			if m.requireOne && m.checkedCount() == 0 {
				m.warn = "Select at least one before continuing."
				return m, nil
			}
			m.outcome.done = true
			return m, tea.Quit
		}
	}
	return m, nil
}

func (m *CheckboxScreenModel) View() string {
	var b strings.Builder
	b.WriteString(ui.Banner("dev"))
	b.WriteString("\n")
	title := lipgloss.NewStyle().Foreground(ui.Primary).Bold(true).MarginLeft(2)
	b.WriteString(title.Render("▸ "+m.title) + "\n\n")
	if m.subtitle != "" {
		desc := lipgloss.NewStyle().Foreground(ui.TextMuted).MarginLeft(4)
		b.WriteString(desc.Render(m.subtitle) + "\n\n")
	}

	// Build rendered lines (one per item) for the viewport window.
	lines := make([]string, len(m.items))
	for i, it := range m.items {
		cursorMark := "  "
		labelStyle := lipgloss.NewStyle().Foreground(ui.Text)
		if m.cursor == i {
			cursorMark = lipgloss.NewStyle().Foreground(ui.Primary).Render("▸ ")
			labelStyle = lipgloss.NewStyle().Foreground(ui.Primary).Bold(true)
		}
		checkbox := "☐"
		checkStyle := lipgloss.NewStyle().Foreground(ui.TextMuted)
		if it.Checked {
			checkbox = "☑"
			checkStyle = lipgloss.NewStyle().Foreground(ui.Success)
		}
		label := it.Label
		if it.Disabled {
			label += " (required)"
			labelStyle = lipgloss.NewStyle().Foreground(ui.TextMuted)
		}
		row := fmt.Sprintf("  %s%s %s", cursorMark, checkStyle.Render(checkbox), labelStyle.Render(label))
		if it.Desc != "" {
			row += lipgloss.NewStyle().Foreground(ui.TextDim).Render("  — " + it.Desc)
		}
		lines[i] = row
	}

	// Viewport window — same approach as reset_menu.go's viewCustomConfiguration.
	const chromeReserved = 16
	const minVisible = 6
	termHeight := m.height
	if termHeight <= 0 {
		termHeight = 30
	}
	visible := termHeight - chromeReserved
	if visible < minVisible {
		visible = minVisible
	}
	if m.cursor < m.scroll {
		m.scroll = m.cursor
	}
	if m.cursor >= m.scroll+visible {
		m.scroll = m.cursor - visible + 1
	}
	maxScroll := len(lines) - visible
	if maxScroll < 0 {
		maxScroll = 0
	}
	if m.scroll > maxScroll {
		m.scroll = maxScroll
	}
	if m.scroll < 0 {
		m.scroll = 0
	}

	indicator := lipgloss.NewStyle().Foreground(ui.TextDim).MarginLeft(2)
	if m.scroll > 0 {
		b.WriteString(indicator.Render("↑ more above") + "\n")
	} else {
		b.WriteString("\n")
	}
	end := m.scroll + visible
	if end > len(lines) {
		end = len(lines)
	}
	for i := m.scroll; i < end; i++ {
		b.WriteString(lines[i] + "\n")
	}
	if end < len(lines) {
		b.WriteString(indicator.Render("↓ more below") + "\n")
	} else {
		b.WriteString("\n")
	}

	summary := lipgloss.NewStyle().Foreground(ui.TextMuted).MarginLeft(4)
	b.WriteString(summary.Render(fmt.Sprintf("  %d/%d selected", m.checkedCount(), len(m.items))) + "\n")
	if m.warn != "" {
		b.WriteString(lipgloss.NewStyle().Foreground(ui.Warning).MarginLeft(4).Render("  "+m.warn) + "\n")
	}
	b.WriteString("\n")
	b.WriteString(launcherControls("Space Toggle  •  Enter Continue") + "\n")
	return b.String()
}

func (m *CheckboxScreenModel) Outcome() screenOutcome { return m.outcome }

// CheckedKeys returns the keys of all checked items, in display order.
func (m *CheckboxScreenModel) CheckedKeys() []string {
	out := make([]string, 0, len(m.items))
	for _, it := range m.items {
		if it.Checked {
			out = append(out, it.Key)
		}
	}
	return out
}

// =============================================================================
// Screen — GCP target configuration (project / zone / instance)
// =============================================================================

// GCPConfigModel collects the GCP coordinates needed for a remote deploy.
type GCPConfigModel struct {
	inputs  []textinput.Model
	labels  []string
	focus   int
	outcome screenOutcome
}

// NewGCPConfigModel seeds the three inputs, defaulting zone to the Canadian
// region and instance to the canonical prod VM name.
func NewGCPConfigModel(project, zone, instance string) *GCPConfigModel {
	if zone == "" {
		zone = "northamerica-northeast2-a"
	}
	if instance == "" {
		instance = "laborforge"
	}
	mk := func(placeholder, val string, focus bool) textinput.Model {
		ti := textinput.New()
		ti.Placeholder = placeholder
		ti.SetValue(val)
		ti.CharLimit = 128
		ti.Width = 48
		if focus {
			ti.Focus()
		}
		return ti
	}
	return &GCPConfigModel{
		labels: []string{"GCP project ID (required)", "Zone", "Instance name"},
		inputs: []textinput.Model{
			mk("my-gcp-project", project, true),
			mk("northamerica-northeast2-a", zone, false),
			mk("laborforge", instance, false),
		},
	}
}

func (m *GCPConfigModel) Init() tea.Cmd { return textinput.Blink }

func (m *GCPConfigModel) Update(msg tea.Msg) (tea.Model, tea.Cmd) {
	if key, ok := msg.(tea.KeyMsg); ok {
		switch key.String() {
		case "ctrl+c", "q":
			m.outcome.cancelled = true
			return m, tea.Quit
		case "esc":
			m.outcome.back = true
			return m, tea.Quit
		case "tab", "down":
			m.focus = (m.focus + 1) % len(m.inputs)
			m.refocus()
			return m, nil
		case "shift+tab", "up":
			m.focus = (m.focus - 1 + len(m.inputs)) % len(m.inputs)
			m.refocus()
			return m, nil
		case "enter":
			if strings.TrimSpace(m.inputs[0].Value()) == "" {
				m.focus = 0
				m.refocus()
				return m, nil
			}
			m.outcome.done = true
			return m, tea.Quit
		}
	}
	var cmd tea.Cmd
	m.inputs[m.focus], cmd = m.inputs[m.focus].Update(msg)
	return m, cmd
}

func (m *GCPConfigModel) refocus() {
	for i := range m.inputs {
		if i == m.focus {
			m.inputs[i].Focus()
		} else {
			m.inputs[i].Blur()
		}
	}
}

func (m *GCPConfigModel) View() string {
	var b strings.Builder
	b.WriteString(ui.Banner("dev"))
	b.WriteString("\n")
	title := lipgloss.NewStyle().Foreground(ui.Primary).Bold(true).MarginLeft(2)
	b.WriteString(title.Render("▸ GCP TARGET") + "\n\n")
	for i, in := range m.inputs {
		lbl := lipgloss.NewStyle().Foreground(ui.TextMuted).MarginLeft(4)
		if i == m.focus {
			lbl = lipgloss.NewStyle().Foreground(ui.Primary).Bold(true).MarginLeft(4)
		}
		b.WriteString(lbl.Render(m.labels[i]) + "\n")
		b.WriteString("    " + in.View() + "\n\n")
	}
	b.WriteString(lipgloss.NewStyle().Foreground(ui.TextDim).Render("  Tab Next  •  Enter Continue  •  Esc Back  •  q Quit") + "\n")
	return b.String()
}

func (m *GCPConfigModel) Outcome() screenOutcome { return m.outcome }
func (m *GCPConfigModel) Project() string        { return strings.TrimSpace(m.inputs[0].Value()) }
func (m *GCPConfigModel) Zone() string           { return strings.TrimSpace(m.inputs[1].Value()) }
func (m *GCPConfigModel) Instance() string       { return strings.TrimSpace(m.inputs[2].Value()) }

// =============================================================================
// Final screen — confirmation summary
// =============================================================================

// LaunchSummary is the read-only view the confirm screen renders.
type LaunchSummary struct {
	TargetLabel string
	Profile     string
	Strategy    string
	Services    []string
	Ecosystems  []string
	Destructive bool   // local reset wipes data; show the warning
	GCPProject  string // shown for GCP
}

// LaunchConfirmModel is the final RESET/LAUNCH vs CANCEL screen.
type LaunchConfirmModel struct {
	summary LaunchSummary
	cursor  int // 0 = go, 1 = cancel
	outcome screenOutcome
}

func NewLaunchConfirmModel(s LaunchSummary) *LaunchConfirmModel {
	return &LaunchConfirmModel{summary: s}
}

func (m *LaunchConfirmModel) Init() tea.Cmd { return nil }

func (m *LaunchConfirmModel) Update(msg tea.Msg) (tea.Model, tea.Cmd) {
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

func (m *LaunchConfirmModel) View() string {
	var b strings.Builder
	b.WriteString(ui.Banner("dev"))
	b.WriteString("\n")
	goLabel := "  LAUNCH  "
	titleColor := ui.Warning
	if m.summary.Destructive {
		titleColor = ui.Error
	}
	title := lipgloss.NewStyle().Foreground(titleColor).Bold(true).MarginLeft(2)
	b.WriteString(title.Render("▸ CONFIRM DEPLOYMENT") + "\n\n")
	if m.summary.Destructive {
		warn := lipgloss.NewStyle().Foreground(ui.Error).Bold(true).MarginLeft(4)
		b.WriteString(warn.Render("This will DESTROY existing local data and reseed!") + "\n\n")
		goLabel = "  RESET  "
	}

	var sum strings.Builder
	sum.WriteString(fmt.Sprintf("Environment: %s\n", m.summary.TargetLabel))
	if m.summary.GCPProject != "" {
		sum.WriteString(fmt.Sprintf("GCP project: %s\n", m.summary.GCPProject))
	}
	sum.WriteString(fmt.Sprintf("Profile: %s", m.summary.Profile))
	if m.summary.Strategy != "" {
		sum.WriteString(fmt.Sprintf("  (strategy: %s)", m.summary.Strategy))
	}
	sum.WriteString("\n")
	sum.WriteString(fmt.Sprintf("Services: %s\n", joinOrNone(m.summary.Services)))
	sum.WriteString(fmt.Sprintf("Ecosystems: %s\n", joinOrNone(m.summary.Ecosystems)))

	box := lipgloss.NewStyle().Border(lipgloss.RoundedBorder()).BorderForeground(ui.TextDim).Padding(1, 2).MarginLeft(4)
	b.WriteString(box.Render(sum.String()) + "\n\n")

	goStyle := lipgloss.NewStyle().Foreground(ui.Success).Bold(true).Padding(0, 2)
	cancelStyle := lipgloss.NewStyle().Foreground(ui.Error).Bold(true).Padding(0, 2)
	if m.cursor == 0 {
		goStyle = goStyle.Background(ui.Success).Foreground(lipgloss.Color("#000000"))
	} else {
		cancelStyle = cancelStyle.Background(ui.Error).Foreground(lipgloss.Color("#000000"))
	}
	b.WriteString("    " + goStyle.Render(goLabel) + "    " + cancelStyle.Render(" CANCEL ") + "\n\n")
	b.WriteString(lipgloss.NewStyle().Foreground(ui.TextDim).Render("  ←/→ Select  •  Enter Confirm  •  y/n  •  Esc Back") + "\n")
	return b.String()
}

func (m *LaunchConfirmModel) Outcome() screenOutcome { return m.outcome }

func joinOrNone(items []string) string {
	if len(items) == 0 {
		return "(none)"
	}
	sorted := append([]string(nil), items...)
	sort.Strings(sorted)
	return strings.Join(sorted, ", ")
}
