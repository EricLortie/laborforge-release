// Package cli provides command-line interface commands
package cli

import (
	"github.com/laborforge/cli/internal/logging"
	"github.com/spf13/cobra"

	// Import tool packages to trigger auto-registration via init()
	_ "github.com/laborforge/cli/internal/tools/catalogtools"
	_ "github.com/laborforge/cli/internal/tools/cloud"
	_ "github.com/laborforge/cli/internal/tools/cloud/gcp"
	_ "github.com/laborforge/cli/internal/tools/computercontrol"
	_ "github.com/laborforge/cli/internal/tools/config"
	_ "github.com/laborforge/cli/internal/tools/database"
	_ "github.com/laborforge/cli/internal/tools/degradation"
	_ "github.com/laborforge/cli/internal/tools/docker"
	_ "github.com/laborforge/cli/internal/tools/export"
	_ "github.com/laborforge/cli/internal/tools/federation"
	_ "github.com/laborforge/cli/internal/tools/healthtools"
	_ "github.com/laborforge/cli/internal/tools/installtools"
	_ "github.com/laborforge/cli/internal/tools/lifecycle"
	_ "github.com/laborforge/cli/internal/tools/mcp"
	_ "github.com/laborforge/cli/internal/tools/memorytools"
	_ "github.com/laborforge/cli/internal/tools/openclaw"
	_ "github.com/laborforge/cli/internal/tools/packages"
	_ "github.com/laborforge/cli/internal/tools/passwordgate"
	_ "github.com/laborforge/cli/internal/tools/rebuildtools"
	_ "github.com/laborforge/cli/internal/tools/remoteops"
	_ "github.com/laborforge/cli/internal/tools/simulation"
	_ "github.com/laborforge/cli/internal/tools/skilltools"
	_ "github.com/laborforge/cli/internal/tools/smoketools"
	_ "github.com/laborforge/cli/internal/tools/system"
	_ "github.com/laborforge/cli/internal/tools/testtools"
	_ "github.com/laborforge/cli/internal/tools/workflow"
)

// BuildInfo contains version information
type BuildInfo struct {
	Version string
	Commit  string
	Date    string
}

// CLI holds the command-line interface configuration
type CLI struct {
	rootCmd   *cobra.Command
	buildInfo BuildInfo
	logger    logging.Logger
}

// New creates a new CLI instance
func New(info BuildInfo) *CLI {
	c := &CLI{
		buildInfo: info,
		logger:    logging.Default(),
	}

	c.rootCmd = c.newRootCommand()
	c.registerCommands()

	return c
}

// Execute runs the CLI
func (c *CLI) Execute() error {
	return c.rootCmd.Execute()
}

// registerCommands adds all subcommands
func (c *CLI) registerCommands() {
	// Core commands
	c.rootCmd.AddCommand(c.newVersionCommand())
	c.rootCmd.AddCommand(c.newSetupCommand())

	// Diagnostic commands
	c.rootCmd.AddCommand(c.newDoctorCommand())
	c.rootCmd.AddCommand(c.newHealthCommand())
	c.rootCmd.AddCommand(c.newStatusCommand())
	c.rootCmd.AddCommand(c.newDetectCommand())
	c.rootCmd.AddCommand(c.newBootstrapCommand())
	c.rootCmd.AddCommand(c.newCleanupCommand())
	c.rootCmd.AddCommand(c.newResetCommand())
	c.rootCmd.AddCommand(c.newAnalyzeCommand())
	c.rootCmd.AddCommand(c.newStatsCommand())

	// Lifecycle commands
	c.rootCmd.AddCommand(c.newLaunchCommand())
	c.rootCmd.AddCommand(c.newSyncCommand())
	c.rootCmd.AddCommand(c.newInstanceCommand())
	c.rootCmd.AddCommand(c.newAutonomyCommand())
	c.rootCmd.AddCommand(c.newImageCommand())
	c.rootCmd.AddCommand(c.newProdSecretCommand())
	c.rootCmd.AddCommand(c.newAgentCommand())
	c.rootCmd.AddCommand(c.newInstallCommand())
	c.rootCmd.AddCommand(c.newStartCommand())
	c.rootCmd.AddCommand(c.newStopCommand())
	c.rootCmd.AddCommand(c.newLogsCommand())
	c.rootCmd.AddCommand(c.newUpgradeCommand())
	c.rootCmd.AddCommand(c.newBackupCommand())
	c.rootCmd.AddCommand(c.newUninstallCommand())
	c.rootCmd.AddCommand(c.newRecoverCommand())

	// Database commands
	c.rootCmd.AddCommand(c.newMigrateCommand())

	// Configuration commands
	c.rootCmd.AddCommand(c.newConfigCommand())
	c.rootCmd.AddCommand(c.newPackageCommand())

	// Simulation command - standalone simulation interface
	c.rootCmd.AddCommand(c.newSimulationCommand())

	// Tools command - direct access to all registered tools
	c.rootCmd.AddCommand(c.newToolsCommand())

	// Computer control command
	c.rootCmd.AddCommand(c.newControlCommand())

	// Memory system commands (purge, purge-audit)
	c.rootCmd.AddCommand(c.newMemoryCommand())
}
