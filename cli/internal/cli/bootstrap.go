package cli

import (
	"context"
	"errors"
	"fmt"

	"github.com/laborforge/cli/internal/bootstrap"
	"github.com/laborforge/cli/internal/detect"
	"github.com/laborforge/cli/internal/ui"
	"github.com/spf13/cobra"
)

// newBootstrapCommand registers `lf bootstrap`: the "install half" of `lf detect`.
// Detect reports whether Docker is present; bootstrap prints the ordered steps
// to make the host Docker-capable when it is not. It is a dry run by default and
// does not mutate the host — see
// docs/plans/DESKTOP_APP_AND_DEPENDENCY_BOOTSTRAP.md.
func (c *CLI) newBootstrapCommand() *cobra.Command {
	var execute, assumeYes, force, launch bool

	cmd := &cobra.Command{
		Use:   "bootstrap",
		Short: "Plan or apply the host dependencies (Docker) needed to run LaborForge",
		Long: `Bootstrap inspects the host, runs a system-requirements preflight, and prints
the ordered steps to make it Docker-capable — the install counterpart to
'lf detect', which only reports.

By default it is a dry run. With --execute --yes it applies the plan: installs
Docker Desktop (winget) and starts the engine. It refuses to mutate a host that
already has Docker, refuses when the preflight reports a blocking issue (override
with --force), and on Windows must be run from an elevated shell. If a step
triggers a restart, re-run after rebooting — completed steps are skipped. Once
Docker is ready, --launch hands off to 'lf launch' to stand up the stack. See
docs/plans/DESKTOP_APP_AND_DEPENDENCY_BOOTSTRAP.md.`,
		RunE: func(cmd *cobra.Command, args []string) error {
			return c.runBootstrap(execute, assumeYes, force, launch)
		},
	}

	cmd.Flags().BoolVar(&execute, "execute", false, "Apply the plan instead of just printing it")
	cmd.Flags().BoolVar(&assumeYes, "yes", false, "Confirm host-mutating steps (required with --execute)")
	cmd.Flags().BoolVar(&force, "force", false, "Proceed even if the preflight reports a blocking issue")
	cmd.Flags().BoolVar(&launch, "launch", false, "Once Docker is ready, hand off to 'lf launch' to set up the stack")

	return cmd
}

func (c *CLI) runBootstrap(execute, assumeYes, force, launch bool) error {
	// DetectForLocalInstall (unlike DetectAll) populates Hardware, so we get the
	// platform and RAM the plan and the resource-weight note rely on.
	state := detect.NewDetector().DetectForLocalInstall()
	plan := bootstrap.BuildPlan(state)

	fmt.Println(ui.SectionHeader("Dependency Bootstrap Plan"))
	fmt.Printf("  Platform: %s/%s (resolved: %s)\n", state.Hardware.Platform, state.Hardware.Architecture, plan.OS)
	if ram := state.Hardware.TotalMemoryMB; ram > 0 {
		fmt.Printf("  Memory:   %.1f GB\n", float64(ram)/1024)
		if ram < 16384 {
			fmt.Println("  " + ui.WarningMessage("Under 16 GB: the full stack (~37 MCP containers) is heavy. v1 ships the full footprint; slimming is a planned future refinement."))
		}
	}
	fmt.Println()

	// System-requirements preflight, consulting the plan so elevation/winget are
	// only checked when the plan actually needs them.
	ctx := context.Background()
	pre := bootstrap.NewPreflighter().Run(ctx, state, plan)
	printPreflight(pre)

	if plan.AlreadyMet {
		fmt.Println(ui.SuccessMessage("Docker is installed, running, and Compose is available — nothing to do."))
		return c.handoffToLaunch(launch)
	}

	if plan.Blocked {
		fmt.Println(ui.WarningMessage(plan.Summary))
		fmt.Println()
	}

	for i, step := range plan.Steps {
		fmt.Printf("  %d. %s\n", i+1, step.Title)
		fmt.Printf("     %s\n", step.Detail)
		if tags := stepTags(step); tags != "" {
			fmt.Printf("     %s\n", tags)
		}
		fmt.Println()
	}

	fmt.Println(ui.SectionHeader("Summary"))
	fmt.Printf("  %s\n", plan.Summary)
	if plan.NeedsReboot() {
		fmt.Println("  Note: at least one step may require a restart; re-run after rebooting to resume.")
	}
	fmt.Println()

	if !execute {
		fmt.Println(ui.Tip("This was a dry run. Re-run with --execute --yes to apply (elevated shell on Windows)."))
		return nil
	}

	if !assumeYes {
		fmt.Println(ui.WarningMessage("--execute installs/starts host dependencies. Re-run with --yes to confirm."))
		return nil
	}

	if pre.Blocked && !force {
		fmt.Println(ui.ErrorMessage("Preflight reported a blocking issue (see [x] above). Fix it, or re-run with --force to override."))
		return fmt.Errorf("preflight blocked")
	}

	completed, err := c.applyBootstrap(plan)
	if err != nil {
		return err
	}
	if !completed {
		// Paused mid-flow (e.g. a reboot is pending); the resume hint was already
		// printed. Don't hand off to launch until Docker is actually ready.
		return nil
	}
	return c.handoffToLaunch(launch)
}

