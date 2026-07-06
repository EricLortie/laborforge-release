package cli

import (
	"fmt"

	tea "github.com/charmbracelet/bubbletea"
	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/setup"
	"github.com/laborforge/cli/internal/ui"
	"github.com/spf13/cobra"
)

func (c *CLI) newSetupCommand() *cobra.Command {
	return &cobra.Command{
		Use:   "setup",
		Short: "Run the setup wizard to configure LLM provider",
		Long: `The setup wizard guides you through configuring an LLM provider
for LaborForge. You can choose from cloud providers like OpenRouter,
Anthropic, OpenAI, or Google, or use a local model server with Ollama.`,
		RunE: func(cmd *cobra.Command, args []string) error {
			return c.runSetupWizard()
		},
	}
}

// runSetupWizard runs the first-time setup wizard
func (c *CLI) runSetupWizard() error {
	wizard := setup.NewWizardModel()
	p := tea.NewProgram(wizard, tea.WithAltScreen())

	finalModel, err := p.Run()
	if err != nil {
		return err
	}

	w, ok := finalModel.(*setup.WizardModel)
	if !ok || !w.Completed() {
		// User cancelled
		return nil
	}

	return nil
}

// showConfiguration displays current configuration
func (c *CLI) showConfiguration() {
	fmt.Println(ui.SectionHeader("Current Configuration"))
	fmt.Println()

	configPath := setup.FindConfigPath()
	if configPath == "" {
		fmt.Println(lipgloss.NewStyle().Foreground(ui.Warning).MarginLeft(2).Render("No configuration found"))
		fmt.Println(lipgloss.NewStyle().Foreground(ui.TextMuted).MarginLeft(2).Render("Run 'Settings → Reconfigure LLM' to set up"))
		return
	}

	fmt.Println(lipgloss.NewStyle().Foreground(ui.TextMuted).MarginLeft(2).Render("Config file: " + configPath))
	fmt.Println()

	providerName, apiKey := setup.GetConfiguredProvider()
	if providerName == "" {
		fmt.Println(lipgloss.NewStyle().Foreground(ui.Warning).MarginLeft(2).Render("No provider configured"))
		return
	}

	labelStyle := lipgloss.NewStyle().Foreground(ui.TextMuted).Width(14)
	valueStyle := lipgloss.NewStyle().Foreground(ui.Text)

	fmt.Println(lipgloss.NewStyle().MarginLeft(2).Render(
		labelStyle.Render("Provider:") + " " + valueStyle.Render(providerName)))

	// Show masked API key
	maskedKey := "••••••••"
	if len(apiKey) > 8 {
		maskedKey = apiKey[:4] + "••••" + apiKey[len(apiKey)-4:]
	}
	fmt.Println(lipgloss.NewStyle().MarginLeft(2).Render(
		labelStyle.Render("API Key:") + " " + valueStyle.Render(maskedKey)))

	fmt.Println(lipgloss.NewStyle().MarginLeft(2).Render(
		labelStyle.Render("Status:") + " " + valueStyle.Render("Configured")))
}
