package tui

import (
	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/ui"
)

// SpinnerStyle represents different spinner animation styles
type SpinnerStyle int

const (
	SpinnerDots SpinnerStyle = iota
	SpinnerLine
	SpinnerCircle
	SpinnerBounce
	SpinnerGrow
	SpinnerArrow
	SpinnerPulse
	SpinnerMeter
)

// spinnerFrames contains animation frames for each spinner style
var spinnerFrames = map[SpinnerStyle][]string{
	SpinnerDots:   {"⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"},
	SpinnerLine:   {"⎯", "\\", "|", "/"},
	SpinnerCircle: {"◐", "◓", "◑", "◒"},
	SpinnerBounce: {"⠁", "⠂", "⠄", "⡀", "⢀", "⠠", "⠐", "⠈"},
	SpinnerGrow:   {"▁", "▂", "▃", "▄", "▅", "▆", "▇", "█", "▇", "▆", "▅", "▄", "▃", "▂"},
	SpinnerArrow:  {"←", "↖", "↑", "↗", "→", "↘", "↓", "↙"},
	SpinnerPulse:  {"█", "▓", "▒", "░", "▒", "▓"},
	SpinnerMeter:  {"▏", "▎", "▍", "▌", "▋", "▊", "▉", "█", "▉", "▊", "▋", "▌", "▍", "▎"},
}

// Spinner provides animated spinner rendering
type Spinner struct {
	Style SpinnerStyle
	Color lipgloss.Color
}

// NewSpinner creates a new spinner with the specified style
func NewSpinner(style SpinnerStyle) *Spinner {
	return &Spinner{
		Style: style,
		Color: ui.Secondary,
	}
}

// NewDefaultSpinner creates a spinner with the default dots style
func NewDefaultSpinner() *Spinner {
	return NewSpinner(SpinnerDots)
}

// WithColor sets the spinner color
func (s *Spinner) WithColor(color lipgloss.Color) *Spinner {
	s.Color = color
	return s
}

// Frame returns the current animation frame for the given tick
func (s *Spinner) Frame(tick int) string {
	frames := spinnerFrames[s.Style]
	if len(frames) == 0 {
		frames = spinnerFrames[SpinnerDots]
	}
	return frames[tick%len(frames)]
}

// Render returns the styled spinner character for the given tick
func (s *Spinner) Render(tick int) string {
	return lipgloss.NewStyle().
		Foreground(s.Color).
		Bold(true).
		Render(s.Frame(tick))
}

// RenderWithText returns the spinner with accompanying text
func (s *Spinner) RenderWithText(tick int, text string) string {
	spinner := s.Render(tick)
	styledText := lipgloss.NewStyle().
		Foreground(s.Color).
		Render(" " + text)
	return spinner + styledText
}

// ProgressIndicator renders a progress-style indicator
type ProgressIndicator struct {
	Width int
	Style ProgressStyle
	Color lipgloss.Color
}

// ProgressStyle represents different progress indicator styles
type ProgressStyle int

const (
	ProgressStyleBar ProgressStyle = iota
	ProgressStyleDots
	ProgressStyleBlocks
)

// NewProgressIndicator creates a new progress indicator
func NewProgressIndicator(width int, style ProgressStyle) *ProgressIndicator {
	return &ProgressIndicator{
		Width: width,
		Style: style,
		Color: ui.Primary,
	}
}

// RenderIndeterminate renders an indeterminate progress animation
func (p *ProgressIndicator) RenderIndeterminate(tick int) string {
	switch p.Style {
	case ProgressStyleDots:
		return p.renderDotsProgress(tick)
	case ProgressStyleBlocks:
		return p.renderBlocksProgress(tick)
	default:
		return p.renderBarProgress(tick)
	}
}

func (p *ProgressIndicator) renderBarProgress(tick int) string {
	width := p.Width
	if width < 5 {
		width = 5
	}

	// Moving bar animation
	pos := tick % (width * 2)
	if pos >= width {
		pos = width*2 - pos - 1
	}

	var result string
	for i := 0; i < width; i++ {
		if i >= pos && i < pos+3 {
			result += lipgloss.NewStyle().Foreground(p.Color).Render("█")
		} else {
			result += lipgloss.NewStyle().Foreground(ui.Border).Render("░")
		}
	}
	return result
}

func (p *ProgressIndicator) renderDotsProgress(tick int) string {
	dots := []string{"   ", ".  ", ".. ", "...", " ..", "  .", "   "}
	return lipgloss.NewStyle().Foreground(p.Color).Render(dots[tick%len(dots)])
}

func (p *ProgressIndicator) renderBlocksProgress(tick int) string {
	blocks := []string{"░░░░░", "█░░░░", "██░░░", "███░░", "████░", "█████", "░████", "░░███", "░░░██", "░░░░█"}
	return lipgloss.NewStyle().Foreground(p.Color).Render(blocks[tick%len(blocks)])
}

// LoadingAnimation provides a collection of loading animations
type LoadingAnimation struct {
	spinner  *Spinner
	progress *ProgressIndicator
	message  string
}

// NewLoadingAnimation creates a new loading animation
func NewLoadingAnimation(message string) *LoadingAnimation {
	return &LoadingAnimation{
		spinner:  NewDefaultSpinner(),
		progress: NewProgressIndicator(10, ProgressStyleBlocks),
		message:  message,
	}
}

// WithSpinnerStyle sets the spinner style
func (l *LoadingAnimation) WithSpinnerStyle(style SpinnerStyle) *LoadingAnimation {
	l.spinner = NewSpinner(style)
	return l
}

// Render returns the full loading animation for the given tick
func (l *LoadingAnimation) Render(tick int) string {
	spinner := l.spinner.Render(tick)
	text := lipgloss.NewStyle().
		Foreground(ui.Secondary).
		Render(" " + l.message)
	return spinner + text
}

// RenderCompact returns a compact loading indicator
func (l *LoadingAnimation) RenderCompact(tick int) string {
	return l.spinner.Render(tick)
}
