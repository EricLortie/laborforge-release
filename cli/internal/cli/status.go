package cli

import (
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"

	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/install"
	"github.com/laborforge/cli/internal/ui"
	"github.com/spf13/cobra"
)

// CostSummary represents platform cost data from the API
type CostSummary struct {
	TotalCost      float64            `json:"total_cost"`
	KnownCostUSD   float64            `json:"known_cost_usd"`
	UnknownCount   int                `json:"unknown_cost_count"`
	CostByProvider map[string]float64 `json:"cost_by_provider"`
	CostByModality map[string]float64 `json:"cost_by_modality,omitempty"`
	TimeRange      string             `json:"time_range"`
	ExtendedTokens *ExtendedTokens    `json:"extended_tokens,omitempty"`
}

// ExtendedTokens captures hidden cost metrics
type ExtendedTokens struct {
	ReasoningTokens int     `json:"reasoning_tokens"`
	CacheReadTokens int     `json:"cache_read_tokens"`
	RetryTokens     int     `json:"retry_tokens"`
	CacheHitRatio   float64 `json:"cache_hit_ratio"`
	RetryWasteRatio float64 `json:"retry_waste_ratio"`
}

// DashboardSnapshot represents the dashboard API response
type DashboardSnapshot struct {
	DashboardData struct {
		Costs *CostSummary `json:"costs"`
	} `json:"dashboard_data"`
}

func (c *CLI) newStatusCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "status",
		Short: "Show LaborForge status",
		RunE: func(cmd *cobra.Command, args []string) error {
			verbose, _ := cmd.Flags().GetBool("verbose")
			return c.runStatus(verbose)
		},
	}

	cmd.Flags().BoolP("verbose", "v", false, "Show detailed status information")

	return cmd
}

// runStatus displays platform status
func (c *CLI) runStatus(verbose bool) error {
	detector := install.NewStateDetector("")
	details, err := detector.Detect()
	if err != nil {
		return fmt.Errorf("failed to detect platform state: %w", err)
	}

	// Header
	fmt.Println(ui.SectionHeader("Platform Status"))

	// Status badge
	stateIcon, stateStyle := c.getStateStyle(details.State)
	stateLabel := stateStyle.Render(strings.ToUpper(details.State.String()))
	fmt.Printf("  %s %s\n\n", stateIcon, stateLabel)

	// Verbose details
	if verbose {
		fmt.Println(ui.KeyValueAligned([][]string{
			{"Docker", boolToStatus(details.DockerInstalled && details.DockerRunning)},
			{"Compose", boolToStatus(details.ComposeAvailable)},
			{"Containers", fmt.Sprintf("%d / %d running", details.ContainersRunning, details.ContainersTotal)},
			{"Database", boolToStatus(details.DatabaseReady)},
			{"Seeded", boolToStatus(details.DatabaseSeeded)},
			{"LLM Config", boolToStatus(details.LLMConfigured)},
		}, 14))
		fmt.Println()
	}

	// Services summary
	if details.ContainersTotal > 0 {
		if len(details.UnhealthyServices) > 0 {
			issuesLabel := lipgloss.NewStyle().Foreground(ui.Error).Bold(true).Render("Issues")
			fmt.Printf("  %s\n", issuesLabel)
			for _, svc := range details.UnhealthyServices {
				icon := lipgloss.NewStyle().Foreground(ui.Error).Render("✗")
				name := lipgloss.NewStyle().Foreground(ui.TextMuted).Render(svc)
				fmt.Printf("    %s %s\n", icon, name)
			}
			fmt.Println()
		}

		// Show healthy count
		if len(details.HealthyServices) > 0 {
			icon := lipgloss.NewStyle().Foreground(ui.Success).Render("✓")
			count := lipgloss.NewStyle().Foreground(ui.Success).Render(
				fmt.Sprintf("%d services running", len(details.HealthyServices)))
			fmt.Printf("  %s %s\n", icon, count)
		}
	}

	// Recommendations
	if len(details.Recommendations) > 0 {
		fmt.Println()
		nextLabel := lipgloss.NewStyle().Foreground(ui.Primary).Bold(true).Render("Next Steps")
		fmt.Printf("  %s\n", nextLabel)
		for _, rec := range details.Recommendations {
			arrow := lipgloss.NewStyle().Foreground(ui.Secondary).Render("→")
			text := lipgloss.NewStyle().Foreground(ui.Text).Render(rec)
			fmt.Printf("    %s %s\n", arrow, text)
		}
	}

	// Quick action
	if action := details.GetRecommendedAction(); action != "" {
		fmt.Println()
		fmt.Println(ui.CommandHint(action))
	}

	// Show URLs if operational
	if details.State == install.StateOperational {
		fmt.Println()
		urls := map[string]string{
			"Web UI": "http://localhost:17003",
			"API":    "http://localhost:17000",
			"Docs":   "http://localhost:17000/docs",
		}
		fmt.Println(ui.URLs(urls))

		// Show cost summary
		if costs := c.fetchPlatformCosts(); costs != nil {
			c.displayCosts(costs)
		}
	}

	return nil
}

