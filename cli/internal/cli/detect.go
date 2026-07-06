package cli

import (
	"encoding/json"
	"fmt"

	"github.com/laborforge/cli/internal/detect"
	"github.com/laborforge/cli/internal/ui"
	"github.com/spf13/cobra"
)

func (c *CLI) newDetectCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "detect",
		Short: "Detect system capabilities for local installation",
		Long: `Analyze system hardware, software, and configuration to determine
the optimal installation profile for your machine.

This command checks:
  - CPU cores and architecture
  - Available RAM and disk space
  - Docker and Docker Compose availability
  - Ollama (local LLM) status and available models
  - Existing LLM provider configuration

Use this before 'laborforge install --local' to preview what will be configured.`,
		RunE: func(cmd *cobra.Command, args []string) error {
			jsonOutput, _ := cmd.Flags().GetBool("json")
			return c.runDetect(jsonOutput)
		},
	}

	cmd.Flags().Bool("json", false, "Output in JSON format")

	return cmd
}

func (c *CLI) runDetect(jsonOutput bool) error {
	detector := detect.NewDetector()
	state := detector.DetectForLocalInstall()

	if jsonOutput {
		return c.outputDetectJSON(state)
	}

	return c.outputDetectHuman(state)
}

func (c *CLI) outputDetectJSON(state *detect.SystemState) error {
	output := map[string]any{
		"state":         state.State.String(),
		"mode":          state.Mode.String(),
		"detected_at":   state.DetectedAt,
		"summary":       state.Summary,
		"issues":        state.Issues,
		"prerequisites": state.Prerequisites,
		"docker":        state.Docker,
		"api":           state.API,
		"config":        state.Config,
		"hardware": map[string]any{
			"platform":            state.Hardware.Platform,
			"architecture":        state.Hardware.Architecture,
			"cpu_cores":           state.Hardware.CPUCores,
			"total_memory_mb":     state.Hardware.TotalMemoryMB,
			"available_memory_mb": state.Hardware.AvailableMemoryMB,
			"disk_free_mb":        state.Hardware.DiskFreeMB,
		},
		"ollama": map[string]any{
			"available":     state.Ollama.Available,
			"url":           state.Ollama.URL,
			"version":       state.Ollama.Version,
			"models_total":  state.Ollama.ModelsTotal,
			"models":        state.Ollama.ModelsLoaded,
			"default_model": state.Ollama.DefaultModel,
			"error":         state.Ollama.Error,
		},
		"local_profile": map[string]any{
			"profile":         state.LocalProfile.Profile,
			"compose_files":   state.LocalProfile.ComposeFiles,
			"reason":          state.LocalProfile.Reason,
			"ollama_ready":    state.LocalProfile.OllamaReady,
			"suggested_llm":   state.LocalProfile.SuggestedLLM,
			"suggested_model": state.LocalProfile.SuggestedModel,
			"warnings":        state.LocalProfile.Warnings,
		},
	}

	data, err := json.MarshalIndent(output, "", "  ")
	if err != nil {
		return err
	}
	fmt.Println(string(data))
	return nil
}

