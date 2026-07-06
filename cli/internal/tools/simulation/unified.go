// Package simulation provides simulation and testing tools for the LaborForge CLI.
//
// These tools enable comprehensive platform simulation including federation,
// provider resilience, degradation cascades, tenant isolation, MCP reliability,
// and infrastructure failure testing.
package simulation

import (
	"encoding/json"
	"fmt"
	"strings"

	"github.com/laborforge/cli/internal/tools"
)

// SimulationRunTool runs simulations across all categories
type SimulationRunTool struct{}

func (t *SimulationRunTool) Name() string {
	return "simulation_run"
}

func (t *SimulationRunTool) Description() string {
	return `Run platform simulations across all categories.

Categories:
- federation: Federated instance discovery, A2A, trust enforcement
- providers: LLM failover, rate limiting, circuit breakers
- degradation: Failure cascades and recovery
- isolation: Multi-tenant data isolation
- mcp: MCP server lifecycle and reliability
- infrastructure: Redis, database, Celery failures
- workflow: Workflow execution, checkpointing, routing
- memory: Embedding, namespace isolation, consolidation
- conversation: Tool loops, streaming, checkpoints
- security: Cascading config, ecosystem isolation, permissions
- rag: Vector search, cross-ecosystem, relevance
- social: Room visibility, posts, reactions, agent participation

Use --category to run a specific category, or --all for everything.`
}

func (t *SimulationRunTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"category": map[string]any{
				"type":        "string",
				"description": "Specific category to run (federation, providers, degradation, isolation, mcp, infrastructure)",
			},
			"scenario": map[string]any{
				"type":        "string",
				"description": "Specific scenario(s) to run, comma-separated",
			},
			"all": map[string]any{
				"type":        "boolean",
				"description": "Run all categories",
				"default":     false,
			},
			"save": map[string]any{
				"type":        "boolean",
				"description": "Save results to disk for health tracking",
				"default":     true,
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

func (t *SimulationRunTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategorySimulation,
		RequiresDocker: true,
		RequiresAPI:    true,
	}
}

func (t *SimulationRunTool) Execute(args map[string]any) (*tools.Result, error) {
	cmdParts := []string{"python", "-m", "modules.simulation", "run"}

	// Add category if specified
	if category, ok := args["category"].(string); ok && category != "" {
		cmdParts = append(cmdParts, "--category", category)
	}

	// Add scenario if specified
	if scenario, ok := args["scenario"].(string); ok && scenario != "" {
		cmdParts = append(cmdParts, "--scenario", scenario)
	}

	// Check for --all flag
	if all, ok := args["all"].(bool); ok && all {
		cmdParts = append(cmdParts, "--all")
	}

	// Default to saving results
	save := true
	if s, ok := args["save"].(bool); ok {
		save = s
	}
	if save {
		cmdParts = append(cmdParts, "--save")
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
			if jsonOutput {
				var data map[string]any
				if err := json.Unmarshal([]byte(output), &data); err == nil {
					return &tools.Result{
						Success: false,
						Message: "Simulation completed with failures",
						Data:    data,
					}, nil
				}
			}

			return &tools.Result{
				Success: false,
				Message: "Simulation completed with failures",
				Data:    map[string]any{"output": output},
			}, nil
		}

		return &tools.Result{
			Success: false,
			Message: "Failed to run simulation",
			Error:   err.Error(),
		}, nil
	}

	// Parse output
	if jsonOutput {
		var data map[string]any
		if err := json.Unmarshal([]byte(output), &data); err == nil {
			return &tools.Result{
				Success: true,
				Message: "Simulation completed successfully",
				Data:    data,
			}, nil
		}
	}

	return &tools.Result{
		Success: true,
		Message: "Simulation completed",
		Data:    map[string]any{"output": output},
	}, nil
}

// SimulationListTool lists available simulations
type SimulationListTool struct{}

func (t *SimulationListTool) Name() string {
	return "simulation_list"
}

func (t *SimulationListTool) Description() string {
	return "List all available simulation categories and their scenarios."
}

func (t *SimulationListTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
		"required":   []string{},
	}
}

func (t *SimulationListTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategorySimulation,
		RequiresDocker: true,
		RequiresAPI:    true,
	}
}