// fetchPlatformCosts retrieves cost data from the API
func (c *CLI) fetchPlatformCosts() *CostSummary {
	client := &http.Client{
		Timeout: 5 * time.Second,
	}

	// Try the dashboard snapshot endpoint (host-published API port; see localhost:17000 elsewhere)
	resp, err := client.Get("http://localhost:17000/api/dashboard/snapshot?scope=platform")
	if err != nil {
		return nil
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		return nil
	}

	body, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil
	}

	var snapshot DashboardSnapshot
	if err := json.Unmarshal(body, &snapshot); err != nil {
		return nil
	}

	return snapshot.DashboardData.Costs
}

// displayCosts renders the cost summary
func (c *CLI) displayCosts(costs *CostSummary) {
	fmt.Println()
	costLabel := lipgloss.NewStyle().Foreground(ui.Primary).Bold(true).Render("Platform Costs (7d)")
	fmt.Printf("  %s\n", costLabel)

	// Total cost
	totalStyle := lipgloss.NewStyle().Foreground(ui.Success)
	if costs.KnownCostUSD > 10.0 {
		totalStyle = lipgloss.NewStyle().Foreground(ui.Warning)
	}
	if costs.KnownCostUSD > 50.0 {
		totalStyle = lipgloss.NewStyle().Foreground(ui.Error)
	}
	fmt.Printf("    Total: %s\n", totalStyle.Render(fmt.Sprintf("$%.4f", costs.KnownCostUSD)))

	// By provider (top 3)
	if len(costs.CostByProvider) > 0 {
		providerLabel := lipgloss.NewStyle().Foreground(ui.TextMuted).Render("By Provider:")
		fmt.Printf("    %s\n", providerLabel)
		count := 0
		for provider, cost := range costs.CostByProvider {
			if count >= 3 {
				break
			}
			fmt.Printf("      %s: $%.4f\n", provider, cost)
			count++
		}
	}

	// Unknown pricing warning
	if costs.UnknownCount > 0 {
		warningStyle := lipgloss.NewStyle().Foreground(ui.Warning)
		fmt.Printf("    %s\n", warningStyle.Render(fmt.Sprintf("⚠ %d records missing pricing", costs.UnknownCount)))
	}

	// Extended metrics if available
	if costs.ExtendedTokens != nil && costs.ExtendedTokens.RetryWasteRatio > 0.05 {
		wasteStyle := lipgloss.NewStyle().Foreground(ui.Warning)
		fmt.Printf("    %s\n", wasteStyle.Render(
			fmt.Sprintf("⚠ %.1f%% tokens wasted on retries", costs.ExtendedTokens.RetryWasteRatio*100)))
	}
}

// runStatusQuick displays a simplified status (for menu mode)
func (c *CLI) runStatusQuick() {
	detector := install.NewStateDetector("")
	details, err := detector.Detect()
	if err != nil {
		fmt.Println(ui.ErrorMessage(err.Error()))
		return
	}

	fmt.Println(ui.SectionHeader("Platform Status"))

	stateIcon, stateStyle := c.getStateStyle(details.State)
	stateLabel := stateStyle.Render(strings.ToUpper(details.State.String()))
	fmt.Printf("  %s %s\n\n", stateIcon, stateLabel)

	if len(details.Recommendations) > 0 {
		nextLabel := lipgloss.NewStyle().Foreground(ui.Primary).Bold(true).Render("Next Steps")
		fmt.Printf("  %s\n", nextLabel)
		for _, rec := range details.Recommendations {
			arrow := lipgloss.NewStyle().Foreground(ui.Secondary).Render("→")
			text := lipgloss.NewStyle().Foreground(ui.Text).Render(rec)
			fmt.Printf("    %s %s\n", arrow, text)
		}
	}
}

// getStateStyle returns the icon and style for a platform state
func (c *CLI) getStateStyle(state install.PlatformState) (string, lipgloss.Style) {
	switch state {
	case install.StateOperational:
		return lipgloss.NewStyle().Foreground(ui.Success).Render("●"),
			lipgloss.NewStyle().Foreground(ui.Success).Bold(true)
	case install.StateDegraded:
		return lipgloss.NewStyle().Foreground(ui.Warning).Render("●"),
			lipgloss.NewStyle().Foreground(ui.Warning).Bold(true)
	case install.StateRunning, install.StateSeeded:
		return lipgloss.NewStyle().Foreground(ui.Secondary).Render("●"),
			lipgloss.NewStyle().Foreground(ui.Secondary).Bold(true)
	case install.StateStopped:
		return lipgloss.NewStyle().Foreground(ui.TextMuted).Render("○"),
			lipgloss.NewStyle().Foreground(ui.TextMuted).Bold(true)
	default:
		return lipgloss.NewStyle().Foreground(ui.Error).Render("○"),
			lipgloss.NewStyle().Foreground(ui.Error).Bold(true)
	}
}
