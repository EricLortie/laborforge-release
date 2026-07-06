// Package simulation provides simulation and testing tools for the LaborForge CLI.
//
// These tools enable testing federation capabilities by simulating networks of
// federated LaborForge instances with synthetic ecosystems and agents.
package simulation

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/tools"
)

// getComposeFile returns the path to docker-compose.dev.yml
func getComposeFile() string {
	// Try to find compose file relative to current dir or standard locations
	candidates := []string{
		"docker/docker-compose.dev.yml",
		"../docker/docker-compose.dev.yml",
		"../../docker/docker-compose.dev.yml",
	}

	for _, candidate := range candidates {
		if _, err := os.Stat(candidate); err == nil {
			abs, _ := filepath.Abs(candidate)
			return abs
		}
	}

	return "docker/docker-compose.dev.yml"
}

// runInContainer executes a command in the API container
func runInContainer(command string) (string, error) {
	composeFile := getComposeFile()

	cmd := executil.Command(
		"docker", "compose",
		"-f", composeFile,
		"exec", "-T", "api",
		"sh", "-c", command,
	)

	output, err := cmd.CombinedOutput()
	return string(output), err
}

// FederationSimTool runs federation simulation tests
type FederationSimTool struct{}

func (t *FederationSimTool) Name() string {
	return "federation_sim_run"
}

func (t *FederationSimTool) Description() string {
	return `Run federation simulation tests.

Simulates networks of federated LaborForge instances and tests:
- A2A Agent Card discovery
- Cross-instance communication
- Multi-environment linking (dev/staging/prod)
- Health and error resilience
- Trust enforcement between peers

Available scenarios: basic, multi_env, degraded, large, isolated, mixed_protocols`
}

func (t *FederationSimTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"scenarios": map[string]any{
				"type":        "string",
				"description": "Comma-separated list of scenarios to run (default: basic,multi_env,degraded,isolated)",
				"default":     "",
			},
			"instances": map[string]any{
				"type":        "integer",
				"description": "Generate custom network with N instances (alternative to scenarios)",
			},
			"seed": map[string]any{
				"type":        "integer",
				"description": "Random seed for reproducible results",
			},
			"verbose": map[string]any{
				"type":        "boolean",
				"description": "Show detailed test output including failures",
				"default":     false,
			},
			"json_output": map[string]any{
				"type":        "boolean",
				"description": "Return raw JSON results",
				"default":     false,
			},
		},
		"required": []string{},
	}
}

func (t *FederationSimTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategorySimulation,
		RequiresDocker: true,
	}
}

func (t *FederationSimTool) Execute(args map[string]any) (*tools.Result, error) {
	// Build command arguments
	cmdParts := []string{"python", "-m", "modules.federation.testing", "run"}

	if scenarios, ok := args["scenarios"].(string); ok && scenarios != "" {
		cmdParts = append(cmdParts, "--scenarios", scenarios)
	}

	if instances, ok := args["instances"].(float64); ok && instances > 0 {
		cmdParts = append(cmdParts, "--instances", fmt.Sprintf("%d", int(instances)))
	}

	if seed, ok := args["seed"].(float64); ok && seed > 0 {
		cmdParts = append(cmdParts, "--seed", fmt.Sprintf("%d", int(seed)))
	}

	if verbose, ok := args["verbose"].(bool); ok && verbose {
		cmdParts = append(cmdParts, "--verbose")
	}

	jsonOutput := false
	if jout, ok := args["json_output"].(bool); ok && jout {
		jsonOutput = true
		cmdParts = append(cmdParts, "--json")
	}

	command := strings.Join(cmdParts, " ")
	output, err := runInContainer(command)

	if err != nil {
		// Even if command returns non-zero (some tests failed), we still have output
		if output != "" {
			// Parse as JSON if we requested JSON output
			if jsonOutput {
				var data map[string]any
				if err := json.Unmarshal([]byte(output), &data); err == nil {
					return &tools.Result{
						Success: false,
						Message: "Federation simulation completed with failures",
						Data:    data,
					}, nil
				}
			}

			return &tools.Result{
				Success: false,
				Message: "Federation simulation completed with failures",
				Data:    map[string]any{"output": output},
			}, nil
		}

		return &tools.Result{
			Success: false,
			Message: "Failed to run federation simulation",
			Error:   err.Error(),
		}, nil
	}

	// Parse output
	if jsonOutput {
		var data map[string]any
		if err := json.Unmarshal([]byte(output), &data); err == nil {
			return &tools.Result{
				Success: true,
				Message: "Federation simulation completed successfully",
				Data:    data,
			}, nil
		}
	}

	return &tools.Result{
		Success: true,
		Message: "Federation simulation completed",
		Data:    map[string]any{"output": output},
	}, nil
}

