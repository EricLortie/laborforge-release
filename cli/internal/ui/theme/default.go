package theme

import "github.com/charmbracelet/lipgloss"

// DefaultTheme is the default LaborForge theme
type DefaultTheme struct {
	*baseTheme
}

// NewDefaultTheme creates the default theme
func NewDefaultTheme() *DefaultTheme {
	return &DefaultTheme{
		baseTheme: &baseTheme{
			colors: Colors{
				// Brand colors - Violet/Purple palette
				Primary:   lipgloss.Color("#8B5CF6"), // Violet 500
				Secondary: lipgloss.Color("#06B6D4"), // Cyan 500
				Accent:    lipgloss.Color("#F59E0B"), // Amber 500

				// Semantic colors
				Success: lipgloss.Color("#10B981"), // Emerald 500
				Warning: lipgloss.Color("#F59E0B"), // Amber 500
				Error:   lipgloss.Color("#EF4444"), // Red 500
				Info:    lipgloss.Color("#3B82F6"), // Blue 500

				// Text colors
				Text:        lipgloss.Color("#F9FAFB"), // Gray 50
				TextMuted:   lipgloss.Color("#9CA3AF"), // Gray 400
				TextDim:     lipgloss.Color("#6B7280"), // Gray 500
				TextInverse: lipgloss.Color("#111827"), // Gray 900

				// Surface colors
				Surface:      lipgloss.Color("#1F2937"), // Gray 800
				SurfaceHover: lipgloss.Color("#374151"), // Gray 700
				Background:   lipgloss.Color("#111827"), // Gray 900
				Border:       lipgloss.Color("#374151"), // Gray 700
				BorderFocus:  lipgloss.Color("#8B5CF6"), // Violet 500

				// Link colors
				Link:      lipgloss.Color("#60A5FA"), // Blue 400
				LinkHover: lipgloss.Color("#93C5FD"), // Blue 300
				Highlight: lipgloss.Color("#FBBF24"), // Amber 400
			},
			icons: Icons{
				Success: "✓",
				Error:   "✗",
				Warning: "⚠",
				Info:    "ℹ",
				Pending: "○",
				Active:  "●",
				Arrow:   "→",
				Bullet:  "•",
			},
		},
	}
}

// LightTheme is a light color scheme
type LightTheme struct {
	*baseTheme
}

// NewLightTheme creates a light theme
func NewLightTheme() *LightTheme {
	return &LightTheme{
		baseTheme: &baseTheme{
			colors: Colors{
				// Brand colors
				Primary:   lipgloss.Color("#7C3AED"), // Violet 600
				Secondary: lipgloss.Color("#0891B2"), // Cyan 600
				Accent:    lipgloss.Color("#D97706"), // Amber 600

				// Semantic colors
				Success: lipgloss.Color("#059669"), // Emerald 600
				Warning: lipgloss.Color("#D97706"), // Amber 600
				Error:   lipgloss.Color("#DC2626"), // Red 600
				Info:    lipgloss.Color("#2563EB"), // Blue 600

				// Text colors
				Text:        lipgloss.Color("#111827"), // Gray 900
				TextMuted:   lipgloss.Color("#6B7280"), // Gray 500
				TextDim:     lipgloss.Color("#9CA3AF"), // Gray 400
				TextInverse: lipgloss.Color("#F9FAFB"), // Gray 50

				// Surface colors
				Surface:      lipgloss.Color("#F3F4F6"), // Gray 100
				SurfaceHover: lipgloss.Color("#E5E7EB"), // Gray 200
				Background:   lipgloss.Color("#FFFFFF"), // White
				Border:       lipgloss.Color("#D1D5DB"), // Gray 300
				BorderFocus:  lipgloss.Color("#7C3AED"), // Violet 600

				// Link colors
				Link:      lipgloss.Color("#2563EB"), // Blue 600
				LinkHover: lipgloss.Color("#1D4ED8"), // Blue 700
				Highlight: lipgloss.Color("#F59E0B"), // Amber 500
			},
			icons: Icons{
				Success: "✓",
				Error:   "✗",
				Warning: "⚠",
				Info:    "ℹ",
				Pending: "○",
				Active:  "●",
				Arrow:   "→",
				Bullet:  "•",
			},
		},
	}
}

// MinimalTheme is a monochrome theme
type MinimalTheme struct {
	*baseTheme
}

// NewMinimalTheme creates a minimal monochrome theme
func NewMinimalTheme() *MinimalTheme {
	return &MinimalTheme{
		baseTheme: &baseTheme{
			colors: Colors{
				// All grays
				Primary:   lipgloss.Color("#E5E7EB"), // Gray 200
				Secondary: lipgloss.Color("#9CA3AF"), // Gray 400
				Accent:    lipgloss.Color("#F9FAFB"), // Gray 50

				// Semantic - still use colors for clarity
				Success: lipgloss.Color("#10B981"),
				Warning: lipgloss.Color("#F59E0B"),
				Error:   lipgloss.Color("#EF4444"),
				Info:    lipgloss.Color("#9CA3AF"),

				// Text colors
				Text:        lipgloss.Color("#F9FAFB"),
				TextMuted:   lipgloss.Color("#9CA3AF"),
				TextDim:     lipgloss.Color("#6B7280"),
				TextInverse: lipgloss.Color("#111827"),

				// Surface colors
				Surface:      lipgloss.Color("#1F2937"),
				SurfaceHover: lipgloss.Color("#374151"),
				Background:   lipgloss.Color("#111827"),
				Border:       lipgloss.Color("#4B5563"),
				BorderFocus:  lipgloss.Color("#E5E7EB"),

				// Link colors
				Link:      lipgloss.Color("#E5E7EB"),
				LinkHover: lipgloss.Color("#F9FAFB"),
				Highlight: lipgloss.Color("#F9FAFB"),
			},
			icons: Icons{
				Success: "[+]",
				Error:   "[x]",
				Warning: "[!]",
				Info:    "[i]",
				Pending: "[ ]",
				Active:  "[*]",
				Arrow:   "->",
				Bullet:  "-",
			},
		},
	}
}
