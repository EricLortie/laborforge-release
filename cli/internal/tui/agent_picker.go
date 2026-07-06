package tui

import (
	"fmt"
	"io"
	"strings"

	"github.com/charmbracelet/bubbles/list"
	tea "github.com/charmbracelet/bubbletea"
	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/ui"
)

// Agent represents an agent item in the list
type Agent struct {
	ID        string
	Name      string
	Desc      string // Description of the agent
	Ecosystem string
	Model     string
	Status    string // "active", "inactive", "disabled"
}

// FilterValue returns the value to filter on
func (a Agent) FilterValue() string { return a.Name }

// Title returns the agent name
func (a Agent) Title() string { return a.Name }

// Description returns the agent description
func (a Agent) Description() string { return a.Desc }

// agentItemDelegate handles rendering of agent items
type agentItemDelegate struct{}

func (d agentItemDelegate) Height() int                             { return 2 }
func (d agentItemDelegate) Spacing() int                            { return 1 }
func (d agentItemDelegate) Update(_ tea.Msg, _ *list.Model) tea.Cmd { return nil }

func (d agentItemDelegate) Render(w io.Writer, m list.Model, index int, listItem list.Item) {
	agent, ok := listItem.(Agent)
	if !ok {
		return
	}

	// Styles for different states
	selectedStyle := lipgloss.NewStyle().
		Border(lipgloss.RoundedBorder()).
		BorderForeground(ui.Primary).
		Padding(0, 1).
		Width(m.Width() - 4)

	normalStyle := lipgloss.NewStyle().
		Border(lipgloss.RoundedBorder()).
		BorderForeground(ui.Border).
		Padding(0, 1).
		Width(m.Width() - 4)

	nameStyle := lipgloss.NewStyle().
		Foreground(ui.Text).
		Bold(true)

	descStyle := lipgloss.NewStyle().
		Foreground(ui.TextMuted)

	ecosystemStyle := lipgloss.NewStyle().
		Foreground(ui.Secondary)

	statusStyle := lipgloss.NewStyle()
	switch agent.Status {
	case "active":
		statusStyle = statusStyle.Foreground(ui.Success)
	case "inactive":
		statusStyle = statusStyle.Foreground(ui.Warning)
	default:
		statusStyle = statusStyle.Foreground(ui.Error)
	}

	// Build content
	name := nameStyle.Render(agent.Name)
	ecosystem := ecosystemStyle.Render("[" + agent.Ecosystem + "]")
	status := statusStyle.Render("●")

	titleLine := status + " " + name + " " + ecosystem
	descLine := descStyle.Render(truncateText(agent.Desc, m.Width()-10))

	content := titleLine + "\n" + descLine

	// Apply style based on selection
	var rendered string
	if index == m.Index() {
		rendered = selectedStyle.Render(content)
	} else {
		rendered = normalStyle.Render(content)
	}

	fmt.Fprint(w, rendered)
}

// truncateText truncates text to a maximum width with ellipsis
func truncateText(s string, maxWidth int) string {
	if maxWidth <= 3 {
		return s
	}
	if len(s) <= maxWidth {
		return s
	}
	return s[:maxWidth-3] + "..."
}

// AgentPicker is the agent selection component
type AgentPicker struct {
	list     list.Model
	selected *Agent
	quitting bool
}

// NewAgentPicker creates a new agent picker
func NewAgentPicker(agents []Agent, width, height int) *AgentPicker {
	// Convert agents to list items
	items := make([]list.Item, len(agents))
	for i, a := range agents {
		items[i] = a
	}

	// Create list with custom delegate
	delegate := agentItemDelegate{}
	l := list.New(items, delegate, width, height)
	l.Title = "Select an Agent"
	l.SetShowStatusBar(true)
	l.SetFilteringEnabled(true)
	l.SetShowHelp(true)

	// Custom styles
	l.Styles.Title = lipgloss.NewStyle().
		Foreground(ui.Primary).
		Bold(true).
		Padding(0, 1)

	l.Styles.PaginationStyle = lipgloss.NewStyle().
		Foreground(ui.TextMuted)

	l.Styles.HelpStyle = lipgloss.NewStyle().
		Foreground(ui.TextMuted)

	l.Styles.FilterPrompt = lipgloss.NewStyle().
		Foreground(ui.Secondary)

	l.Styles.FilterCursor = lipgloss.NewStyle().
		Foreground(ui.Primary)

	return &AgentPicker{
		list: l,
	}
}

