package ui

import (
	"fmt"
	"strings"

	"github.com/charmbracelet/lipgloss"
)

// Box styles
var (
	BoxStyle = lipgloss.NewStyle().
			Border(lipgloss.RoundedBorder()).
			BorderForeground(Border).
			Padding(1, 2)

	BoxStyleAccent = lipgloss.NewStyle().
			Border(lipgloss.RoundedBorder()).
			BorderForeground(Primary).
			Padding(1, 2)

	BoxStyleSuccess = lipgloss.NewStyle().
			Border(lipgloss.RoundedBorder()).
			BorderForeground(Success).
			Padding(1, 2)

	BoxStyleError = lipgloss.NewStyle().
			Border(lipgloss.RoundedBorder()).
			BorderForeground(Error).
			Padding(1, 2)

	BoxStyleWarning = lipgloss.NewStyle().
			Border(lipgloss.RoundedBorder()).
			BorderForeground(Warning).
			Padding(1, 2)
)

// Text styles
var (
	TitleStyle = lipgloss.NewStyle().
			Foreground(Text).
			Bold(true).
			MarginBottom(1)

	SubtitleStyle = lipgloss.NewStyle().
			Foreground(TextMuted).
			Italic(true)

	HeadingStyle = lipgloss.NewStyle().
			Foreground(Primary).
			Bold(true).
			MarginTop(1).
			MarginBottom(1)

	LabelStyle = lipgloss.NewStyle().
			Foreground(TextMuted)

	ValueStyle = lipgloss.NewStyle().
			Foreground(Text)

	LinkStyle = lipgloss.NewStyle().
			Foreground(Link).
			Underline(true)

	CodeStyle = lipgloss.NewStyle().
			Foreground(Secondary).
			Background(Surface)

	DimStyle = lipgloss.NewStyle().
			Foreground(TextDim)
)

// Status indicators
var (
	SuccessIcon = lipgloss.NewStyle().Foreground(Success).Render("✓")
	ErrorIcon   = lipgloss.NewStyle().Foreground(Error).Render("✗")
	WarningIcon = lipgloss.NewStyle().Foreground(Warning).Render("⚠")
	InfoIcon    = lipgloss.NewStyle().Foreground(Secondary).Render("ℹ")
	PendingIcon = lipgloss.NewStyle().Foreground(TextMuted).Render("○")
	ActiveIcon  = lipgloss.NewStyle().Foreground(Primary).Render("●")
	ArrowIcon   = lipgloss.NewStyle().Foreground(Primary).Render("→")
	SparkleIcon = lipgloss.NewStyle().Foreground(Highlight).Render("✦")
)

// StatusBadge creates a colored status badge
func StatusBadge(status string) string {
	var style lipgloss.Style
	var icon string

	switch strings.ToLower(status) {
	case "ok", "success", "passed", "healthy", "running", "operational":
		style = lipgloss.NewStyle().
			Foreground(lipgloss.Color("#000000")).
			Background(Success).
			Padding(0, 1).
			Bold(true)
		icon = "✓ "
	case "error", "failed", "unhealthy", "stopped":
		style = lipgloss.NewStyle().
			Foreground(lipgloss.Color("#FFFFFF")).
			Background(Error).
			Padding(0, 1).
			Bold(true)
		icon = "✗ "
	case "warning", "degraded", "partial":
		style = lipgloss.NewStyle().
			Foreground(lipgloss.Color("#000000")).
			Background(Warning).
			Padding(0, 1).
			Bold(true)
		icon = "! "
	case "pending", "waiting", "installing":
		style = lipgloss.NewStyle().
			Foreground(lipgloss.Color("#000000")).
			Background(TextMuted).
			Padding(0, 1)
		icon = "○ "
	default:
		style = lipgloss.NewStyle().
			Foreground(Text).
			Background(Surface).
			Padding(0, 1)
		icon = ""
	}

	return style.Render(icon + strings.ToUpper(status))
}

// Divider creates a horizontal divider
func Divider(width int) string {
	return lipgloss.NewStyle().
		Foreground(Border).
		Render(strings.Repeat("─", width))
}

// DividerWithLabel creates a divider with a centered label
func DividerWithLabel(label string, width int) string {
	labelLen := len(label) + 2
	sideLen := (width - labelLen) / 2
	if sideLen < 0 {
		sideLen = 0
	}

	side := strings.Repeat("─", sideLen)
	styledLabel := lipgloss.NewStyle().
		Foreground(TextMuted).
		Render(" " + label + " ")

	return lipgloss.NewStyle().
		Foreground(Border).
		Render(side) + styledLabel + lipgloss.NewStyle().
		Foreground(Border).
		Render(side)
}

// KeyValue renders a key-value pair
func KeyValue(key, value string) string {
	return fmt.Sprintf("%s %s",
		LabelStyle.Render(key+":"),
		ValueStyle.Render(value))
}

// KeyValueAligned renders key-value pairs with alignment
func KeyValueAligned(pairs [][]string, keyWidth int) string {
	var result strings.Builder
	for _, pair := range pairs {
		if len(pair) >= 2 {
			key := lipgloss.NewStyle().
				Foreground(TextMuted).
				Width(keyWidth).
				Render(pair[0])
			value := lipgloss.NewStyle().
				Foreground(Text).
				Render(pair[1])
			result.WriteString(fmt.Sprintf("%s %s\n", key, value))
		}
	}
	return strings.TrimSuffix(result.String(), "\n")
}

// BulletList creates a styled bullet list
func BulletList(items []string) string {
	var result strings.Builder
	bullet := lipgloss.NewStyle().Foreground(Primary).Render("•")
	for _, item := range items {
		result.WriteString(fmt.Sprintf("  %s %s\n", bullet, item))
	}
	return strings.TrimSuffix(result.String(), "\n")
}

