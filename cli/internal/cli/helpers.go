package cli

import (
	"fmt"

	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/ui"
)

// boolToStatus converts a boolean to a styled status string
func boolToStatus(b bool) string {
	if b {
		return lipgloss.NewStyle().Foreground(ui.Success).Render("✓ Ready")
	}
	return lipgloss.NewStyle().Foreground(ui.Error).Render("✗ Not Ready")
}

// waitForKey waits for user to press Enter
func waitForKey() {
	fmt.Println()
	hint := lipgloss.NewStyle().Foreground(ui.TextMuted).Render("  Press Enter to continue...")
	fmt.Println(hint)
	_, _ = fmt.Scanln()
}