func (t *SimulationListTool) Execute(args map[string]any) (*tools.Result, error) {
	output, err := runInContainer("python -m modules.simulation list")

	if err != nil {
		return &tools.Result{
			Success: false,
			Message: "Failed to list simulations",
			Error:   err.Error(),
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: "Available simulations",
		Data:    map[string]any{"output": output},
	}, nil
}

// SimulationStatusTool shows simulation health status
type SimulationStatusTool struct{}

func (t *SimulationStatusTool) Name() string {
	return "simulation_status"
}

func (t *SimulationStatusTool) Description() string {
	return `Get simulation health status.

Shows the current state of simulations including:
- Last run timestamp
- Overall pass rate
- Per-category status (passing/failing)
- Recommendations for improvement`
}

func (t *SimulationStatusTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"json_output": map[string]any{
				"type":        "boolean",
				"description": "Return raw JSON",
				"default":     false,
			},
		},
		"required": []string{},
	}
}

func (t *SimulationStatusTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategorySimulation,
		RequiresDocker: true,
		RequiresAPI:    true,
	}
}

func (t *SimulationStatusTool) Execute(args map[string]any) (*tools.Result, error) {
	cmdParts := []string{"python", "-m", "modules.simulation", "status"}

	jsonOutput := false
	if jout, ok := args["json_output"].(bool); ok && jout {
		jsonOutput = true
		cmdParts = append(cmdParts, "--json")
	}

	command := strings.Join(cmdParts, " ")
	output, err := runInContainer(command)

	if err != nil {
		// Non-zero exit means non-healthy status, but still valid output
		if output != "" {
			if jsonOutput {
				var data map[string]any
				if err := json.Unmarshal([]byte(output), &data); err == nil {
					return &tools.Result{
						Success: true,
						Message: "Simulation status (non-healthy)",
						Data:    data,
					}, nil
				}
			}
			return &tools.Result{
				Success: true,
				Message: "Simulation status",
				Data:    map[string]any{"output": output},
			}, nil
		}

		return &tools.Result{
			Success: false,
			Message: "Failed to get simulation status",
			Error:   err.Error(),
		}, nil
	}

	if jsonOutput {
		var data map[string]any
		if err := json.Unmarshal([]byte(output), &data); err == nil {
			return &tools.Result{
				Success: true,
				Message: "Simulation status (healthy)",
				Data:    data,
			}, nil
		}
	}

	return &tools.Result{
		Success: true,
		Message: "Simulation status",
		Data:    map[string]any{"output": output},
	}, nil
}

// SimulationHistoryTool shows simulation run history
type SimulationHistoryTool struct{}

func (t *SimulationHistoryTool) Name() string {
	return "simulation_history"
}

func (t *SimulationHistoryTool) Description() string {
	return "View simulation run history with pass rates and timestamps."
}

func (t *SimulationHistoryTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"limit": map[string]any{
				"type":        "integer",
				"description": "Number of runs to show",
				"default":     10,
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

func (t *SimulationHistoryTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategorySimulation,
		RequiresDocker: true,
		RequiresAPI:    true,
	}
}

func (t *SimulationHistoryTool) Execute(args map[string]any) (*tools.Result, error) {
	cmdParts := []string{"python", "-m", "modules.simulation", "history"}

	if limit, ok := args["limit"].(float64); ok && limit > 0 {
		cmdParts = append(cmdParts, "--limit", fmt.Sprintf("%d", int(limit)))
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
			Message: "Failed to get simulation history",
			Error:   err.Error(),
		}, nil
	}

	if jsonOutput {
		var data any
		if err := json.Unmarshal([]byte(output), &data); err == nil {
			return &tools.Result{
				Success: true,
				Message: "Simulation history",
				Data:    map[string]any{"history": data},
			}, nil
		}
	}

	return &tools.Result{
		Success: true,
		Message: "Simulation history",
		Data:    map[string]any{"output": output},
	}, nil
}

func init() {
	// Register unified simulation tools
	tools.Register(&SimulationRunTool{})
	tools.Register(&SimulationListTool{})
	tools.Register(&SimulationStatusTool{})
	tools.Register(&SimulationHistoryTool{})
}
