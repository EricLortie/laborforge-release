package workflow

import (
	"context"
	"encoding/json"
	"fmt"
	"os/exec"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/executil"
)

// RunDiagnostics executes workflow diagnostics for a specific category
func RunDiagnostics(ctx context.Context, category DiagnosticCategory, ecosystemID int, agentID *int, env string) (*DiagnosticResult, error) {
	containerName := fmt.Sprintf("laborforge-%s-api-1", env)

	// Build command args
	args := []string{
		"exec", "-T", containerName,
		"python", "scripts/workflow_diagnostics.py",
		"--category", string(category),
		"--ecosystem-id", fmt.Sprintf("%d", ecosystemID),
	}

	if agentID != nil {
		args = append(args, "--agent-id", fmt.Sprintf("%d", *agentID))
	}

	cmd := executil.CommandContext(ctx, "docker", args...)
	output, err := cmd.Output()

	if err != nil {
		// Check if it's an exit error with stderr
		if exitErr, ok := err.(*exec.ExitError); ok {
			errorMsg := strings.TrimSpace(string(exitErr.Stderr))
			if errorMsg == "" {
				errorMsg = strings.TrimSpace(string(output))
			}
			if errorMsg == "" {
				errorMsg = "Unknown error"
			}

			return &DiagnosticResult{
				Category: category,
				Checks: []DiagnosticCheck{{
					Name:    "Diagnostic Script",
					Status:  StatusFail,
					Message: truncate(errorMsg, 200),
				}},
				Summary: DiagnosticSummary{Total: 1, Fail: 1},
				Error:   errorMsg,
			}, nil
		}

		return nil, fmt.Errorf("failed to execute docker command: %w", err)
	}

	// Parse JSON output
	var result DiagnosticResult
	if err := json.Unmarshal(output, &result); err != nil {
		return &DiagnosticResult{
			Category: category,
			Checks: []DiagnosticCheck{{
				Name:    "Output Parse",
				Status:  StatusFail,
				Message: fmt.Sprintf("Invalid JSON: %s", truncate(string(output), 100)),
			}},
			Summary:   DiagnosticSummary{Total: 1, Fail: 1},
			RawOutput: string(output),
		}, nil
	}

	return &result, nil
}

// RunAllDiagnostics executes all workflow diagnostic categories
func RunAllDiagnostics(ctx context.Context, ecosystemID int, agentID *int, env string) (*AllCategoriesResult, error) {
	startTime := time.Now()

	categories := []DiagnosticCategory{
		CategoryProvider,
		CategoryMCP,
		CategoryGraph,
		CategoryMemory,
		CategoryExecution,
	}

	result := &AllCategoriesResult{
		Results:     make(CategoryResults),
		EcosystemID: ecosystemID,
		AgentID:     agentID,
	}

	var totalSummary DiagnosticSummary

	for _, category := range categories {
		diagResult, err := RunDiagnostics(ctx, category, ecosystemID, agentID, env)
		if err != nil {
			// Create error result for this category
			diagResult = &DiagnosticResult{
				Category: category,
				Checks: []DiagnosticCheck{{
					Name:    "Category Execution",
					Status:  StatusFail,
					Message: err.Error(),
				}},
				Summary: DiagnosticSummary{Total: 1, Fail: 1},
			}
		}

		result.Results[category] = diagResult

		// Aggregate summary
		totalSummary.Total += diagResult.Summary.Total
		totalSummary.Pass += diagResult.Summary.Pass
		totalSummary.Fail += diagResult.Summary.Fail
		totalSummary.Warn += diagResult.Summary.Warn
		totalSummary.Skip += diagResult.Summary.Skip
	}

	result.Summary = totalSummary
	result.Grade = GetHealthGrade(totalSummary)
	result.DurationMs = time.Since(startTime).Milliseconds()

	return result, nil
}