// NumberedList creates a styled numbered list
func NumberedList(items []string) string {
	var result strings.Builder
	for i, item := range items {
		num := lipgloss.NewStyle().
			Foreground(Primary).
			Bold(true).
			Width(3).
			Align(lipgloss.Right).
			Render(fmt.Sprintf("%d.", i+1))
		result.WriteString(fmt.Sprintf("%s %s\n", num, item))
	}
	return strings.TrimSuffix(result.String(), "\n")
}

// ProgressBar creates a progress bar
func ProgressBar(percent float64, width int) string {
	filled := int(percent * float64(width))
	if filled > width {
		filled = width
	}
	if filled < 0 {
		filled = 0
	}
	empty := width - filled

	filledStyle := lipgloss.NewStyle().Foreground(Primary)
	emptyStyle := lipgloss.NewStyle().Foreground(Border)

	bar := filledStyle.Render(strings.Repeat("█", filled)) +
		emptyStyle.Render(strings.Repeat("░", empty))

	percentText := lipgloss.NewStyle().
		Foreground(TextMuted).
		Render(fmt.Sprintf(" %3.0f%%", percent*100))

	return bar + percentText
}

// ProgressBarWithLabel creates a progress bar with a label
func ProgressBarWithLabel(label string, percent float64, width int) string {
	labelStyled := lipgloss.NewStyle().
		Foreground(Text).
		Width(20).
		Render(label)

	return labelStyled + " " + ProgressBar(percent, width-21)
}

// Spinner frames for animation
var SpinnerFrames = []string{"⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"}

// Table creates a simple table
func Table(headers []string, rows [][]string) string {
	if len(headers) == 0 || len(rows) == 0 {
		return ""
	}

	// Calculate column widths
	widths := make([]int, len(headers))
	for i, h := range headers {
		widths[i] = len(h)
	}
	for _, row := range rows {
		for i, cell := range row {
			if i < len(widths) && len(cell) > widths[i] {
				widths[i] = len(cell)
			}
		}
	}

	// Build table
	var result strings.Builder

	// Header
	headerStyle := lipgloss.NewStyle().Foreground(Primary).Bold(true)
	for i, h := range headers {
		cell := lipgloss.NewStyle().Width(widths[i] + 2).Render(h)
		result.WriteString(headerStyle.Render(cell))
	}
	result.WriteString("\n")

	// Header separator
	for i := range headers {
		result.WriteString(lipgloss.NewStyle().
			Foreground(Border).
			Render(strings.Repeat("─", widths[i]+2)))
	}
	result.WriteString("\n")

	// Rows
	rowStyle := lipgloss.NewStyle().Foreground(Text)
	for _, row := range rows {
		for i, cell := range row {
			if i < len(widths) {
				cellStyled := lipgloss.NewStyle().Width(widths[i] + 2).Render(cell)
				result.WriteString(rowStyle.Render(cellStyled))
			}
		}
		result.WriteString("\n")
	}

	return strings.TrimSuffix(result.String(), "\n")
}

// Card creates a styled card with title and content
func Card(title, content string) string {
	titleStyled := lipgloss.NewStyle().
		Foreground(Primary).
		Bold(true).
		MarginBottom(1).
		Render(title)

	return BoxStyle.Render(titleStyled + "\n" + content)
}

// CardAccent creates an accent-colored card
func CardAccent(title, content string) string {
	titleStyled := lipgloss.NewStyle().
		Foreground(Text).
		Bold(true).
		MarginBottom(1).
		Render(title)

	return BoxStyleAccent.Render(titleStyled + "\n" + content)
}

// Tip creates a tip/hint box
func Tip(message string) string {
	icon := lipgloss.NewStyle().Foreground(Secondary).Render("💡")
	label := lipgloss.NewStyle().Foreground(Secondary).Bold(true).Render("TIP")
	text := lipgloss.NewStyle().Foreground(TextMuted).Render(message)
	return fmt.Sprintf("%s %s %s", icon, label, text)
}

// WarningBox creates a warning message
func WarningBox(message string) string {
	icon := lipgloss.NewStyle().Foreground(Warning).Render("⚠")
	label := lipgloss.NewStyle().Foreground(Warning).Bold(true).Render("WARNING")
	text := lipgloss.NewStyle().Foreground(Text).Render(message)
	return fmt.Sprintf("%s %s %s", icon, label, text)
}

// WarningMessage creates a warning message (alias for consistency)
func WarningMessage(message string) string {
	return WarningBox(message)
}

// ErrorMessage creates an error message
func ErrorMessage(message string) string {
	icon := lipgloss.NewStyle().Foreground(Error).Render("✗")
	label := lipgloss.NewStyle().Foreground(Error).Bold(true).Render("ERROR")
	text := lipgloss.NewStyle().Foreground(Text).Render(message)
	return fmt.Sprintf("%s %s %s", icon, label, text)
}

// SuccessMessage creates a success message
func SuccessMessage(message string) string {
	icon := lipgloss.NewStyle().Foreground(Success).Render("✓")
	label := lipgloss.NewStyle().Foreground(Success).Bold(true).Render("SUCCESS")
	text := lipgloss.NewStyle().Foreground(Text).Render(message)
	return fmt.Sprintf("%s %s %s", icon, label, text)
}

// CommandHint shows a command the user can run
func CommandHint(command string) string {
	arrow := lipgloss.NewStyle().Foreground(Primary).Render("→")
	cmd := lipgloss.NewStyle().
		Foreground(Secondary).
		Background(Surface).
		Padding(0, 1).
		Render(command)
	return fmt.Sprintf("  %s %s", arrow, cmd)
}
