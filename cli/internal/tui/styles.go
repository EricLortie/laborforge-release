package tui

import (
	"strings"

	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/ui"
)

var (
	// Use theme colors
	primaryColor   = ui.Primary
	secondaryColor = ui.Secondary
	accentColor    = ui.Warning
	errorColor     = ui.Error
	successColor   = ui.Success
	mutedColor     = ui.TextMuted
	textColor      = ui.Text
	surfaceColor   = ui.Surface
	borderColor    = ui.Border

	// Chat container style
	chatBoxStyle = lipgloss.NewStyle().
			Border(lipgloss.RoundedBorder()).
			BorderForeground(borderColor).
			Padding(1, 2)

	// Input box style with accent border
	inputBoxStyle = lipgloss.NewStyle().
			Border(lipgloss.RoundedBorder()).
			BorderForeground(primaryColor).
			Padding(0, 1).
			MarginTop(1)

	// Input focused style
	inputFocusedStyle = lipgloss.NewStyle().
				Border(lipgloss.RoundedBorder()).
				BorderForeground(secondaryColor).
				Padding(0, 1)

	// Input disabled style (when waiting for response)
	inputDisabledStyle = lipgloss.NewStyle().
				Border(lipgloss.RoundedBorder()).
				BorderForeground(mutedColor).
				Foreground(mutedColor).
				Padding(0, 1)

	// Activity status style
	activityStyle = lipgloss.NewStyle().
			Foreground(secondaryColor).
			PaddingLeft(2).
			Height(1)

	// Message styles
	userLabelStyle = lipgloss.NewStyle().
			Foreground(primaryColor).
			Bold(true)

	userMessageStyle = lipgloss.NewStyle().
				Foreground(textColor).
				PaddingLeft(2)

	assistantLabelStyle = lipgloss.NewStyle().
				Foreground(secondaryColor).
				Bold(true)

	assistantMessageStyle = lipgloss.NewStyle().
				Foreground(textColor).
				PaddingLeft(2)

	systemStyle = lipgloss.NewStyle().
			Foreground(accentColor).
			Italic(true).
			PaddingLeft(2)

	toolStyle = lipgloss.NewStyle().
			Foreground(successColor).
			Background(surfaceColor).
			Padding(0, 1).
			MarginLeft(2)

	toolLabelStyle = lipgloss.NewStyle().
			Foreground(successColor).
			Bold(true)

	// Waiting indicator with animation support
	waitingStyle = lipgloss.NewStyle().
			Foreground(secondaryColor).
			Italic(true)

	// Success style
	successStyle = lipgloss.NewStyle().
			Foreground(successColor).
			Bold(true)

	// Error style
	errorStyle = lipgloss.NewStyle().
			Foreground(errorColor).
			Bold(true)

	// Progress bar styles
	progressBarStyle = lipgloss.NewStyle().
				Foreground(primaryColor)

	progressEmptyStyle = lipgloss.NewStyle().
				Foreground(mutedColor)

	// Code block style
	codeStyle = lipgloss.NewStyle().
			Foreground(secondaryColor).
			Background(surfaceColor).
			Padding(0, 1)

	// Hint style
	hintStyle = lipgloss.NewStyle().
			Foreground(mutedColor).
			Italic(true)
)

// RenderHeader renders the chat header with logo
func RenderHeader(width int) string {
	title := "LABORFORGE"
	subtitle := "Autonomous AI Ecosystem"

	titleStyled := lipgloss.NewStyle().
		Foreground(lipgloss.Color("#FFFFFF")).
		Bold(true).
		Render(title)

	subtitleStyled := lipgloss.NewStyle().
		Foreground(lipgloss.Color("#A78BFA")).
		Render(subtitle)

	content := titleStyled + "  " + subtitleStyled

	return lipgloss.NewStyle().
		Background(primaryColor).
		Width(width).
		Padding(0, 2).
		Render(content)
}

// RenderUserMessage formats a user message
func RenderUserMessage(content string) string {
	label := userLabelStyle.Render("You")
	msg := userMessageStyle.Render(content)
	return label + "\n" + msg
}

// RenderAssistantMessage formats an assistant message with markdown rendering
func RenderAssistantMessage(content string, agentName string) string {
	if agentName == "" {
		agentName = "Assistant"
	}
	label := assistantLabelStyle.Render(agentName)
	// Use glamour for markdown rendering
	rendered := RenderMarkdown(content)
	return label + "\n" + rendered
}

// RenderSystemMessage formats a system message
func RenderSystemMessage(content string) string {
	return systemStyle.Render(content)
}

