// Package text provides text formatting utilities
package text

import (
	"fmt"
	"strings"
	"unicode/utf8"

	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/ui/theme"
)

// Truncate truncates text to a maximum length with ellipsis
func Truncate(text string, maxLen int) string {
	if utf8.RuneCountInString(text) <= maxLen {
		return text
	}
	if maxLen <= 3 {
		return "..."
	}
	runes := []rune(text)
	return string(runes[:maxLen-3]) + "..."
}

// TruncateMiddle truncates text in the middle with ellipsis
func TruncateMiddle(text string, maxLen int) string {
	length := utf8.RuneCountInString(text)
	if length <= maxLen {
		return text
	}
	if maxLen <= 5 {
		return Truncate(text, maxLen)
	}

	runes := []rune(text)
	halfLen := (maxLen - 3) / 2
	return string(runes[:halfLen]) + "..." + string(runes[length-halfLen:])
}

// PadRight pads text to a minimum width on the right
func PadRight(text string, width int) string {
	length := utf8.RuneCountInString(text)
	if length >= width {
		return text
	}
	return text + strings.Repeat(" ", width-length)
}

// PadLeft pads text to a minimum width on the left
func PadLeft(text string, width int) string {
	length := utf8.RuneCountInString(text)
	if length >= width {
		return text
	}
	return strings.Repeat(" ", width-length) + text
}

// PadCenter centers text within a given width
func PadCenter(text string, width int) string {
	length := utf8.RuneCountInString(text)
	if length >= width {
		return text
	}
	leftPad := (width - length) / 2
	rightPad := width - length - leftPad
	return strings.Repeat(" ", leftPad) + text + strings.Repeat(" ", rightPad)
}

// Indent adds indentation to each line
func Indent(text string, spaces int) string {
	indent := strings.Repeat(" ", spaces)
	lines := strings.Split(text, "\n")
	for i, line := range lines {
		if line != "" {
			lines[i] = indent + line
		}
	}
	return strings.Join(lines, "\n")
}

// Dedent removes leading whitespace from each line based on the minimum indent
func Dedent(text string) string {
	lines := strings.Split(text, "\n")

	// Find minimum indent
	minIndent := -1
	for _, line := range lines {
		if strings.TrimSpace(line) == "" {
			continue
		}
		indent := len(line) - len(strings.TrimLeft(line, " \t"))
		if minIndent == -1 || indent < minIndent {
			minIndent = indent
		}
	}

	if minIndent <= 0 {
		return text
	}

	// Remove minimum indent
	for i, line := range lines {
		if len(line) >= minIndent {
			lines[i] = line[minIndent:]
		}
	}

	return strings.Join(lines, "\n")
}

// StripANSI removes ANSI escape codes from text
func StripANSI(text string) string {
	var result strings.Builder
	inEscape := false

	for _, r := range text {
		if r == '\x1b' {
			inEscape = true
			continue
		}
		if inEscape {
			if (r >= 'a' && r <= 'z') || (r >= 'A' && r <= 'Z') {
				inEscape = false
			}
			continue
		}
		result.WriteRune(r)
	}

	return result.String()
}

// VisibleLength returns the visible length of text (excluding ANSI codes)
func VisibleLength(text string) int {
	return utf8.RuneCountInString(StripANSI(text))
}

// Highlight highlights occurrences of a substring
func Highlight(text, substr string) string {
	if substr == "" {
		return text
	}

	t := theme.Current()
	highlightStyle := lipgloss.NewStyle().
		Background(t.Warning()).
		Foreground(lipgloss.Color("#000000"))

	return strings.ReplaceAll(text, substr, highlightStyle.Render(substr))
}

// HighlightCI highlights occurrences of a substring (case-insensitive)
func HighlightCI(text, substr string) string {
	if substr == "" {
		return text
	}

	t := theme.Current()
	highlightStyle := lipgloss.NewStyle().
		Background(t.Warning()).
		Foreground(lipgloss.Color("#000000"))

	lowerText := strings.ToLower(text)
	lowerSubstr := strings.ToLower(substr)

	var result strings.Builder
	lastEnd := 0

	for {
		idx := strings.Index(lowerText[lastEnd:], lowerSubstr)
		if idx == -1 {
			result.WriteString(text[lastEnd:])
			break
		}

		idx += lastEnd
		result.WriteString(text[lastEnd:idx])
		result.WriteString(highlightStyle.Render(text[idx : idx+len(substr)]))
		lastEnd = idx + len(substr)
	}

	return result.String()
}

// FormatBytes formats bytes as human-readable size
func FormatBytes(bytes int64) string {
	const unit = 1024
	if bytes < unit {
		return fmt.Sprintf("%d B", bytes)
	}
	div, exp := int64(unit), 0
	for n := bytes / unit; n >= unit; n /= unit {
		div *= unit
		exp++
	}
	return fmt.Sprintf("%.1f %cB", float64(bytes)/float64(div), "KMGTPE"[exp])
}

// FormatNumber formats a number with thousand separators
func FormatNumber(n int64) string {
	sign := ""
	if n < 0 {
		sign = "-"
		n = -n
	}

	str := fmt.Sprintf("%d", n)
	length := len(str)

	if length <= 3 {
		return sign + str
	}

	var result strings.Builder
	offset := length % 3
	if offset > 0 {
		result.WriteString(str[:offset])
		if length > offset {
			result.WriteString(",")
		}
	}

	for i := offset; i < length; i += 3 {
		result.WriteString(str[i : i+3])
		if i+3 < length {
			result.WriteString(",")
		}
	}

	return sign + result.String()
}

// FormatDuration formats a duration in a human-readable way
func FormatDuration(seconds int64) string {
	if seconds < 60 {
		return fmt.Sprintf("%ds", seconds)
	}
	if seconds < 3600 {
		return fmt.Sprintf("%dm %ds", seconds/60, seconds%60)
	}
	if seconds < 86400 {
		hours := seconds / 3600
		minutes := (seconds % 3600) / 60
		return fmt.Sprintf("%dh %dm", hours, minutes)
	}
	days := seconds / 86400
	hours := (seconds % 86400) / 3600
	return fmt.Sprintf("%dd %dh", days, hours)
}

// Pluralize returns singular or plural form based on count
func Pluralize(count int, singular, plural string) string {
	if count == 1 {
		return singular
	}
	return plural
}

// FormatList formats a list of items with proper grammar
func FormatList(items []string) string {
	switch len(items) {
	case 0:
		return ""
	case 1:
		return items[0]
	case 2:
		return items[0] + " and " + items[1]
	default:
		return strings.Join(items[:len(items)-1], ", ") + ", and " + items[len(items)-1]
	}
}

// Slugify converts text to a URL-friendly slug
func Slugify(text string) string {
	text = strings.ToLower(text)
	text = strings.TrimSpace(text)

	var result strings.Builder
	lastWasHyphen := false

	for _, r := range text {
		if (r >= 'a' && r <= 'z') || (r >= '0' && r <= '9') {
			result.WriteRune(r)
			lastWasHyphen = false
		} else if !lastWasHyphen {
			result.WriteRune('-')
			lastWasHyphen = true
		}
	}

	return strings.Trim(result.String(), "-")
}