// CheckContainerRunning verifies the API container is running
func CheckContainerRunning(ctx context.Context, env string) (*ContainerStatus, error) {
	containerName := fmt.Sprintf("laborforge-%s-api-1", env)

	cmd := executil.CommandContext(ctx, "docker", "ps",
		"--filter", fmt.Sprintf("name=%s", containerName),
		"--format", "{{.Names}}|{{.Status}}|{{.State}}")

	output, err := cmd.Output()
	if err != nil {
		return &ContainerStatus{
			Running: false,
			Error:   err.Error(),
		}, nil
	}

	outputStr := strings.TrimSpace(string(output))
	if outputStr == "" {
		return &ContainerStatus{
			Running: false,
			Name:    containerName,
			Status:  "not found",
		}, nil
	}

	parts := strings.Split(outputStr, "|")
	status := &ContainerStatus{
		Running: true,
		Name:    parts[0],
	}

	if len(parts) > 1 {
		status.Status = parts[1]
	}
	if len(parts) > 2 {
		status.Health = parts[2]
	}

	return status, nil
}

// GetDiagnosticsHelp returns help text for diagnostic categories
func GetDiagnosticsHelp() string {
	var sb strings.Builder
	sb.WriteString("Available Diagnostic Categories:\n")
	sb.WriteString(strings.Repeat("-", 50) + "\n\n")

	for _, cat := range ValidCategories {
		sb.WriteString(fmt.Sprintf("  %-12s %s\n", cat, CategoryDisplay[cat]))
	}

	sb.WriteString("\n")
	sb.WriteString("Each category tests specific components:\n\n")
	sb.WriteString("  provider    - API keys, model availability, ecosystem config\n")
	sb.WriteString("  mcp         - MCP server connections and tool registration\n")
	sb.WriteString("  graph       - LangGraph factory and agent graph building\n")
	sb.WriteString("  memory      - Memory store connection and operations\n")
	sb.WriteString("  execution   - End-to-end agent execution and response\n")
	sb.WriteString("  all         - Run all categories sequentially\n")

	return sb.String()
}

// FormatDiagnosticResult formats a diagnostic result for display
func FormatDiagnosticResult(result *DiagnosticResult) string {
	var sb strings.Builder

	// Header
	sb.WriteString(strings.Repeat("=", 70) + "\n")
	title := fmt.Sprintf("WORKFLOW DIAGNOSTICS - %s", strings.ToUpper(string(result.Category)))
	padding := (70 - len(title)) / 2
	sb.WriteString(strings.Repeat(" ", padding) + title + "\n")
	sb.WriteString(strings.Repeat("=", 70) + "\n")

	if result.EcosystemID > 0 {
		sb.WriteString(fmt.Sprintf("Ecosystem: %d", result.EcosystemID))
		if result.AgentID != nil {
			sb.WriteString(fmt.Sprintf(" | Agent: %d", *result.AgentID))
		}
		sb.WriteString("\n")
	}

	// Checks
	sb.WriteString("\n")
	for _, check := range result.Checks {
		sb.WriteString(formatCheck(check))
	}

	// Summary
	sb.WriteString("\n" + strings.Repeat("=", 70) + "\n")
	sb.WriteString(fmt.Sprintf("%35s\n", "SUMMARY"))
	sb.WriteString(strings.Repeat("=", 70) + "\n")

	sb.WriteString(fmt.Sprintf("  Total Checks: %d\n", result.Summary.Total))
	sb.WriteString(fmt.Sprintf("  Passed: %d  |  Failed: %d  |  Warnings: %d  |  Skipped: %d\n",
		result.Summary.Pass, result.Summary.Fail, result.Summary.Warn, result.Summary.Skip))
	sb.WriteString(fmt.Sprintf("  Duration: %dms\n", result.DurationMs))

	// Status message
	grade := GetHealthGrade(result.Summary)
	switch grade {
	case GradeExcellent:
		sb.WriteString("\n  [OK] EXCELLENT: All checks passed!\n")
	case GradeGood:
		sb.WriteString(fmt.Sprintf("\n  [OK] GOOD: All checks passed with %d warning(s)\n", result.Summary.Warn))
	case GradeFair:
		sb.WriteString(fmt.Sprintf("\n  [!]  FAIR: %d issue(s) found\n", result.Summary.Fail))
	case GradePoor:
		sb.WriteString(fmt.Sprintf("\n  [X]  POOR: %d issue(s) require attention\n", result.Summary.Fail))
	default:
		sb.WriteString("\n  [!]  No checks were run\n")
	}

	// List failures
	failures := []DiagnosticCheck{}
	for _, c := range result.Checks {
		if c.Status == StatusFail {
			failures = append(failures, c)
		}
	}
	if len(failures) > 0 {
		sb.WriteString("\n  Issues Found:\n")
		for _, check := range failures {
			sb.WriteString(fmt.Sprintf("    [X] %s: %s\n", check.Name, check.Message))
		}
	}

	// List warnings (up to 5)
	warnings := []DiagnosticCheck{}
	for _, c := range result.Checks {
		if c.Status == StatusWarn {
			warnings = append(warnings, c)
		}
	}
	if len(warnings) > 0 && len(warnings) <= 5 {
		sb.WriteString("\n  Warnings:\n")
		for _, check := range warnings {
			sb.WriteString(fmt.Sprintf("    [!] %s: %s\n", check.Name, check.Message))
		}
	}

	sb.WriteString(strings.Repeat("=", 70) + "\n")

	return sb.String()
}