// RenderToolResult formats a tool result
func RenderToolResult(content string) string {
	label := toolLabelStyle.Render("⚡ Tool")
	msg := toolStyle.Render(content)
	return label + "\n" + msg
}

// ProgressBar renders a progress bar
func ProgressBar(percent float64, width int) string {
	filled := int(percent * float64(width))
	empty := width - filled

	if filled > width {
		filled = width
	}
	if filled < 0 {
		filled = 0
	}
	if empty < 0 {
		empty = 0
	}

	filledBar := progressBarStyle.Render(strings.Repeat("█", filled))
	emptyBar := progressEmptyStyle.Render(strings.Repeat("░", empty))

	return filledBar + emptyBar
}

// RenderWaiting renders a waiting indicator with configurable style
func RenderWaiting(frame int) string {
	spinner := NewSpinner(SpinnerDots).WithColor(secondaryColor)
	return spinner.RenderWithText(frame, "Thinking...")
}

// RenderWaitingWithStyle renders a waiting indicator with the specified spinner style
func RenderWaitingWithStyle(frame int, style SpinnerStyle, text string) string {
	spinner := NewSpinner(style).WithColor(secondaryColor)
	return spinner.RenderWithText(frame, text)
}

// RenderActivityStatus renders a persistent activity status line
func RenderActivityStatus(frame int, waiting bool) string {
	if waiting {
		spinner := NewSpinner(SpinnerDots).WithColor(secondaryColor)
		spinnerChar := spinner.Render(frame)
		text := lipgloss.NewStyle().Foreground(secondaryColor).Render(" Processing your request...")
		return activityStyle.Render(spinnerChar + text)
	}
	// Ready state - subtle indicator
	ready := lipgloss.NewStyle().Foreground(successColor).Render("●")
	text := lipgloss.NewStyle().Foreground(mutedColor).Render(" Ready")
	return activityStyle.Render(ready + text)
}

// RenderStreamingStatus renders the streaming activity indicator
func RenderStreamingStatus(frame int) string {
	// Use the meter-style spinner for streaming
	spinner := NewSpinner(SpinnerMeter).WithColor(primaryColor)
	cursor := spinner.Render(frame)
	text := lipgloss.NewStyle().Foreground(primaryColor).Render(" Streaming response")
	dots := lipgloss.NewStyle().Foreground(mutedColor).Render(strings.Repeat(".", (frame/3)%4))
	return activityStyle.Render(cursor + text + dots)
}

// RenderToolExecutionStatus renders status when executing tools
func RenderToolExecutionStatus(frame int, toolName string) string {
	spinner := NewSpinner(SpinnerCircle).WithColor(accentColor)
	spinnerChar := spinner.Render(frame)
	text := lipgloss.NewStyle().Foreground(accentColor).Render(" Running " + toolName + "...")
	return activityStyle.Render(spinnerChar + text)
}

// FormatSuccess formats a success message
func FormatSuccess(msg string) string {
	icon := lipgloss.NewStyle().Foreground(successColor).Render("✓")
	text := successStyle.Render(msg)
	return icon + " " + text
}

// FormatError formats an error message
func FormatError(msg string) string {
	icon := lipgloss.NewStyle().Foreground(errorColor).Render("✗")
	text := errorStyle.Render(msg)
	return icon + " " + text
}

// FormatWarning formats a warning message
func FormatWarning(msg string) string {
	icon := lipgloss.NewStyle().Foreground(accentColor).Render("⚠")
	text := lipgloss.NewStyle().Foreground(accentColor).Render(msg)
	return icon + " " + text
}

// FormatInfo formats an info message
func FormatInfo(msg string) string {
	icon := lipgloss.NewStyle().Foreground(secondaryColor).Render("ℹ")
	text := lipgloss.NewStyle().Foreground(mutedColor).Render(msg)
	return icon + " " + text
}

// FormatCode formats inline code
func FormatCode(code string) string {
	return codeStyle.Render(code)
}

// FormatHint formats a hint/tip
func FormatHint(hint string) string {
	return hintStyle.Render("💡 " + hint)
}

// RenderStatusBar renders the status bar
func RenderStatusBar(width int) string {
	left := lipgloss.NewStyle().Foreground(mutedColor).Render("Type a message or 'exit' to quit")
	right := lipgloss.NewStyle().Foreground(lipgloss.Color("#4B5563")).Render("Ctrl+C to exit")

	gap := width - lipgloss.Width(left) - lipgloss.Width(right) - 4
	if gap < 0 {
		gap = 0
	}

	return left + strings.Repeat(" ", gap) + right
}
