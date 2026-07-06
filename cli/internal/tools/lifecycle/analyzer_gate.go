package lifecycle

import (
	"encoding/json"
	"fmt"
	"os/exec"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/compose"
)

// AnalyzerGateResult is the compact result shape consumed by the reset gate.
// The full per-package report is emitted to stdout for operator review; this
// struct just carries what reset.go needs to decide pass / escalate / reject.
type AnalyzerGateResult struct {
	Verdict       string `json:"verdict"`
	PackagesTotal int    `json:"packages_total"`
	PassCount     int    `json:"packages_pass"`
	EscalateCount int    `json:"packages_escalate"`
	RejectCount   int    `json:"packages_reject"`
	ErrorCount    int    `json:"error_count"`
	WarningCount  int    `json:"warning_count"`
	MaxRiskScore  int    `json:"max_risk_score"`
	UnsignedCount int    `json:"unsigned_count"`
}

// runPackageAnalyzer invokes the Python analyzer inside the API container and
// parses the JSON summary. Used as a pre-seed gate by reset.go.
//
// profile:  "seed" (trusted bundled) or "strict" (external uploads)
// failOn:   unused here — the reset caller decides how to react to the verdict,
//
//	but we pass it through for future use (e.g. a --strict reset flag).
//
// The Python driver mirrors the shape used by `lf analyze --json`; we reuse
// the analyzer module directly rather than shelling out to `lf analyze` so
// the gate doesn't depend on the CLI being on PATH.
func runPackageAnalyzer(profile, failOn string) (*AnalyzerGateResult, error) {
	driver := `
import json, sys
from modules.import_package.analyzer import analyze_imports
report = analyze_imports(profile="` + profile + `")
sys.stdout.write(json.dumps({
    "verdict": report.verdict,
    "summary": report.summary,
    "cross_package_issues": [
        {"level": i.level, "code": i.code, "scope": i.scope, "message": i.message}
        for i in report.cross_package_issues
    ],
}))
`
	cmd := executil.Command(
		"docker", "exec",
		compose.DefaultContainerName("api"),
		"python", "-c", driver,
	)
	out, err := cmd.Output()
	if err != nil {
		if exitErr, ok := err.(*exec.ExitError); ok {
			return nil, fmt.Errorf("analyzer exited with code %d: %s",
				exitErr.ExitCode(), strings.TrimSpace(string(exitErr.Stderr)))
		}
		return nil, fmt.Errorf("running analyzer: %w", err)
	}

	var raw struct {
		Verdict            string                   `json:"verdict"`
		Summary            map[string]int           `json:"summary"`
		CrossPackageIssues []map[string]interface{} `json:"cross_package_issues"`
	}
	if err := json.Unmarshal(out, &raw); err != nil {
		return nil, fmt.Errorf("parsing analyzer output: %w\nraw: %s", err, string(out))
	}

	// Surface cross-package issues + non-pass overview to operator on ESCALATE/REJECT.
	if raw.Verdict != "pass" {
		fmt.Println()
		fmt.Printf("Analyzer verdict: %s\n", strings.ToUpper(raw.Verdict))
		fmt.Printf("  packages: %d total | %d pass | %d escalate | %d reject\n",
			raw.Summary["packages_total"],
			raw.Summary["packages_pass"],
			raw.Summary["packages_escalate"],
			raw.Summary["packages_reject"],
		)
		if len(raw.CrossPackageIssues) > 0 {
			fmt.Printf("  cross-package issues (%d):\n", len(raw.CrossPackageIssues))
			for _, issue := range raw.CrossPackageIssues {
				fmt.Printf("    [%v] %v: %v\n",
					issue["level"], issue["code"], issue["message"])
			}
		}
		fmt.Println()
	}

	return &AnalyzerGateResult{
		Verdict:       raw.Verdict,
		PackagesTotal: raw.Summary["packages_total"],
		PassCount:     raw.Summary["packages_pass"],
		EscalateCount: raw.Summary["packages_escalate"],
		RejectCount:   raw.Summary["packages_reject"],
		ErrorCount:    raw.Summary["error_count"],
		WarningCount:  raw.Summary["warning_count"],
		MaxRiskScore:  raw.Summary["max_risk_score"],
		UnsignedCount: raw.Summary["unsigned_count"],
	}, nil
}
