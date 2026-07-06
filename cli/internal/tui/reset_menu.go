package tui

import (
	"fmt"
	"strings"

	tea "github.com/charmbracelet/bubbletea"
	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/tools/lifecycle"
	"github.com/laborforge/cli/internal/ui"
)

// ResetMenuState represents the current state of the reset menu
type ResetMenuState int

const (
	StateProfileSelection ResetMenuState = iota
	StateCustomConfiguration
	StateConfirmation
)

// ResetMenuModel is the interactive reset configuration TUI
type ResetMenuModel struct {
	state   ResetMenuState
	options *lifecycle.ResetOptions

	// Profile selection
	profiles        []lifecycle.ResetProfile
	profileCursor   int
	selectedProfile lifecycle.ResetProfile

	// Custom configuration (toggles by category)
	categories       []string
	toggles          []lifecycle.ResetOption
	toggleCursor     int
	toggleSelected   map[string]bool // key -> enabled
	toggleScrollLine int             // first rendered line of toggles area visible in viewport

	// Confirmation
	confirmCursor int

	// Window dimensions
	width  int
	height int

	// Output
	confirmed bool
	cancelled bool
}

// NewResetMenuModel creates a new reset menu model
func NewResetMenuModel() *ResetMenuModel {
	// Include both base profiles and archetypes
	profiles := lifecycle.AllProfiles()
	defaultOpts := lifecycle.DefaultOptions()
	toggles := defaultOpts.ToToggleList()

	// Extract unique categories in order
	categories := extractCategories(toggles)

	// Initialize toggle states from default options
	toggleSelected := make(map[string]bool)
	for _, t := range toggles {
		toggleSelected[t.Key] = t.Enabled
	}

	return &ResetMenuModel{
		state:          StateProfileSelection,
		options:        defaultOpts,
		profiles:       profiles,
		profileCursor:  1, // Default to "dev" which is index 1
		categories:     categories,
		toggles:        toggles,
		toggleSelected: toggleSelected,
	}
}

// extractCategories returns unique categories in display order
func extractCategories(toggles []lifecycle.ResetOption) []string {
	seen := make(map[string]bool)
	var categories []string
	for _, t := range toggles {
		if !seen[t.Category] {
			seen[t.Category] = true
			categories = append(categories, t.Category)
		}
	}
	return categories
}

// Init initializes the model
func (m *ResetMenuModel) Init() tea.Cmd {
	return nil
}

// Update handles input
func (m *ResetMenuModel) Update(msg tea.Msg) (tea.Model, tea.Cmd) {
	switch msg := msg.(type) {
	case tea.KeyMsg:
		switch m.state {
		case StateProfileSelection:
			return m.updateProfileSelection(msg)
		case StateCustomConfiguration:
			return m.updateCustomConfiguration(msg)
		case StateConfirmation:
			return m.updateConfirmation(msg)
		}

	case tea.WindowSizeMsg:
		m.width = msg.Width
		m.height = msg.Height
	}

	return m, nil
}

func (m *ResetMenuModel) updateProfileSelection(msg tea.KeyMsg) (tea.Model, tea.Cmd) {
	switch msg.String() {
	case "ctrl+c", "q", "esc":
		m.cancelled = true
		return m, tea.Quit

	case "up", "k":
		if m.profileCursor > 0 {
			m.profileCursor--
		}

	case "down", "j":
		if m.profileCursor < len(m.profiles) { // +1 for "Custom" option
			m.profileCursor++
		}

	case "enter", " ":
		if m.profileCursor < len(m.profiles) {
			// Selected a preset profile
			m.selectedProfile = m.profiles[m.profileCursor]
			m.options = lifecycle.GetProfileOptions(m.selectedProfile)
			m.state = StateConfirmation
		} else {
			// Selected "Custom" - go to configuration
			m.selectedProfile = lifecycle.ProfileCustom
			m.options = lifecycle.DefaultOptions()
			m.options.Profile = lifecycle.ProfileCustom
			m.updateTogglesFromOptions()
			m.state = StateCustomConfiguration
		}
	}

	return m, nil
}

