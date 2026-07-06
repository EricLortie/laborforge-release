package components

import (
	"strings"

	tea "github.com/charmbracelet/bubbletea"
	"github.com/charmbracelet/lipgloss"
)

// SelectOption represents a selectable option
type SelectOption struct {
	Label       string
	Value       string
	Description string
	Disabled    bool
	Icon        string
}

// Select is a selection component
type Select struct {
	*BaseInteractive
	options     []SelectOption
	cursor      int
	selected    int
	title       string
	showCursor  bool
	multiSelect bool
	selectedMap map[int]bool
}

// NewSelect creates a new select component
func NewSelect() *Select {
	return &Select{
		BaseInteractive: NewBaseInteractive(),
		selected:        -1,
		showCursor:      true,
		selectedMap:     make(map[int]bool),
	}
}

// Options sets the available options
func (s *Select) Options(opts ...SelectOption) *Select {
	s.options = opts
	return s
}

// AddOption adds a single option
func (s *Select) AddOption(label, value string) *Select {
	s.options = append(s.options, SelectOption{Label: label, Value: value})
	return s
}

// AddOptionWithDescription adds an option with description
func (s *Select) AddOptionWithDescription(label, value, desc string) *Select {
	s.options = append(s.options, SelectOption{Label: label, Value: value, Description: desc})
	return s
}

// Title sets the select title
func (s *Select) Title(title string) *Select {
	s.title = title
	return s
}

// Cursor sets the current cursor position
func (s *Select) Cursor(pos int) *Select {
	if pos >= 0 && pos < len(s.options) {
		s.cursor = pos
	}
	return s
}

// Selected sets the selected option
func (s *Select) Selected(idx int) *Select {
	if idx >= 0 && idx < len(s.options) {
		s.selected = idx
	}
	return s
}

// MultiSelect enables multi-select mode
func (s *Select) MultiSelect() *Select {
	s.multiSelect = true
	return s
}

// GetSelected returns the selected option index
func (s *Select) GetSelected() int {
	return s.selected
}

// GetSelectedValue returns the selected option value
func (s *Select) GetSelectedValue() string {
	if s.selected >= 0 && s.selected < len(s.options) {
		return s.options[s.selected].Value
	}
	return ""
}

// GetSelectedOption returns the selected option
func (s *Select) GetSelectedOption() *SelectOption {
	if s.selected >= 0 && s.selected < len(s.options) {
		return &s.options[s.selected]
	}
	return nil
}

// GetMultiSelected returns all selected indices in multi-select mode
func (s *Select) GetMultiSelected() []int {
	var result []int
	for i := range s.options {
		if s.selectedMap[i] {
			result = append(result, i)
		}
	}
	return result
}

// GetCursor returns the current cursor position
func (s *Select) GetCursor() int {
	return s.cursor
}

// Update handles input
func (s *Select) Update(msg tea.Msg) (*Select, tea.Cmd) {
	if !s.focused {
		return s, nil
	}

	switch msg := msg.(type) {
	case tea.KeyMsg:
		switch msg.Type {
		case tea.KeyUp:
			s.cursor--
			if s.cursor < 0 {
				s.cursor = len(s.options) - 1
			}
			// Skip disabled options
			for s.options[s.cursor].Disabled && s.cursor > 0 {
				s.cursor--
			}

		case tea.KeyDown:
			s.cursor++
			if s.cursor >= len(s.options) {
				s.cursor = 0
			}
			// Skip disabled options
			for s.options[s.cursor].Disabled && s.cursor < len(s.options)-1 {
				s.cursor++
			}

		case tea.KeyEnter, tea.KeySpace:
			if !s.options[s.cursor].Disabled {
				if s.multiSelect {
					s.selectedMap[s.cursor] = !s.selectedMap[s.cursor]
				} else {
					s.selected = s.cursor
				}
			}
		}
	}

	return s, nil
}

