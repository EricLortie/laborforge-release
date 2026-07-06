package cli

import (
	"github.com/laborforge/cli/internal/app"
	"github.com/spf13/cobra"
)

func (c *CLI) newUpgradeCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "upgrade",
		Short: "Upgrade LaborForge to a new version",
		Long: `Upgrade LaborForge to a specified version or the latest available.

This command will:
  1. Check for available updates
  2. Download new container images
  3. Apply database migrations
  4. Restart services with new versions`,
		RunE: func(cmd *cobra.Command, args []string) error {
			version, _ := cmd.Flags().GetString("version")
			return app.Upgrade(version)
		},
	}

	cmd.Flags().String("version", "latest", "Version to upgrade to")

	return cmd
}
