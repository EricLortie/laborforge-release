package smoketools

import (
	"fmt"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/tools"
)

// SmokeTool runs agential smoke tests in the API container.
//
// Suites:
//   - core: fast RC gate (post-seed DB checks + MCP contract + discovery/reads)
//   - tools: full agential integration (workflows, memory lifecycle, events)
//   - mcp, projects, external-deps, all: map to existing smoke_test_*.py files
type SmokeTool struct{}

func (t *SmokeTool) Name() string {
	return "smoke"
}

func (t *SmokeTool) Description() string {
	return "Run agential smoke tests through the external agent integration. The core suite is the fast post-seed RC gate; tools is the full no-LLM workflow suite."
}

func (t *SmokeTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"suite": map[string]any{
				"type":        "string",
				"description": "Which smoke suite to run. core = fast RC gate; tools = full agential workflows.",
				"enum":        []string{"core", "tools", "projects", "mcp", "external-deps", "all"},
				"default":     "core",
			},
			"ecosystem_id": map[string]any{
				"type":        "integer",
				"description": "Target ecosystem for ecosystem-scoped tools (default: 1 = admin).",
				"default":     1,
			},
			"verbose": map[string]any{
				"type":        "boolean",
				"description": "Show extra per-tool output.",
				"default":     false,
			},
		},
		"required": []string{},
	}
}

func (t *SmokeTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryTesting,
		RequiresDocker: true,
		RequiresAPI:    true,
	}
}

func (t *SmokeTool) Execute(args map[string]any) (*tools.Result, error) {
	suite := "core"
	if s, ok := args["suite"].(string); ok && s != "" {
		suite = s
	}

	ecosystemID := 1
	if e, ok := args["ecosystem_id"].(float64); ok {
		ecosystemID = int(e)
	} else if e, ok := args["ecosystem_id"].(int); ok {
		ecosystemID = e
	}

	verbose := false
	if v, ok := args["verbose"].(bool); ok {
		verbose = v
	}

	if suite == "core" {
		return t.runCoreSuite(ecosystemID, verbose)
	}

	var testFiles []string
	switch suite {
	case "tools":
		testFiles = []string{"tests/smoke_test_tool_integration.py"}
	case "projects":
		testFiles = []string{"tests/smoke_test_projects.py"}
	case "mcp":
		testFiles = []string{"tests/smoke_test_mcp_contract.py"}
	case "external-deps":
		testFiles = []string{"tests/smoke_test_external_deps.py"}
	case "all":
		testFiles = []string{
			"tests/smoke_test_tool_integration.py",
			"tests/smoke_test_projects.py",
			"tests/smoke_test_mcp_contract.py",
			"tests/smoke_test_external_deps.py",
		}
	default:
		testFiles = []string{suite}
	}

	return t.runPythonSuites(suite, ecosystemID, verbose, testFiles, nil)
}

type smokeStep struct {
	label string
	file  string
	// pytest mode runs `pytest <file>` instead of `python <file>`
	pytest bool
	extra  map[string]string
}

func (t *SmokeTool) runCoreSuite(ecosystemID int, verbose bool) (*tools.Result, error) {
	steps := []smokeStep{
		{
			label:  "post-seed stack checks",
			file:   "tests/integration/system/test_reset_smoke.py",
			pytest: true,
			extra:  map[string]string{"PYTEST_DB_MODE": "shared"},
		},
		{label: "mcp contract", file: "tests/smoke_test_mcp_contract.py"},
		{
			label: "tool discovery + reads",
			file:  "tests/smoke_test_tool_integration.py",
			extra: map[string]string{"SMOKE_SUITE": "core"},
		},
	}

	var sb strings.Builder
	sb.WriteString(fmt.Sprintf("Smoke suite: core (ecosystem_id=%d)\n", ecosystemID))
	sb.WriteString(strings.Repeat("=", 70) + "\n")

	overallSuccess := true
	failures := []string{}

	for _, step := range steps {
		sb.WriteString(fmt.Sprintf("\n>>> %s (%s)\n", step.label, step.file))
		output, err := t.runInAPIContainer(ecosystemID, verbose, step.file, step.pytest, step.extra)
		sb.WriteString(output)
		if err != nil {
			overallSuccess = false
			failures = append(failures, step.file)
			sb.WriteString(fmt.Sprintf("\n[FAILED] %s: %s\n", step.file, err.Error()))
		}
	}

	sb.WriteString("\n" + strings.Repeat("=", 70) + "\n")
	if overallSuccess {
		sb.WriteString(fmt.Sprintf("Core RC gate passed (%d step(s)).\n", len(steps)))
	} else {
		sb.WriteString(fmt.Sprintf("FAILED: %d/%d step(s)\n", len(failures), len(steps)))
		for _, f := range failures {
			sb.WriteString("  - " + f + "\n")
		}
	}

	return &tools.Result{
		Success: overallSuccess,
		Message: sb.String(),
		Data: map[string]any{
			"suite":    "core",
			"failures": failures,
		},
	}, nil
}

func (t *SmokeTool) runPythonSuites(
	suite string,
	ecosystemID int,
	verbose bool,
	testFiles []string,
	extra map[string]string,
) (*tools.Result, error) {
	var sb strings.Builder
	sb.WriteString(fmt.Sprintf("Smoke suite: %s (ecosystem_id=%d)\n", suite, ecosystemID))
	sb.WriteString(strings.Repeat("=", 70) + "\n")

	overallSuccess := true
	failures := []string{}

	for _, file := range testFiles {
		sb.WriteString(fmt.Sprintf("\n>>> %s\n", file))
		output, err := t.runInAPIContainer(ecosystemID, verbose, file, false, extra)
		sb.WriteString(output)
		if err != nil {
			overallSuccess = false
			failures = append(failures, file)
			sb.WriteString(fmt.Sprintf("\n[FAILED] %s: %s\n", file, err.Error()))
		}
	}

	sb.WriteString("\n" + strings.Repeat("=", 70) + "\n")
	if overallSuccess {
		sb.WriteString(fmt.Sprintf("All %d suite(s) passed.\n", len(testFiles)))
	} else {
		sb.WriteString(fmt.Sprintf("FAILED: %d/%d suite(s)\n", len(failures), len(testFiles)))
		for _, f := range failures {
			sb.WriteString("  - " + f + "\n")
		}
	}

	return &tools.Result{
		Success: overallSuccess,
		Message: sb.String(),
		Data: map[string]any{
			"suite":    suite,
			"files":    testFiles,
			"failures": failures,
		},
	}, nil
}

func (t *SmokeTool) runInAPIContainer(
	ecosystemID int,
	verbose bool,
	file string,
	pytest bool,
	extra map[string]string,
) (string, error) {
	dockerArgs := []string{
		"exec",
		"-e", fmt.Sprintf("SMOKE_ECOSYSTEM_ID=%d", ecosystemID),
	}
	if verbose {
		dockerArgs = append(dockerArgs, "-e", "SMOKE_VERBOSE=1")
	}
	for k, v := range extra {
		dockerArgs = append(dockerArgs, "-e", fmt.Sprintf("%s=%s", k, v))
	}
	dockerArgs = append(dockerArgs, "laborforge-dev-api-1")
	if pytest {
		dockerArgs = append(dockerArgs, "pytest", file, "-q", "--tb=short")
	} else {
		dockerArgs = append(dockerArgs, "python", file)
	}

	cmd := executil.Command("docker", dockerArgs...)
	output, err := cmd.CombinedOutput()
	return string(output), err
}
