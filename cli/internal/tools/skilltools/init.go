// Package skilltools provides external skill discovery and import tools.
//
// These tools connect to the LaborForge API to:
// - Search external skill registries (ClawHub, MCP Registry)
// - Preview skills before import
// - Import skills into the local database
// - Sync imported skills with their source registry
package skilltools

import (
	"github.com/laborforge/cli/internal/tools"
)

func init() {
	// Register all skill tools with the global registry
	tools.Register(NewSkillSearchTool())
	tools.Register(NewSkillPreviewTool())
	tools.Register(NewSkillImportTool())
	tools.Register(NewSkillListTool())
	tools.Register(NewSkillSyncTool())
	tools.Register(NewRegistryListTool())
}
