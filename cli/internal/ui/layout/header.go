// Package layout provides layout components for terminal UIs
package layout

import (
	"strings"

	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/ui/theme"
)

// Header is a header/banner component
type Header struct {
	title    string
	subtitle string
	logo     string
	width    int
	theme    theme.Theme
	centered bool
}

// NewHeader creates a new header
func NewHeader() *Header {
	return &Header{
		theme: theme.Current(),
	}
}

// Title sets the header title
func (h *Header) Title(title string) *Header {
	h.title = title
	return h
}

// Subtitle sets the header subtitle
func (h *Header) Subtitle(subtitle string) *Header {
	h.subtitle = subtitle
	return h
}

// Logo sets a custom logo
func (h *Header) Logo(logo string) *Header {
	h.logo = logo
	return h
}

// Width sets the header width
func (h *Header) Width(w int) *Header {
	h.width = w
	return h
}

// Centered centers the content
func (h *Header) Centered() *Header {
	h.centered = true
	return h
}

// SetTheme sets the theme
func (h *Header) SetTheme(t theme.Theme) *Header {
	h.theme = t
	return h
}

// Render returns the styled header
func (h *Header) Render() string {
	t := h.theme
	if t == nil {
		t = theme.Current()
	}

	var result strings.Builder

	// Logo
	if h.logo != "" {
		logoStyle := lipgloss.NewStyle().Foreground(t.Primary())
		result.WriteString(logoStyle.Render(h.logo))
		result.WriteString("\n")
	}

	// Title
	if h.title != "" {
		titleStyle := lipgloss.NewStyle().
			Foreground(t.Text()).
			Bold(true)
		if h.centered && h.width > 0 {
			titleStyle = titleStyle.Width(h.width).Align(lipgloss.Center)
		}
		result.WriteString(titleStyle.Render(h.title))
		result.WriteString("\n")
	}

	// Subtitle
	if h.subtitle != "" {
		subtitleStyle := lipgloss.NewStyle().
			Foreground(t.TextMuted()).
			Italic(true)
		if h.centered && h.width > 0 {
			subtitleStyle = subtitleStyle.Width(h.width).Align(lipgloss.Center)
		}
		result.WriteString(subtitleStyle.Render(h.subtitle))
	}

	return result.String()
}

// Banner creates a full-width banner
type Banner struct {
	content string
	width   int
	theme   theme.Theme
	accent  bool
}

// NewBanner creates a new banner
func NewBanner() *Banner {
	return &Banner{
		theme: theme.Current(),
	}
}

// Content sets the banner content
func (b *Banner) Content(content string) *Banner {
	b.content = content
	return b
}

// Width sets the banner width
func (b *Banner) Width(w int) *Banner {
	b.width = w
	return b
}

// Accent uses accent styling
func (b *Banner) Accent() *Banner {
	b.accent = true
	return b
}

// SetTheme sets the theme
func (b *Banner) SetTheme(t theme.Theme) *Banner {
	b.theme = t
	return b
}

// Render returns the styled banner
func (b *Banner) Render() string {
	t := b.theme
	if t == nil {
		t = theme.Current()
	}

	borderColor := t.Border()
	if b.accent {
		borderColor = t.Primary()
	}

	style := lipgloss.NewStyle().
		Border(lipgloss.RoundedBorder()).
		BorderForeground(borderColor).
		Padding(1, 2)

	if b.width > 0 {
		style = style.Width(b.width)
	}

	return style.Render(b.content)
}

// SectionHeader creates a section header with divider
type SectionHeader struct {
	title string
	width int
	theme theme.Theme
}

// NewSectionHeader creates a new section header
func NewSectionHeader(title string) *SectionHeader {
	return &SectionHeader{
		title: title,
		theme: theme.Current(),
	}
}

// Width sets the header width
func (s *SectionHeader) Width(w int) *SectionHeader {
	s.width = w
	return s
}

// SetTheme sets the theme
func (s *SectionHeader) SetTheme(t theme.Theme) *SectionHeader {
	s.theme = t
	return s
}

// Render returns the styled section header
func (s *SectionHeader) Render() string {
	t := s.theme
	if t == nil {
		t = theme.Current()
	}

	titleStyle := lipgloss.NewStyle().
		Foreground(t.Primary()).
		Bold(true)

	title := titleStyle.Render(s.title)

	// Calculate divider width
	dividerWidth := s.width - len(s.title) - 2
	if dividerWidth < 3 {
		dividerWidth = 20
	}

	dividerStyle := lipgloss.NewStyle().Foreground(t.Border())
	divider := dividerStyle.Render(strings.Repeat("─", dividerWidth))

	return title + " " + divider
}

// PageTitle creates a page title
func PageTitle(title, subtitle string) string {
	return NewHeader().
		Title(title).
		Subtitle(subtitle).
		Render()
}

// Section creates a section with header
func Section(title string, content string) string {
	header := NewSectionHeader(title).Render()
	return header + "\n\n" + content
}