// Render returns the styled select
func (s *Select) Render() string {
	t := s.Theme()

	var result strings.Builder

	// Title
	if s.title != "" {
		titleStyle := lipgloss.NewStyle().
			Foreground(t.Text()).
			Bold(true).
			MarginBottom(1)
		result.WriteString(titleStyle.Render(s.title))
		result.WriteString("\n")
	}

	// Options
	for i, opt := range s.options {
		var line strings.Builder

		// Cursor/selection indicator
		if s.focused && i == s.cursor {
			cursorStyle := lipgloss.NewStyle().Foreground(t.Primary())
			line.WriteString(cursorStyle.Render("▸ "))
		} else {
			line.WriteString("  ")
		}

		// Checkbox for multi-select
		if s.multiSelect {
			if s.selectedMap[i] {
				checkStyle := lipgloss.NewStyle().Foreground(t.Success())
				line.WriteString(checkStyle.Render("[✓] "))
			} else {
				checkStyle := lipgloss.NewStyle().Foreground(t.TextMuted())
				line.WriteString(checkStyle.Render("[ ] "))
			}
		} else if s.selected == i {
			selectStyle := lipgloss.NewStyle().Foreground(t.Success())
			line.WriteString(selectStyle.Render("● "))
		} else {
			line.WriteString("  ")
		}

		// Icon
		if opt.Icon != "" {
			line.WriteString(opt.Icon + " ")
		}

		// Label
		var labelStyle lipgloss.Style
		if opt.Disabled {
			labelStyle = lipgloss.NewStyle().Foreground(t.TextMuted()).Strikethrough(true)
		} else if i == s.cursor && s.focused {
			labelStyle = lipgloss.NewStyle().Foreground(t.Primary()).Bold(true)
		} else if s.selected == i {
			labelStyle = lipgloss.NewStyle().Foreground(t.Text()).Bold(true)
		} else {
			labelStyle = lipgloss.NewStyle().Foreground(t.Text())
		}
		line.WriteString(labelStyle.Render(opt.Label))

		// Description
		if opt.Description != "" {
			descStyle := lipgloss.NewStyle().Foreground(t.TextMuted())
			line.WriteString("\n    ")
			line.WriteString(descStyle.Render(opt.Description))
		}

		result.WriteString(line.String())
		if i < len(s.options)-1 {
			result.WriteString("\n")
		}
	}

	return result.String()
}

// Menu is a simplified select for menu-style selections
type Menu struct {
	*Select
}

// NewMenu creates a new menu
func NewMenu() *Menu {
	return &Menu{
		Select: NewSelect(),
	}
}

// Items sets menu items from strings
func (m *Menu) Items(items ...string) *Menu {
	opts := make([]SelectOption, len(items))
	for i, item := range items {
		opts[i] = SelectOption{Label: item, Value: item}
	}
	m.options = opts
	return m
}

// Render returns the styled menu
func (m *Menu) Render() string {
	t := m.Theme()

	var result strings.Builder

	for i, opt := range m.options {
		var line strings.Builder

		// Highlight current
		if m.focused && i == m.cursor {
			highlightStyle := lipgloss.NewStyle().
				Foreground(t.Primary()).
				Bold(true)
			line.WriteString(highlightStyle.Render("▸ " + opt.Label))
		} else {
			normalStyle := lipgloss.NewStyle().Foreground(t.Text())
			line.WriteString(normalStyle.Render("  " + opt.Label))
		}

		result.WriteString(line.String())
		if i < len(m.options)-1 {
			result.WriteString("\n")
		}
	}

	return result.String()
}

// RadioGroup is a radio button group
type RadioGroup struct {
	*Select
}

// NewRadioGroup creates a new radio group
func NewRadioGroup() *RadioGroup {
	return &RadioGroup{
		Select: NewSelect(),
	}
}