func (m *ResetMenuModel) updateCustomConfiguration(msg tea.KeyMsg) (tea.Model, tea.Cmd) {
	switch msg.String() {
	case "ctrl+c", "q":
		m.cancelled = true
		return m, tea.Quit

	case "esc":
		// Go back to profile selection
		m.state = StateProfileSelection
		return m, nil

	case "up", "k":
		if m.toggleCursor > 0 {
			m.toggleCursor--
		}

	case "down", "j":
		if m.toggleCursor < len(m.toggles)-1 {
			m.toggleCursor++
		}

	case " ":
		// Toggle the current item
		key := m.toggles[m.toggleCursor].Key
		m.toggleSelected[key] = !m.toggleSelected[key]
		m.applyTogglesToOptions()

	case "enter":
		// Proceed to confirmation
		m.applyTogglesToOptions()
		m.state = StateConfirmation

	case "a":
		// Toggle all in current category
		currentCategory := m.toggles[m.toggleCursor].Category
		m.toggleCategory(currentCategory)
	}

	return m, nil
}

func (m *ResetMenuModel) updateConfirmation(msg tea.KeyMsg) (tea.Model, tea.Cmd) {
	switch msg.String() {
	case "ctrl+c", "q":
		m.cancelled = true
		return m, tea.Quit

	case "esc":
		// Go back based on profile type
		if m.selectedProfile == lifecycle.ProfileCustom {
			m.state = StateCustomConfiguration
		} else {
			m.state = StateProfileSelection
		}
		return m, nil

	case "left", "h":
		if m.confirmCursor > 0 {
			m.confirmCursor--
		}

	case "right", "l":
		if m.confirmCursor < 1 {
			m.confirmCursor++
		}

	case "enter", " ":
		if m.confirmCursor == 0 {
			// Confirmed
			m.confirmed = true
		} else {
			// Cancelled
			m.cancelled = true
		}
		return m, tea.Quit

	case "y", "Y":
		m.confirmed = true
		return m, tea.Quit

	case "n", "N":
		m.cancelled = true
		return m, tea.Quit
	}

	return m, nil
}

// toggleCategory toggles all options in a category
func (m *ResetMenuModel) toggleCategory(category string) {
	// Check if any in category are enabled
	anyEnabled := false
	for _, t := range m.toggles {
		if t.Category == category && m.toggleSelected[t.Key] {
			anyEnabled = true
			break
		}
	}

	// Toggle all to the opposite
	for _, t := range m.toggles {
		if t.Category == category {
			m.toggleSelected[t.Key] = !anyEnabled
		}
	}
	m.applyTogglesToOptions()
}

// updateTogglesFromOptions syncs toggle states from current options
func (m *ResetMenuModel) updateTogglesFromOptions() {
	toggles := m.options.ToToggleList()
	for _, t := range toggles {
		m.toggleSelected[t.Key] = t.Enabled
	}
	m.toggles = toggles
}

// applyTogglesToOptions applies current toggle states to options
func (m *ResetMenuModel) applyTogglesToOptions() {
	for key, enabled := range m.toggleSelected {
		m.options.ApplyToggle(key, enabled)
	}
}

// View renders the menu
func (m *ResetMenuModel) View() string {
	switch m.state {
	case StateProfileSelection:
		return m.viewProfileSelection()
	case StateCustomConfiguration:
		return m.viewCustomConfiguration()
	case StateConfirmation:
		return m.viewConfirmation()
	}
	return ""
}