// handoffToLaunch either runs the interactive launcher (when --launch is set) or
// prints the next step. Called only once Docker is confirmed ready.
func (c *CLI) handoffToLaunch(launch bool) error {
	if launch {
		fmt.Println()
		fmt.Println(ui.SectionHeader("Launching LaborForge Setup"))
		return c.runLauncher()
	}
	fmt.Println(ui.Tip("Docker is ready. Run 'lf launch' to set up and start the stack (or re-run with --launch)."))
	return nil
}

// printPreflight renders the system-requirements report with pass/warn/block
// markers and remediation hints.
func printPreflight(pre *bootstrap.Preflight) {
	fmt.Println(ui.SectionHeader("System Requirements"))
	for _, ch := range pre.Checks {
		icon := "+"
		switch ch.Severity {
		case bootstrap.SevWarn:
			icon = "!"
		case bootstrap.SevBlock:
			icon = "x"
		}
		fmt.Printf("  [%s] %s: %s\n", icon, ch.Name, ch.Detail)
		if ch.Fix != "" && ch.Severity != bootstrap.SevPass {
			fmt.Printf("      -> %s\n", ch.Fix)
		}
	}
	fmt.Println()
}

// applyBootstrap runs the plan, skipping steps already completed in a prior run
// (resume after a reboot), and halting on the first failure or rebooting step.
// It reports completed=true only when every step finished and Docker is ready;
// a pending reboot returns completed=false so callers don't hand off early.
func (c *CLI) applyBootstrap(plan *bootstrap.Plan) (bool, error) {
	ctx := context.Background()
	resumePath, _ := bootstrap.DefaultResumePath()
	resume, err := bootstrap.LoadResume(resumePath)
	if err != nil {
		return false, fmt.Errorf("read resume marker: %w", err)
	}

	ex := bootstrap.NewExecutor()
	fmt.Println(ui.SectionHeader("Applying Bootstrap"))

	for _, step := range plan.Steps {
		if resume.IsDone(step.ID) {
			fmt.Printf("  [skip] %s (already completed)\n", step.Title)
			continue
		}

		fmt.Printf("  [run]  %s ...\n", step.Title)
		if err := ex.Do(ctx, plan.OS, step); err != nil {
			switch {
			case errors.Is(err, bootstrap.ErrManualStep):
				fmt.Println("  " + ui.WarningMessage(step.Title+" has no automated path — install it manually, then re-run."))
			case errors.Is(err, bootstrap.ErrNotImplemented):
				fmt.Println("  " + ui.WarningMessage(step.Title+" is not wired in this build: "+err.Error()))
			default:
				fmt.Println("  " + ui.ErrorMessage(err.Error()))
			}
			_ = bootstrap.SaveResume(resumePath, resume) // persist progress so far
			return false, fmt.Errorf("bootstrap halted at %q", step.Title)
		}

		resume.OS = plan.OS
		resume.Mark(step.ID)
		_ = bootstrap.SaveResume(resumePath, resume)

		if step.MayReboot {
			fmt.Println("  " + ui.WarningMessage(
				"This step may require a restart. If prompted, reboot, then re-run "+
					"'lf bootstrap --execute --yes' — completed steps will be skipped."))
			return false, nil
		}
	}

	_ = bootstrap.ClearResume(resumePath)
	fmt.Println(ui.SuccessMessage("Bootstrap complete — Docker is ready."))
	return true, nil
}

// stepTags renders the honest per-step flags (elevation / reboot / decision).
func stepTags(s bootstrap.Step) string {
	var tags []string
	if s.NeedsElevation {
		tags = append(tags, "needs elevation")
	}
	if s.MayReboot {
		tags = append(tags, "may restart")
	}
	if s.DecisionRequired {
		tags = append(tags, fmt.Sprintf("decision %s", s.DecisionRef))
	}
	if len(tags) == 0 {
		return ""
	}
	out := "("
	for i, t := range tags {
		if i > 0 {
			out += ", "
		}
		out += t
	}
	return out + ")"
}
