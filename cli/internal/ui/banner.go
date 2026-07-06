package ui

import (
	"fmt"
	"strings"

	"github.com/charmbracelet/lipgloss"
)

// Banner displays the startup banner
func Banner(version string) string {
	// Gradient-style logo using block characters
	logo := []string{
		"  ██╗      █████╗ ██████╗  ██████╗ ██████╗ ███████╗ ██████╗ ██████╗  ██████╗ ███████╗",
		"  ██║     ██╔══██╗██╔══██╗██╔═══██╗██╔══██╗██╔════╝██╔═══██╗██╔══██╗██╔════╝ ██╔════╝",
		"  ██║     ███████║██████╔╝██║   ██║██████╔╝█████╗  ██║   ██║██████╔╝██║  ███╗█████╗  ",
		"  ██║     ██╔══██║██╔══██╗██║   ██║██╔══██╗██╔══╝  ██║   ██║██╔══██╗██║   ██║██╔══╝  ",
		"  ███████╗██║  ██║██████╔╝╚██████╔╝██║  ██║██║     ╚██████╔╝██║  ██║╚██████╔╝███████╗",
		"  ╚══════╝╚═╝  ╚═╝╚═════╝  ╚═════╝ ╚═╝  ╚═╝╚═╝      ╚═════╝ ╚═╝  ╚═╝ ╚═════╝ ╚══════╝",
	}

	// Apply gradient colors to each line
	colors := []lipgloss.Color{
		"#C084FC", // Light purple
		"#A855F7", // Purple
		"#8B5CF6", // Violet
		"#7C3AED", // Dark violet
		"#6D28D9", // Darker violet
		"#5B21B6", // Darkest violet
	}

	var result strings.Builder
	for i, line := range logo {
		color := colors[i%len(colors)]
		styled := lipgloss.NewStyle().Foreground(color).Render(line)
		result.WriteString(styled + "\n")
	}

	// Add tagline
	tagline := lipgloss.NewStyle().
		Foreground(TextMuted).
		Italic(true).
		Render("  Source-Available Autonomous AI Ecosystem")

	// Add version
	versionText := lipgloss.NewStyle().
		Foreground(TextDim).
		Render(fmt.Sprintf("  v%s", version))

	result.WriteString("\n")
	result.WriteString(tagline + "  " + versionText + "\n")

	return result.String()
}

// BannerCompact displays a compact banner for narrower terminals
func BannerCompact(version string) string {
	box := lipgloss.NewStyle().
		Border(lipgloss.RoundedBorder()).
		BorderForeground(Primary).
		Padding(0, 2)

	title := lipgloss.NewStyle().
		Foreground(Primary).
		Bold(true).
		Render("LABORFORGE")

	tagline := lipgloss.NewStyle().
		Foreground(TextMuted).
		Render("Autonomous AI Ecosystem")

	ver := lipgloss.NewStyle().
		Foreground(TextDim).
		Render(fmt.Sprintf("v%s", version))

	content := fmt.Sprintf("%s  %s  %s", title, tagline, ver)

	return box.Render(content)
}

// WelcomeMessage displays a welcome message for interactive mode
func WelcomeMessage() string {
	var result strings.Builder

	// Welcome text
	welcome := lipgloss.NewStyle().
		Foreground(Text).
		Bold(true).
		Render("Welcome to LaborForge!")

	result.WriteString(welcome + "\n\n")

	// Description
	desc := lipgloss.NewStyle().
		Foreground(TextMuted).
		Render("I can help you install, configure, and manage LaborForge.")

	result.WriteString(desc + "\n\n")

	// Examples
	examplesTitle := lipgloss.NewStyle().
		Foreground(Primary).
		Bold(true).
		Render("Try saying:")

	result.WriteString(examplesTitle + "\n")

	examples := []string{
		"\"Install LaborForge with the standard bundle\"",
		"\"What bundles are available?\"",
		"\"Check if Docker is running\"",
		"\"Show me the status\"",
	}

	for _, ex := range examples {
		bullet := lipgloss.NewStyle().Foreground(Secondary).Render("•")
		text := lipgloss.NewStyle().Foreground(Text).Render(ex)
		result.WriteString(fmt.Sprintf("  %s %s\n", bullet, text))
	}

	result.WriteString("\n")

	// Exit hint
	hint := lipgloss.NewStyle().
		Foreground(TextDim).
		Render("Type 'exit' or press Ctrl+C to quit.")

	result.WriteString(hint)

	return result.String()
}

