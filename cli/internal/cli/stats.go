package cli

import (
	"fmt"
	"os"
	"os/exec"

	"github.com/laborforge/cli/internal/executil"

	"github.com/spf13/cobra"
)

// statsScript is the offline generator (Phase 1). It is pure source analysis —
// no DB, network, or LLM — so `lf stats generate` can run locally, in CI, or from
// a cloud VM. The platform only ever READS the committed artifact; the analysis
// never runs in the prod image or on a request.
const statsScript = "scripts/maintenance/codebase_stats.py"

const statsArtifactDefault = "frontend/public/codebase_stats.json"

// newStatsCommand registers `lf stats` with the `generate` subcommand.
func (c *CLI) newStatsCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "stats",
		Short: "Codebase statistics — regenerate the committed codebase_stats.json artifact",
		Long: `Codebase-stats tooling.

The stats are generated OFFLINE from source (no DB, network, or LLM) and committed
as ` + statsArtifactDefault + `. The platform only ever reads that artifact — the
analysis never runs in the prod image or on a request. Regenerate it locally, in CI,
or from a cloud VM whenever the codebase changes, then commit the result.`,
	}
	cmd.AddCommand(c.newStatsGenerateCommand())
	return cmd
}

func (c *CLI) newStatsGenerateCommand() *cobra.Command {
	var (
		out    string
		scc    string
		check  bool
		commit bool
		push   bool
	)
	cmd := &cobra.Command{
		Use:   "generate",
		Short: "Regenerate codebase_stats.json from source (host Python; offline)",
		Long: `Run the offline codebase-stats generator and write the artifact.

Runs against the host Python interpreter, so scc (if installed) adds complexity
metrics; without scc the generator falls back to a line count. --check validates
against the schema without writing. --commit (and --push) version the regenerated
artifact "up and out".`,
		Example: `  lf stats generate
  lf stats generate --check
  lf stats generate --commit --push`,
		RunE: func(cmd *cobra.Command, args []string) error {
			return c.runStatsGenerate(out, scc, check, commit, push)
		},
	}
	cmd.Flags().StringVar(&out, "out", statsArtifactDefault, "Artifact output path (relative to repo root)")
	cmd.Flags().StringVar(&scc, "scc", "", "Path to scc (default: auto-detect; optional, adds complexity)")
	cmd.Flags().BoolVar(&check, "check", false, "Validate against the schema without writing")
	cmd.Flags().BoolVar(&commit, "commit", false, "git add + commit the regenerated artifact")
	cmd.Flags().BoolVar(&push, "push", false, "git push after committing (implies --commit)")
	return cmd
}

// findPython prefers python3 (Linux/Mac/VM/CI) and falls back to python (Windows).
func findPython() string {
	for _, name := range []string{"python3", "python"} {
		if p, err := exec.LookPath(name); err == nil {
			return p
		}
	}
	return "python"
}

func (c *CLI) runStatsGenerate(out, scc string, check, commit, push bool) error {
	repoRoot, err := locateRepoRoot(statsScript)
	if err != nil {
		return fmt.Errorf("locate repo root (is %s present?): %w", statsScript, err)
	}

	genArgs := []string{statsScript, "--root", repoRoot}
	if check {
		genArgs = append(genArgs, "--check")
	} else {
		genArgs = append(genArgs, "--out", out)
	}
	if scc != "" {
		genArgs = append(genArgs, "--scc", scc)
	}

	gen := executil.Command(findPython(), genArgs...)
	gen.Dir = repoRoot
	gen.Stdout = os.Stdout
	gen.Stderr = os.Stderr
	if err := gen.Run(); err != nil {
		// Propagate the generator's exit code (e.g. --check schema failure) so CI
		// and shell callers can gate on it.
		if gen.ProcessState != nil && gen.ProcessState.ExitCode() != 0 {
			os.Exit(gen.ProcessState.ExitCode())
		}
		return fmt.Errorf("generator failed (is python on PATH?): %w", err)
	}

	if check {
		return nil
	}
	if push {
		commit = true
	}
	if !commit {
		return nil
	}

	if err := runGit(repoRoot, "add", out); err != nil {
		return err
	}
	// Skip the commit if the artifact is byte-identical to HEAD (nothing staged).
	if executil.Command("git", "-C", repoRoot, "diff", "--cached", "--quiet").Run() == nil {
		fmt.Fprintln(os.Stderr, "stats: artifact unchanged — nothing to commit.")
		return nil
	}
	if err := runGit(repoRoot, "commit", "-m", "chore(stats): regenerate codebase_stats.json"); err != nil {
		return err
	}
	if push {
		return runGit(repoRoot, "push")
	}
	return nil
}

func runGit(root string, args ...string) error {
	cmd := executil.Command("git", append([]string{"-C", root}, args...)...)
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	return cmd.Run()
}