// Init initializes the agent picker
func (p *AgentPicker) Init() tea.Cmd {
	return nil
}

// Update handles messages
func (p *AgentPicker) Update(msg tea.Msg) (tea.Model, tea.Cmd) {
	switch msg := msg.(type) {
	case tea.KeyMsg:
		switch msg.String() {
		case "q", "ctrl+c", "esc":
			p.quitting = true
			return p, tea.Quit
		case "enter":
			if item := p.list.SelectedItem(); item != nil {
				agent := item.(Agent)
				p.selected = &agent
			}
			return p, tea.Quit
		}

	case tea.WindowSizeMsg:
		p.list.SetWidth(msg.Width)
		p.list.SetHeight(msg.Height - 2)
	}

	var cmd tea.Cmd
	p.list, cmd = p.list.Update(msg)
	return p, cmd
}

// View renders the agent picker
func (p *AgentPicker) View() string {
	if p.quitting {
		return ""
	}

	return p.list.View()
}

// Selected returns the selected agent, or nil if cancelled
func (p *AgentPicker) Selected() *Agent {
	return p.selected
}

// Quitting returns true if the user quit without selecting
func (p *AgentPicker) Quitting() bool {
	return p.quitting
}

// CompactAgentPicker is a simpler single-line agent picker
type CompactAgentPicker struct {
	agents   []Agent
	selected int
	width    int
}

// NewCompactAgentPicker creates a compact inline agent picker
func NewCompactAgentPicker(agents []Agent, width int) *CompactAgentPicker {
	return &CompactAgentPicker{
		agents:   agents,
		selected: 0,
		width:    width,
	}
}

// Next moves to the next agent
func (p *CompactAgentPicker) Next() {
	if p.selected < len(p.agents)-1 {
		p.selected++
	}
}

// Previous moves to the previous agent
func (p *CompactAgentPicker) Previous() {
	if p.selected > 0 {
		p.selected--
	}
}

// Selected returns the currently selected agent
func (p *CompactAgentPicker) Selected() Agent {
	if len(p.agents) == 0 {
		return Agent{}
	}
	return p.agents[p.selected]
}

// Render renders the compact picker
func (p *CompactAgentPicker) Render() string {
	if len(p.agents) == 0 {
		return lipgloss.NewStyle().
			Foreground(ui.TextMuted).
			Render("No agents available")
	}

	var items []string
	for i, agent := range p.agents {
		style := lipgloss.NewStyle()
		if i == p.selected {
			style = style.
				Foreground(ui.Primary).
				Bold(true).
				Background(ui.Surface).
				Padding(0, 1)
		} else {
			style = style.
				Foreground(ui.TextMuted).
				Padding(0, 1)
		}
		items = append(items, style.Render(agent.Name))
	}

	return strings.Join(items, " ")
}

// RenderWithArrows renders the picker with navigation arrows
func (p *CompactAgentPicker) RenderWithArrows() string {
	leftArrow := lipgloss.NewStyle().Foreground(ui.TextMuted).Render("◀ ")
	rightArrow := lipgloss.NewStyle().Foreground(ui.TextMuted).Render(" ▶")

	if p.selected == 0 {
		leftArrow = lipgloss.NewStyle().Foreground(ui.Border).Render("◀ ")
	}
	if p.selected >= len(p.agents)-1 {
		rightArrow = lipgloss.NewStyle().Foreground(ui.Border).Render(" ▶")
	}

	current := p.Render()
	return leftArrow + current + rightArrow
}
