package layout

import (
	"fmt"
	"strings"

	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/ui/theme"
)

// WizardStep represents a step in a wizard
type WizardStep struct {
	Title       string
	Description string
	Complete    bool
	Current     bool
}

// Wizard is a multi-step wizard layout
type Wizard struct {
	title       string
	description string
	steps       []WizardStep
	currentStep int
	content     string
	footer      string
	width       int
	theme       theme.Theme
	showSteps   bool
}

// NewWizard creates a new wizard layout
func NewWizard() *Wizard {
	return &Wizard{
		theme:     theme.Current(),
		showSteps: true,
	}
}

// Title sets the wizard title
func (w *Wizard) Title(title string) *Wizard {
	w.title = title
	return w
}

// Description sets the wizard description
func (w *Wizard) Description(desc string) *Wizard {
	w.description = desc
	return w
}

// Steps sets the wizard steps
func (w *Wizard) Steps(steps ...WizardStep) *Wizard {
	w.steps = steps
	return w
}

// AddStep adds a step
func (w *Wizard) AddStep(title, description string) *Wizard {
	w.steps = append(w.steps, WizardStep{
		Title:       title,
		Description: description,
	})
	return w
}

// CurrentStep sets the current step index
func (w *Wizard) CurrentStep(step int) *Wizard {
	w.currentStep = step
	// Update step states
	for i := range w.steps {
		w.steps[i].Complete = i < step
		w.steps[i].Current = i == step
	}
	return w
}

// Content sets the main content area
func (w *Wizard) Content(content string) *Wizard {
	w.content = content
	return w
}

// Footer sets the footer content
func (w *Wizard) Footer(footer string) *Wizard {
	w.footer = footer
	return w
}

// Width sets the wizard width
func (w *Wizard) Width(width int) *Wizard {
	w.width = width
	return w
}

// HideSteps hides the step indicator
func (w *Wizard) HideSteps() *Wizard {
	w.showSteps = false
	return w
}

// SetTheme sets the theme
func (w *Wizard) SetTheme(t theme.Theme) *Wizard {
	w.theme = t
	return w
}

// Render returns the styled wizard layout
func (w *Wizard) Render() string {
	t := w.theme
	if t == nil {
		t = theme.Current()
	}

	var result strings.Builder

	// Title
	if w.title != "" {
		titleStyle := lipgloss.NewStyle().
			Foreground(t.Primary()).
			Bold(true)
		result.WriteString(titleStyle.Render(w.title))
		result.WriteString("\n")

		if w.description != "" {
			descStyle := lipgloss.NewStyle().Foreground(t.TextMuted())
			result.WriteString(descStyle.Render(w.description))
			result.WriteString("\n")
		}
		result.WriteString("\n")
	}

	// Step indicator
	if w.showSteps && len(w.steps) > 0 {
		result.WriteString(w.renderStepIndicator(t))
		result.WriteString("\n\n")
	}

	// Current step title
	if w.currentStep >= 0 && w.currentStep < len(w.steps) {
		step := w.steps[w.currentStep]
		stepTitleStyle := lipgloss.NewStyle().
			Foreground(t.Text()).
			Bold(true)
		result.WriteString(stepTitleStyle.Render(step.Title))
		result.WriteString("\n")

		if step.Description != "" {
			stepDescStyle := lipgloss.NewStyle().Foreground(t.TextMuted())
			result.WriteString(stepDescStyle.Render(step.Description))
			result.WriteString("\n")
		}
		result.WriteString("\n")
	}

	// Main content
	if w.content != "" {
		result.WriteString(w.content)
		result.WriteString("\n")
	}

	// Footer
	if w.footer != "" {
		result.WriteString("\n")
		footerStyle := lipgloss.NewStyle().Foreground(t.TextMuted())
		result.WriteString(footerStyle.Render(w.footer))
	}

	return result.String()
}

