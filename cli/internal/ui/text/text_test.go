package text

import (
	"strings"
	"testing"
)

func TestTruncate(t *testing.T) {
	tests := []struct {
		input    string
		maxLen   int
		expected string
	}{
		{"hello", 10, "hello"},
		{"hello world", 8, "hello..."},
		{"abc", 3, "abc"},
		{"abcd", 3, "..."},
		{"", 5, ""},
	}

	for _, tt := range tests {
		result := Truncate(tt.input, tt.maxLen)
		if result != tt.expected {
			t.Errorf("Truncate(%q, %d) = %q, want %q", tt.input, tt.maxLen, result, tt.expected)
		}
	}
}

func TestTruncateMiddle(t *testing.T) {
	tests := []struct {
		input    string
		maxLen   int
		expected string
	}{
		{"hello", 10, "hello"},
		{"hello world", 9, "hel...rld"},
		{"abcdefghij", 7, "ab...ij"},
	}

	for _, tt := range tests {
		result := TruncateMiddle(tt.input, tt.maxLen)
		if result != tt.expected {
			t.Errorf("TruncateMiddle(%q, %d) = %q, want %q", tt.input, tt.maxLen, result, tt.expected)
		}
	}
}

func TestPadRight(t *testing.T) {
	tests := []struct {
		input    string
		width    int
		expected string
	}{
		{"hello", 10, "hello     "},
		{"hello", 5, "hello"},
		{"hello", 3, "hello"},
		{"", 5, "     "},
	}

	for _, tt := range tests {
		result := PadRight(tt.input, tt.width)
		if result != tt.expected {
			t.Errorf("PadRight(%q, %d) = %q, want %q", tt.input, tt.width, result, tt.expected)
		}
	}
}

func TestPadLeft(t *testing.T) {
	tests := []struct {
		input    string
		width    int
		expected string
	}{
		{"hello", 10, "     hello"},
		{"hello", 5, "hello"},
		{"hello", 3, "hello"},
	}

	for _, tt := range tests {
		result := PadLeft(tt.input, tt.width)
		if result != tt.expected {
			t.Errorf("PadLeft(%q, %d) = %q, want %q", tt.input, tt.width, result, tt.expected)
		}
	}
}

func TestPadCenter(t *testing.T) {
	tests := []struct {
		input    string
		width    int
		expected string
	}{
		{"hi", 6, "  hi  "},
		{"hello", 5, "hello"},
		{"a", 4, " a  "},
	}

	for _, tt := range tests {
		result := PadCenter(tt.input, tt.width)
		if result != tt.expected {
			t.Errorf("PadCenter(%q, %d) = %q, want %q", tt.input, tt.width, result, tt.expected)
		}
	}
}

func TestIndent(t *testing.T) {
	tests := []struct {
		input    string
		spaces   int
		expected string
	}{
		{"hello", 2, "  hello"},
		{"line1\nline2", 2, "  line1\n  line2"},
		{"", 4, ""},
		{"a\n\nb", 2, "  a\n\n  b"},
	}

	for _, tt := range tests {
		result := Indent(tt.input, tt.spaces)
		if result != tt.expected {
			t.Errorf("Indent(%q, %d) = %q, want %q", tt.input, tt.spaces, result, tt.expected)
		}
	}
}

func TestDedent(t *testing.T) {
	tests := []struct {
		input    string
		expected string
	}{
		{"  hello\n  world", "hello\nworld"},
		{"    a\n  b\n    c", "  a\nb\n  c"},
		{"no indent", "no indent"},
	}

	for _, tt := range tests {
		result := Dedent(tt.input)
		if result != tt.expected {
			t.Errorf("Dedent(%q) = %q, want %q", tt.input, result, tt.expected)
		}
	}
}

func TestFormatBytes(t *testing.T) {
	tests := []struct {
		bytes    int64
		expected string
	}{
		{0, "0 B"},
		{500, "500 B"},
		{1024, "1.0 KB"},
		{1536, "1.5 KB"},
		{1048576, "1.0 MB"},
		{1073741824, "1.0 GB"},
	}

	for _, tt := range tests {
		result := FormatBytes(tt.bytes)
		if result != tt.expected {
			t.Errorf("FormatBytes(%d) = %q, want %q", tt.bytes, result, tt.expected)
		}
	}
}

func TestFormatNumber(t *testing.T) {
	tests := []struct {
		n        int64
		expected string
	}{
		{0, "0"},
		{999, "999"},
		{1000, "1,000"},
		{1234567, "1,234,567"},
		{-1234, "-1,234"},
	}

	for _, tt := range tests {
		result := FormatNumber(tt.n)
		if result != tt.expected {
			t.Errorf("FormatNumber(%d) = %q, want %q", tt.n, result, tt.expected)
		}
	}
}

func TestFormatDuration(t *testing.T) {
	tests := []struct {
		seconds  int64
		expected string
	}{
		{30, "30s"},
		{90, "1m 30s"},
		{3661, "1h 1m"},
		{90000, "1d 1h"},
	}

	for _, tt := range tests {
		result := FormatDuration(tt.seconds)
		if result != tt.expected {
			t.Errorf("FormatDuration(%d) = %q, want %q", tt.seconds, result, tt.expected)
		}
	}
}

