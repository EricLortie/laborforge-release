package ui

import (
	"github.com/charmbracelet/lipgloss"
)

// Theme colors - Modern, vibrant palette
var (
	// Primary gradient colors (purple to cyan)
	Primary      = lipgloss.Color("#8B5CF6") // Violet
	PrimaryLight = lipgloss.Color("#A78BFA") // Light violet
	PrimaryDark  = lipgloss.Color("#7C3AED") // Dark violet

	// Secondary accent (cyan/teal)
	Secondary      = lipgloss.Color("#06B6D4") // Cyan
	SecondaryLight = lipgloss.Color("#22D3EE") // Light cyan

	// Success/Error/Warning
	Success      = lipgloss.Color("#10B981") // Emerald
	SuccessLight = lipgloss.Color("#34D399")
	Warning      = lipgloss.Color("#F59E0B") // Amber
	WarningLight = lipgloss.Color("#FBBF24")
	Error        = lipgloss.Color("#EF4444") // Red
	ErrorLight   = lipgloss.Color("#F87171")

	// Neutrals
	Text         = lipgloss.Color("#F9FAFB") // Near white
	TextMuted    = lipgloss.Color("#9CA3AF") // Gray
	TextDim      = lipgloss.Color("#6B7280") // Darker gray
	Surface      = lipgloss.Color("#1F2937") // Dark surface
	SurfaceLight = lipgloss.Color("#374151")
	Border       = lipgloss.Color("#4B5563")
	BorderLight  = lipgloss.Color("#6B7280")

	// Special
	Highlight = lipgloss.Color("#FCD34D") // Yellow highlight
	Link      = lipgloss.Color("#60A5FA") // Blue link
)

// Logo renders the LaborForge ASCII logo
func Logo() string {
	logo := `
    ██╗      █████╗ ██████╗  ██████╗ ██████╗ ███████╗ ██████╗ ██████╗  ██████╗ ███████╗
    ██║     ██╔══██╗██╔══██╗██╔═══██╗██╔══██╗██╔════╝██╔═══██╗██╔══██╗██╔════╝ ██╔════╝
    ██║     ███████║██████╔╝██║   ██║██████╔╝█████╗  ██║   ██║██████╔╝██║  ███╗█████╗
    ██║     ██╔══██║██╔══██╗██║   ██║██╔══██╗██╔══╝  ██║   ██║██╔══██╗██║   ██║██╔══╝
    ███████╗██║  ██║██████╔╝╚██████╔╝██║  ██║██║     ╚██████╔╝██║  ██║╚██████╔╝███████╗
    ╚══════╝╚═╝  ╚═╝╚═════╝  ╚═════╝ ╚═╝  ╚═╝╚═╝      ╚═════╝ ╚═╝  ╚═╝ ╚═════╝ ╚══════╝`

	return lipgloss.NewStyle().
		Foreground(Primary).
		Bold(true).
		Render(logo)
}

// LogoCompact renders a smaller logo
func LogoCompact() string {
	logo := `╭─────────────────────────────────────╮
│  ▄█▀     LABORFORGE     ▀█▄  │
│  ███  Autonomous AI Ecosystem  ███  │
╰─────────────────────────────────────╯`

	return lipgloss.NewStyle().
		Foreground(Primary).
		Bold(true).
		Render(logo)
}

// Tagline returns the product tagline
func Tagline() string {
	return lipgloss.NewStyle().
		Foreground(TextMuted).
		Italic(true).
		Render("Source-Available Autonomous AI Ecosystem")
}

// GradientText applies a gradient effect (simulated with alternating colors)
func GradientText(text string) string {
	colors := []lipgloss.Color{Primary, PrimaryLight, Secondary, SecondaryLight}
	result := ""
	for i, char := range text {
		color := colors[i%len(colors)]
		result += lipgloss.NewStyle().Foreground(color).Render(string(char))
	}
	return result
}
