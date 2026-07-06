package cli

import (
	"github.com/laborforge/cli/internal/app"
	"github.com/spf13/cobra"
)

func (c *CLI) newBackupCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "backup",
		Short: "Backup LaborForge data",
		Long: `Create a backup of LaborForge data including:
  - Database contents
  - Configuration files
  - Uploaded files and assets
  - Vector store data

The backup is saved as a compressed archive.`,
		RunE: func(cmd *cobra.Command, args []string) error {
			output, _ := cmd.Flags().GetString("output")
			return app.Backup(output)
		},
	}

	cmd.Flags().StringP("output", "o", "laborforge-backup.tar.gz", "Output file path")

	return cmd
}

func (c *CLI) newUninstallCommand() *cobra.Command {
	return &cobra.Command{
		Use:   "uninstall",
		Short: "Uninstall LaborForge",
		Long: `Remove LaborForge installation including:
  - Stop and remove containers
  - Remove Docker images
  - Clean up volumes (optional)

WARNING: This may result in data loss. Create a backup first.`,
		RunE: func(cmd *cobra.Command, args []string) error {
			return app.Uninstall()
		},
	}
}