func (m *ResetMenuModel) viewProfileSelection() string {
	var b strings.Builder

	b.WriteString(ui.Banner("dev"))
	b.WriteString("\n")

	// Title
	titleStyle := lipgloss.NewStyle().
		Foreground(ui.Primary).
		Bold(true).
		MarginLeft(2)
	b.WriteString(titleStyle.Render("▸ SELECT RESET PROFILE") + "\n\n")

	// Description
	descStyle := lipgloss.NewStyle().
		Foreground(ui.TextMuted).
		MarginLeft(4)
	b.WriteString(descStyle.Render("Choose a preset profile or customize options:") + "\n\n")

	// Section header style
	sectionStyle := lipgloss.NewStyle().
		Foreground(ui.Secondary).
		Bold(true).
		MarginLeft(2)

	// Base profiles section
	baseProfiles := lifecycle.ValidProfiles()
	b.WriteString(sectionStyle.Render("Base Profiles") + "\n")

	for i, profile := range m.profiles {
		// Only show base profiles in this section
		isBase := false
		for _, bp := range baseProfiles {
			if profile == bp {
				isBase = true
				break
			}
		}
		if !isBase {
			continue
		}

		cursor := "  "
		itemStyle := lipgloss.NewStyle().Foreground(ui.Text)
		descStyle := lipgloss.NewStyle().Foreground(ui.TextMuted)

		if m.profileCursor == i {
			cursor = lipgloss.NewStyle().Foreground(ui.Primary).Render("▸ ")
			itemStyle = lipgloss.NewStyle().Foreground(ui.Primary).Bold(true)
		}

		label := itemStyle.Render(string(profile))
		desc := descStyle.Render(" - " + profile.Describe())

		b.WriteString(fmt.Sprintf("  %s%s%s\n", cursor, label, desc))
	}

	// Archetypes section
	archetypes := lifecycle.ValidArchetypes()
	if len(archetypes) > 0 {
		b.WriteString("\n")
		b.WriteString(sectionStyle.Render("Deployment Archetypes") + "\n")

		for i, profile := range m.profiles {
			// Only show archetypes in this section
			isArchetype := false
			for _, ap := range archetypes {
				if profile == ap {
					isArchetype = true
					break
				}
			}
			if !isArchetype {
				continue
			}

			cursor := "  "
			itemStyle := lipgloss.NewStyle().Foreground(ui.Text)
			descStyle := lipgloss.NewStyle().Foreground(ui.TextMuted)

			if m.profileCursor == i {
				cursor = lipgloss.NewStyle().Foreground(ui.Primary).Render("▸ ")
				itemStyle = lipgloss.NewStyle().Foreground(ui.Primary).Bold(true)
			}

			label := itemStyle.Render(string(profile))
			desc := descStyle.Render(" - " + profile.Describe())

			b.WriteString(fmt.Sprintf("  %s%s%s\n", cursor, label, desc))
		}
	}

	// Custom option
	customCursor := "  "
	customItemStyle := lipgloss.NewStyle().Foreground(ui.Text)
	customDescStyle := lipgloss.NewStyle().Foreground(ui.TextMuted)

	if m.profileCursor == len(m.profiles) {
		customCursor = lipgloss.NewStyle().Foreground(ui.Primary).Render("▸ ")
		customItemStyle = lipgloss.NewStyle().Foreground(ui.Primary).Bold(true)
	}
	b.WriteString(fmt.Sprintf("\n  %s%s%s\n",
		customCursor,
		customItemStyle.Render("custom"),
		customDescStyle.Render(" - Configure individual options"),
	))

	// Controls
	b.WriteString("\n")
	controlsStyle := lipgloss.NewStyle().Foreground(ui.TextDim)
	b.WriteString(controlsStyle.Render("  ↑/↓ Navigate  •  Enter Select  •  q Quit") + "\n")

	return b.String()
}

