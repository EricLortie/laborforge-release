// Package catalogtools provides bundle and ecosystem catalog tools for the LaborForge CLI.
package catalogtools

import (
	"fmt"
	"strings"

	"github.com/laborforge/cli/internal/catalog"
	"github.com/laborforge/cli/internal/tools"
)

// ListBundlesTool lists available bundles
type ListBundlesTool struct {
	loader *catalog.Loader
}

func NewListBundlesTool() *ListBundlesTool {
	return &ListBundlesTool{
		loader: catalog.DefaultLoader(),
	}
}

func (t *ListBundlesTool) Name() string { return "list_bundles" }

func (t *ListBundlesTool) Description() string {
	return "List all available installation bundles with their descriptions and components"
}

func (t *ListBundlesTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
	}
}

func (t *ListBundlesTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category: tools.CategoryCatalog,
	}
}

func (t *ListBundlesTool) Execute(args map[string]any) (*tools.Result, error) {
	index, err := t.loader.Load()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to load catalog: " + err.Error(),
		}, nil
	}

	var bundles []map[string]any
	for name, bundle := range index.Bundles {
		bundles = append(bundles, map[string]any{
			"name":            name,
			"display_name":    bundle.DisplayName,
			"description":     bundle.Description,
			"ecosystems":      bundle.Ecosystems,
			"integrations":    bundle.Integrations,
			"recommended_for": bundle.RecommendedFor,
			"default":         bundle.Default,
		})
	}

	// Build human-readable message
	var msg strings.Builder
	msg.WriteString("Available bundles:\n")
	for _, bundle := range index.Bundles {
		defaultTag := ""
		if bundle.Default {
			defaultTag = " (default)"
		}
		msg.WriteString(fmt.Sprintf("\n• %s%s\n", bundle.DisplayName, defaultTag))
		msg.WriteString(fmt.Sprintf("  %s\n", bundle.Description))
		msg.WriteString(fmt.Sprintf("  Ecosystems: %s\n", strings.Join(bundle.Ecosystems, ", ")))
		if len(bundle.Integrations) > 0 {
			msg.WriteString(fmt.Sprintf("  Integrations: %s\n", strings.Join(bundle.Integrations, ", ")))
		}
	}

	return &tools.Result{
		Success: true,
		Message: msg.String(),
		Data: map[string]any{
			"bundles": bundles,
		},
	}, nil
}

// GetBundleTool gets detailed info about a specific bundle
type GetBundleTool struct {
	loader *catalog.Loader
}

func NewGetBundleTool() *GetBundleTool {
	return &GetBundleTool{
		loader: catalog.DefaultLoader(),
	}
}

func (t *GetBundleTool) Name() string { return "get_bundle" }

func (t *GetBundleTool) Description() string {
	return "Get detailed information about a specific installation bundle"
}

func (t *GetBundleTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"name": map[string]any{
				"type":        "string",
				"description": "Bundle name (minimal, standard, full, consolidated)",
			},
		},
		"required": []string{"name"},
	}
}

func (t *GetBundleTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category: tools.CategoryCatalog,
	}
}

func (t *GetBundleTool) Execute(args map[string]any) (*tools.Result, error) {
	name, _ := args["name"].(string)
	if name == "" {
		return &tools.Result{
			Success: false,
			Error:   "Bundle name is required",
		}, nil
	}

	details, err := t.loader.GetBundleDetails(name)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Bundle not found: " + name,
		}, nil
	}

	// Build human-readable message
	var msg strings.Builder
	msg.WriteString(fmt.Sprintf("Bundle: %s\n", details.DisplayName))
	msg.WriteString(fmt.Sprintf("Description: %s\n\n", details.Description))

	msg.WriteString("Ecosystems:\n")
	for _, eco := range details.Ecosystems {
		msg.WriteString(fmt.Sprintf("  • %s - %s (%d agents)\n", eco.DisplayName, eco.Description, eco.AgentsCount))
	}

	if len(details.Integrations) > 0 {
		msg.WriteString("\nIntegrations:\n")
		for _, intg := range details.Integrations {
			msg.WriteString(fmt.Sprintf("  • %s - %s\n", intg.DisplayName, intg.Description))
		}
	}

	msg.WriteString(fmt.Sprintf("\nResource Requirements:\n"))
	msg.WriteString(fmt.Sprintf("  RAM: %s minimum\n", details.Resources.MinRAM))
	msg.WriteString(fmt.Sprintf("  Disk: %s minimum\n", details.Resources.MinDisk))
	msg.WriteString(fmt.Sprintf("  CPU: %d cores minimum\n", details.Resources.MinCPU))

	return &tools.Result{
		Success: true,
		Message: msg.String(),
		Data: map[string]any{
			"name":            details.Name,
			"display_name":    details.DisplayName,
			"description":     details.Description,
			"ecosystems":      details.Ecosystems,
			"integrations":    details.Integrations,
			"resources":       details.Resources,
			"recommended_for": details.RecommendedFor,
		},
	}, nil
}

