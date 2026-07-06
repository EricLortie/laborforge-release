package skilltools

import (
	"fmt"
	"strings"

	"github.com/laborforge/cli/internal/tools"
)

// =============================================================================
// RegistryListTool - List available skill registries
// =============================================================================

type RegistryListTool struct {
	client *APIClient
}

func NewRegistryListTool() *RegistryListTool {
	return &RegistryListTool{client: NewAPIClient()}
}

func (t *RegistryListTool) Name() string { return "skill_registries" }

func (t *RegistryListTool) Description() string {
	return "List available external skill registries (ClawHub, MCP Registry)"
}

func (t *RegistryListTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
	}
}

func (t *RegistryListTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category: tools.CategorySkill,
	}
}

func (t *RegistryListTool) Execute(args map[string]any) (*tools.Result, error) {
	result, err := t.client.ListRegistries()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to list registries: " + err.Error(),
		}, nil
	}

	var msg strings.Builder
	msg.WriteString("Available Skill Registries:\n")

	for _, reg := range result.Registries {
		status := "enabled"
		if !reg.IsEnabled {
			status = "disabled"
		}
		system := ""
		if reg.IsSystem {
			system = " (system)"
		}

		msg.WriteString(fmt.Sprintf("\n• %s%s [%s]\n", reg.Name, system, status))
		msg.WriteString(fmt.Sprintf("  Slug: %s\n", reg.Slug))
		msg.WriteString(fmt.Sprintf("  %s\n", reg.Description))
	}

	return &tools.Result{
		Success: true,
		Message: msg.String(),
		Data: map[string]any{
			"registries": result.Registries,
			"total":      result.Total,
		},
	}, nil
}

// =============================================================================
// SkillSearchTool - Search for skills in external registries
// =============================================================================

type SkillSearchTool struct {
	client *APIClient
}

func NewSkillSearchTool() *SkillSearchTool {
	return &SkillSearchTool{client: NewAPIClient()}
}

func (t *SkillSearchTool) Name() string { return "skill_search" }

func (t *SkillSearchTool) Description() string {
	return "Search for skills in external registries (ClawHub, MCP Registry). Use this to discover AI skills for browser automation, coding, research, and more."
}

func (t *SkillSearchTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"query": map[string]any{
				"type":        "string",
				"description": "Search query (e.g., 'browser automation', 'github', 'code review')",
			},
			"registry": map[string]any{
				"type":        "string",
				"description": "Registry to search: 'clawhub' or 'mcp-registry' (default: clawhub)",
				"default":     "clawhub",
			},
			"limit": map[string]any{
				"type":        "integer",
				"description": "Maximum results to return (default: 10)",
				"default":     10,
			},
		},
		"required": []string{"query"},
	}
}

func (t *SkillSearchTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category: tools.CategorySkill,
	}
}

func (t *SkillSearchTool) Execute(args map[string]any) (*tools.Result, error) {
	query, _ := args["query"].(string)
	registry, _ := args["registry"].(string)
	limit, _ := args["limit"].(float64)

	if registry == "" {
		registry = "clawhub"
	}
	if limit == 0 {
		limit = 10
	}

	result, err := t.client.SearchSkills(registry, query, int(limit))
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Search failed: " + err.Error(),
		}, nil
	}

	var msg strings.Builder
	msg.WriteString(fmt.Sprintf("Found %d skills matching '%s' in %s:\n", result.Total, query, registry))

	for _, skill := range result.Results {
		imported := ""
		if skill.IsImported {
			imported = " [imported]"
		}

		msg.WriteString(fmt.Sprintf("\n• %s%s\n", skill.Name, imported))
		msg.WriteString(fmt.Sprintf("  Slug: %s\n", skill.Slug))
		if skill.Description != "" {
			desc := skill.Description
			if len(desc) > 100 {
				desc = desc[:100] + "..."
			}
			msg.WriteString(fmt.Sprintf("  %s\n", desc))
		}
		if skill.Category != "" {
			msg.WriteString(fmt.Sprintf("  Category: %s\n", skill.Category))
		}
		if skill.Author != "" {
			msg.WriteString(fmt.Sprintf("  Author: %s\n", skill.Author))
		}
		if skill.Stars > 0 {
			msg.WriteString(fmt.Sprintf("  Stars: %d\n", skill.Stars))
		}
	}

	if result.Total > len(result.Results) {
		msg.WriteString(fmt.Sprintf("\n... and %d more. Use skill_preview to see details.\n", result.Total-len(result.Results)))
	}

	return &tools.Result{
		Success: true,
		Message: msg.String(),
		Data: map[string]any{
			"results":  result.Results,
			"total":    result.Total,
			"query":    query,
			"registry": registry,
		},
	}, nil
}