func (m *ResetMenuModel) viewCustomConfiguration() string {
	var b strings.Builder

	b.WriteString(ui.Banner("dev"))
	b.WriteString("\n")

	// Title
	titleStyle := lipgloss.NewStyle().
		Foreground(ui.Primary).
		Bold(true).
		MarginLeft(2)
	b.WriteString(titleStyle.Render("▸ CUSTOM CONFIGURATION") + "\n\n")

	// Description
	descStyle := lipgloss.NewStyle().
		Foreground(ui.TextMuted).
		MarginLeft(4)
	b.WriteString(descStyle.Render("Toggle options on/off. Press Enter when done.") + "\n\n")

	// Category header style
	categoryStyle := lipgloss.NewStyle().
		Foreground(ui.TextDim).
		Bold(true).
		MarginLeft(2)

	// Build the full list of rendered lines first so we can compute a viewport
	// window. Each entry is one printed line; toggleIndex is -1 for category
	// headers and inter-category spacers, otherwise the index into m.toggles.
	type renderedLine struct {
		text        string
		toggleIndex int
	}
	var lines []renderedLine
	currentCategory := ""
	for i, toggle := range m.toggles {
		if toggle.Category != currentCategory {
			if currentCategory != "" {
				lines = append(lines, renderedLine{text: "", toggleIndex: -1})
			}
			currentCategory = toggle.Category
			lines = append(lines, renderedLine{
				text:        categoryStyle.Render("── " + toggle.Category + " ──"),
				toggleIndex: -1,
			})
		}

		cursorMark := "  "
		labelStyle := lipgloss.NewStyle().Foreground(ui.Text)
		if m.toggleCursor == i {
			cursorMark = lipgloss.NewStyle().Foreground(ui.Primary).Render("▸ ")
			labelStyle = lipgloss.NewStyle().Foreground(ui.Primary).Bold(true)
		}

		checkbox := "☐"
		checkStyle := lipgloss.NewStyle().Foreground(ui.TextMuted)
		if m.toggleSelected[toggle.Key] {
			checkbox = "☑"
			checkStyle = lipgloss.NewStyle().Foreground(ui.Success)
		}

		lines = append(lines, renderedLine{
			text: fmt.Sprintf("  %s%s %s",
				cursorMark,
				checkStyle.Render(checkbox),
				labelStyle.Render(toggle.Name),
			),
			toggleIndex: i,
		})
	}

	// Viewport budget: total terminal height minus the chrome above and below
	// the toggle list (banner ~6, title 3, description 2, summary 3, controls 2,
	// margins). Falls back to a sensible default if no WindowSizeMsg arrived.
	const chromeReserved = 18
	const minVisibleLines = 6
	terminalHeight := m.height
	if terminalHeight <= 0 {
		terminalHeight = 30
	}
	visibleLines := terminalHeight - chromeReserved
	if visibleLines < minVisibleLines {
		visibleLines = minVisibleLines
	}

	// Find the rendered line index for the cursor toggle so we can keep it
	// inside the visible window as the user navigates.
	cursorLine := 0
	for j, l := range lines {
		if l.toggleIndex == m.toggleCursor {
			cursorLine = j
			break
		}
	}

	scroll := m.toggleScrollLine
	if cursorLine < scroll {
		scroll = cursorLine
	}
	if cursorLine >= scroll+visibleLines {
		scroll = cursorLine - visibleLines + 1
	}
	maxScroll := len(lines) - visibleLines
	if maxScroll < 0 {
		maxScroll = 0
	}
	if scroll > maxScroll {
		scroll = maxScroll
	}
	if scroll < 0 {
		scroll = 0
	}
	m.toggleScrollLine = scroll

	indicatorStyle := lipgloss.NewStyle().Foreground(ui.TextDim).MarginLeft(2)
	if scroll > 0 {
		b.WriteString(indicatorStyle.Render("↑ more above") + "\n")
	} else {
		b.WriteString("\n")
	}

	end := scroll + visibleLines
	if end > len(lines) {
		end = len(lines)
	}
	for i := scroll; i < end; i++ {
		b.WriteString(lines[i].text + "\n")
	}

	if end < len(lines) {
		b.WriteString(indicatorStyle.Render("↓ more below") + "\n")
	} else {
		b.WriteString("\n")
	}

	// Summary of enabled options + position indicator so the user knows where
	// they are in the list when it's scrolling.
	summaryStyle := lipgloss.NewStyle().Foreground(ui.TextMuted).MarginLeft(4)
	enabledCount := 0
	for _, enabled := range m.toggleSelected {
		if enabled {
			enabledCount++
		}
	}
	b.WriteString(summaryStyle.Render(fmt.Sprintf("  %d/%d options enabled  •  toggle %d/%d",
		enabledCount, len(m.toggles), m.toggleCursor+1, len(m.toggles))) + "\n")

	// Controls
	b.WriteString("\n")
	controlsStyle := lipgloss.NewStyle().Foreground(ui.TextDim)
	b.WriteString(controlsStyle.Render("  ↑/↓ Navigate  •  Space Toggle  •  a Toggle Category  •  Enter Done  •  Esc Back") + "\n")

	return b.String()
}