// FederationGenTool generates simulated federation networks
type FederationGenTool struct{}

func (t *FederationGenTool) Name() string {
	return "federation_sim_generate"
}

func (t *FederationGenTool) Description() string {
	return `Generate a simulated federation network.

Creates synthetic instances with ecosystems and agents for inspection.
Useful for understanding what the simulator creates before running tests.`
}

func (t *FederationGenTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"instances": map[string]any{
				"type":        "integer",
				"description": "Number of instances to generate",
				"default":     5,
			},
			"scenario": map[string]any{
				"type":        "string",
				"description": "Generate a specific scenario network",
			},
			"seed": map[string]any{
				"type":        "integer",
				"description": "Random seed for reproducibility",
			},
			"json_output": map[string]any{
				"type":        "boolean",
				"description": "Return raw JSON",
				"default":     false,
			},
		},
		"required": []string{},
	}
}

func (t *FederationGenTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategorySimulation,
		RequiresDocker: true,
	}
}

func (t *FederationGenTool) Execute(args map[string]any) (*tools.Result, error) {
	cmdParts := []string{"python", "-m", "modules.federation.testing", "generate"}

	if instances, ok := args["instances"].(float64); ok && instances > 0 {
		cmdParts = append(cmdParts, "--instances", fmt.Sprintf("%d", int(instances)))
	}

	if scenario, ok := args["scenario"].(string); ok && scenario != "" {
		cmdParts = append(cmdParts, "--scenario", scenario)
	}

	if seed, ok := args["seed"].(float64); ok && seed > 0 {
		cmdParts = append(cmdParts, "--seed", fmt.Sprintf("%d", int(seed)))
	}

	jsonOutput := false
	if jout, ok := args["json_output"].(bool); ok && jout {
		jsonOutput = true
		cmdParts = append(cmdParts, "--json")
	}

	command := strings.Join(cmdParts, " ")
	output, err := runInContainer(command)

	if err != nil {
		return &tools.Result{
			Success: false,
			Message: "Failed to generate network",
			Error:   err.Error(),
		}, nil
	}

	if jsonOutput {
		var data map[string]any
		if err := json.Unmarshal([]byte(output), &data); err == nil {
			return &tools.Result{
				Success: true,
				Message: "Network generated",
				Data:    data,
			}, nil
		}
	}

	return &tools.Result{
		Success: true,
		Message: "Network generated",
		Data:    map[string]any{"output": output},
	}, nil
}

// FederationScenariosTool lists available test scenarios
type FederationScenariosTool struct{}

func (t *FederationScenariosTool) Name() string {
	return "federation_sim_scenarios"
}

func (t *FederationScenariosTool) Description() string {
	return "List available federation simulation scenarios."
}

func (t *FederationScenariosTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
		"required":   []string{},
	}
}

func (t *FederationScenariosTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategorySimulation,
		RequiresDocker: true,
	}
}

func (t *FederationScenariosTool) Execute(args map[string]any) (*tools.Result, error) {
	output, err := runInContainer("python -m modules.federation.testing scenarios")

	if err != nil {
		return &tools.Result{
			Success: false,
			Message: "Failed to list scenarios",
			Error:   err.Error(),
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: "Available scenarios",
		Data:    map[string]any{"output": output},
	}, nil
}

func init() {
	// Register federation-specific simulation tools
	tools.Register(&FederationSimTool{})
	tools.Register(&FederationGenTool{})
	tools.Register(&FederationScenariosTool{})
}
