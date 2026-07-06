package cli

import (
	"fmt"

	"github.com/laborforge/cli/internal/ui"
	"github.com/spf13/cobra"
)

func (c *CLI) newVersionCommand() *cobra.Command {
	return &cobra.Command{
		Use:   "version",
		Short: "Print version information",
		Run: func(cmd *cobra.Command, args []string) {
			fmt.Println(ui.Banner(c.buildInfo.Version))
			fmt.Println()

			info := ui.KeyValueAligned([][]string{
				{"Version", c.buildInfo.Version},
				{"Commit", c.buildInfo.Commit},
				{"Built", c.buildInfo.Date},
			}, 10)
			fmt.Println(info)
		},
	}
}