// FormatAllCategoriesResult formats results from all categories
func FormatAllCategoriesResult(result *AllCategoriesResult) string {
	var sb strings.Builder

	// Header
	sb.WriteString(strings.Repeat("=", 70) + "\n")
	sb.WriteString(fmt.Sprintf("%40s\n", "COMPREHENSIVE WORKFLOW DIAGNOSTICS"))
	sb.WriteString(strings.Repeat("=", 70) + "\n")

	sb.WriteString(fmt.Sprintf("Ecosystem: %d", result.EcosystemID))
	if result.AgentID != nil {
		sb.WriteString(fmt.Sprintf(" | Agent: %d", *result.AgentID))
	}
	sb.WriteString("\n\n")

	// Category summaries
	categories := []DiagnosticCategory{
		CategoryProvider,
		CategoryMCP,
		CategoryGraph,
		CategoryMemory,
		CategoryExecution,
	}

	for _, cat := range categories {
		diagResult, ok := result.Results[cat]
		if !ok {
			continue
		}

		displayName := CategoryDisplay[cat]
		grade := GetHealthGrade(diagResult.Summary)
		gradeIcon := getGradeIcon(grade)

		sb.WriteString(fmt.Sprintf("%s %s: %d/%d passed",
			gradeIcon, displayName, diagResult.Summary.Pass, diagResult.Summary.Total))

		if diagResult.Summary.Fail > 0 {
			sb.WriteString(fmt.Sprintf(" (%d failed)", diagResult.Summary.Fail))
		}
		if diagResult.Summary.Warn > 0 {
			sb.WriteString(fmt.Sprintf(" (%d warnings)", diagResult.Summary.Warn))
		}
		sb.WriteString("\n")

		// Show failures for this category
		for _, check := range diagResult.Checks {
			if check.Status == StatusFail {
				sb.WriteString(fmt.Sprintf("    [X] %s: %s\n", check.Name, check.Message))
			}
		}
	}

	// Overall summary
	sb.WriteString("\n" + strings.Repeat("=", 70) + "\n")
	sb.WriteString(fmt.Sprintf("%35s\n", "OVERALL SUMMARY"))
	sb.WriteString(strings.Repeat("=", 70) + "\n")

	sb.WriteString(fmt.Sprintf("  Total Checks: %d\n", result.Summary.Total))
	sb.WriteString(fmt.Sprintf("  Passed: %d  |  Failed: %d  |  Warnings: %d  |  Skipped: %d\n",
		result.Summary.Pass, result.Summary.Fail, result.Summary.Warn, result.Summary.Skip))
	sb.WriteString(fmt.Sprintf("  Duration: %dms\n", result.DurationMs))
	sb.WriteString(fmt.Sprintf("  Grade: %s\n", result.Grade))

	sb.WriteString(strings.Repeat("=", 70) + "\n")

	return sb.String()
}

func formatCheck(check DiagnosticCheck) string {
	var icon string
	switch check.Status {
	case StatusPass:
		icon = "[OK]"
	case StatusFail:
		icon = "[X] "
	case StatusWarn:
		icon = "[!] "
	case StatusSkip:
		icon = "[--]"
	default:
		icon = "[?] "
	}

	return fmt.Sprintf("  %s %s: %s\n", icon, check.Name, check.Message)
}

func getGradeIcon(grade HealthGrade) string {
	switch grade {
	case GradeExcellent:
		return "[OK]"
	case GradeGood:
		return "[OK]"
	case GradeFair:
		return "[!] "
	case GradePoor:
		return "[X] "
	default:
		return "[?] "
	}
}

func truncate(s string, maxLen int) string {
	if len(s) <= maxLen {
		return s
	}
	return s[:maxLen-3] + "..."
}
