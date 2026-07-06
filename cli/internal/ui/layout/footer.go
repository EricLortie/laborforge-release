package layout

import (
	"strings"

	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/ui/theme"
)

// Footer is a footer/status bar component
type Footer struct {
	leftContent   string
	centerContent string
	rightContent  string
	width         int
	theme         theme.Theme
	showBorder    bool
}

// NewFooter creates a new footer
func NewFooter() *Footer {
	return &Footer{
		theme:      theme.Current(),
		showBorder: true,
	}
}

// Left sets the left content
func (f *Footer) Left(content string) *Footer {
	f.leftContent = content
	return f
}

// Center sets the center content
func (f *Footer) Center(content string) *Footer {
	f.centerContent = content
	return f
}

// Right sets the right content
func (f *Footer) Right(content string) *Footer {
	f.rightContent = content
	return f
}

// Width sets the footer width
func (f *Footer) Width(w int) *Footer {
	f.width = w
	return f
}

// NoBorder removes the top border
func (f *Footer) NoBorder() *Footer {
	f.showBorder = false
	return f
}

// SetTheme sets the theme
func (f *Footer) SetTheme(t theme.Theme) *Footer {
	f.theme = t
	return f
}

// Render returns the styled footer
func (f *Footer) Render() string {
	t := f.theme
	if t == nil {
		t = theme.Current()
	}

	var result strings.Builder

	// Border
	if f.showBorder {
		borderStyle := lipgloss.NewStyle().Foreground(t.Border())
		borderWidth := f.width
		if borderWidth == 0 {
			borderWidth = 60
		}
		result.WriteString(borderStyle.Render(strings.Repeat("─", borderWidth)))
		result.WriteString("\n")
	}

	// Content row
	contentStyle := lipgloss.NewStyle().Foreground(t.TextMuted())

	if f.width > 0 {
		// Calculate spacing
		leftLen := len(f.leftContent)
		rightLen := len(f.rightContent)
		centerLen := len(f.centerContent)

		// Left
		result.WriteString(contentStyle.Render(f.leftContent))

		// Center (with padding)
		if f.centerContent != "" {
			leftPad := (f.width-centerLen)/2 - leftLen
			if leftPad < 1 {
				leftPad = 1
			}
			result.WriteString(strings.Repeat(" ", leftPad))
			result.WriteString(contentStyle.Render(f.centerContent))
		}

		// Right (with padding)
		if f.rightContent != "" {
			usedWidth := leftLen + centerLen
			if f.centerContent != "" {
				usedWidth += (f.width - centerLen) / 2
			}
			rightPad := f.width - usedWidth - rightLen
			if rightPad < 1 {
				rightPad = 1
			}
			result.WriteString(strings.Repeat(" ", rightPad))
			result.WriteString(contentStyle.Render(f.rightContent))
		}
	} else {
		// Simple concatenation
		parts := []string{}
		if f.leftContent != "" {
			parts = append(parts, f.leftContent)
		}
		if f.centerContent != "" {
			parts = append(parts, f.centerContent)
		}
		if f.rightContent != "" {
			parts = append(parts, f.rightContent)
		}
		result.WriteString(contentStyle.Render(strings.Join(parts, "  |  ")))
	}

	return result.String()
}

// StatusBar is a simple status bar
type StatusBar struct {
	items []statusItem
	width int
	theme theme.Theme
}

type statusItem struct {
	label string
	value string
}

// NewStatusBar creates a new status bar
func NewStatusBar() *StatusBar {
	return &StatusBar{
		theme: theme.Current(),
	}
}

// Add adds a status item
func (s *StatusBar) Add(label, value string) *StatusBar {
	s.items = append(s.items, statusItem{label: label, value: value})
	return s
}

// Width sets the status bar width
func (s *StatusBar) Width(w int) *StatusBar {
	s.width = w
	return s
}

// SetTheme sets the theme
func (s *StatusBar) SetTheme(t theme.Theme) *StatusBar {
	s.theme = t
	return s
}

// Render returns the styled status bar
func (s *StatusBar) Render() string {
	t := s.theme
	if t == nil {
		t = theme.Current()
	}

	var parts []string
	for _, item := range s.items {
		labelStyle := lipgloss.NewStyle().Foreground(t.TextMuted())
		valueStyle := lipgloss.NewStyle().Foreground(t.Text())

		part := labelStyle.Render(item.label+":") + " " + valueStyle.Render(item.value)
		parts = append(parts, part)
	}

	separator := lipgloss.NewStyle().Foreground(t.Border()).Render(" │ ")
	return strings.Join(parts, separator)
}

// HelpBar shows keyboard shortcuts
type HelpBar struct {
	shortcuts []shortcut
	width     int
	theme     theme.Theme
}

type shortcut struct {
	key  string
	desc string
}

// NewHelpBar creates a new help bar
func NewHelpBar() *HelpBar {
	return &HelpBar{
		theme: theme.Current(),
	}
}

// Add adds a shortcut
func (h *HelpBar) Add(key, description string) *HelpBar {
	h.shortcuts = append(h.shortcuts, shortcut{key: key, desc: description})
	return h
}

// Width sets the help bar width
func (h *HelpBar) Width(w int) *HelpBar {
	h.width = w
	return h
}

// SetTheme sets the theme
func (h *HelpBar) SetTheme(t theme.Theme) *HelpBar {
	h.theme = t
	return h
}

// Render returns the styled help bar
func (h *HelpBar) Render() string {
	t := h.theme
	if t == nil {
		t = theme.Current()
	}

	var parts []string
	for _, sc := range h.shortcuts {
		keyStyle := lipgloss.NewStyle().
			Foreground(t.Surface()).
			Background(t.TextMuted()).
			Padding(0, 1)
		descStyle := lipgloss.NewStyle().Foreground(t.TextMuted())

		part := keyStyle.Render(sc.key) + " " + descStyle.Render(sc.desc)
		parts = append(parts, part)
	}

	return strings.Join(parts, "  ")
}

// SimpleFooter creates a simple footer with hints
func SimpleFooter(hints ...string) string {
	return NewFooter().
		Left(strings.Join(hints, " • ")).
		NoBorder().
		Render()
}

// SimpleHelpBar creates a help bar with common shortcuts
func SimpleHelpBar() string {
	return NewHelpBar().
		Add("↑/↓", "Navigate").
		Add("Enter", "Select").
		Add("q", "Quit").
		Render()
}