func TestPluralize(t *testing.T) {
	tests := []struct {
		count    int
		singular string
		plural   string
		expected string
	}{
		{0, "item", "items", "items"},
		{1, "item", "items", "item"},
		{2, "item", "items", "items"},
		{100, "file", "files", "files"},
	}

	for _, tt := range tests {
		result := Pluralize(tt.count, tt.singular, tt.plural)
		if result != tt.expected {
			t.Errorf("Pluralize(%d, %q, %q) = %q, want %q",
				tt.count, tt.singular, tt.plural, result, tt.expected)
		}
	}
}

func TestFormatList(t *testing.T) {
	tests := []struct {
		items    []string
		expected string
	}{
		{[]string{}, ""},
		{[]string{"a"}, "a"},
		{[]string{"a", "b"}, "a and b"},
		{[]string{"a", "b", "c"}, "a, b, and c"},
		{[]string{"a", "b", "c", "d"}, "a, b, c, and d"},
	}

	for _, tt := range tests {
		result := FormatList(tt.items)
		if result != tt.expected {
			t.Errorf("FormatList(%v) = %q, want %q", tt.items, result, tt.expected)
		}
	}
}

func TestSlugify(t *testing.T) {
	tests := []struct {
		input    string
		expected string
	}{
		{"Hello World", "hello-world"},
		{"  spaces  ", "spaces"},
		{"Special!@#Characters", "special-characters"},
		{"Multiple   Spaces", "multiple-spaces"},
		{"123 Numbers", "123-numbers"},
	}

	for _, tt := range tests {
		result := Slugify(tt.input)
		if result != tt.expected {
			t.Errorf("Slugify(%q) = %q, want %q", tt.input, result, tt.expected)
		}
	}
}

func TestWrap(t *testing.T) {
	tests := []struct {
		text     string
		width    int
		minLines int // minimum number of lines expected
	}{
		{"hello world", 5, 2}, // "hello" and "world" at minimum
		{"hello", 10, 1},
		{"a b c d e f", 5, 2}, // some letters fit on same line
		{"", 10, 1},
	}

	for _, tt := range tests {
		result := Wrap(tt.text, tt.width)
		lines := strings.Split(result, "\n")
		if len(lines) < tt.minLines {
			t.Errorf("Wrap(%q, %d) produced %d lines, want at least %d",
				tt.text, tt.width, len(lines), tt.minLines)
		}
	}
}

func TestWordWrap(t *testing.T) {
	text := "This is a longer text that should be wrapped at word boundaries."
	result := WordWrap(text, 20)

	lines := strings.Split(result, "\n")
	for _, line := range lines {
		if len(line) > 20 {
			// Allow for edge cases where a single word is longer than width
			words := strings.Fields(line)
			if len(words) > 1 {
				t.Errorf("Line too long: %q (len=%d)", line, len(line))
			}
		}
	}
}

func TestCharWrap(t *testing.T) {
	text := "abcdefghij"
	result := CharWrap(text, 4)
	expected := "abcd\nefgh\nij"

	if result != expected {
		t.Errorf("CharWrap(%q, 4) = %q, want %q", text, result, expected)
	}
}

func TestReflowParagraph(t *testing.T) {
	text := "This is a\nparagraph with\nexisting line breaks."
	result := ReflowParagraph(text, 50)

	if strings.Contains(result, "\n\n") {
		t.Error("should not have double newlines")
	}

	// Should be a single paragraph now
	lines := strings.Split(result, "\n")
	if len(lines) > 2 {
		t.Error("should be reflowed into fewer lines")
	}
}

func TestColumns(t *testing.T) {
	texts := []string{"Column 1 text", "Column 2 text", "Column 3 text"}
	result := Columns(texts, 60, 2)

	if result == "" {
		t.Error("columns should not be empty")
	}

	// Should be on same line (mostly)
	lines := strings.Split(result, "\n")
	if len(lines) > 5 { // Allow some wrapping
		t.Errorf("columns produced too many lines: %d", len(lines))
	}
}

func TestWrapPreserveIndent(t *testing.T) {
	text := "    indented text that is long enough to wrap"
	result := WrapPreserveIndent(text, 20)

	lines := strings.Split(result, "\n")
	for _, line := range lines {
		if line != "" && !strings.HasPrefix(line, "    ") {
			t.Errorf("line should preserve indent: %q", line)
		}
	}
}

func TestWrapWithPrefix(t *testing.T) {
	text := "This is some text to wrap with a prefix"
	result := WrapWithPrefix(text, 30, "• ", "  ")

	if !strings.HasPrefix(result, "• ") {
		t.Error("first line should start with bullet")
	}

	lines := strings.Split(result, "\n")
	for i, line := range lines {
		if i > 0 && !strings.HasPrefix(line, "  ") {
			t.Errorf("subsequent lines should have indent: %q", line)
		}
	}
}
