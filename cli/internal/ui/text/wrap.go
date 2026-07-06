package text

import (
	"strings"
	"unicode"
	"unicode/utf8"
)

// Wrap wraps text to a maximum width, breaking at word boundaries
func Wrap(text string, width int) string {
	if width <= 0 {
		return text
	}

	var result strings.Builder
	lines := strings.Split(text, "\n")

	for i, line := range lines {
		if i > 0 {
			result.WriteString("\n")
		}
		result.WriteString(wrapLine(line, width))
	}

	return result.String()
}

// wrapLine wraps a single line of text
func wrapLine(line string, width int) string {
	if utf8.RuneCountInString(line) <= width {
		return line
	}

	var result strings.Builder
	var currentLine strings.Builder
	currentLen := 0

	words := splitWords(line)

	for _, word := range words {
		wordLen := utf8.RuneCountInString(word)

		// If word itself is longer than width, break it
		if wordLen > width {
			if currentLen > 0 {
				result.WriteString(currentLine.String())
				result.WriteString("\n")
				currentLine.Reset()
				currentLen = 0
			}
			result.WriteString(breakWord(word, width))
			continue
		}

		// Check if word fits on current line
		if currentLen+wordLen > width {
			// Start new line
			if currentLen > 0 {
				result.WriteString(strings.TrimRight(currentLine.String(), " "))
				result.WriteString("\n")
				currentLine.Reset()
				currentLen = 0
			}
		}

		currentLine.WriteString(word)
		currentLen += wordLen
	}

	// Add remaining content
	if currentLen > 0 {
		result.WriteString(strings.TrimRight(currentLine.String(), " "))
	}

	return result.String()
}

// splitWords splits text into words while preserving spaces
func splitWords(text string) []string {
	var words []string
	var current strings.Builder

	for _, r := range text {
		if unicode.IsSpace(r) {
			if current.Len() > 0 {
				words = append(words, current.String())
				current.Reset()
			}
			words = append(words, string(r))
		} else {
			current.WriteRune(r)
		}
	}

	if current.Len() > 0 {
		words = append(words, current.String())
	}

	return words
}

// breakWord breaks a word that's longer than width
func breakWord(word string, width int) string {
	var result strings.Builder
	runes := []rune(word)

	for i := 0; i < len(runes); i += width {
		end := i + width
		if end > len(runes) {
			end = len(runes)
		}
		if i > 0 {
			result.WriteString("\n")
		}
		result.WriteString(string(runes[i:end]))
	}

	return result.String()
}

// WrapPreserveIndent wraps text while preserving the indentation of each line
func WrapPreserveIndent(text string, width int) string {
	if width <= 0 {
		return text
	}

	var result strings.Builder
	lines := strings.Split(text, "\n")

	for i, line := range lines {
		if i > 0 {
			result.WriteString("\n")
		}

		// Find indentation
		indent := ""
		for _, r := range line {
			if r == ' ' || r == '\t' {
				indent += string(r)
			} else {
				break
			}
		}

		// Wrap the content
		content := strings.TrimLeft(line, " \t")
		indentLen := utf8.RuneCountInString(indent)
		contentWidth := width - indentLen

		if contentWidth <= 10 {
			// Too narrow, don't wrap
			result.WriteString(line)
			continue
		}

		wrapped := wrapLine(content, contentWidth)
		wrappedLines := strings.Split(wrapped, "\n")

		for j, wl := range wrappedLines {
			if j > 0 {
				result.WriteString("\n")
			}
			result.WriteString(indent)
			result.WriteString(wl)
		}
	}

	return result.String()
}

// WrapWithPrefix wraps text and adds a prefix to each line
func WrapWithPrefix(text string, width int, firstPrefix, restPrefix string) string {
	if width <= 0 {
		return text
	}

	firstLen := utf8.RuneCountInString(firstPrefix)
	restLen := utf8.RuneCountInString(restPrefix)

	// Wrap at the narrower width
	contentWidth := width - restLen
	if width-firstLen < contentWidth {
		contentWidth = width - firstLen
	}

	if contentWidth <= 10 {
		return firstPrefix + text
	}

	wrapped := Wrap(text, contentWidth)
	lines := strings.Split(wrapped, "\n")

	var result strings.Builder
	for i, line := range lines {
		if i == 0 {
			result.WriteString(firstPrefix)
		} else {
			result.WriteString("\n")
			result.WriteString(restPrefix)
		}
		result.WriteString(line)
	}

	return result.String()
}

// WordWrap wraps text at word boundaries, never breaking words
func WordWrap(text string, width int) string {
	return Wrap(text, width)
}

// CharWrap wraps text at character boundaries
func CharWrap(text string, width int) string {
	if width <= 0 {
		return text
	}

	var result strings.Builder
	runes := []rune(text)

	for i := 0; i < len(runes); i += width {
		if i > 0 {
			result.WriteString("\n")
		}
		end := i + width
		if end > len(runes) {
			end = len(runes)
		}
		result.WriteString(string(runes[i:end]))
	}

	return result.String()
}

// ReflowParagraph reflows a paragraph, removing existing line breaks
func ReflowParagraph(text string, width int) string {
	// Replace line breaks with spaces
	text = strings.ReplaceAll(text, "\n", " ")
	// Collapse multiple spaces
	for strings.Contains(text, "  ") {
		text = strings.ReplaceAll(text, "  ", " ")
	}
	text = strings.TrimSpace(text)

	return Wrap(text, width)
}

// Columns formats text into columns
func Columns(texts []string, width int, gap int) string {
	if len(texts) == 0 {
		return ""
	}

	numCols := len(texts)
	colWidth := (width - (numCols-1)*gap) / numCols

	if colWidth < 10 {
		// Too narrow, stack vertically
		return strings.Join(texts, "\n\n")
	}

	// Wrap each column
	wrapped := make([][]string, numCols)
	maxLines := 0
	for i, text := range texts {
		wrapped[i] = strings.Split(Wrap(text, colWidth), "\n")
		if len(wrapped[i]) > maxLines {
			maxLines = len(wrapped[i])
		}
	}

	// Build output
	var result strings.Builder
	gapStr := strings.Repeat(" ", gap)

	for line := 0; line < maxLines; line++ {
		if line > 0 {
			result.WriteString("\n")
		}
		for col := 0; col < numCols; col++ {
			if col > 0 {
				result.WriteString(gapStr)
			}
			content := ""
			if line < len(wrapped[col]) {
				content = wrapped[col][line]
			}
			result.WriteString(PadRight(content, colWidth))
		}
	}

	return result.String()
}
