package cli

import (
	"fmt"
	"os"
	"strconv"

	"github.com/laborforge/cli/internal/tools"
	"github.com/spf13/cobra"
)

// newMemoryCommand builds `lf memory ...` — a thin Cobra wrapper over the
// memory tools registered by modules/memory/purge.go. The tools are also
// reachable via `lf tools run memory_purge` and via `lf --chat`; this
// command exists to give ops a memorable entry point for the GDPR /
// compliance workflow.
func (c *CLI) newMemoryCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "memory",
		Short: "Memory-system operations (purge, purge-audit)",
		Long: `Memory-system operations for LaborForge.

Subcommands:
  purge          Cascading GDPR/CCPA purge of memory data for an entity.
                 Deletes agent_memories, memory_links, retrieval_metrics,
                 Redis cache entries, and notifies external memory providers.
                 Writes an immutable PurgeAudit row.

  purge-audit    List recent PurgeAudit rows (counts + metadata, never content).

All subcommands talk to the platform API via HTTP. They require a superuser
auth token; set LABORFORGE_API_TOKEN before running. The token is passed as
'Authorization: Bearer <token>'; credentials are never written to disk.`,
	}

	cmd.AddCommand(c.newMemoryPurgeCommand())
	cmd.AddCommand(c.newMemoryPurgeAuditCommand())
	return cmd
}

func (c *CLI) newMemoryPurgeCommand() *cobra.Command {
	var (
		entityType  string
		entityID    int
		ecosystemID int
		reason      string
		dryRun      bool
		token       string
	)

	cmd := &cobra.Command{
		Use:   "purge",
		Short: "Cascading memory purge for an entity",
		Long: `Delete memory data for a user, agent, or ecosystem across every store
it lives in. Produces a PurgeAudit row even on failure.

Examples:
  # Dry-run a GDPR deletion for user 123 in ecosystem 7:
  lf memory purge --entity-type user --entity-id 123 \\
                  --ecosystem-id 7 --reason gdpr_article_17 --dry-run

  # Real deletion:
  lf memory purge --entity-type user --entity-id 123 \\
                  --ecosystem-id 7 --reason gdpr_article_17

  # Cross-tenant (no ecosystem-id) — used when wiping an ecosystem itself:
  lf memory purge --entity-type ecosystem --entity-id 99 \\
                  --reason ecosystem_teardown
`,
		RunE: func(cmd *cobra.Command, args []string) error {
			if entityType == "" || entityID == 0 || reason == "" {
				return fmt.Errorf("--entity-type, --entity-id, and --reason are required")
			}
			params := map[string]any{
				"entity_type": entityType,
				"entity_id":   entityID,
				"reason":      reason,
				"dry_run":     dryRun,
			}
			if ecosystemID != 0 {
				params["ecosystem_id"] = ecosystemID
			}
			if token != "" {
				params["token"] = token
			}
			registry := tools.Global()
			result, err := registry.Execute("memory_purge", params)
			if err != nil {
				return err
			}
			fmt.Print(result.Message)
			if !result.Success {
				fmt.Fprintln(os.Stderr, result.Error)
				os.Exit(1)
			}
			return nil
		},
	}

	cmd.Flags().StringVar(&entityType, "entity-type", "", "user | agent | ecosystem (required)")
	cmd.Flags().IntVar(&entityID, "entity-id", 0, "Numeric ID of the entity (required)")
	cmd.Flags().IntVar(&ecosystemID, "ecosystem-id", 0, "Tenant scope (omit for cross-tenant purges)")
	cmd.Flags().StringVar(&reason, "reason", "", "Short reason; stored in PurgeAudit (required)")
	cmd.Flags().BoolVar(&dryRun, "dry-run", false, "Count deletions without actually deleting")
	cmd.Flags().StringVar(&token, "token", "", "Superuser API token (overrides LABORFORGE_API_TOKEN)")
	return cmd
}

func (c *CLI) newMemoryPurgeAuditCommand() *cobra.Command {
	var (
		ecosystemID int
		limit       int
		token       string
	)

	cmd := &cobra.Command{
		Use:   "purge-audit",
		Short: "List recent memory-purge audit rows",
		RunE: func(cmd *cobra.Command, args []string) error {
			params := map[string]any{
				"limit": limit,
			}
			if ecosystemID != 0 {
				params["ecosystem_id"] = ecosystemID
			}
			if token != "" {
				params["token"] = token
			}
			registry := tools.Global()
			result, err := registry.Execute("memory_purge_audit", params)
			if err != nil {
				return err
			}
			fmt.Print(result.Message)
			if !result.Success {
				fmt.Fprintln(os.Stderr, result.Error)
				os.Exit(1)
			}
			return nil
		},
	}

	cmd.Flags().IntVar(&ecosystemID, "ecosystem-id", 0, "Filter to a single ecosystem")
	cmd.Flags().IntVar(&limit, "limit", 100, "Max rows to return")
	cmd.Flags().StringVar(&token, "token", "", "Superuser API token (overrides LABORFORGE_API_TOKEN)")
	return cmd
}

// _ = strconv.Itoa used to keep imports stable when flags evolve
var _ = strconv.Itoa
