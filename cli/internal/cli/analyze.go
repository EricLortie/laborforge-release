package cli

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/compose"
	"github.com/spf13/cobra"
)

// locateRepoRoot walks up from the current working directory until `relPath`
// is found. Used by analyze --docker=false to pick up modules/ from anywhere.
func locateRepoRoot(relPath string) (string, error) {
	cwd, err := os.Getwd()
	if err != nil {
		return "", err
	}
	dir := cwd
	for {
		if _, err := os.Stat(filepath.Join(dir, relPath)); err == nil {
			return dir, nil
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			return "", fmt.Errorf("could not find %s from %s", relPath, cwd)
		}
		dir = parent
	}
}

// newAnalyzeCommand registers `lf analyze`, the unified pre-seed package
// analyzer. It invokes the Python analyzer inside the API container (default)
// or against the host Python interpreter (with --docker=false, useful when
// the stack is down).
//
// Exit codes:
//
//	0  - verdict == pass (or verdict met the --fail-on threshold)
//	1  - analyzer crashed
//	2  - verdict breached --fail-on (default: reject)
//
// See docs/architecture/PROMPT_COMPOSITION.md and
// modules/import_package/analyzer.py for the underlying model.
func (c *CLI) newAnalyzeCommand() *cobra.Command {
	var (
		profile     string
		failOn      string
		insideStack bool
		jsonOut     bool
		root        string
	)

	cmd := &cobra.Command{
		Use:   "analyze",
		Short: "Pre-seed package import analyzer (structural + composition + security)",
		Long: `Run the unified import package analyzer over the bundled package tree.

The analyzer runs three layers against imports/packages/**:
  1. Structural    - every PackageReader.validate()
  2. Composition   - slug alignment, platform prompt presence, stale rebrand,
                     prompt ASSEMBLY_ORDER integrity
  3. Security      - signatures, capability rules, prompt-injection scan,
                     aggregated risk score

Profiles:
  seed    (default) Bundled platform packages; security findings are
                    informational. Structural + composition errors still block.
  strict            External uploads; all security findings become blockers.

Use this as a pre-reset gate, in CI on any PR touching imports/packages/**,
and as a Guard scheduled check-in.`,
		Example: `  lf analyze
  lf analyze --profile=strict --fail-on=any
  lf analyze --docker=false --json > analysis.json`,
		RunE: func(cmd *cobra.Command, args []string) error {
			return c.runAnalyze(profile, failOn, insideStack, jsonOut, root)
		},
	}

	cmd.Flags().StringVar(&profile, "profile", "seed", "Profile: 'seed' (trusted bundled) or 'strict' (external)")
	cmd.Flags().StringVar(&failOn, "fail-on", "reject", "Exit non-zero when verdict is at or above: reject|escalate|any")
	cmd.Flags().BoolVar(&insideStack, "docker", true, "Run inside API container; --docker=false runs locally")
	cmd.Flags().BoolVar(&jsonOut, "json", false, "Emit the full JSON report instead of human-readable output")
	cmd.Flags().StringVar(&root, "root", "", "Override scan root (default: imports/packages)")

	// Keep `lf prompt validate` as a deprecated alias that calls the same path.
	cmd.AddCommand(c.newAnalyzeDeprecationShim())

	return cmd
}

// newAnalyzeDeprecationShim lets `lf analyze prompt` continue to work for
// anyone who learned the earlier name. The real command is `lf analyze`.
func (c *CLI) newAnalyzeDeprecationShim() *cobra.Command {
	return &cobra.Command{
		Use:    "prompt",
		Short:  "Deprecated alias — use `lf analyze` directly",
		Hidden: true,
		RunE: func(cmd *cobra.Command, args []string) error {
			fmt.Fprintln(os.Stderr, "note: `lf analyze prompt` is deprecated; use `lf analyze`.")
			return c.runAnalyze("seed", "reject", true, false, "")
		},
	}
}

