package i18n

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"sync"
)

// Locale represents a language/region combination
type Locale struct {
	Code     string // e.g., "en-US", "es-MX", "ja-JP"
	Language string // e.g., "en", "es", "ja"
	Region   string // e.g., "US", "MX", "JP"
	Name     string // Human-readable name
}

// Common locales
var (
	LocaleEnUS = Locale{Code: "en-US", Language: "en", Region: "US", Name: "English (US)"}
	LocaleEnGB = Locale{Code: "en-GB", Language: "en", Region: "GB", Name: "English (UK)"}
	LocaleEsES = Locale{Code: "es-ES", Language: "es", Region: "ES", Name: "Spanish (Spain)"}
	LocaleEsMX = Locale{Code: "es-MX", Language: "es", Region: "MX", Name: "Spanish (Mexico)"}
	LocaleFrFR = Locale{Code: "fr-FR", Language: "fr", Region: "FR", Name: "French"}
	LocaleDeDE = Locale{Code: "de-DE", Language: "de", Region: "DE", Name: "German"}
	LocaleJaJP = Locale{Code: "ja-JP", Language: "ja", Region: "JP", Name: "Japanese"}
	LocaleZhCN = Locale{Code: "zh-CN", Language: "zh", Region: "CN", Name: "Chinese (Simplified)"}
	LocalePtBR = Locale{Code: "pt-BR", Language: "pt", Region: "BR", Name: "Portuguese (Brazil)"}
)

// SupportedLocales lists all supported locales
var SupportedLocales = []Locale{
	LocaleEnUS,
	LocaleEnGB,
	LocaleEsES,
	LocaleEsMX,
	LocaleFrFR,
	LocaleDeDE,
	LocaleJaJP,
	LocaleZhCN,
	LocalePtBR,
}

// ParseLocale parses a locale string into a Locale
func ParseLocale(code string) Locale {
	parts := strings.Split(code, "-")
	locale := Locale{
		Code:     code,
		Language: parts[0],
	}
	if len(parts) > 1 {
		locale.Region = parts[1]
	}

	// Look up name from supported locales
	for _, l := range SupportedLocales {
		if l.Code == code {
			locale.Name = l.Name
			break
		}
	}
	if locale.Name == "" {
		locale.Name = code
	}

	return locale
}

// Messages is a map of message keys to translated strings
type Messages map[string]string

// Bundle contains translations for a specific locale
type Bundle struct {
	Locale   Locale
	Messages Messages
	Fallback *Bundle
}

// NewBundle creates a new translation bundle
func NewBundle(locale Locale) *Bundle {
	return &Bundle{
		Locale:   locale,
		Messages: make(Messages),
	}
}

// SetFallback sets the fallback bundle for missing translations
func (b *Bundle) SetFallback(fallback *Bundle) *Bundle {
	b.Fallback = fallback
	return b
}

// Add adds a message to the bundle
func (b *Bundle) Add(key, message string) *Bundle {
	b.Messages[key] = message
	return b
}

// AddAll adds multiple messages to the bundle
func (b *Bundle) AddAll(messages Messages) *Bundle {
	for k, v := range messages {
		b.Messages[k] = v
	}
	return b
}

// Get retrieves a message by key, falling back if not found
func (b *Bundle) Get(key string) (string, bool) {
	if msg, ok := b.Messages[key]; ok {
		return msg, true
	}
	if b.Fallback != nil {
		return b.Fallback.Get(key)
	}
	return "", false
}

// LoadFromJSON loads messages from a JSON file
func (b *Bundle) LoadFromJSON(path string) error {
	data, err := os.ReadFile(path)
	if err != nil {
		return fmt.Errorf("failed to read file: %w", err)
	}

	var messages Messages
	if err := json.Unmarshal(data, &messages); err != nil {
		return fmt.Errorf("failed to parse JSON: %w", err)
	}

	b.AddAll(messages)
	return nil
}

// LocaleManager manages locale bundles
type LocaleManager struct {
	mu       sync.RWMutex
	bundles  map[string]*Bundle
	current  *Bundle
	fallback *Bundle
}