func (c *CLI) outputDetectHuman(state *detect.SystemState) error {
	// Header
	fmt.Println(ui.SectionHeader("LaborForge System Detection"))
	fmt.Println()

	// Platform state
	fmt.Println(ui.SectionHeader("Platform State"))
	stateIcon := "?"
	switch state.State {
	case detect.StateRunning:
		stateIcon = "+"
	case detect.StateInstalled:
		stateIcon = "-"
	case detect.StateNotInstalled:
		stateIcon = "x"
	case detect.StateDegraded:
		stateIcon = "!"
	}
	fmt.Printf("  [%s] Status:  %s\n", stateIcon, state.Summary)
	if state.Mode != detect.ModeUnknown {
		fmt.Printf("      Mode:    %s\n", state.Mode.String())
	}
	fmt.Println()

	// Hardware
	fmt.Println(ui.SectionHeader("Hardware"))
	fmt.Printf("  Platform:      %s/%s\n", state.Hardware.Platform, state.Hardware.Architecture)
	fmt.Printf("  CPU Cores:     %d\n", state.Hardware.CPUCores)
	fmt.Printf("  Total RAM:     %d MB (%.1f GB)\n", state.Hardware.TotalMemoryMB, float64(state.Hardware.TotalMemoryMB)/1024)
	fmt.Printf("  Available RAM: %d MB (%.1f GB)\n", state.Hardware.AvailableMemoryMB, float64(state.Hardware.AvailableMemoryMB)/1024)
	fmt.Printf("  Free Disk:     %d MB (%.1f GB)\n", state.Hardware.DiskFreeMB, float64(state.Hardware.DiskFreeMB)/1024)
	fmt.Println()

	// Prerequisites
	fmt.Println(ui.SectionHeader("Prerequisites"))
	printCheck("Docker installed", state.Prerequisites.DockerInstalled)
	printCheck("Docker running", state.Prerequisites.DockerRunning)
	printCheck("Docker Compose", state.Prerequisites.ComposeAvailable)
	printCheck("Git installed", state.Prerequisites.GitInstalled)
	fmt.Println()

	// Docker containers (if any)
	if state.Docker.ContainersTotal > 0 {
		fmt.Println(ui.SectionHeader("Docker Containers"))
		fmt.Printf("  Running: %d / %d\n", state.Docker.ContainersUp, state.Docker.ContainersTotal)
		if len(state.Docker.Containers) > 0 && len(state.Docker.Containers) <= 10 {
			for _, c := range state.Docker.Containers {
				icon := "-"
				if c.Health == "healthy" || (c.Health == "none" && len(c.Status) > 0 && c.Status[0:2] == "Up") {
					icon = "+"
				} else if c.Health == "unhealthy" {
					icon = "x"
				}
				fmt.Printf("  [%s] %s\n", icon, c.Name)
			}
		}
		fmt.Println()
	}

	// Ollama
	fmt.Println(ui.SectionHeader("Local LLM (Ollama)"))
	if state.Ollama.Available {
		fmt.Printf("  [+] Status:   Available (v%s)\n", state.Ollama.Version)
		fmt.Printf("      URL:      %s\n", state.Ollama.URL)
		fmt.Printf("      Models:   %d installed\n", state.Ollama.ModelsTotal)
		if len(state.Ollama.ModelsLoaded) > 0 {
			for i, m := range state.Ollama.ModelsLoaded {
				if i >= 5 {
					fmt.Printf("                ... and %d more\n", len(state.Ollama.ModelsLoaded)-5)
					break
				}
				marker := " "
				if m == state.Ollama.DefaultModel {
					marker = "*"
				}
				fmt.Printf("      %s %s\n", marker, m)
			}
		}
	} else {
		fmt.Println("  [x] Status:   Not detected")
		fmt.Println("      Install:  https://ollama.ai")
		fmt.Println("      Then run: ollama pull qwen3:8b")
	}
	fmt.Println()

	// LLM Configuration
	fmt.Println(ui.SectionHeader("LLM Providers"))
	if state.Config.ProvidersActive > 0 {
		fmt.Printf("  [+] Configured: %d provider(s)\n", state.Config.ProvidersActive)
		for _, p := range state.Config.ActiveProviders {
			marker := " "
			if p == state.Config.PrimaryProvider {
				marker = "*"
			}
			fmt.Printf("      %s %s\n", marker, p)
		}
	} else {
		fmt.Println("  [-] No cloud providers configured")
		if state.Ollama.Available {
			fmt.Println("      Ollama can be used as local provider")
		}
	}
	fmt.Println()

	// Recommended profile
	fmt.Println(ui.SectionHeader("Recommended Local Install Profile"))
	fmt.Printf("  Profile:       %s\n", state.LocalProfile.Profile)
	fmt.Printf("  Reason:        %s\n", state.LocalProfile.Reason)
	fmt.Printf("  LLM Provider:  %s\n", state.LocalProfile.SuggestedLLM)
	if state.LocalProfile.SuggestedModel != "" {
		fmt.Printf("  Model:         %s\n", state.LocalProfile.SuggestedModel)
	}
	fmt.Println()

	// Warnings
	if len(state.LocalProfile.Warnings) > 0 {
		fmt.Println(ui.SectionHeader("Warnings"))
		for _, w := range state.LocalProfile.Warnings {
			fmt.Printf("  [!] %s\n", w)
		}
		fmt.Println()
	}

	// Next steps
	fmt.Println(ui.SectionHeader("Next Steps"))
	switch state.State {
	case detect.StateNotInstalled:
		fmt.Println("  Run: laborforge install --local")
	case detect.StateInstalled:
		fmt.Println("  Run: laborforge start")
	case detect.StateRunning:
		fmt.Println("  Open: http://localhost:17003")
	case detect.StateDegraded:
		fmt.Println("  Run: laborforge health diagnose")
	default:
		fmt.Println("  Run: laborforge install --local")
	}

	return nil
}

func printCheck(label string, ok bool) {
	if ok {
		fmt.Printf("  [+] %s\n", label)
	} else {
		fmt.Printf("  [x] %s\n", label)
	}
}
