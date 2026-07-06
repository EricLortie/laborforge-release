package tui

import (
	"fmt"
	"strings"

	tea "github.com/charmbracelet/bubbletea"
	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/install"
	"github.com/laborforge/cli/internal/ui"
)

// LandingItem represents a simple menu option on the landing page
type LandingItem struct {
	ID          string
	Label       string
	Description string
}

// LandingModel is the compact landing page TUI
type LandingModel struct {
	items    []LandingItem
	cursor   int
	selected string
	quitting bool

	// Platform state
	platformState *install.StateDetails

	// Chat availability
	agentChatAvailable bool
}

// NewLandingModel creates a new landing page model
func NewLandingModel() *LandingModel {
	return NewLandingModelWithChatStatus(false)
}

// NewLandingModelWithChatStatus creates a landing model with known agent chat availability
func NewLandingModelWithChatStatus(agentChatAvailable bool) *LandingModel {
	// Detect platform state
	detector := install.NewStateDetector("")
	state, _ := detector.Detect()

	// Build menu items based on chat availability. "Launch / Deploy" leads —
	// it's the guided multi-environment installer (env → features → ecosystems).
	items := []LandingItem{
		{
			ID:          "launch",
			Label:       "Launch / Deploy",
			Description: "Guided install: environment, features, ecosystems",
		},
		{
			ID:          "sync",
			Label:       "Sync & Rebuild",
			Description: "Switch branch, rebuild changed services, run migrations",
		},
		{
			ID:          "chat",
			Label:       "Chat",
			Description: "Talk with AI assistant",
		},
		{
			ID:          "menu",
			Label:       "Full Menu",
			Description: "All tools and options",
		},
		{
			ID:          "status",
			Label:       "Status",
			Description: "Quick system status",
		},
		{
			ID:          "exit",
			Label:       "Exit",
			Description: "Close CLI",
		},
	}

	return &LandingModel{
		platformState:      state,
		agentChatAvailable: agentChatAvailable,
		items:              items,
	}
}

// AgentChatAvailable returns whether agent chat is available
func (m *LandingModel) AgentChatAvailable() bool {
	return m.agentChatAvailable
}

// Init initializes the landing page
func (m *LandingModel) Init() tea.Cmd {
	return nil
}

// Update handles input
func (m *LandingModel) Update(msg tea.Msg) (tea.Model, tea.Cmd) {
	switch msg := msg.(type) {
	case tea.KeyMsg:
		switch msg.String() {
		case "ctrl+c", "q":
			m.quitting = true
			return m, tea.Quit

		case "up", "k":
			if m.cursor > 0 {
				m.cursor--
			}

		case "down", "j":
			if m.cursor < len(m.items)-1 {
				m.cursor++
			}

		case "enter", " ":
			item := m.items[m.cursor]
			if item.ID == "exit" {
				m.quitting = true
				return m, tea.Quit
			}
			m.selected = item.ID
			return m, tea.Quit
		}
	}

	return m, nil
}

// View renders the landing page
func (m *LandingModel) View() string {
	if m.quitting {
		goodbye := lipgloss.NewStyle().
			Foreground(ui.Primary).
			Bold(true).
			Render("Thanks for using LaborForge!")
		return "\n" + goodbye + "\n\n"
	}

	var b strings.Builder

	// Compact logo
	logo := []string{
		"  ██╗      █████╗ ██████╗  ██████╗ ██████╗ ███████╗ ██████╗ ██████╗  ██████╗ ███████╗",
		"  ██║     ██╔══██╗██╔══██╗██╔═══██╗██╔══██╗██╔════╝██╔═══██╗██╔══██╗██╔════╝ ██╔════╝",
		"  ██║     ███████║██████╔╝██║   ██║██████╔╝█████╗  ██║   ██║██████╔╝██║  ███╗█████╗  ",
		"  ██║     ██╔══██║██╔══██╗██║   ██║██╔══██╗██╔══╝  ██║   ██║██╔══██╗██║   ██║██╔══╝  ",
		"  ███████╗██║  ██║██████╔╝╚██████╔╝██║  ██║██║     ╚██████╔╝██║  ██║╚██████╔╝███████╗",
		"  ╚══════╝╚═╝  ╚═╝╚═════╝  ╚═════╝ ╚═╝  ╚═╝╚═╝      ╚═════╝ ╚═╝  ╚═╝ ╚═════╝ ╚══════╝",
	}

	// Gradient colors
	colors := []lipgloss.Color{
		"#C084FC", "#A855F7", "#8B5CF6", "#7C3AED", "#6D28D9", "#5B21B6",
	}

	for i, line := range logo {
		color := colors[i%len(colors)]
		styled := lipgloss.NewStyle().Foreground(color).Render(line)
		b.WriteString(styled + "\n")
	}

	// Tagline and state
	tagline := lipgloss.NewStyle().
		Foreground(ui.TextMuted).
		Italic(true).
		Render("  Source-Available Autonomous AI Ecosystem")
	b.WriteString("\n" + tagline + "\n")

	// Platform state badge
	if m.platformState != nil {
		stateColor := ui.TextMuted
		switch m.platformState.State {
		case install.StateOperational:
			stateColor = ui.Success
		case install.StateRunning, install.StateSeeded:
			stateColor = ui.Primary
		case install.StateDegraded:
			stateColor = ui.Warning
		case install.StatePrerequisitesMissing:
			stateColor = ui.Error
		}
		stateText := lipgloss.NewStyle().
			Foreground(stateColor).
			Render(fmt.Sprintf("  [%s]", m.platformState.State.String()))
		b.WriteString(stateText + "\n")
	}

	b.WriteString("\n")

	// Menu items - compact style
	for i, item := range m.items {
		cursor := "  "
		labelStyle := lipgloss.NewStyle().Foreground(ui.Text)
		descStyle := lipgloss.NewStyle().Foreground(ui.TextMuted)

		if m.cursor == i {
			cursor = lipgloss.NewStyle().Foreground(ui.Primary).Render("▸ ")
			labelStyle = lipgloss.NewStyle().Foreground(ui.Primary).Bold(true)
		}

		label := labelStyle.Render(item.Label)
		desc := descStyle.Render(" - " + item.Description)

		b.WriteString(fmt.Sprintf("  %s%s%s\n", cursor, label, desc))
	}

	// Footer
	b.WriteString("\n")
	controlsStyle := lipgloss.NewStyle().Foreground(ui.TextDim)
	controls := controlsStyle.Render("  ↑/↓ Navigate  •  Enter Select  •  q Quit")
	b.WriteString(controls + "\n")

	return b.String()
}

