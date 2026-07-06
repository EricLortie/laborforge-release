package cli

import (
	"fmt"
	"os"

	"github.com/laborforge/cli/internal/app"
	"github.com/laborforge/cli/internal/detect"
	"github.com/laborforge/cli/internal/install"
	"github.com/laborforge/cli/internal/tools"
	"github.com/laborforge/cli/internal/ui"
	"github.com/spf13/cobra"
)

func (c *CLI) newInstallCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "install",
		Short: "Install LaborForge (non-interactive)",
		Long: `Install LaborForge with the specified bundle and target environment.

Bundles:
  minimal   - Core services only (API, database, vector store)
  standard  - Standard deployment with workers and frontend
  full      - Full deployment with all optional services

Targets:
  docker     - Local Docker deployment (default)
  kubernetes - Kubernetes cluster deployment
  gcp        - Google Cloud Platform
  aws        - Amazon Web Services
  azure      - Microsoft Azure

Local Mode (--local):
  Automatically detects system resources and configures optimal settings:
  - Selects appropriate memory profile based on available RAM
  - Auto-configures Ollama if available for local LLM
  - Chooses compose files suited for your hardware`,
		RunE: func(cmd *cobra.Command, args []string) error {
			bundle, _ := cmd.Flags().GetString("bundle")
			target, _ := cmd.Flags().GetString("target")
			yes, _ := cmd.Flags().GetBool("yes")
			skipChecks, _ := cmd.Flags().GetBool("skip-checks")
			local, _ := cmd.Flags().GetBool("local")

			// Local mode: auto-detect and configure
			if local {
				return c.runLocalInstall(yes, skipChecks)
			}

			// Check platform state first
			if !skipChecks {
				detector := install.NewStateDetector("")
				state, _ := detector.Detect()

				// Check prerequisites
				if state.State == install.StatePrerequisitesMissing {
					fmt.Println(ui.SectionHeader("Prerequisites Check"))
					fmt.Println()
					registry := tools.Global()
					result, _ := registry.Execute("prerequisite_check", nil)
					if result != nil {
						fmt.Println(result.Message)
					}
					if !yes {
						return fmt.Errorf("prerequisites not met - install required components or use --skip-checks")
					}
				}

				// Warn if already operational
				if state.State == install.StateOperational {
					fmt.Println(ui.WarningMessage("LaborForge is already operational"))
					fmt.Println("  Use 'laborforge stop' to stop services first")
					fmt.Println("  Or use --skip-checks to proceed anyway")
					if !yes {
						return nil
					}
				}
			}

			return app.Install(bundle, target, yes)
		},
	}

	cmd.Flags().StringP("bundle", "b", "standard", "Bundle to install (minimal, standard, full)")
	cmd.Flags().StringP("target", "t", "docker", "Target environment (docker, kubernetes, gcp, aws, azure)")
	cmd.Flags().BoolP("yes", "y", false, "Skip confirmation prompts")
	cmd.Flags().Bool("skip-checks", false, "Skip prerequisite and state checks")
	cmd.Flags().BoolP("local", "l", false, "Auto-detect system resources and optimize for local installation")

	return cmd
}

