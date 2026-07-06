package cli

import (
	"errors"
	"fmt"

	"github.com/laborforge/cli/internal/tools"
	"github.com/spf13/cobra"
)

func (c *CLI) newConfigCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "config",
		Short: "Manage LaborForge API keys and configuration",
		Long: `Manage API keys and configuration for LaborForge.

Configuration is stored in config/api_keys.yaml and can be imported
into the running LaborForge stack for secure storage.`,
	}

	// Add subcommands
	cmd.AddCommand(c.newConfigListCommand())
	cmd.AddCommand(c.newConfigSetCommand())
	cmd.AddCommand(c.newConfigGetCommand())
	cmd.AddCommand(c.newConfigValidateCommand())
	cmd.AddCommand(c.newConfigImportCommand())
	cmd.AddCommand(c.newConfigShowCommand())

	return cmd
}

func (c *CLI) newConfigListCommand() *cobra.Command {
	var showKeys bool

	cmd := &cobra.Command{
		Use:   "list",
		Short: "List all API providers and their key status",
		RunE: func(cmd *cobra.Command, args []string) error {
			registry := tools.Global()
			result, err := registry.Execute("config_list_providers", map[string]any{
				"show_keys": showKeys,
			})
			if err != nil {
				return err
			}
			fmt.Print(result.Message)
			return nil
		},
	}

	cmd.Flags().BoolVar(&showKeys, "show-keys", false, "Show key prefixes for identification")

	return cmd
}

func (c *CLI) newConfigSetCommand() *cobra.Command {
	var ecosystem string

	cmd := &cobra.Command{
		Use:   "set <provider> <api-key>",
		Short: "Set an API key for a provider",
		Args:  cobra.ExactArgs(2),
		RunE: func(cmd *cobra.Command, args []string) error {
			registry := tools.Global()
			result, err := registry.Execute("config_set_api_key", map[string]any{
				"provider":  args[0],
				"api_key":   args[1],
				"ecosystem": ecosystem,
			})
			if err != nil {
				return err
			}
			if !result.Success {
				return errors.New(result.Error)
			}
			fmt.Println(result.Message)
			return nil
		},
	}

	cmd.Flags().StringVar(&ecosystem, "ecosystem", "", "Set key for specific ecosystem")

	return cmd
}

func (c *CLI) newConfigGetCommand() *cobra.Command {
	var ecosystem string
	var showFull bool

	cmd := &cobra.Command{
		Use:   "get <provider>",
		Short: "Get an API key for a provider",
		Args:  cobra.ExactArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			registry := tools.Global()
			result, err := registry.Execute("config_get_api_key", map[string]any{
				"provider":  args[0],
				"ecosystem": ecosystem,
				"show_full": showFull,
			})
			if err != nil {
				return err
			}
			fmt.Println(result.Message)
			return nil
		},
	}

	cmd.Flags().StringVar(&ecosystem, "ecosystem", "", "Check ecosystem-specific key first")
	cmd.Flags().BoolVar(&showFull, "show-full", false, "Show full key (not masked)")

	return cmd
}

func (c *CLI) newConfigValidateCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "validate <provider>",
		Short: "Validate an API key against the provider",
		Args:  cobra.ExactArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			registry := tools.Global()
			result, err := registry.Execute("config_validate_api_key", map[string]any{
				"provider": args[0],
			})
			if err != nil {
				return err
			}
			if !result.Success {
				return errors.New(result.Error)
			}
			fmt.Println(result.Message)
			return nil
		},
	}

	return cmd
}

func (c *CLI) newConfigImportCommand() *cobra.Command {
	var ecosystem string

	cmd := &cobra.Command{
		Use:   "import",
		Short: "Import API keys into the running LaborForge stack",
		RunE: func(cmd *cobra.Command, args []string) error {
			registry := tools.Global()
			result, err := registry.Execute("config_import_keys", map[string]any{
				"ecosystem": ecosystem,
			})
			if err != nil {
				return err
			}
			if !result.Success {
				return errors.New(result.Error)
			}
			fmt.Println(result.Message)
			return nil
		},
	}

	cmd.Flags().StringVar(&ecosystem, "ecosystem", "", "Import keys for specific ecosystem only")

	return cmd
}

func (c *CLI) newConfigShowCommand() *cobra.Command {
	var section string

	cmd := &cobra.Command{
		Use:   "show",
		Short: "Display the current configuration",
		RunE: func(cmd *cobra.Command, args []string) error {
			registry := tools.Global()
			result, err := registry.Execute("config_show", map[string]any{
				"section": section,
			})
			if err != nil {
				return err
			}
			fmt.Print(result.Message)
			return nil
		},
	}

	cmd.Flags().StringVar(&section, "section", "all", "Section to show: global, ecosystems, seed_policy, or all")

	return cmd
}