// Selected returns the selected item ID
func (m *LandingModel) Selected() string {
	return m.selected
}

// =============================================================================
// Chat Submenu Model - shown when both chat options are available
// =============================================================================

// ChatSubmenuModel provides choice between launcher chat and agent chat
type ChatSubmenuModel struct {
	items    []LandingItem
	cursor   int
	selected string
	quitting bool
}

// NewChatSubmenuModel creates a new chat submenu
func NewChatSubmenuModel() *ChatSubmenuModel {
	return &ChatSubmenuModel{
		items: []LandingItem{
			{
				ID:          "agent-chat",
				Label:       "Chat with an ecosystem agent",
				Description: "Talk with LaborForge AI agents",
			},
			{
				ID:          "launcher-chat",
				Label:       "Chat with this launcher",
				Description: "Natural language CLI assistant",
			},
			{
				ID:          "back",
				Label:       "← Back",
				Description: "Return to main menu",
			},
		},
	}
}

// Init initializes the chat submenu
func (m *ChatSubmenuModel) Init() tea.Cmd {
	return nil
}

// Update handles input for chat submenu
func (m *ChatSubmenuModel) Update(msg tea.Msg) (tea.Model, tea.Cmd) {
	switch msg := msg.(type) {
	case tea.KeyMsg:
		switch msg.String() {
		case "ctrl+c", "q", "esc":
			m.selected = "back"
			return m, tea.Quit

		case "up", "k":
			if m.cursor > 0 {
				m.cursor--
			}

		case "down", "j":
			if m.cursor < len(m.items)-1 {
				m.cursor++
			}

		case "enter", " ":
			m.selected = m.items[m.cursor].ID
			return m, tea.Quit
		}
	}

	return m, nil
}

// View renders the chat submenu
func (m *ChatSubmenuModel) View() string {
	if m.quitting {
		return ""
	}

	var b strings.Builder

	// Simple header
	header := lipgloss.NewStyle().
		Foreground(ui.Primary).
		Bold(true).
		Render("  ▸ CHAT")
	b.WriteString("\n" + header + "\n\n")

	// Menu items
	for i, item := range m.items {
		cursor := "  "
		labelStyle := lipgloss.NewStyle().Foreground(ui.Text)
		descStyle := lipgloss.NewStyle().Foreground(ui.TextMuted)

		if m.cursor == i {
			cursor = lipgloss.NewStyle().Foreground(ui.Primary).Render("▸ ")
			labelStyle = lipgloss.NewStyle().Foreground(ui.Primary).Bold(true)
		}

		label := labelStyle.Render(item.Label)
		desc := descStyle.Render(" - " + item.Description)

		b.WriteString(fmt.Sprintf("  %s%s%s\n", cursor, label, desc))
	}

	// Footer
	b.WriteString("\n")
	controlsStyle := lipgloss.NewStyle().Foreground(ui.TextDim)
	controls := controlsStyle.Render("  ↑/↓ Navigate  •  Enter Select  •  Esc Back")
	b.WriteString(controls + "\n")

	return b.String()
}

// Selected returns the selected item ID
func (m *ChatSubmenuModel) Selected() string {
	return m.selected
}
