package cli

import (
	"fmt"

	"github.com/laborforge/cli/internal/tools"
	"github.com/spf13/cobra"
)

func (c *CLI) newHealthCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "health",
		Short: "Check LaborForge service health",
		RunE: func(cmd *cobra.Command, args []string) error {
			verbose, _ := cmd.Flags().GetBool("verbose")
			return c.runHealth(verbose)
		},
	}

	cmd.Flags().BoolP("verbose", "v", false, "Show detailed health information")

	return cmd
}

// runHealth executes the health check
func (c *CLI) runHealth(verbose bool) error {
	registry := tools.Global()
	result, err := registry.Execute("health", map[string]any{
		"verbose": verbose,
	})
	if err != nil {
		return err
	}
	fmt.Print(result.Message)
	return nil
}
