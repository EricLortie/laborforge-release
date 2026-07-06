package components

import (
	"fmt"
	"strings"

	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/ui/theme"
)

// ProgressStyle defines the visual style of a progress bar
type ProgressStyle string

const (
	ProgressStyleDefault ProgressStyle = "default"
	ProgressStyleBlocks  ProgressStyle = "blocks"
	ProgressStyleDots    ProgressStyle = "dots"
	ProgressStyleArrow   ProgressStyle = "arrow"
)

// ProgressBar is a styled progress bar component
type ProgressBar struct {
	*BaseComponent
	percent     float64
	label       string
	showPercent bool
	showLabel   bool
	barWidth    int
	style       ProgressStyle
	filledChar  string
	emptyChar   string
	filledColor lipgloss.Color
	emptyColor  lipgloss.Color
}

// NewProgressBar creates a new progress bar
func NewProgressBar() *ProgressBar {
	return &ProgressBar{
		BaseComponent: NewBaseComponent(),
		showPercent:   true,
		barWidth:      30,
		style:         ProgressStyleDefault,
		filledChar:    "█",
		emptyChar:     "░",
	}
}

// Percent sets the progress percentage (0.0 to 1.0)
func (p *ProgressBar) Percent(pct float64) *ProgressBar {
	if pct < 0 {
		pct = 0
	}
	if pct > 1 {
		pct = 1
	}
	p.percent = pct
	return p
}

// Label sets the progress label
func (p *ProgressBar) Label(label string) *ProgressBar {
	p.label = label
	p.showLabel = true
	return p
}

// HidePercent hides the percentage display
func (p *ProgressBar) HidePercent() *ProgressBar {
	p.showPercent = false
	return p
}

// BarWidth sets the width of the progress bar
func (p *ProgressBar) BarWidth(w int) *ProgressBar {
	p.barWidth = w
	return p
}

// Style sets the progress bar style
func (p *ProgressBar) Style(s ProgressStyle) *ProgressBar {
	p.style = s
	switch s {
	case ProgressStyleBlocks:
		p.filledChar = "▓"
		p.emptyChar = "░"
	case ProgressStyleDots:
		p.filledChar = "●"
		p.emptyChar = "○"
	case ProgressStyleArrow:
		p.filledChar = "="
		p.emptyChar = "-"
	default:
		p.filledChar = "█"
		p.emptyChar = "░"
	}
	return p
}

// Colors sets custom colors
func (p *ProgressBar) Colors(filled, empty lipgloss.Color) *ProgressBar {
	p.filledColor = filled
	p.emptyColor = empty
	return p
}

// Render returns the styled progress bar
func (p *ProgressBar) Render() string {
	t := p.Theme()

	// Determine colors
	filledColor := p.filledColor
	emptyColor := p.emptyColor
	if filledColor == "" {
		filledColor = t.Primary()
	}
	if emptyColor == "" {
		emptyColor = t.Border()
	}

	// Calculate filled/empty sections
	filled := int(p.percent * float64(p.barWidth))
	if filled > p.barWidth {
		filled = p.barWidth
	}
	empty := p.barWidth - filled

	// Build bar
	filledStyle := lipgloss.NewStyle().Foreground(filledColor)
	emptyStyle := lipgloss.NewStyle().Foreground(emptyColor)

	bar := filledStyle.Render(strings.Repeat(p.filledChar, filled)) +
		emptyStyle.Render(strings.Repeat(p.emptyChar, empty))

	// Add arrow style cap
	if p.style == ProgressStyleArrow && filled > 0 && filled < p.barWidth {
		bar = filledStyle.Render(strings.Repeat(p.filledChar, filled-1)) +
			filledStyle.Render(">") +
			emptyStyle.Render(strings.Repeat(p.emptyChar, empty))
	}

	var result strings.Builder

	// Label
	if p.showLabel && p.label != "" {
		labelStyle := lipgloss.NewStyle().
			Foreground(t.Text()).
			Width(20)
		result.WriteString(labelStyle.Render(p.label))
		result.WriteString(" ")
	}

	// Bar
	result.WriteString(bar)

	// Percentage
	if p.showPercent {
		pctStyle := lipgloss.NewStyle().
			Foreground(t.TextMuted()).
			Width(5).
			Align(lipgloss.Right)
		result.WriteString(pctStyle.Render(fmt.Sprintf("%3.0f%%", p.percent*100)))
	}

	return result.String()
}

