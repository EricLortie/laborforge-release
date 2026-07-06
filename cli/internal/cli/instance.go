package cli

import (
	"fmt"
	"net/http"
	"sort"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/compose"
	"github.com/laborforge/cli/internal/instance"
	"github.com/laborforge/cli/internal/tools/lifecycle"
	"github.com/laborforge/cli/internal/ui"
	"github.com/spf13/cobra"
)

// newInstanceCommand registers `lf instance` — manage multiple concurrent local
// stacks. Each named instance is an isolated docker compose project on a uniform
// host-port offset (index * 1000), so a second stack runs alongside the primary
// dev stack without colliding on containers, ports, volumes, or networks.
//
// Every operation runs through compose.Context with the instance's own project
// name (-p laborforge-<name>), so it is isolated by construction and can never
// touch the primary "dev" stack — the safety property that makes this safe to
// run next to live work.
func (c *CLI) newInstanceCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:     "instance",
		Aliases: []string{"inst", "stack"},
		Short:   "Manage additional concurrent local stacks (isolated by port offset)",
		Long: `Spin up and manage additional local LaborForge stacks alongside the primary
dev stack. Each instance gets its own compose project (laborforge-<name>), its
own host-port offset (index * 1000 — e.g. api 18000 for the first secondary),
and its own database/redis/chroma volumes. The primary "dev" stack is untouched.

Typical flow:
  lf instance create scratch          # register a second stack
  lf instance up scratch              # bring it up on offset ports + seed (ollama)
  # ... reachable at http://localhost:18000 ...
  lf instance down scratch            # stop it
  lf instance rm scratch              # forget it (and tear down)`,
		SilenceUsage: true,
	}
	cmd.AddCommand(
		c.newInstanceListCommand(),
		c.newInstanceCreateCommand(),
		c.newInstanceRemoveCommand(),
		c.newInstanceEnvCommand(),
		c.newInstanceUpCommand(),
		c.newInstanceDownCommand(),
	)
	return cmd
}

func (c *CLI) newInstanceListCommand() *cobra.Command {
	return &cobra.Command{
		Use:     "ls",
		Aliases: []string{"list"},
		Short:   "List local instances and their ports",
		RunE: func(cmd *cobra.Command, args []string) error {
			reg, err := instance.Open()
			if err != nil {
				return err
			}
			root := composeRoot()
			rows := []*instance.Instance{instance.Default(root)}
			rows = append(rows, reg.List()...)

			fmt.Printf("%-14s %-22s %-10s %-8s %s\n", "NAME", "PROJECT", "API PORT", "OFFSET", "STATUS")
			for _, in := range rows {
				status := containerStatus(in.ContainerName("api"))
				fmt.Printf("%-14s %-22s %-10d %-8d %s\n",
					in.Name, in.ProjectName(), in.APIPort(), in.PortOffset(), status)
			}
			return nil
		},
	}
}

func (c *CLI) newInstanceCreateCommand() *cobra.Command {
	return &cobra.Command{
		Use:   "create <name>",
		Short: "Register a new secondary instance (allocates the next port offset)",
		Args:  cobra.ExactArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			reg, err := instance.Open()
			if err != nil {
				return err
			}
			in, err := reg.Create(args[0], composeRoot())
			if err != nil {
				return err
			}
			fmt.Println(ui.SuccessMessage(fmt.Sprintf(
				"Created instance %q (project %s, api port %d, offset %d).",
				in.Name, in.ProjectName(), in.APIPort(), in.PortOffset())))
			fmt.Printf("Bring it up with:  lf instance up %s\n", in.Name)
			return nil
		},
	}
}

func (c *CLI) newInstanceRemoveCommand() *cobra.Command {
	var keep bool
	cmd := &cobra.Command{
		Use:     "rm <name>",
		Aliases: []string{"remove"},
		Short:   "Tear down and forget a secondary instance",
		Args:    cobra.ExactArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			reg, err := instance.Open()
			if err != nil {
				return err
			}
			in, ok := reg.Get(args[0])
			if !ok {
				return fmt.Errorf("unknown instance %q", args[0])
			}
			if !keep {
				if err := composeDown(in, true); err != nil {
					fmt.Println(ui.WarningMessage(fmt.Sprintf("compose down failed (continuing): %v", err)))
				}
			}
			if err := reg.Remove(in.Name); err != nil {
				return err
			}
			fmt.Println(ui.SuccessMessage(fmt.Sprintf("Removed instance %q.", in.Name)))
			return nil
		},
	}
	cmd.Flags().BoolVar(&keep, "keep-volumes", false, "do not tear down containers/volumes, just forget the instance")
	return cmd
}