// SectionHeader creates a styled section header
func SectionHeader(title string) string {
	icon := lipgloss.NewStyle().Foreground(Primary).Render("▸")
	text := lipgloss.NewStyle().
		Foreground(Primary).
		Bold(true).
		Render(strings.ToUpper(title))

	return fmt.Sprintf("\n%s %s\n", icon, text)
}

// QuickStatus shows a quick status line
func QuickStatus(label, status string, healthy bool) string {
	var icon string
	var statusStyle lipgloss.Style

	if healthy {
		icon = lipgloss.NewStyle().Foreground(Success).Render("●")
		statusStyle = lipgloss.NewStyle().Foreground(Success)
	} else {
		icon = lipgloss.NewStyle().Foreground(Error).Render("●")
		statusStyle = lipgloss.NewStyle().Foreground(Error)
	}

	labelStyle := lipgloss.NewStyle().
		Foreground(TextMuted).
		Width(20)

	return fmt.Sprintf("  %s %s %s",
		icon,
		labelStyle.Render(label),
		statusStyle.Render(status))
}

// ServiceList displays a list of services with their status
func ServiceList(services []ServiceInfo) string {
	var result strings.Builder

	for _, svc := range services {
		var icon string
		var nameStyle lipgloss.Style

		switch svc.Status {
		case "running", "healthy":
			icon = lipgloss.NewStyle().Foreground(Success).Render("●")
			nameStyle = lipgloss.NewStyle().Foreground(Text)
		case "stopped", "exited":
			icon = lipgloss.NewStyle().Foreground(Error).Render("○")
			nameStyle = lipgloss.NewStyle().Foreground(TextMuted)
		case "starting", "restarting":
			icon = lipgloss.NewStyle().Foreground(Warning).Render("◐")
			nameStyle = lipgloss.NewStyle().Foreground(Warning)
		default:
			icon = lipgloss.NewStyle().Foreground(TextMuted).Render("○")
			nameStyle = lipgloss.NewStyle().Foreground(TextMuted)
		}

		name := nameStyle.Width(35).Render(svc.Name)
		status := lipgloss.NewStyle().Foreground(TextDim).Render(svc.Status)

		line := fmt.Sprintf("  %s %s %s", icon, name, status)
		if svc.Port != "" {
			port := lipgloss.NewStyle().Foreground(Secondary).Render(svc.Port)
			line += " " + port
		}

		result.WriteString(line + "\n")
	}

	return strings.TrimSuffix(result.String(), "\n")
}

// ServiceInfo holds service display info
type ServiceInfo struct {
	Name   string
	Status string
	Port   string
}

// NextSteps displays recommended next steps
func NextSteps(steps []string) string {
	if len(steps) == 0 {
		return ""
	}

	var result strings.Builder

	header := lipgloss.NewStyle().
		Foreground(Primary).
		Bold(true).
		Render("Next Steps")

	result.WriteString("\n" + header + "\n\n")

	for i, step := range steps {
		num := lipgloss.NewStyle().
			Foreground(Primary).
			Bold(true).
			Render(fmt.Sprintf("%d.", i+1))

		text := lipgloss.NewStyle().
			Foreground(Text).
			Render(step)

		result.WriteString(fmt.Sprintf("  %s %s\n", num, text))
	}

	return result.String()
}

// URLs displays important URLs
func URLs(urls map[string]string) string {
	var result strings.Builder

	header := lipgloss.NewStyle().
		Foreground(Primary).
		Bold(true).
		Render("Access URLs")

	result.WriteString("\n" + header + "\n\n")

	for label, url := range urls {
		labelStyled := lipgloss.NewStyle().
			Foreground(TextMuted).
			Width(12).
			Render(label)

		urlStyled := lipgloss.NewStyle().
			Foreground(Link).
			Underline(true).
			Render(url)

		result.WriteString(fmt.Sprintf("  %s %s\n", labelStyled, urlStyled))
	}

	return result.String()
}

// Credits displays credits/footer
func Credits() string {
	return lipgloss.NewStyle().
		Foreground(TextDim).
		MarginTop(1).
		Render("  Made with ♥ by the LaborForge community • https://laborforge.io")
}
