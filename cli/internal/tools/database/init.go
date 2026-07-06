package database

import (
	"github.com/laborforge/cli/internal/tools"
)

func init() {
	// Register all database tools with the global registry
	tools.Register(&MigrateTool{})
	tools.Register(&MigrationStatusTool{})
	tools.Register(&SeedTool{})
	tools.Register(&BackupTool{})
	tools.Register(&RestoreTool{})
}