// NewLocaleManager creates a new locale manager
func NewLocaleManager() *LocaleManager {
	return &LocaleManager{
		bundles: make(map[string]*Bundle),
	}
}

// globalManager is the default locale manager
var (
	globalManager     *LocaleManager
	globalManagerOnce sync.Once
)

// Manager returns the global locale manager
func Manager() *LocaleManager {
	globalManagerOnce.Do(func() {
		globalManager = NewLocaleManager()
		// Set up default English bundle
		globalManager.RegisterBundle(DefaultBundle())
		globalManager.SetLocale(LocaleEnUS.Code)
	})
	return globalManager
}

// RegisterBundle adds a bundle to the manager
func (m *LocaleManager) RegisterBundle(bundle *Bundle) {
	m.mu.Lock()
	defer m.mu.Unlock()

	m.bundles[bundle.Locale.Code] = bundle

	// Also register by language code for fallback
	if _, exists := m.bundles[bundle.Locale.Language]; !exists {
		m.bundles[bundle.Locale.Language] = bundle
	}
}

// SetLocale sets the current locale
func (m *LocaleManager) SetLocale(code string) error {
	m.mu.Lock()
	defer m.mu.Unlock()

	// Try exact match first
	if bundle, ok := m.bundles[code]; ok {
		m.current = bundle
		return nil
	}

	// Try language-only match
	locale := ParseLocale(code)
	if bundle, ok := m.bundles[locale.Language]; ok {
		m.current = bundle
		return nil
	}

	return fmt.Errorf("locale %q not found", code)
}

// SetFallback sets the fallback locale
func (m *LocaleManager) SetFallback(code string) error {
	m.mu.Lock()
	defer m.mu.Unlock()

	if bundle, ok := m.bundles[code]; ok {
		m.fallback = bundle
		// Set as fallback for all other bundles
		for _, b := range m.bundles {
			if b != bundle && b.Fallback == nil {
				b.Fallback = bundle
			}
		}
		return nil
	}

	return fmt.Errorf("fallback locale %q not found", code)
}

// CurrentLocale returns the current locale
func (m *LocaleManager) CurrentLocale() Locale {
	m.mu.RLock()
	defer m.mu.RUnlock()

	if m.current != nil {
		return m.current.Locale
	}
	return LocaleEnUS
}

// Get retrieves a translated message
func (m *LocaleManager) Get(key string) string {
	m.mu.RLock()
	defer m.mu.RUnlock()

	if m.current != nil {
		if msg, ok := m.current.Get(key); ok {
			return msg
		}
	}

	if m.fallback != nil {
		if msg, ok := m.fallback.Get(key); ok {
			return msg
		}
	}

	return key
}

// LoadDirectory loads all JSON locale files from a directory
func (m *LocaleManager) LoadDirectory(dir string) error {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return fmt.Errorf("failed to read directory: %w", err)
	}

	for _, entry := range entries {
		if entry.IsDir() || !strings.HasSuffix(entry.Name(), ".json") {
			continue
		}

		// Parse locale from filename (e.g., "en-US.json" -> "en-US")
		code := strings.TrimSuffix(entry.Name(), ".json")
		locale := ParseLocale(code)

		bundle := NewBundle(locale)
		if err := bundle.LoadFromJSON(filepath.Join(dir, entry.Name())); err != nil {
			return fmt.Errorf("failed to load %s: %w", entry.Name(), err)
		}

		m.RegisterBundle(bundle)
	}

	return nil
}

// AvailableLocales returns all registered locales
func (m *LocaleManager) AvailableLocales() []Locale {
	m.mu.RLock()
	defer m.mu.RUnlock()

	locales := make([]Locale, 0, len(m.bundles))
	seen := make(map[string]bool)

	for _, bundle := range m.bundles {
		// Only include full locale codes, not language-only entries
		if !seen[bundle.Locale.Code] && strings.Contains(bundle.Locale.Code, "-") {
			locales = append(locales, bundle.Locale)
			seen[bundle.Locale.Code] = true
		}
	}

	return locales
}