// runLocalInstall performs hardware-aware local installation
func (c *CLI) runLocalInstall(skipConfirm, skipChecks bool) error {
	fmt.Println(ui.SectionHeader("Local Installation"))
	fmt.Println()

	// Detect system capabilities
	fmt.Println("Detecting system capabilities...")
	detector := detect.NewDetector()
	state := detector.DetectForLocalInstall()

	// Display hardware info
	fmt.Println()
	fmt.Println(ui.SectionHeader("System Hardware"))
	fmt.Printf("  Platform:     %s/%s\n", state.Hardware.Platform, state.Hardware.Architecture)
	fmt.Printf("  CPU Cores:    %d\n", state.Hardware.CPUCores)
	fmt.Printf("  Total RAM:    %d MB (%.1f GB)\n", state.Hardware.TotalMemoryMB, float64(state.Hardware.TotalMemoryMB)/1024)
	fmt.Printf("  Available:    %d MB (%.1f GB)\n", state.Hardware.AvailableMemoryMB, float64(state.Hardware.AvailableMemoryMB)/1024)
	fmt.Printf("  Free Disk:    %d MB (%.1f GB)\n", state.Hardware.DiskFreeMB, float64(state.Hardware.DiskFreeMB)/1024)

	// Display Ollama status
	fmt.Println()
	fmt.Println(ui.SectionHeader("Local LLM (Ollama)"))
	if state.Ollama.Available {
		fmt.Printf("  Status:       Available (v%s)\n", state.Ollama.Version)
		fmt.Printf("  Models:       %d installed\n", state.Ollama.ModelsTotal)
		if len(state.Ollama.ModelsLoaded) > 0 {
			models := state.Ollama.ModelsLoaded
			if len(models) > 3 {
				models = append(models[:3], "...")
			}
			fmt.Printf("  Available:    %s\n", joinStrings(models, ", "))
		}
		if state.Ollama.DefaultModel != "" {
			fmt.Printf("  Suggested:    %s\n", state.Ollama.DefaultModel)
		}
	} else {
		fmt.Println("  Status:       Not detected")
		fmt.Println("  Install:      https://ollama.ai")
	}

	// Display recommended profile
	fmt.Println()
	fmt.Println(ui.SectionHeader("Recommended Configuration"))
	fmt.Printf("  Profile:      %s\n", state.LocalProfile.Profile)
	fmt.Printf("  Reason:       %s\n", state.LocalProfile.Reason)
	fmt.Printf("  LLM Provider: %s\n", state.LocalProfile.SuggestedLLM)
	if state.LocalProfile.SuggestedModel != "" {
		fmt.Printf("  LLM Model:    %s\n", state.LocalProfile.SuggestedModel)
	}

	// Display warnings
	if len(state.LocalProfile.Warnings) > 0 {
		fmt.Println()
		fmt.Println(ui.SectionHeader("Warnings"))
		for _, w := range state.LocalProfile.Warnings {
			fmt.Printf("  - %s\n", w)
		}
	}

	// Check prerequisites
	if !skipChecks {
		if !state.Prerequisites.DockerInstalled {
			return fmt.Errorf("Docker is not installed - please install Docker Desktop first")
		}
		if !state.Prerequisites.DockerRunning {
			return fmt.Errorf("Docker is not running - please start Docker Desktop")
		}
		if !state.Prerequisites.ComposeAvailable {
			return fmt.Errorf("Docker Compose is not available")
		}
	}

	// Confirm installation
	if !skipConfirm {
		fmt.Println()
		fmt.Print("Proceed with installation? [y/N]: ")
		var response string
		fmt.Scanln(&response)
		if response != "y" && response != "Y" {
			fmt.Println("Installation cancelled")
			return nil
		}
	}

	// Set environment for Ollama if available
	if state.Ollama.Available && state.Ollama.ModelsTotal > 0 {
		// Configure CLI to use Ollama
		fmt.Println()
		fmt.Println("Configuring Ollama as LLM provider...")
		os.Setenv("LABORFORGE_LLM_PROVIDER", "ollama")
		if state.Ollama.DefaultModel != "" {
			os.Setenv("LABORFORGE_LLM_MODEL", state.Ollama.DefaultModel)
		}
	}

	// Perform installation with selected compose files
	fmt.Println()
	fmt.Println("Starting installation...")

	// Map profile to bundle
	bundle := "standard"
	switch state.LocalProfile.Profile {
	case "ultra-low", "low":
		bundle = "minimal"
	case "full":
		bundle = "full"
	}

	return app.InstallLocal(bundle, state.LocalProfile.ComposeFiles)
}

func joinStrings(strs []string, sep string) string {
	if len(strs) == 0 {
		return ""
	}
	result := strs[0]
	for i := 1; i < len(strs); i++ {
		result += sep + strs[i]
	}
	return result
}

// runInstall executes installation for a specific bundle (used by menu mode)
func (c *CLI) runInstall(bundle string) {
	fmt.Println(ui.SectionHeader(fmt.Sprintf("Installing %s Bundle", bundle)))
	if err := app.Install(bundle, "docker", true); err != nil {
		fmt.Println(ui.ErrorMessage(err.Error()))
	}
}