// ListEcosystemsTool lists available ecosystems
type ListEcosystemsTool struct {
	loader *catalog.Loader
}

func NewListEcosystemsTool() *ListEcosystemsTool {
	return &ListEcosystemsTool{
		loader: catalog.DefaultLoader(),
	}
}

func (t *ListEcosystemsTool) Name() string { return "list_ecosystems" }

func (t *ListEcosystemsTool) Description() string {
	return "List all available ecosystems that can be installed"
}

func (t *ListEcosystemsTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
	}
}

func (t *ListEcosystemsTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category: tools.CategoryCatalog,
	}
}

func (t *ListEcosystemsTool) Execute(args map[string]any) (*tools.Result, error) {
	index, err := t.loader.Load()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to load catalog: " + err.Error(),
		}, nil
	}

	var ecosystems []map[string]any
	var msg strings.Builder
	msg.WriteString("Available ecosystems:\n")

	for name, eco := range index.Ecosystems {
		ecosystems = append(ecosystems, map[string]any{
			"name":         name,
			"display_name": eco.DisplayName,
			"description":  eco.Description,
			"agents_count": eco.AgentsCount,
			"features":     eco.Features,
			"required":     eco.Required,
		})

		requiredTag := ""
		if eco.Required {
			requiredTag = " (required)"
		}
		msg.WriteString(fmt.Sprintf("\n• %s%s\n", eco.DisplayName, requiredTag))
		msg.WriteString(fmt.Sprintf("  %s\n", eco.Description))
		msg.WriteString(fmt.Sprintf("  Agents: %d\n", eco.AgentsCount))
		msg.WriteString(fmt.Sprintf("  Features: %s\n", strings.Join(eco.Features, ", ")))
	}

	return &tools.Result{
		Success: true,
		Message: msg.String(),
		Data: map[string]any{
			"ecosystems": ecosystems,
		},
	}, nil
}

// ListIntegrationsTool lists available integrations
type ListIntegrationsTool struct {
	loader *catalog.Loader
}

func NewListIntegrationsTool() *ListIntegrationsTool {
	return &ListIntegrationsTool{
		loader: catalog.DefaultLoader(),
	}
}

func (t *ListIntegrationsTool) Name() string { return "list_integrations" }

func (t *ListIntegrationsTool) Description() string {
	return "List all available third-party integrations"
}

func (t *ListIntegrationsTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
	}
}

func (t *ListIntegrationsTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category: tools.CategoryCatalog,
	}
}

func (t *ListIntegrationsTool) Execute(args map[string]any) (*tools.Result, error) {
	index, err := t.loader.Load()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to load catalog: " + err.Error(),
		}, nil
	}

	var integrations []map[string]any
	var msg strings.Builder
	msg.WriteString("Available integrations:\n")

	for name, intg := range index.Integrations {
		integrations = append(integrations, map[string]any{
			"name":               name,
			"display_name":       intg.DisplayName,
			"description":        intg.Description,
			"features":           intg.Features,
			"requires_container": intg.RequiresContainer,
			"requires_api_key":   intg.RequiresAPIKey,
		})

		msg.WriteString(fmt.Sprintf("\n• %s\n", intg.DisplayName))
		msg.WriteString(fmt.Sprintf("  %s\n", intg.Description))
		msg.WriteString(fmt.Sprintf("  Features: %s\n", strings.Join(intg.Features, ", ")))

		var requirements []string
		if intg.RequiresContainer {
			requirements = append(requirements, "Docker container")
		}
		if intg.RequiresAPIKey {
			requirements = append(requirements, "API key")
		}
		if len(requirements) > 0 {
			msg.WriteString(fmt.Sprintf("  Requires: %s\n", strings.Join(requirements, ", ")))
		}
	}

	return &tools.Result{
		Success: true,
		Message: msg.String(),
		Data: map[string]any{
			"integrations": integrations,
		},
	}, nil
}
