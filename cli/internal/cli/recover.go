package cli

import (
	"github.com/laborforge/cli/internal/app"
	"github.com/spf13/cobra"
)

func (c *CLI) newRecoverCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "recover",
		Short: "Retry failed LLM-dependent seeding tasks",
		Long: `Retry LLM-dependent seeding tasks that were skipped during a previous
reset due to credit exhaustion or provider errors.

This command will:
  1. Check if there are skipped steps from a previous seed run
  2. Verify LLM availability before retrying
  3. Run the skipped operations (branding, avatars, bootstrap)

Use this after fixing your LLM provider credits or configuration.

Examples:
  laborforge recover                    # Retry all skipped steps
  laborforge recover --branding-only    # Only retry branding generation
  laborforge recover --avatars-only     # Only retry avatar generation
  laborforge recover --bootstrap-only   # Only retry bootstrap conversations
  laborforge recover --verbose          # Show detailed output`,
		RunE: func(cmd *cobra.Command, args []string) error {
			brandingOnly, _ := cmd.Flags().GetBool("branding-only")
			avatarsOnly, _ := cmd.Flags().GetBool("avatars-only")
			bootstrapOnly, _ := cmd.Flags().GetBool("bootstrap-only")
			forceCheck, _ := cmd.Flags().GetBool("force-check")
			verbose, _ := cmd.Flags().GetBool("verbose")

			return app.Recover(brandingOnly, avatarsOnly, bootstrapOnly, forceCheck, verbose)
		},
	}

	cmd.Flags().Bool("branding-only", false, "Only retry ecosystem branding generation")
	cmd.Flags().Bool("avatars-only", false, "Only retry agent avatar generation")
	cmd.Flags().Bool("bootstrap-only", false, "Only retry bootstrap conversations")
	cmd.Flags().Bool("force-check", true, "Force LLM health check before retrying")
	cmd.Flags().BoolP("verbose", "v", false, "Show detailed output")

	return cmd
}
