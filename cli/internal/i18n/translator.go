package i18n

import (
	"fmt"
	"regexp"
	"strconv"
	"strings"
)

// T translates a key using the global manager
func T(key string, args ...any) string {
	msg := Manager().Get(key)
	return Format(msg, args...)
}

// TPlural translates with pluralization support
func TPlural(key string, count int, args ...any) string {
	// Try specific plural form first
	pluralKey := pluralKeyFor(key, count)
	msg := Manager().Get(pluralKey)

	// Fall back to base key if plural form not found
	if msg == pluralKey {
		msg = Manager().Get(key)
	}

	// Insert count as first argument
	allArgs := append([]any{count}, args...)
	return Format(msg, allArgs...)
}

// pluralKeyFor returns the appropriate plural key
func pluralKeyFor(key string, count int) string {
	switch {
	case count == 0:
		return key + ".zero"
	case count == 1:
		return key + ".one"
	case count >= 2 && count <= 4:
		return key + ".few"
	default:
		return key + ".other"
	}
}

// Format formats a message with arguments
// Supports both positional ({0}, {1}) and named ({name}) placeholders
func Format(msg string, args ...any) string {
	if len(args) == 0 {
		return msg
	}

	// Check if we have named arguments (map)
	if len(args) == 1 {
		if m, ok := args[0].(map[string]any); ok {
			return formatNamed(msg, m)
		}
	}

	// Positional arguments
	return formatPositional(msg, args)
}

// formatPositional handles {0}, {1} style placeholders
func formatPositional(msg string, args []any) string {
	re := regexp.MustCompile(`\{(\d+)\}`)
	result := re.ReplaceAllStringFunc(msg, func(match string) string {
		// Extract the index
		idxStr := match[1 : len(match)-1]
		idx, err := strconv.Atoi(idxStr)
		if err != nil || idx < 0 || idx >= len(args) {
			return match
		}
		return fmt.Sprintf("%v", args[idx])
	})
	return result
}

// formatNamed handles {name} style placeholders
func formatNamed(msg string, args map[string]any) string {
	re := regexp.MustCompile(`\{(\w+)\}`)
	result := re.ReplaceAllStringFunc(msg, func(match string) string {
		// Extract the key
		key := match[1 : len(match)-1]
		if val, ok := args[key]; ok {
			return fmt.Sprintf("%v", val)
		}
		return match
	})
	return result
}

// Translator provides a fluent interface for translations
type Translator struct {
	manager *LocaleManager
}

// NewTranslator creates a new translator
func NewTranslator(manager *LocaleManager) *Translator {
	return &Translator{manager: manager}
}

// Global returns a translator using the global manager
func Global() *Translator {
	return NewTranslator(Manager())
}

// Get translates a key
func (t *Translator) Get(key string) string {
	return t.manager.Get(key)
}

// Format translates and formats a key with arguments
func (t *Translator) Format(key string, args ...any) string {
	msg := t.manager.Get(key)
	return Format(msg, args...)
}

// Plural translates with pluralization
func (t *Translator) Plural(key string, count int, args ...any) string {
	pluralKey := pluralKeyFor(key, count)
	msg := t.manager.Get(pluralKey)
	if msg == pluralKey {
		msg = t.manager.Get(key)
	}
	allArgs := append([]any{count}, args...)
	return Format(msg, allArgs...)
}

// With returns a scoped translator with a key prefix
func (t *Translator) With(prefix string) *ScopedTranslator {
	return &ScopedTranslator{
		translator: t,
		prefix:     prefix,
	}
}

// ScopedTranslator provides translations within a key prefix
type ScopedTranslator struct {
	translator *Translator
	prefix     string
}

// Get translates a key within the scope
func (s *ScopedTranslator) Get(key string) string {
	return s.translator.Get(s.prefix + "." + key)
}

// Format translates and formats within the scope
func (s *ScopedTranslator) Format(key string, args ...any) string {
	return s.translator.Format(s.prefix+"."+key, args...)
}

// MessageBuilder helps build complex messages
type MessageBuilder struct {
	parts []string
}

// NewMessageBuilder creates a new message builder
func NewMessageBuilder() *MessageBuilder {
	return &MessageBuilder{
		parts: make([]string, 0),
	}
}

// Add adds a translated string
func (b *MessageBuilder) Add(key string, args ...any) *MessageBuilder {
	b.parts = append(b.parts, T(key, args...))
	return b
}

// AddText adds a literal string
func (b *MessageBuilder) AddText(text string) *MessageBuilder {
	b.parts = append(b.parts, text)
	return b
}

// AddIf adds a translated string conditionally
func (b *MessageBuilder) AddIf(condition bool, key string, args ...any) *MessageBuilder {
	if condition {
		b.Add(key, args...)
	}
	return b
}

// Join joins all parts with a separator
func (b *MessageBuilder) Join(sep string) string {
	return strings.Join(b.parts, sep)
}

// String joins all parts with spaces
func (b *MessageBuilder) String() string {
	return b.Join(" ")
}
