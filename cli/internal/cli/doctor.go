package cli

import (
	"fmt"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/compose"
	"github.com/laborforge/cli/internal/tools"
	"github.com/spf13/cobra"
)

func (c *CLI) newDoctorCommand() *cobra.Command {
	var repairRLSRoles bool

	cmd := &cobra.Command{
		Use:   "doctor",
		Short: "Check system prerequisites and diagnose issues",
		Long: `Doctor performs a comprehensive check of your system to ensure
all prerequisites are met for running LaborForge.

Checks include:
  - Docker installation and daemon status
  - Docker Compose availability
  - Container status
  - API and Frontend health
  - Configuration files
  - Postgres RLS role separation (laborforge_app, laborforge_admin)

Use --repair-rls-roles to re-run the Postgres init script on an existing
database volume. Safe to run multiple times — idempotent. Needed only when
the initdb script didn't execute (e.g., volume predates role separation).`,
		RunE: func(cmd *cobra.Command, args []string) error {
			if repairRLSRoles {
				return runRepairRLSRoles()
			}
			return c.runDoctor()
		},
	}

	cmd.Flags().BoolVar(
		&repairRLSRoles, "repair-rls-roles", false,
		"Re-run the RLS-role init script against the running postgres container",
	)

	return cmd
}

// runDoctor executes the doctor diagnostic
func (c *CLI) runDoctor() error {
	registry := tools.Global()
	result, err := registry.Execute("doctor", nil)
	if err != nil {
		return err
	}
	fmt.Print(result.Message)
	return nil
}

// runRepairRLSRoles copies the initdb script into the running postgres
// container and executes it against app_db. The script is idempotent (DO blocks
// with IF NOT EXISTS) so repeat invocations are safe.
//
// This exists to fix the common case of a Postgres volume created before role
// separation was introduced — on fresh volumes, the initdb script runs
// automatically via /docker-entrypoint-initdb.d. See docker/initdb/01-rls-roles.sh.
func runRepairRLSRoles() error {
	pgContainer := compose.DefaultContainerName("postgres")
	fmt.Printf("Repairing RLS roles in %s...\n", pgContainer)

	// Check container is up.
	check := executil.Command("docker", "inspect", "--format", "{{.State.Status}}",
		pgContainer)
	out, err := check.Output()
	if err != nil || !strings.Contains(string(out), "running") {
		return fmt.Errorf(
			"postgres container is not running; start the stack first " +
				"(docker compose -f docker/docker-compose.dev.yml up -d postgres)",
		)
	}

	// Copy the init script into the container.
	cp := executil.Command("docker", "cp",
		"docker/initdb/01-rls-roles.sh",
		pgContainer+":/tmp/01-rls-roles.sh",
	)
	cp.Stderr = nil
	if err := cp.Run(); err != nil {
		return fmt.Errorf(
			"failed to copy docker/initdb/01-rls-roles.sh into container: %w\n"+
				"(are you running `lf doctor --repair-rls-roles` from the repo root?)",
			err,
		)
	}

	// Execute it. The script reads POSTGRES_USER + POSTGRES_DB from the
	// container env; it sources role creds from LABORFORGE_APP_* / _ADMIN_*
	// which the compose file injects.
	run := executil.Command("docker", "exec", pgContainer,
		"bash", "/tmp/01-rls-roles.sh",
	)
	output, err := run.CombinedOutput()
	fmt.Print(string(output))
	if err != nil {
		return fmt.Errorf("init script failed: %w", err)
	}
	fmt.Println("\n✓ RLS roles repaired.")
	return nil
}