func (c *CLI) newInstanceEnvCommand() *cobra.Command {
	return &cobra.Command{
		Use:   "env <name>",
		Short: "Print the compose env overrides (port offsets, BASE_URL) for an instance",
		Args:  cobra.ExactArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			reg, err := instance.Open()
			if err != nil {
				return err
			}
			in, err := reg.Resolve(args[0], composeRoot())
			if err != nil {
				return err
			}
			composeFile, err := composeFilePath()
			if err != nil {
				return err
			}
			env, err := in.ComposeEnv(composeFile)
			if err != nil {
				return err
			}
			keys := make([]string, 0, len(env))
			for k := range env {
				keys = append(keys, k)
			}
			sort.Strings(keys)
			for _, k := range keys {
				v := env[k]
				if k == "INTERNAL_SERVICE_JWT_SECRET" {
					v = "<generated>"
				}
				fmt.Printf("%s=%s\n", k, v)
			}
			return nil
		},
	}
}

func (c *CLI) newInstanceUpCommand() *cobra.Command {
	var profileStr, textModel string
	var noSeed, federated bool
	cmd := &cobra.Command{
		Use:   "up <name>",
		Short: "Bring a secondary instance up on its offset ports (compose up + migrate + seed)",
		Args:  cobra.ExactArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			return c.instanceUp(args[0], profileStr, textModel, noSeed, federated)
		},
	}
	cmd.Flags().StringVar(&profileStr, "profile", "local_ollama", "reset profile to seed with (default: local_ollama)")
	cmd.Flags().StringVar(&textModel, "text-model", "", "override the local Ollama text model (empty = profile/overlay default)")
	cmd.Flags().BoolVar(&noSeed, "no-seed", false, "bring containers up and migrate, but skip seeding")
	cmd.Flags().BoolVar(&federated, "federated", false, "enable federation (mcp-federation + federation identity) so this stack can peer with other instances")
	return cmd
}

func (c *CLI) newInstanceDownCommand() *cobra.Command {
	var volumes bool
	cmd := &cobra.Command{
		Use:   "down <name>",
		Short: "Stop a secondary instance's containers",
		Args:  cobra.ExactArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			reg, err := instance.Open()
			if err != nil {
				return err
			}
			in, err := reg.Resolve(args[0], composeRoot())
			if err != nil {
				return err
			}
			if in.IsDefault() {
				return fmt.Errorf("refusing to down the primary 'dev' stack; use the normal stop/reset flow")
			}
			if err := composeDown(in, volumes); err != nil {
				return err
			}
			fmt.Println(ui.SuccessMessage(fmt.Sprintf("Instance %q stopped.", in.Name)))
			return nil
		},
	}
	cmd.Flags().BoolVar(&volumes, "volumes", false, "also remove the instance's data volumes (destructive)")
	return cmd
}

// instanceUp brings a secondary stack up: compose up its data + api services,
// wait for health, migrate, start the rest, then seed. Every step runs through
// the instance's compose.Context (-p laborforge-<name>), so it is isolated from
// the primary stack by construction.
func (c *CLI) instanceUp(name, profileStr, textModel string, noSeed, federated bool) error {
	reg, err := instance.Open()
	if err != nil {
		return err
	}
	root := composeRoot()
	in, err := reg.Resolve(name, root)
	if err != nil {
		return err
	}
	if in.IsDefault() {
		return fmt.Errorf("refusing to manage the primary 'dev' stack here; use `lf reset`")
	}
	composeFile, err := composeFilePath()
	if err != nil {
		return err
	}

	profile, err := lifecycle.ParseProfile(profileStr)
	if err != nil {
		return err
	}
	opts := lifecycle.GetProfileOptions(profile)
	if textModel != "" {
		opts.LocalTextModel = textModel
	}
	if federated {
		// Turn federation on: mcp-federation joins the service set, and
		// SKIP_FEDERATION stays unset so the seeder writes the federation
		// identity + settings this stack needs to peer with others.
		opts.SkipFederation = false
	}

	// Host Ollama reachability + models-pulled pre-flight before any work.
	if opts.UseLocalModels {
		fmt.Println("→ local models pre-flight (host Ollama)...")
		if err := lifecycle.CheckLocalModelsPreflight(opts.LocalRequiredModels()); err != nil {
			return err
		}
		if w := lifecycle.OllamaConcurrencyWarning(); w != "" {
			fmt.Printf("⚠ %s\n", w)
		}
	}

	// Compose-interpolation env: port offsets + BASE_URL + per-instance secret,
	// plus the profile's LABORFORGE_ENV so the seeder picks the matching MCP set.
	cenv, err := in.ComposeEnv(composeFile)
	if err != nil {
		return err
	}
	labenv := laborforgeEnvForProfile(profile)
	if federated {
		// The minimal MCP env profile doesn't seed the federation MCP instance;
		// admin_only does (and stays lean). Use it so federation is fully wired.
		labenv = "admin_only"
	}
	if labenv != "" {
		cenv["LABORFORGE_ENV"] = labenv
	}

	ctx, err := compose.NewInstanceContext(root, compose.EnvDev, in.ProjectName(), cenv)
	if err != nil {
		return err
	}

	fmt.Printf("Bringing up instance %q (project %s, api %s)\n", in.Name, in.ProjectName(), in.APIBaseURL())

	// 1. Data services.
	fmt.Println("→ starting postgres / redis / chroma...")
	if err := ctx.Up(true, "postgres", "redis", "chroma"); err != nil {
		return fmt.Errorf("starting data services: %w", err)
	}
	if !waitExecOK(ctx, 60, "postgres", "pg_isready", "-U", "postgres", "-d", "app_db") {
		return fmt.Errorf("postgres did not become ready")
	}

	// 2. API, then wait for health on the instance's offset port.
	fmt.Println("→ starting api...")
	if err := ctx.Up(true, "api"); err != nil {
		return fmt.Errorf("starting api: %w", err)
	}
	if !waitHTTPOK(in.APIHealthURL(), 180) {
		return fmt.Errorf("api did not become healthy at %s", in.APIHealthURL())
	}

	// 3. Migrate this instance's database.
	fmt.Println("→ migrating database (alembic upgrade head)...")
	if err := ctx.Exec("api", "alembic", "upgrade", "head"); err != nil {
		return fmt.Errorf("migrations failed: %w", err)
	}

	// 4. Workers + MCP servers for the selected profile (best-effort: an MCP
	//    container failing shouldn't abort the whole bring-up).
	rest := append([]string{"frontend", "worker", "worker-low", "celery-beat"}, lifecycle.MCPServersToStart(opts)...)
	fmt.Println("→ starting workers + MCP servers...")
	if err := ctx.Up(true, rest...); err != nil {
		fmt.Println(ui.WarningMessage(fmt.Sprintf("some non-core services failed to start (continuing): %v", err)))
	}

	// 5. Seed.
	if !noSeed {
		fmt.Println("→ seeding (this can take a few minutes)...")
		seedEnv := opts.GetEnvVars()
		if labenv != "" {
			seedEnv["LABORFORGE_ENV"] = labenv
		}
		if err := ctx.ExecWithEnv("api", seedEnv, "python", "-u", "scripts/seed/run_seed.py"); err != nil {
			return fmt.Errorf("seed failed: %w", err)
		}
	}

	fmt.Println(ui.SuccessMessage(fmt.Sprintf("Instance %q is up — API %s, frontend http://localhost:%d",
		in.Name, in.APIBaseURL(), in.FrontendPort())))
	return nil
}