// ProgressGroup is a collection of progress bars
type ProgressGroup struct {
	*BaseComponent
	items []progressItem
}

type progressItem struct {
	label   string
	percent float64
}

// NewProgressGroup creates a new progress group
func NewProgressGroup() *ProgressGroup {
	return &ProgressGroup{
		BaseComponent: NewBaseComponent(),
	}
}

// Add adds a progress item
func (g *ProgressGroup) Add(label string, percent float64) *ProgressGroup {
	g.items = append(g.items, progressItem{label: label, percent: percent})
	return g
}

// Render returns the styled progress group
func (g *ProgressGroup) Render() string {
	if len(g.items) == 0 {
		return ""
	}

	// Find max label width
	maxLabel := 0
	for _, item := range g.items {
		if len(item.label) > maxLabel {
			maxLabel = len(item.label)
		}
	}

	var result strings.Builder
	for i, item := range g.items {
		bar := NewProgressBar().
			Percent(item.percent).
			Label(item.label).
			BarWidth(30)
		bar.BaseComponent.SetTheme(g.Theme())

		result.WriteString(bar.Render())
		if i < len(g.items)-1 {
			result.WriteString("\n")
		}
	}

	return result.String()
}

// StepProgress shows progress through a series of steps
type StepProgress struct {
	*BaseComponent
	steps       []string
	currentStep int
	showNumbers bool
}

// NewStepProgress creates a new step progress indicator
func NewStepProgress() *StepProgress {
	return &StepProgress{
		BaseComponent: NewBaseComponent(),
		showNumbers:   true,
	}
}

// Steps sets the step labels
func (s *StepProgress) Steps(steps ...string) *StepProgress {
	s.steps = steps
	return s
}

// Current sets the current step (0-indexed)
func (s *StepProgress) Current(step int) *StepProgress {
	s.currentStep = step
	return s
}

// HideNumbers hides step numbers
func (s *StepProgress) HideNumbers() *StepProgress {
	s.showNumbers = false
	return s
}

// Render returns the styled step progress
func (s *StepProgress) Render() string {
	if len(s.steps) == 0 {
		return ""
	}

	t := s.Theme()

	var result strings.Builder
	for i, step := range s.steps {
		var icon string
		var style lipgloss.Style

		if i < s.currentStep {
			// Completed
			icon = "✓"
			style = lipgloss.NewStyle().Foreground(t.Success())
		} else if i == s.currentStep {
			// Current
			icon = "●"
			style = lipgloss.NewStyle().Foreground(t.Primary()).Bold(true)
		} else {
			// Pending
			icon = "○"
			style = lipgloss.NewStyle().Foreground(t.TextMuted())
		}

		if s.showNumbers {
			numStyle := lipgloss.NewStyle().
				Foreground(style.GetForeground()).
				Width(3)
			result.WriteString(numStyle.Render(fmt.Sprintf("%d.", i+1)))
		}

		iconStyle := lipgloss.NewStyle().Foreground(style.GetForeground())
		result.WriteString(iconStyle.Render(icon))
		result.WriteString(" ")
		result.WriteString(style.Render(step))

		if i < len(s.steps)-1 {
			result.WriteString("\n")
		}
	}

	return result.String()
}

// SimpleProgress creates a simple progress bar
func SimpleProgress(percent float64, width int) string {
	bar := NewProgressBar().
		Percent(percent).
		BarWidth(width)
	bar.BaseComponent.SetTheme(theme.Current())
	return bar.Render()
}

// LabeledProgress creates a labeled progress bar
func LabeledProgress(label string, percent float64, width int) string {
	bar := NewProgressBar().
		Percent(percent).
		Label(label).
		BarWidth(width)
	bar.BaseComponent.SetTheme(theme.Current())
	return bar.Render()
}
