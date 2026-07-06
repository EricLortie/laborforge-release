// Package theme provides a configurable theming system
package theme

import "github.com/charmbracelet/lipgloss"

// Theme defines the visual theme interface
type Theme interface {
	// Brand colors
	Primary() lipgloss.Color
	Secondary() lipgloss.Color
	Accent() lipgloss.Color

	// Semantic colors
	Success() lipgloss.Color
	Warning() lipgloss.Color
	Error() lipgloss.Color
	Info() lipgloss.Color

	// Text colors
	Text() lipgloss.Color
	TextMuted() lipgloss.Color
	TextDim() lipgloss.Color
	TextInverse() lipgloss.Color

	// Surface colors
	Surface() lipgloss.Color
	SurfaceHover() lipgloss.Color
	Background() lipgloss.Color
	Border() lipgloss.Color
	BorderFocus() lipgloss.Color

	// Link colors
	Link() lipgloss.Color
	LinkHover() lipgloss.Color
	Highlight() lipgloss.Color

	// Component styles
	BoxStyle() lipgloss.Style
	CardStyle() lipgloss.Style
	InputStyle() lipgloss.Style
	InputFocusedStyle() lipgloss.Style
	ButtonStyle() lipgloss.Style
	ButtonPrimaryStyle() lipgloss.Style

	// Typography
	HeadingStyle() lipgloss.Style
	SubheadingStyle() lipgloss.Style
	LabelStyle() lipgloss.Style
	CodeStyle() lipgloss.Style

	// Icons
	SuccessIcon() string
	ErrorIcon() string
	WarningIcon() string
	InfoIcon() string
	PendingIcon() string
	ActiveIcon() string
	ArrowIcon() string
	BulletIcon() string
}

// Colors holds all theme colors
type Colors struct {
	Primary      lipgloss.Color
	Secondary    lipgloss.Color
	Accent       lipgloss.Color
	Success      lipgloss.Color
	Warning      lipgloss.Color
	Error        lipgloss.Color
	Info         lipgloss.Color
	Text         lipgloss.Color
	TextMuted    lipgloss.Color
	TextDim      lipgloss.Color
	TextInverse  lipgloss.Color
	Surface      lipgloss.Color
	SurfaceHover lipgloss.Color
	Background   lipgloss.Color
	Border       lipgloss.Color
	BorderFocus  lipgloss.Color
	Link         lipgloss.Color
	LinkHover    lipgloss.Color
	Highlight    lipgloss.Color
}

// Icons holds all theme icons
type Icons struct {
	Success string
	Error   string
	Warning string
	Info    string
	Pending string
	Active  string
	Arrow   string
	Bullet  string
}

// baseTheme provides a base implementation
type baseTheme struct {
	colors Colors
	icons  Icons
}

// Color accessors
func (t *baseTheme) Primary() lipgloss.Color      { return t.colors.Primary }
func (t *baseTheme) Secondary() lipgloss.Color    { return t.colors.Secondary }
func (t *baseTheme) Accent() lipgloss.Color       { return t.colors.Accent }
func (t *baseTheme) Success() lipgloss.Color      { return t.colors.Success }
func (t *baseTheme) Warning() lipgloss.Color      { return t.colors.Warning }
func (t *baseTheme) Error() lipgloss.Color        { return t.colors.Error }
func (t *baseTheme) Info() lipgloss.Color         { return t.colors.Info }
func (t *baseTheme) Text() lipgloss.Color         { return t.colors.Text }
func (t *baseTheme) TextMuted() lipgloss.Color    { return t.colors.TextMuted }
func (t *baseTheme) TextDim() lipgloss.Color      { return t.colors.TextDim }
func (t *baseTheme) TextInverse() lipgloss.Color  { return t.colors.TextInverse }
func (t *baseTheme) Surface() lipgloss.Color      { return t.colors.Surface }
func (t *baseTheme) SurfaceHover() lipgloss.Color { return t.colors.SurfaceHover }
func (t *baseTheme) Background() lipgloss.Color   { return t.colors.Background }
func (t *baseTheme) Border() lipgloss.Color       { return t.colors.Border }
func (t *baseTheme) BorderFocus() lipgloss.Color  { return t.colors.BorderFocus }
func (t *baseTheme) Link() lipgloss.Color         { return t.colors.Link }
func (t *baseTheme) LinkHover() lipgloss.Color    { return t.colors.LinkHover }
func (t *baseTheme) Highlight() lipgloss.Color    { return t.colors.Highlight }

// Icon accessors
func (t *baseTheme) SuccessIcon() string { return t.icons.Success }
func (t *baseTheme) ErrorIcon() string   { return t.icons.Error }
func (t *baseTheme) WarningIcon() string { return t.icons.Warning }
func (t *baseTheme) InfoIcon() string    { return t.icons.Info }
func (t *baseTheme) PendingIcon() string { return t.icons.Pending }
func (t *baseTheme) ActiveIcon() string  { return t.icons.Active }
func (t *baseTheme) ArrowIcon() string   { return t.icons.Arrow }
func (t *baseTheme) BulletIcon() string  { return t.icons.Bullet }

// Component styles
func (t *baseTheme) BoxStyle() lipgloss.Style {
	return lipgloss.NewStyle().
		Border(lipgloss.RoundedBorder()).
		BorderForeground(t.colors.Border).
		Padding(1, 2)
}

func (t *baseTheme) CardStyle() lipgloss.Style {
	return lipgloss.NewStyle().
		Border(lipgloss.RoundedBorder()).
		BorderForeground(t.colors.Primary).
		Padding(1, 2)
}

func (t *baseTheme) InputStyle() lipgloss.Style {
	return lipgloss.NewStyle().
		Border(lipgloss.RoundedBorder()).
		BorderForeground(t.colors.Border).
		Padding(0, 1)
}

func (t *baseTheme) InputFocusedStyle() lipgloss.Style {
	return lipgloss.NewStyle().
		Border(lipgloss.RoundedBorder()).
		BorderForeground(t.colors.Primary).
		Padding(0, 1)
}

func (t *baseTheme) ButtonStyle() lipgloss.Style {
	return lipgloss.NewStyle().
		Foreground(t.colors.Text).
		Background(t.colors.Surface).
		Padding(0, 2)
}

func (t *baseTheme) ButtonPrimaryStyle() lipgloss.Style {
	return lipgloss.NewStyle().
		Foreground(t.colors.TextInverse).
		Background(t.colors.Primary).
		Padding(0, 2).
		Bold(true)
}

// Typography styles
func (t *baseTheme) HeadingStyle() lipgloss.Style {
	return lipgloss.NewStyle().
		Foreground(t.colors.Text).
		Bold(true).
		MarginBottom(1)
}

func (t *baseTheme) SubheadingStyle() lipgloss.Style {
	return lipgloss.NewStyle().
		Foreground(t.colors.Primary).
		Bold(true)
}

func (t *baseTheme) LabelStyle() lipgloss.Style {
	return lipgloss.NewStyle().
		Foreground(t.colors.TextMuted)
}

func (t *baseTheme) CodeStyle() lipgloss.Style {
	return lipgloss.NewStyle().
		Foreground(t.colors.Secondary).
		Background(t.colors.Surface).
		Padding(0, 1)
}

// Global theme instance
var current Theme = NewDefaultTheme()

// Current returns the current theme
func Current() Theme {
	return current
}

// Set sets the current theme
func Set(t Theme) {
	current = t
}