// laborforgeEnvForProfile mirrors the lean-profile LABORFORGE_ENV mapping in
// lifecycle.envOverridesForProfile (which is unexported) for the profiles the
// instance command supports. Empty = leave the compose default.
func laborforgeEnvForProfile(p lifecycle.ResetProfile) string {
	switch p {
	case lifecycle.ProfileMinimal,
		lifecycle.ArchetypeLocalOllama:
		return "minimal"
	}
	return ""
}

// composeDown stops an instance via its own compose project (-p isolated).
func composeDown(in *instance.Instance, volumes bool) error {
	ctx, err := compose.NewInstanceContext(composeRoot(), compose.EnvDev, in.ProjectName(), nil)
	if err != nil {
		return err
	}
	return ctx.Down(volumes)
}

// composeRoot resolves the project root for compose operations (empty on
// failure lets NewContext re-resolve / surface the error later).
func composeRoot() string {
	ctx, err := compose.NewContext("", compose.EnvDev)
	if err != nil {
		return ""
	}
	return ctx.ProjectRoot
}

// composeFilePath resolves the dev compose file path (for LF_PORT_ parsing).
func composeFilePath() (string, error) {
	ctx, err := compose.NewContext("", compose.EnvDev)
	if err != nil {
		return "", err
	}
	return ctx.ComposeFile, nil
}

// waitExecOK polls a container command until it exits 0 or the timeout elapses.
func waitExecOK(ctx *compose.Context, timeoutSeconds int, service string, command ...string) bool {
	for i := 0; i < timeoutSeconds; i++ {
		if _, _, err := ctx.ExecCapture(service, command...); err == nil {
			return true
		}
		time.Sleep(time.Second)
	}
	return false
}

// waitHTTPOK polls url until it returns 2xx/503 (api up but degraded counts as
// "running") or the timeout elapses.
func waitHTTPOK(url string, timeoutSeconds int) bool {
	client := &http.Client{Timeout: 3 * time.Second}
	for i := 0; i < timeoutSeconds; i++ {
		resp, err := client.Get(url)
		if err == nil {
			resp.Body.Close()
			if resp.StatusCode == http.StatusOK || resp.StatusCode == http.StatusServiceUnavailable {
				return true
			}
		}
		time.Sleep(time.Second)
	}
	return false
}

// containerStatus returns a short running/stopped label for a container name.
func containerStatus(container string) string {
	out, err := executil.Command("docker", "inspect", "--format", "{{.State.Status}}", container).Output()
	if err != nil {
		return "—"
	}
	return strings.TrimSpace(string(out))
}
