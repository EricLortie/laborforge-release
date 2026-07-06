package cli

import (
	"fmt"

	"github.com/laborforge/cli/internal/tools"
	"github.com/spf13/cobra"
)

func (c *CLI) newSimulationCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "simulation",
		Short: "Run platform simulations for resilience testing",
		Long: `Run platform simulations across all categories to test resilience.

Categories:
  federation       - Federated instance discovery, A2A, trust enforcement
  providers        - LLM failover, rate limiting, circuit breakers
  degradation      - Failure cascades and recovery
  isolation        - Multi-tenant data isolation
  mcp              - MCP server lifecycle and reliability
  infrastructure   - Redis, database, Celery failures
  workflow         - Workflow execution, checkpointing, routing
  memory           - Embedding, namespace isolation, consolidation
  conversation     - Tool loops, streaming, checkpoints
  security         - Cascading config, ecosystem isolation, permissions
  rag              - Vector search, cross-ecosystem, relevance
  social           - Room visibility, posts, reactions, agent participation

Use subcommands to run, list, or check status of simulations.`,
		RunE: func(cmd *cobra.Command, args []string) error {
			// Default behavior: show help
			return cmd.Help()
		},
	}

	// Add subcommands
	cmd.AddCommand(c.newSimulationRunCommand())
	cmd.AddCommand(c.newSimulationListCommand())
	cmd.AddCommand(c.newSimulationStatusCommand())
	cmd.AddCommand(c.newSimulationHistoryCommand())

	return cmd
}

func (c *CLI) newSimulationRunCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "run",
		Short: "Run simulations",
		Long:  `Run platform simulations. Use --category to run a specific category, or --all for everything.`,
		RunE: func(cmd *cobra.Command, args []string) error {
			category, _ := cmd.Flags().GetString("category")
			scenario, _ := cmd.Flags().GetString("scenario")
			all, _ := cmd.Flags().GetBool("all")
			save, _ := cmd.Flags().GetBool("save")
			jsonOutput, _ := cmd.Flags().GetBool("json")

			return c.runSimulationRun(category, scenario, all, save, jsonOutput)
		},
	}

	cmd.Flags().StringP("category", "c", "", "Specific category to run (federation, providers, degradation, isolation, mcp, infrastructure, workflow, memory, conversation, security, rag, social)")
	cmd.Flags().StringP("scenario", "s", "", "Specific scenario(s) to run, comma-separated")
	cmd.Flags().BoolP("all", "a", false, "Run all categories")
	cmd.Flags().Bool("save", true, "Save results to disk for health tracking")
	cmd.Flags().BoolP("json", "j", false, "Return raw JSON results")

	return cmd
}

func (c *CLI) newSimulationListCommand() *cobra.Command {
	return &cobra.Command{
		Use:   "list",
		Short: "List available simulations",
		RunE: func(cmd *cobra.Command, args []string) error {
			return c.runSimulationList()
		},
	}
}

func (c *CLI) newSimulationStatusCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "status",
		Short: "Get simulation health status",
		RunE: func(cmd *cobra.Command, args []string) error {
			jsonOutput, _ := cmd.Flags().GetBool("json")
			return c.runSimulationStatus(jsonOutput)
		},
	}

	cmd.Flags().BoolP("json", "j", false, "Return raw JSON")

	return cmd
}

func (c *CLI) newSimulationHistoryCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "history",
		Short: "View simulation run history",
		RunE: func(cmd *cobra.Command, args []string) error {
			limit, _ := cmd.Flags().GetInt("limit")
			jsonOutput, _ := cmd.Flags().GetBool("json")
			return c.runSimulationHistory(limit, jsonOutput)
		},
	}

	cmd.Flags().IntP("limit", "n", 10, "Number of runs to show")
	cmd.Flags().BoolP("json", "j", false, "Return raw JSON")

	return cmd
}

// runSimulationRun executes simulation run
func (c *CLI) runSimulationRun(category, scenario string, all, save, jsonOutput bool) error {
	registry := tools.Global()

	args := map[string]any{
		"save":        save,
		"json_output": jsonOutput,
	}

	if category != "" {
		args["category"] = category
	}
	if scenario != "" {
		args["scenario"] = scenario
	}
	if all {
		args["all"] = true
	}

	result, err := registry.Execute("simulation_run", args)
	if err != nil {
		return err
	}
	fmt.Print(result.Message)
	if result.Data != nil {
		if output, ok := result.Data.(map[string]any)["output"].(string); ok {
			fmt.Println(output)
		}
	}
	return nil
}

// runSimulationList lists available simulations
func (c *CLI) runSimulationList() error {
	registry := tools.Global()
	result, err := registry.Execute("simulation_list", nil)
	if err != nil {
		return err
	}
	fmt.Print(result.Message)
	if result.Data != nil {
		if output, ok := result.Data.(map[string]any)["output"].(string); ok {
			fmt.Println(output)
		}
	}
	return nil
}

// runSimulationStatus gets simulation health status
func (c *CLI) runSimulationStatus(jsonOutput bool) error {
	registry := tools.Global()
	result, err := registry.Execute("simulation_status", map[string]any{
		"json_output": jsonOutput,
	})
	if err != nil {
		return err
	}
	fmt.Print(result.Message)
	if result.Data != nil {
		if output, ok := result.Data.(map[string]any)["output"].(string); ok {
			fmt.Println(output)
		}
	}
	return nil
}

// runSimulationHistory shows simulation run history
func (c *CLI) runSimulationHistory(limit int, jsonOutput bool) error {
	registry := tools.Global()
	result, err := registry.Execute("simulation_history", map[string]any{
		"limit":       float64(limit),
		"json_output": jsonOutput,
	})
	if err != nil {
		return err
	}
	fmt.Print(result.Message)
	if result.Data != nil {
		if output, ok := result.Data.(map[string]any)["output"].(string); ok {
			fmt.Println(output)
		}
	}
	return nil
}