// Render returns the styled radio group
func (r *RadioGroup) Render() string {
	t := r.Theme()

	var result strings.Builder

	if r.title != "" {
		titleStyle := lipgloss.NewStyle().
			Foreground(t.Text()).
			Bold(true).
			MarginBottom(1)
		result.WriteString(titleStyle.Render(r.title))
		result.WriteString("\n")
	}

	for i, opt := range r.options {
		var line strings.Builder

		// Radio button
		if r.selected == i {
			radioStyle := lipgloss.NewStyle().Foreground(t.Primary())
			line.WriteString(radioStyle.Render("◉ "))
		} else {
			radioStyle := lipgloss.NewStyle().Foreground(t.TextMuted())
			line.WriteString(radioStyle.Render("○ "))
		}

		// Label
		var labelStyle lipgloss.Style
		if opt.Disabled {
			labelStyle = lipgloss.NewStyle().Foreground(t.TextMuted())
		} else if i == r.cursor && r.focused {
			labelStyle = lipgloss.NewStyle().Foreground(t.Primary())
		} else {
			labelStyle = lipgloss.NewStyle().Foreground(t.Text())
		}
		line.WriteString(labelStyle.Render(opt.Label))

		result.WriteString(line.String())
		if i < len(r.options)-1 {
			result.WriteString("\n")
		}
	}

	return result.String()
}

// CheckboxGroup is a checkbox group (multi-select)
type CheckboxGroup struct {
	*Select
}

// NewCheckboxGroup creates a new checkbox group
func NewCheckboxGroup() *CheckboxGroup {
	sel := NewSelect()
	sel.multiSelect = true
	return &CheckboxGroup{
		Select: sel,
	}
}

// Toggle toggles the checkbox at the cursor
func (c *CheckboxGroup) Toggle() *CheckboxGroup {
	if c.cursor >= 0 && c.cursor < len(c.options) && !c.options[c.cursor].Disabled {
		c.selectedMap[c.cursor] = !c.selectedMap[c.cursor]
	}
	return c
}

// IsChecked returns whether an option is checked
func (c *CheckboxGroup) IsChecked(idx int) bool {
	return c.selectedMap[idx]
}

// Render returns the styled checkbox group
func (c *CheckboxGroup) Render() string {
	t := c.Theme()

	var result strings.Builder

	if c.title != "" {
		titleStyle := lipgloss.NewStyle().
			Foreground(t.Text()).
			Bold(true).
			MarginBottom(1)
		result.WriteString(titleStyle.Render(c.title))
		result.WriteString("\n")
	}

	for i, opt := range c.options {
		var line strings.Builder

		// Checkbox
		if c.selectedMap[i] {
			checkStyle := lipgloss.NewStyle().Foreground(t.Success())
			line.WriteString(checkStyle.Render("☑ "))
		} else {
			checkStyle := lipgloss.NewStyle().Foreground(t.TextMuted())
			line.WriteString(checkStyle.Render("☐ "))
		}

		// Label
		var labelStyle lipgloss.Style
		if opt.Disabled {
			labelStyle = lipgloss.NewStyle().Foreground(t.TextMuted())
		} else if i == c.cursor && c.focused {
			labelStyle = lipgloss.NewStyle().Foreground(t.Primary())
		} else {
			labelStyle = lipgloss.NewStyle().Foreground(t.Text())
		}
		line.WriteString(labelStyle.Render(opt.Label))

		result.WriteString(line.String())
		if i < len(c.options)-1 {
			result.WriteString("\n")
		}
	}

	return result.String()
}

// SimpleMenu creates a simple menu from items
func SimpleMenu(items ...string) *Menu {
	return NewMenu().Items(items...)
}

// SimpleRadio creates a simple radio group
func SimpleRadio(title string, options ...string) *RadioGroup {
	radio := NewRadioGroup()
	radio.title = title
	for _, opt := range options {
		radio.AddOption(opt, opt)
	}
	return radio
}
