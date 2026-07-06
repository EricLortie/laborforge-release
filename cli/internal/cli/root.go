package cli

import (
	"github.com/laborforge/cli/internal/app"
	"github.com/laborforge/cli/internal/setup"
	"github.com/spf13/cobra"
)

func (c *CLI) newRootCommand() *cobra.Command {
	var chatMode bool

	cmd := &cobra.Command{
		Use:   "laborforge",
		Short: "LaborForge CLI - Source-Available Autonomous AI Ecosystem",
		Long: `LaborForge CLI provides an interactive interface for installing,
configuring, and managing LaborForge across multiple environments.

Run without arguments to start interactive menu mode, or use --chat
for natural language mode. Commands are available for scripted/CI operations.`,
		SilenceUsage:  true,
		SilenceErrors: true,
		RunE: func(cmd *cobra.Command, args []string) error {
			// Check if first-run setup is needed
			if !setup.HasValidConfig() {
				if err := c.runSetupWizard(); err != nil {
					return err
				}
			}

			if chatMode {
				// Run chat-driven TUI
				return app.Run()
			}

			// Run menu-driven TUI (default - more accessible)
			return c.runMenuMode()
		},
	}

	cmd.Flags().BoolVar(&chatMode, "chat", false, "Start in chat mode (natural language interface)")

	return cmd
}
