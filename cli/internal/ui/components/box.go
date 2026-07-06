package components

import (
	"strings"

	"github.com/charmbracelet/lipgloss"
)

// BoxVariant defines the visual style of a box
type BoxVariant string

const (
	BoxDefault BoxVariant = "default"
	BoxAccent  BoxVariant = "accent"
	BoxSuccess BoxVariant = "success"
	BoxWarning BoxVariant = "warning"
	BoxError   BoxVariant = "error"
	BoxMuted   BoxVariant = "muted"
)

// Box is a styled container component
type Box struct {
	*BaseComponent
	title    string
	content  string
	variant  BoxVariant
	padding  int
	noBorder bool
}

// NewBox creates a new box component
func NewBox() *Box {
	return &Box{
		BaseComponent: NewBaseComponent(),
		variant:       BoxDefault,
		padding:       1,
	}
}

// Title sets the box title
func (b *Box) Title(title string) *Box {
	b.title = title
	return b
}

// Content sets the box content
func (b *Box) Content(content string) *Box {
	b.content = content
	return b
}

// Variant sets the box variant
func (b *Box) Variant(v BoxVariant) *Box {
	b.variant = v
	return b
}

// Padding sets the box padding
func (b *Box) Padding(p int) *Box {
	b.padding = p
	return b
}

// NoBorder removes the border
func (b *Box) NoBorder() *Box {
	b.noBorder = true
	return b
}

// Render returns the styled box
func (b *Box) Render() string {
	t := b.Theme()

	// Determine border color based on variant
	var borderColor lipgloss.Color
	var titleColor lipgloss.Color

	switch b.variant {
	case BoxAccent:
		borderColor = t.Primary()
		titleColor = t.Primary()
	case BoxSuccess:
		borderColor = t.Success()
		titleColor = t.Success()
	case BoxWarning:
		borderColor = t.Warning()
		titleColor = t.Warning()
	case BoxError:
		borderColor = t.Error()
		titleColor = t.Error()
	case BoxMuted:
		borderColor = t.TextMuted()
		titleColor = t.TextMuted()
	default:
		borderColor = t.Border()
		titleColor = t.Text()
	}

	// Build style
	style := lipgloss.NewStyle().
		Padding(b.padding, b.padding*2)

	if !b.noBorder {
		style = style.
			Border(lipgloss.RoundedBorder()).
			BorderForeground(borderColor)
	}

	if b.width > 0 {
		style = style.Width(b.width)
	}

	// Build content
	var content strings.Builder

	if b.title != "" {
		titleStyle := lipgloss.NewStyle().
			Foreground(titleColor).
			Bold(true).
			MarginBottom(1)
		content.WriteString(titleStyle.Render(b.title))
		content.WriteString("\n")
	}

	content.WriteString(b.content)

	return style.Render(content.String())
}

// Card is a convenience wrapper for a titled box
type Card struct {
	*Box
}

// NewCard creates a new card component
func NewCard(title, content string) *Card {
	box := NewBox().Title(title).Content(content)
	return &Card{Box: box}
}

// MessageBox creates a message box with icon
type MessageBox struct {
	*BaseComponent
	message string
	variant BoxVariant
	icon    string
	label   string
}

// NewMessageBox creates a new message box
func NewMessageBox(message string, variant BoxVariant) *MessageBox {
	m := &MessageBox{
		BaseComponent: NewBaseComponent(),
		message:       message,
		variant:       variant,
	}

	// Set defaults based on variant
	switch variant {
	case BoxSuccess:
		m.icon = "✓"
		m.label = "SUCCESS"
	case BoxWarning:
		m.icon = "⚠"
		m.label = "WARNING"
	case BoxError:
		m.icon = "✗"
		m.label = "ERROR"
	default:
		m.icon = "ℹ"
		m.label = "INFO"
	}

	return m
}

// Icon sets a custom icon
func (m *MessageBox) Icon(icon string) *MessageBox {
	m.icon = icon
	return m
}

// Label sets a custom label
func (m *MessageBox) Label(label string) *MessageBox {
	m.label = label
	return m
}

// Render returns the styled message box
func (m *MessageBox) Render() string {
	t := m.Theme()

	var color lipgloss.Color
	switch m.variant {
	case BoxSuccess:
		color = t.Success()
	case BoxWarning:
		color = t.Warning()
	case BoxError:
		color = t.Error()
	default:
		color = t.Secondary()
	}

	iconStyle := lipgloss.NewStyle().Foreground(color)
	labelStyle := lipgloss.NewStyle().Foreground(color).Bold(true)
	textStyle := lipgloss.NewStyle().Foreground(t.Text())

	return iconStyle.Render(m.icon) + " " +
		labelStyle.Render(m.label) + " " +
		textStyle.Render(m.message)
}

// Tip creates a tip/hint message
func Tip(message string) *MessageBox {
	m := NewMessageBox(message, BoxDefault)
	m.icon = "💡"
	m.label = "TIP"
	return m
}

// Success creates a success message
func Success(message string) *MessageBox {
	return NewMessageBox(message, BoxSuccess)
}

// Warning creates a warning message
func Warning(message string) *MessageBox {
	return NewMessageBox(message, BoxWarning)
}

// Error creates an error message
func Error(message string) *MessageBox {
	return NewMessageBox(message, BoxError)
}