// =============================================================================
// SkillPreviewTool - Preview a skill before import
// =============================================================================

type SkillPreviewTool struct {
	client *APIClient
}

func NewSkillPreviewTool() *SkillPreviewTool {
	return &SkillPreviewTool{client: NewAPIClient()}
}

func (t *SkillPreviewTool) Name() string { return "skill_preview" }

func (t *SkillPreviewTool) Description() string {
	return "Preview detailed information about a skill before importing it. Shows prompt template, required tools, and metadata."
}

func (t *SkillPreviewTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"slug": map[string]any{
				"type":        "string",
				"description": "Skill slug from search results",
			},
			"registry": map[string]any{
				"type":        "string",
				"description": "Registry slug (clawhub or mcp-registry)",
				"default":     "clawhub",
			},
		},
		"required": []string{"slug"},
	}
}

func (t *SkillPreviewTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category: tools.CategorySkill,
	}
}

func (t *SkillPreviewTool) Execute(args map[string]any) (*tools.Result, error) {
	slug, _ := args["slug"].(string)
	registry, _ := args["registry"].(string)

	if slug == "" {
		return &tools.Result{
			Success: false,
			Error:   "Skill slug is required",
		}, nil
	}
	if registry == "" {
		registry = "clawhub"
	}

	preview, err := t.client.PreviewSkill(registry, slug)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Preview failed: " + err.Error(),
		}, nil
	}

	var msg strings.Builder
	msg.WriteString(fmt.Sprintf("Skill: %s\n", preview.Name))
	msg.WriteString(fmt.Sprintf("Slug: %s\n", preview.Slug))

	if preview.AlreadyImported {
		msg.WriteString(fmt.Sprintf("Status: Already imported (ID: %d)\n", preview.LocalSkillID))
	}

	msg.WriteString(fmt.Sprintf("\nDescription:\n%s\n", preview.Description))

	if preview.Category != "" {
		msg.WriteString(fmt.Sprintf("\nCategory: %s\n", preview.Category))
	}
	if preview.Author != "" {
		msg.WriteString(fmt.Sprintf("Author: %s\n", preview.Author))
	}
	if preview.Version != "" {
		msg.WriteString(fmt.Sprintf("Version: %s\n", preview.Version))
	}
	if preview.License != "" {
		msg.WriteString(fmt.Sprintf("License: %s\n", preview.License))
	}

	if len(preview.RequiredTools) > 0 {
		msg.WriteString(fmt.Sprintf("\nRequired Tools: %s\n", strings.Join(preview.RequiredTools, ", ")))
	}

	if len(preview.Tags) > 0 {
		msg.WriteString(fmt.Sprintf("Tags: %s\n", strings.Join(preview.Tags, ", ")))
	}

	if preview.PromptTemplate != "" {
		template := preview.PromptTemplate
		if len(template) > 500 {
			template = template[:500] + "\n... (truncated)"
		}
		msg.WriteString(fmt.Sprintf("\nPrompt Template:\n%s\n", template))
	}

	if !preview.AlreadyImported {
		msg.WriteString(fmt.Sprintf("\nTo import: skill_import --slug %s --registry %s\n", slug, registry))
	}

	return &tools.Result{
		Success: true,
		Message: msg.String(),
		Data: map[string]any{
			"skill":            preview,
			"already_imported": preview.AlreadyImported,
		},
	}, nil
}

// =============================================================================
// SkillImportTool - Import a skill from external registry
// =============================================================================

type SkillImportTool struct {
	client *APIClient
}

func NewSkillImportTool() *SkillImportTool {
	return &SkillImportTool{client: NewAPIClient()}
}

func (t *SkillImportTool) Name() string { return "skill_import" }

func (t *SkillImportTool) Description() string {
	return "Import a skill from an external registry into the local skill database. Imported skills become available to all agents."
}

func (t *SkillImportTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"slug": map[string]any{
				"type":        "string",
				"description": "Skill slug to import",
			},
			"registry": map[string]any{
				"type":        "string",
				"description": "Source registry (clawhub or mcp-registry)",
				"default":     "clawhub",
			},
			"sync_policy": map[string]any{
				"type":        "string",
				"description": "How to sync with source: 'manual', 'daily', or 'on_access'",
				"default":     "manual",
			},
		},
		"required": []string{"slug"},
	}
}

func (t *SkillImportTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category: tools.CategorySkill,
	}
}