// renderStepIndicator renders the step progress indicator
func (w *Wizard) renderStepIndicator(t theme.Theme) string {
	var parts []string

	for i, step := range w.steps {
		var icon string
		var style lipgloss.Style

		if step.Complete {
			icon = "✓"
			style = lipgloss.NewStyle().Foreground(t.Success())
		} else if step.Current {
			icon = "●"
			style = lipgloss.NewStyle().Foreground(t.Primary()).Bold(true)
		} else {
			icon = "○"
			style = lipgloss.NewStyle().Foreground(t.TextMuted())
		}

		// Number + icon
		num := lipgloss.NewStyle().
			Foreground(style.GetForeground()).
			Render(fmt.Sprintf("%d", i+1))
		iconStyled := style.Render(icon)

		parts = append(parts, num+" "+iconStyled)

		// Connector (except for last)
		if i < len(w.steps)-1 {
			connectorStyle := lipgloss.NewStyle().Foreground(t.Border())
			parts = append(parts, connectorStyle.Render("──"))
		}
	}

	return strings.Join(parts, " ")
}

// StepProgress renders just the step progress indicator
func StepProgress(current, total int) string {
	t := theme.Current()
	var parts []string

	for i := 0; i < total; i++ {
		var icon string
		var style lipgloss.Style

		if i < current {
			icon = "✓"
			style = lipgloss.NewStyle().Foreground(t.Success())
		} else if i == current {
			icon = "●"
			style = lipgloss.NewStyle().Foreground(t.Primary())
		} else {
			icon = "○"
			style = lipgloss.NewStyle().Foreground(t.TextMuted())
		}

		parts = append(parts, style.Render(icon))

		if i < total-1 {
			connectorStyle := lipgloss.NewStyle().Foreground(t.Border())
			parts = append(parts, connectorStyle.Render("─"))
		}
	}

	return strings.Join(parts, "")
}

// WizardPage creates a simple wizard page
func WizardPage(title, content string, currentStep, totalSteps int) string {
	t := theme.Current()

	var result strings.Builder

	// Step indicator
	result.WriteString(StepProgress(currentStep, totalSteps))
	result.WriteString("\n\n")

	// Title
	titleStyle := lipgloss.NewStyle().
		Foreground(t.Primary()).
		Bold(true)
	result.WriteString(titleStyle.Render(title))
	result.WriteString("\n\n")

	// Content
	result.WriteString(content)

	return result.String()
}

// TwoColumnLayout creates a two-column layout
type TwoColumnLayout struct {
	leftContent  string
	rightContent string
	leftWidth    int
	rightWidth   int
	gap          int
	theme        theme.Theme
}

// NewTwoColumnLayout creates a new two-column layout
func NewTwoColumnLayout() *TwoColumnLayout {
	return &TwoColumnLayout{
		leftWidth:  30,
		rightWidth: 50,
		gap:        4,
		theme:      theme.Current(),
	}
}

// Left sets the left column content
func (l *TwoColumnLayout) Left(content string) *TwoColumnLayout {
	l.leftContent = content
	return l
}

// Right sets the right column content
func (l *TwoColumnLayout) Right(content string) *TwoColumnLayout {
	l.rightContent = content
	return l
}

// Widths sets the column widths
func (l *TwoColumnLayout) Widths(left, right int) *TwoColumnLayout {
	l.leftWidth = left
	l.rightWidth = right
	return l
}

// Gap sets the gap between columns
func (l *TwoColumnLayout) Gap(g int) *TwoColumnLayout {
	l.gap = g
	return l
}

// SetTheme sets the theme
func (l *TwoColumnLayout) SetTheme(t theme.Theme) *TwoColumnLayout {
	l.theme = t
	return l
}

// Render returns the styled two-column layout
func (l *TwoColumnLayout) Render() string {
	leftStyle := lipgloss.NewStyle().Width(l.leftWidth)
	rightStyle := lipgloss.NewStyle().Width(l.rightWidth)
	gapStyle := lipgloss.NewStyle().Width(l.gap)

	return lipgloss.JoinHorizontal(
		lipgloss.Top,
		leftStyle.Render(l.leftContent),
		gapStyle.Render(""),
		rightStyle.Render(l.rightContent),
	)
}
