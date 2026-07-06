package components

import (
	"strings"

	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/ui/theme"
)

// Divider is a horizontal divider component
type Divider struct {
	*BaseComponent
	label string
	char  string
}

// NewDivider creates a new divider
func NewDivider() *Divider {
	return &Divider{
		BaseComponent: NewBaseComponent(),
		char:          "─",
	}
}

// Label adds a centered label
func (d *Divider) Label(label string) *Divider {
	d.label = label
	return d
}

// Char sets the divider character
func (d *Divider) Char(c string) *Divider {
	d.char = c
	return d
}

// SetWidth implements Component
func (d *Divider) SetWidth(w int) Component {
	d.BaseComponent.SetWidth(w)
	return d
}

// SetTheme implements Component
func (d *Divider) SetTheme(t theme.Theme) Component {
	d.BaseComponent.SetTheme(t)
	return d
}

// Render renders the divider
func (d *Divider) Render() string {
	t := d.Theme()
	width := d.width
	if width == 0 {
		width = 60
	}

	lineStyle := lipgloss.NewStyle().Foreground(t.Border())

	if d.label == "" {
		return lineStyle.Render(strings.Repeat(d.char, width))
	}

	// Divider with label
	labelStyle := lipgloss.NewStyle().Foreground(t.TextMuted())
	labelText := " " + d.label + " "
	labelLen := len(labelText)

	sideLen := (width - labelLen) / 2
	if sideLen < 0 {
		sideLen = 0
	}

	side := lineStyle.Render(strings.Repeat(d.char, sideLen))
	return side + labelStyle.Render(labelText) + side
}

// Section creates a section header with divider
type Section struct {
	*BaseComponent
	title string
}

// NewSection creates a new section
func NewSection(title string) *Section {
	return &Section{
		BaseComponent: NewBaseComponent(),
		title:         title,
	}
}

// SetWidth implements Component
func (s *Section) SetWidth(w int) Component {
	s.BaseComponent.SetWidth(w)
	return s
}

// SetTheme implements Component
func (s *Section) SetTheme(t theme.Theme) Component {
	s.BaseComponent.SetTheme(t)
	return s
}

// Render renders the section header
func (s *Section) Render() string {
	t := s.Theme()

	arrow := lipgloss.NewStyle().Foreground(t.Primary()).Render("▸")
	title := lipgloss.NewStyle().
		Foreground(t.Primary()).
		Bold(true).
		Render(strings.ToUpper(s.title))

	return arrow + " " + title
}