func (c *CLI) runAnalyze(profile, failOn string, insideStack, jsonOut bool, root string) error {
	// Build the small Python driver inline — the analyzer module does all the
	// work; we just need to print the result and exit with the right code.
	driver := buildAnalyzerDriver(profile, failOn, jsonOut, root)

	var execCmd *exec.Cmd
	if insideStack {
		execCmd = executil.Command(
			"docker", "exec",
			"-e", "LABORFORGE_ANALYZER_PROFILE="+profile,
			"-e", "LABORFORGE_ANALYZER_FAIL_ON="+failOn,
			compose.DefaultContainerName("api"),
			"python", "-c", driver,
		)
	} else {
		repoRoot, err := locateRepoRoot("modules/import_package/analyzer.py")
		if err != nil {
			return fmt.Errorf("locate repo root: %w", err)
		}
		execCmd = executil.Command("python", "-c", driver)
		execCmd.Dir = repoRoot
	}

	execCmd.Stdout = os.Stdout
	execCmd.Stderr = os.Stderr
	err := execCmd.Run()
	// Propagate the exit code from the Python driver so scripts / CI / the
	// reset gate can detect verdict-breach via standard shell semantics.
	if execCmd.ProcessState != nil {
		code := execCmd.ProcessState.ExitCode()
		if code != 0 {
			os.Exit(code)
		}
	}
	return err
}

// buildAnalyzerDriver returns a small python -c script that:
//  1. Runs the analyzer
//  2. Prints summary (human) or full report (JSON)
//  3. Exits with code 2 on --fail-on breach
//
// The driver is kept in Python because it needs to import the analyzer module
// which lives in the container. The Go side only handles flag parsing + IPC.
func buildAnalyzerDriver(profile, failOn string, jsonOut bool, root string) string {
	// NOTE: Any change to this driver must preserve the exit-code contract.
	rootLiteral := "None"
	if root != "" {
		// Properly escape the user-supplied root; best effort — repr-style.
		escaped := ""
		for _, r := range root {
			if r == '\'' || r == '\\' {
				escaped += "\\"
			}
			escaped += string(r)
		}
		rootLiteral = "Path('" + escaped + "')"
	}

	outputMode := "summary"
	if jsonOut {
		outputMode = "json"
	}

	return `
import json, os, sys
from pathlib import Path
from modules.import_package.analyzer import analyze_imports, ANALYZER_VERSION

profile = os.environ.get("LABORFORGE_ANALYZER_PROFILE", "` + profile + `")
fail_on = os.environ.get("LABORFORGE_ANALYZER_FAIL_ON", "` + failOn + `")
output_mode = "` + outputMode + `"

report = analyze_imports(root=` + rootLiteral + `, profile=profile)

if output_mode == "json":
    print(json.dumps(report.to_dict(), indent=2))
else:
    summary = report.summary
    print(f"Package analyzer v{ANALYZER_VERSION} — profile={report.profile} verdict={report.verdict.upper()}")
    print(f"  packages: {summary['packages_total']} total | {summary['packages_pass']} pass | {summary['packages_escalate']} escalate | {summary['packages_reject']} reject")
    print(f"  issues:   {summary['error_count']} errors | {summary['warning_count']} warnings")
    print(f"  risk:     max {summary['max_risk_score']} | {summary['unsigned_count']} unsigned")
    non_pass = [p for p in report.packages if p.verdict != 'pass']
    if non_pass:
        print("")
        print(f"  non-pass packages ({len(non_pass)}):")
        for p in non_pass[:10]:
            top_err = next((i for i in p.all_issues if i.level == 'error'), None)
            first_line = top_err.message.splitlines()[0] if top_err else '(no errors at this level)'
            print(f"    - {p.package_id} [{p.verdict}] risk={p.risk_score}: {first_line[:90]}")
    if report.cross_package_issues:
        print("")
        print(f"  cross-package issues ({len(report.cross_package_issues)}):")
        for i in report.cross_package_issues[:10]:
            print(f"    [{i.level}] {i.code}: {i.message[:90]}")

sys.exit(2 if report.should_halt(fail_on) else 0)
`
}