func (m *ResetMenuModel) viewConfirmation() string {
	var b strings.Builder

	b.WriteString(ui.Banner("dev"))
	b.WriteString("\n")

	// Title
	titleStyle := lipgloss.NewStyle().
		Foreground(ui.Warning).
		Bold(true).
		MarginLeft(2)
	b.WriteString(titleStyle.Render("⚠ CONFIRM RESET") + "\n\n")

	// Warning
	warningStyle := lipgloss.NewStyle().
		Foreground(ui.Error).
		Bold(true).
		MarginLeft(4)
	b.WriteString(warningStyle.Render("This will DESTROY all data!") + "\n\n")

	// Summary box
	boxStyle := lipgloss.NewStyle().
		Border(lipgloss.RoundedBorder()).
		BorderForeground(ui.TextDim).
		Padding(1, 2).
		MarginLeft(4)

	var summary strings.Builder
	summary.WriteString(fmt.Sprintf("Profile: %s\n", m.selectedProfile))
	summary.WriteString(fmt.Sprintf("Seeding Strategy: %s\n", m.options.SeedingStrategy))
	summary.WriteString("\n")

	// Local-models mode is a high-impact toggle (rewrites every routing layer
	// and disables RAG indexing). Surface it explicitly at the top so the
	// operator can confirm it before pressing RESET — otherwise it's invisible
	// among the dozens of other toggles and easy to think you flipped when
	// you didn't.
	if m.options.UseLocalModels {
		summary.WriteString("• LOCAL OLLAMA MODELS (qwen3:8b text + qwen3:4b background + gemma3:4b vision + bge-m3 embeddings)\n")
	}

	// Key options
	if m.options.SkipBranding {
		summary.WriteString("• Skip AI branding\n")
	}
	if m.options.SkipAvatars {
		summary.WriteString("• Skip avatar generation\n")
	}
	if m.options.SkipDocuments {
		summary.WriteString("• Skip document seeding\n")
	} else if m.options.LimitDocuments {
		summary.WriteString("• Limited document seeding (5/ecosystem)\n")
	}
	if m.options.SkipVoice {
		summary.WriteString("• Skip voice settings\n")
	}
	if m.options.SkipFederation {
		summary.WriteString("• Skip federation\n")
	}
	if m.options.SeedOpenClaw {
		summary.WriteString("• Seed OpenClaw agents\n")
	}
	if m.options.RunPostSeedTests {
		summary.WriteString("• Run post-seed tests\n")
	}
	if m.options.RunPostSeedSimulations {
		summary.WriteString("• Run simulations\n")
	}

	// MCP Server summary
	mcpServers := lifecycle.GetMCPServersForProfile(m.options)
	skippedMCP := lifecycle.GetSkippedMCPServers(m.options)
	summary.WriteString(fmt.Sprintf("\nMCP Servers: %d/%d\n", len(mcpServers), len(mcpServers)+len(skippedMCP)))
	if len(skippedMCP) > 0 {
		// Show categories being skipped
		if m.options.SkipVision {
			summary.WriteString("• Skip vision server\n")
		}
		if m.options.SkipBrowser {
			summary.WriteString("• Skip browser server\n")
		}
		if m.options.SkipSocial {
			summary.WriteString("• Skip social servers\n")
		}
		if m.options.SkipClaudeCode {
			summary.WriteString("• Skip Claude Code server\n")
		}
		if m.options.SkipExternalSkills {
			summary.WriteString("• Skip external skills server\n")
		}
	}

	b.WriteString(boxStyle.Render(summary.String()) + "\n\n")

	// Confirmation buttons
	confirmStyle := lipgloss.NewStyle().
		Foreground(ui.Success).
		Bold(true).
		Padding(0, 2)
	cancelStyle := lipgloss.NewStyle().
		Foreground(ui.Error).
		Bold(true).
		Padding(0, 2)

	if m.confirmCursor == 0 {
		confirmStyle = confirmStyle.Background(ui.Success).Foreground(lipgloss.Color("#000000"))
	} else {
		cancelStyle = cancelStyle.Background(ui.Error).Foreground(lipgloss.Color("#000000"))
	}

	b.WriteString("    ")
	b.WriteString(confirmStyle.Render("  RESET  "))
	b.WriteString("    ")
	b.WriteString(cancelStyle.Render(" CANCEL "))
	b.WriteString("\n\n")

	// Controls
	controlsStyle := lipgloss.NewStyle().Foreground(ui.TextDim)
	b.WriteString(controlsStyle.Render("  ←/→ Select  •  Enter Confirm  •  y/n Quick Choice  •  Esc Back") + "\n")

	return b.String()
}

// GetOptions returns the configured options
func (m *ResetMenuModel) GetOptions() *lifecycle.ResetOptions {
	return m.options
}

// IsConfirmed returns whether the user confirmed the reset
func (m *ResetMenuModel) IsConfirmed() bool {
	return m.confirmed
}

// IsCancelled returns whether the user cancelled
func (m *ResetMenuModel) IsCancelled() bool {
	return m.cancelled
}
