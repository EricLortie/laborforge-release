package cli

import (
	"encoding/json"
	"fmt"
	"sort"
	"strings"

	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/tools"
	"github.com/laborforge/cli/internal/ui"
	"github.com/spf13/cobra"
)

func (c *CLI) newToolsCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "tools",
		Short: "Manage and execute CLI tools",
		Long: `Access the full power of LaborForge's tool registry.

Tools are organized by category and can be executed directly from the command line.
This enables scripting and automation of LaborForge operations.`,
	}

	cmd.AddCommand(c.newToolsListCommand())
	cmd.AddCommand(c.newToolsRunCommand())
	cmd.AddCommand(c.newToolsInfoCommand())
	cmd.AddCommand(c.newToolsCategoriesCommand())

	return cmd
}

func (c *CLI) newToolsListCommand() *cobra.Command {
	var category string
	var jsonOutput bool

	cmd := &cobra.Command{
		Use:   "list",
		Short: "List all available tools",
		Long:  "Display all registered tools, optionally filtered by category.",
		RunE: func(cmd *cobra.Command, args []string) error {
			registry := tools.Global()
			toolNames := registry.List()

			// Group by category
			byCategory := make(map[tools.Category][]tools.Tool)
			for _, name := range toolNames {
				tool, ok := registry.Get(name)
				if !ok {
					continue
				}

				cat := tools.CategorySystem // default
				if meta, ok := registry.GetMetadata(name); ok {
					cat = meta.Category
				}

				// Filter by category if specified
				if category != "" && string(cat) != category {
					continue
				}

				byCategory[cat] = append(byCategory[cat], tool)
			}

			if jsonOutput {
				// JSON output for scripting
				output := make(map[string][]map[string]string)
				for cat, catTools := range byCategory {
					for _, t := range catTools {
						output[string(cat)] = append(output[string(cat)], map[string]string{
							"name":        t.Name(),
							"description": t.Description(),
						})
					}
				}
				data, _ := json.MarshalIndent(output, "", "  ")
				fmt.Println(string(data))
				return nil
			}

			// Pretty output
			fmt.Println(ui.SectionHeader("Available Tools"))
			fmt.Println()

			// Sort categories
			categories := make([]tools.Category, 0, len(byCategory))
			for cat := range byCategory {
				categories = append(categories, cat)
			}
			sort.Slice(categories, func(i, j int) bool {
				return string(categories[i]) < string(categories[j])
			})

			totalCount := 0
			catStyle := lipgloss.NewStyle().Foreground(ui.Primary).Bold(true)
			nameStyle := lipgloss.NewStyle().Foreground(ui.Text).Bold(true)
			descStyle := lipgloss.NewStyle().Foreground(ui.TextMuted)

			for _, cat := range categories {
				catTools := byCategory[cat]
				totalCount += len(catTools)

				fmt.Printf("%s (%d)\n", catStyle.Render(strings.ToUpper(string(cat))), len(catTools))

				// Sort tools by name
				sort.Slice(catTools, func(i, j int) bool {
					return catTools[i].Name() < catTools[j].Name()
				})

				for _, t := range catTools {
					name := nameStyle.Render(t.Name())
					desc := descStyle.Render(t.Description())
					// Truncate long descriptions
					if len(t.Description()) > 60 {
						desc = descStyle.Render(t.Description()[:57] + "...")
					}
					fmt.Printf("  %s\n    %s\n", name, desc)
				}
				fmt.Println()
			}

			fmt.Printf("Total: %d tools\n", totalCount)
			return nil
		},
	}

	cmd.Flags().StringVarP(&category, "category", "c", "", "Filter by category (docker, database, cloud, health, etc.)")
	cmd.Flags().BoolVar(&jsonOutput, "json", false, "Output in JSON format")

	return cmd
}

func (c *CLI) newToolsRunCommand() *cobra.Command {
	var jsonOutput bool
	var argsJSON string

	cmd := &cobra.Command{
		Use:   "run <tool-name>",
		Short: "Execute a tool by name",
		Long: `Execute a specific tool with optional arguments.

Arguments can be passed as JSON using the --args flag, or as key=value pairs.

Examples:
  laborforge tools run docker_status
  laborforge tools run db_backup --args '{"output": "/backup/db.sql"}'
  laborforge tools run gcs_bucket_list project_id=my-project`,
		Args: cobra.MinimumNArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			toolName := args[0]
			registry := tools.Global()

			tool, ok := registry.Get(toolName)
			if !ok {
				return fmt.Errorf("tool not found: %s", toolName)
			}

			// Parse arguments
			toolArgs := make(map[string]any)

			// From --args JSON
			if argsJSON != "" {
				if err := json.Unmarshal([]byte(argsJSON), &toolArgs); err != nil {
					return fmt.Errorf("invalid JSON arguments: %w", err)
				}
			}

			// From key=value pairs
			for _, arg := range args[1:] {
				parts := strings.SplitN(arg, "=", 2)
				if len(parts) == 2 {
					toolArgs[parts[0]] = parts[1]
				}
			}

			// Execute
			result, err := tool.Execute(toolArgs)
			if err != nil {
				return fmt.Errorf("execution error: %w", err)
			}

			if jsonOutput {
				data, _ := json.MarshalIndent(result, "", "  ")
				fmt.Println(string(data))
				return nil
			}

			// Pretty output
			if result.Success {
				if result.Message != "" {
					fmt.Println(result.Message)
				}
				if result.Data != nil {
					data, _ := json.MarshalIndent(result.Data, "", "  ")
					fmt.Println(string(data))
				}
			} else {
				fmt.Println(ui.ErrorMessage(result.Error))
				return fmt.Errorf("tool failed: %s", result.Error)
			}

			return nil
		},
	}

	cmd.Flags().BoolVar(&jsonOutput, "json", false, "Output in JSON format")
	cmd.Flags().StringVar(&argsJSON, "args", "", "Tool arguments as JSON")

	return cmd
}