func (t *SkillImportTool) Execute(args map[string]any) (*tools.Result, error) {
	slug, _ := args["slug"].(string)
	registry, _ := args["registry"].(string)
	syncPolicy, _ := args["sync_policy"].(string)

	if slug == "" {
		return &tools.Result{
			Success: false,
			Error:   "Skill slug is required",
		}, nil
	}
	if registry == "" {
		registry = "clawhub"
	}
	if syncPolicy == "" {
		syncPolicy = "manual"
	}

	result, err := t.client.ImportSkill(registry, slug, syncPolicy)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Import failed: " + err.Error(),
		}, nil
	}

	if !result.Success {
		return &tools.Result{
			Success: false,
			Error:   "Import failed: " + result.Error,
		}, nil
	}

	msg := fmt.Sprintf("Successfully imported skill '%s' (ID: %d)\n", result.SkillSlug, result.SkillID)
	msg += fmt.Sprintf("Sync policy: %s\n", syncPolicy)
	msg += "\nThe skill is now available to all agents in this ecosystem."

	return &tools.Result{
		Success: true,
		Message: msg,
		Data: map[string]any{
			"skill_id":    result.SkillID,
			"skill_slug":  result.SkillSlug,
			"sync_policy": syncPolicy,
		},
	}, nil
}

// =============================================================================
// SkillListTool - List imported skills
// =============================================================================

type SkillListTool struct {
	client *APIClient
}

func NewSkillListTool() *SkillListTool {
	return &SkillListTool{client: NewAPIClient()}
}

func (t *SkillListTool) Name() string { return "skill_list" }

func (t *SkillListTool) Description() string {
	return "List skills imported from external registries. Shows sync status and source information."
}

func (t *SkillListTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
	}
}

func (t *SkillListTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category: tools.CategorySkill,
	}
}

func (t *SkillListTool) Execute(args map[string]any) (*tools.Result, error) {
	result, err := t.client.ListImportedSkills()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to list skills: " + err.Error(),
		}, nil
	}

	if len(result.Skills) == 0 {
		return &tools.Result{
			Success: true,
			Message: "No skills have been imported from external registries.\n\nUse skill_search to find skills, then skill_import to import them.",
			Data: map[string]any{
				"skills": []any{},
				"total":  0,
			},
		}, nil
	}

	var msg strings.Builder
	msg.WriteString(fmt.Sprintf("Imported Skills (%d):\n", result.Total))

	for _, skill := range result.Skills {
		syncStatus := ""
		if skill.NeedsSync {
			syncStatus = " [needs sync]"
		}

		msg.WriteString(fmt.Sprintf("\n• %s (ID: %d)%s\n", skill.Name, skill.ID, syncStatus))
		msg.WriteString(fmt.Sprintf("  Slug: %s\n", skill.Slug))
		msg.WriteString(fmt.Sprintf("  Source: %s/%s v%s\n", skill.SourceRegistry, skill.SourceSlug, skill.SourceVersion))
		msg.WriteString(fmt.Sprintf("  Sync Policy: %s\n", skill.SyncPolicy))
		if skill.LastSyncedAt != "" {
			msg.WriteString(fmt.Sprintf("  Last Synced: %s\n", skill.LastSyncedAt))
		}
	}

	return &tools.Result{
		Success: true,
		Message: msg.String(),
		Data: map[string]any{
			"skills": result.Skills,
			"total":  result.Total,
		},
	}, nil
}

// =============================================================================
// SkillSyncTool - Sync an imported skill with its source
// =============================================================================

type SkillSyncTool struct {
	client *APIClient
}

func NewSkillSyncTool() *SkillSyncTool {
	return &SkillSyncTool{client: NewAPIClient()}
}

func (t *SkillSyncTool) Name() string { return "skill_sync" }

func (t *SkillSyncTool) Description() string {
	return "Sync an imported skill with its source registry to get the latest version."
}

func (t *SkillSyncTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"skill_id": map[string]any{
				"type":        "integer",
				"description": "ID of the imported skill to sync",
			},
		},
		"required": []string{"skill_id"},
	}
}

func (t *SkillSyncTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category: tools.CategorySkill,
	}
}

func (t *SkillSyncTool) Execute(args map[string]any) (*tools.Result, error) {
	skillID, _ := args["skill_id"].(float64)

	if skillID == 0 {
		return &tools.Result{
			Success: false,
			Error:   "skill_id is required",
		}, nil
	}

	result, err := t.client.SyncSkill(int(skillID))
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Sync failed: " + err.Error(),
		}, nil
	}

	var msg string
	if result.WasUpdated {
		msg = fmt.Sprintf("Skill updated from v%s to v%s", result.OldVersion, result.NewVersion)
	} else {
		msg = "Skill is already up to date"
	}

	return &tools.Result{
		Success: result.Success,
		Message: msg,
		Data: map[string]any{
			"was_updated": result.WasUpdated,
			"old_version": result.OldVersion,
			"new_version": result.NewVersion,
		},
	}, nil
}
