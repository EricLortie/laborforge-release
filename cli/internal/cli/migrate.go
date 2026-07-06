package cli

import (
	"fmt"

	"github.com/laborforge/cli/internal/tools"
	"github.com/spf13/cobra"
)

func (c *CLI) newMigrateCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "migrate",
		Short: "Run database migrations",
		Long: `Run Alembic database migrations for LaborForge.

By default, ` + "`lf migrate`" + ` uses the safe-upgrade flow:
  1. Skip everything if the DB is already at head.
  2. Stop worker / worker-low / celery-beat (so their long-lived
     transactions don't block ACCESS EXCLUSIVE locks on DROP TABLE
     / ALTER TABLE).
  3. Terminate remaining laborforge_app connections via
     pg_terminate_backend (the api's pool reconnects on demand).
  4. Run ` + "`alembic upgrade head`" + ` against the api container.
  5. Restart the stopped services.

Pass --raw to skip the orchestration and run alembic directly --
useful when the stack was just started and no transactions are
holding locks (the install / post-reset paths use --raw internally).

Examples:
  lf migrate                    # Safe upgrade to head
  lf migrate --raw              # Plain alembic upgrade head (no stop/start)
  lf migrate --status           # Show current migration status
  lf migrate --revision abc123  # Safe upgrade to a specific revision
  lf migrate --down             # Downgrade by one revision (no orchestration)
  lf migrate --down -r base     # Downgrade to base (empty database)
  lf migrate --history          # Show migration history`,
		RunE: func(cmd *cobra.Command, args []string) error {
			status, _ := cmd.Flags().GetBool("status")
			history, _ := cmd.Flags().GetBool("history")
			down, _ := cmd.Flags().GetBool("down")
			raw, _ := cmd.Flags().GetBool("raw")
			revision, _ := cmd.Flags().GetString("revision")

			if status {
				return c.runMigrationStatus()
			}
			if history {
				return c.runMigration("history", "")
			}
			if down {
				// Downgrades don't need the safe orchestration -- they
				// don't typically take ACCESS EXCLUSIVE locks (the
				// usual shape is CREATE INDEX / column re-add).
				return c.runMigration("downgrade", revision)
			}
			if raw {
				return c.runMigration("upgrade", revision)
			}
			return c.runMigration("safe_upgrade", revision)
		},
	}

	cmd.Flags().BoolP("status", "s", false, "Show current migration status")
	cmd.Flags().BoolP("history", "H", false, "Show migration history")
	cmd.Flags().BoolP("down", "d", false, "Downgrade instead of upgrade")
	cmd.Flags().Bool("raw", false,
		"Skip safe-upgrade orchestration (stop/terminate/start); run alembic directly")
	cmd.Flags().StringP("revision", "r", "", "Target revision (default: head for upgrade, -1 for downgrade)")

	return cmd
}

// runMigration executes the migration tool
func (c *CLI) runMigration(action, revision string) error {
	registry := tools.Global()
	result, err := registry.Execute("db_migrate", map[string]any{
		"action":   action,
		"revision": revision,
	})
	if err != nil {
		return err
	}
	if !result.Success {
		return fmt.Errorf("migration failed: %s", result.Error)
	}
	fmt.Println(result.Message)
	return nil
}

// runMigrationStatus shows detailed migration status
func (c *CLI) runMigrationStatus() error {
	registry := tools.Global()
	result, err := registry.Execute("db_migration_status", map[string]any{})
	if err != nil {
		return err
	}
	fmt.Print(result.Message)
	return nil
}