func (c *CLI) newToolsInfoCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "info <tool-name>",
		Short: "Show detailed information about a tool",
		Long:  "Display the tool's description, parameters, and metadata.",
		Args:  cobra.ExactArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			toolName := args[0]
			registry := tools.Global()

			tool, ok := registry.Get(toolName)
			if !ok {
				return fmt.Errorf("tool not found: %s", toolName)
			}

			headerStyle := lipgloss.NewStyle().Foreground(ui.Primary).Bold(true)
			labelStyle := lipgloss.NewStyle().Foreground(ui.TextMuted)
			valueStyle := lipgloss.NewStyle().Foreground(ui.Text)

			fmt.Println(headerStyle.Render(tool.Name()))
			fmt.Println()
			fmt.Printf("%s %s\n", labelStyle.Render("Description:"), valueStyle.Render(tool.Description()))
			fmt.Println()

			// Metadata
			if tm, ok := tool.(tools.ToolWithMetadata); ok {
				meta := tm.Metadata()
				fmt.Printf("%s %s\n", labelStyle.Render("Category:"), valueStyle.Render(string(meta.Category)))
				fmt.Printf("%s %v\n", labelStyle.Render("Requires Docker:"), valueStyle.Render(fmt.Sprintf("%v", meta.RequiresDocker)))
				fmt.Printf("%s %v\n", labelStyle.Render("Requires API:"), valueStyle.Render(fmt.Sprintf("%v", meta.RequiresAPI)))
				if meta.Dangerous {
					fmt.Printf("%s %s\n", labelStyle.Render("WARNING:"), lipgloss.NewStyle().Foreground(ui.Error).Bold(true).Render("DANGEROUS - May cause data loss"))
				}
				fmt.Println()
			}

			// Parameters
			params := tool.Parameters()
			fmt.Println(headerStyle.Render("Parameters:"))

			if props, ok := params["properties"].(map[string]any); ok {
				required := make(map[string]bool)
				if req, ok := params["required"].([]string); ok {
					for _, r := range req {
						required[r] = true
					}
				}

				// Sort parameter names
				names := make([]string, 0, len(props))
				for name := range props {
					names = append(names, name)
				}
				sort.Strings(names)

				for _, name := range names {
					prop := props[name].(map[string]any)
					reqMarker := ""
					if required[name] {
						reqMarker = lipgloss.NewStyle().Foreground(ui.Error).Render("*")
					}

					pType := "any"
					if t, ok := prop["type"].(string); ok {
						pType = t
					}

					desc := ""
					if d, ok := prop["description"].(string); ok {
						desc = d
					}

					fmt.Printf("  %s%s (%s)\n", valueStyle.Bold(true).Render(name), reqMarker, pType)
					if desc != "" {
						fmt.Printf("    %s\n", labelStyle.Render(desc))
					}

					if def, ok := prop["default"]; ok {
						fmt.Printf("    %s %v\n", labelStyle.Render("Default:"), def)
					}
				}
			} else {
				fmt.Println("  (no parameters)")
			}

			return nil
		},
	}

	return cmd
}

func (c *CLI) newToolsCategoriesCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "categories",
		Short: "List all tool categories",
		RunE: func(cmd *cobra.Command, args []string) error {
			registry := tools.Global()
			toolNames := registry.List()

			// Count by category
			counts := make(map[tools.Category]int)
			for _, name := range toolNames {
				cat := tools.CategorySystem
				if meta, ok := registry.GetMetadata(name); ok {
					cat = meta.Category
				}
				counts[cat]++
			}

			// Sort categories
			categories := make([]tools.Category, 0, len(counts))
			for cat := range counts {
				categories = append(categories, cat)
			}
			sort.Slice(categories, func(i, j int) bool {
				return string(categories[i]) < string(categories[j])
			})

			fmt.Println(ui.SectionHeader("Tool Categories"))
			fmt.Println()

			catStyle := lipgloss.NewStyle().Foreground(ui.Primary).Bold(true)
			countStyle := lipgloss.NewStyle().Foreground(ui.TextMuted)

			total := 0
			for _, cat := range categories {
				count := counts[cat]
				total += count
				fmt.Printf("  %s %s\n",
					catStyle.Render(strings.ToUpper(string(cat))),
					countStyle.Render(fmt.Sprintf("(%d tools)", count)))
			}
			fmt.Println()
			fmt.Printf("Total: %d tools in %d categories\n", total, len(categories))

			return nil
		},
	}

	return cmd
}
