package cli

import (
	"bufio"
	"fmt"
	"os"
	"strconv"
	"strings"

	"github.com/spf13/cobra"
	"golang.org/x/term"

	"github.com/laborforge/cli/internal/config"
	"github.com/laborforge/cli/internal/tools/cloud/gcp"
	"github.com/laborforge/cli/internal/ui"
)

// prodSecretPreset is a commonly-needed app secret on prod.
type prodSecretPreset struct {
	Key   string
	Label string
}

var prodSecretPresets = []prodSecretPreset{
	{"STRIPE_SECRET_KEY", "Stripe secret key (sk_live_… / sk_test_…)"},
	{"STRIPE_WEBHOOK_SECRET", "Stripe subscription webhook secret (whsec_…)"},
	{"STRIPE_DONATION_WEBHOOK_SECRET", "Stripe donation webhook secret (whsec_…)"},
	{"GA_PROPERTY_ID", "GA4 numeric property ID for the /stats Audience read path"},
	{"POSTMARK_SERVER_TOKEN", "Postmark server token (email receipts)"},
	{"SENDGRID_API_KEY", "SendGrid API key (email)"},
	{"MAILGUN_API_KEY", "Mailgun API key (email)"},
}

// resolveProdGCPTarget resolves the prod VM target from data that already
// exists: first the active deployment profile, then the local gcloud
// environment (active project + the sole compute instance). The caller only
// falls back to asking if both are unavailable/ambiguous.
func resolveProdGCPTarget() (project, zone, instance string, err error) {
	// 1. Saved deployment profile, if it carries a full GCP target.
	if sm, e := config.NewStateManager(); e == nil {
		if p, e2 := sm.GetActiveProfile(); e2 == nil && p != nil &&
			p.GCPProject != "" && p.GCPZone != "" && p.GCPInstance != "" {
			return p.GCPProject, p.GCPZone, p.GCPInstance, nil
		}
	}
	// 2. Auto-discover from the local gcloud environment.
	return gcp.DiscoverDefaultTarget()
}

// readMaskedValue reads a secret from the terminal with echo OFF, so the value
// never lands in the scrollback, shell history, or process arguments.
func readMaskedValue(prompt string) (string, error) {
	fmt.Print(prompt)
	b, err := term.ReadPassword(int(os.Stdin.Fd()))
	fmt.Println()
	if err != nil {
		return "", err
	}
	return strings.TrimSpace(string(b)), nil
}

// promptMaskedValueTwice reads a value and a confirmation; errors if they differ.
func promptMaskedValueTwice(key string) (string, error) {
	value, err := readMaskedValue(fmt.Sprintf("  Value for %s (hidden): ", key))
	if err != nil {
		return "", err
	}
	if value == "" {
		return "", fmt.Errorf("no value entered")
	}
	confirm, err := readMaskedValue("  Re-enter to confirm (hidden): ")
	if err != nil {
		return "", err
	}
	if confirm != value {
		return "", fmt.Errorf("values did not match")
	}
	return value, nil
}

// pushProdSecret resolves gcloud creds and pushes one secret to the VM's
// docker/.env, optionally recreating services. The value is never logged.
func pushProdSecret(project, zone, instance, key, value string, restart []string) error {
	gcloudDir, err := gcp.DefaultGCloudConfigDir()
	if err != nil {
		return fmt.Errorf("gcloud credentials not found (run 'gcloud auth login'): %w", err)
	}
	projectRoot, _ := os.Getwd()
	_, err = gcp.PushEnvSecretsToVM(
		projectRoot, gcloudDir, project, zone, instance,
		map[string]string{key: value}, restart, 120,
	)
	return err
}

// promptLine prints prompt and reads one trimmed line.
func promptLine(reader *bufio.Reader, prompt string) string {
	fmt.Print(prompt)
	s, _ := reader.ReadString('\n')
	return strings.TrimSpace(s)
}

// promptGCPTarget asks for the VM target by hand — the fallback when no active
// deployment profile is configured, so the menu flow doesn't dead-end.
func promptGCPTarget(reader *bufio.Reader) (project, zone, instance string, err error) {
	fmt.Println(ui.WarningMessage("No active GCP deployment profile — enter the target manually:"))
	project = promptLine(reader, "  GCP project: ")
	zone = promptLine(reader, "  GCP zone (e.g. northamerica-northeast1-a): ")
	instance = promptLine(reader, "  VM instance name: ")
	if project == "" || zone == "" || instance == "" {
		return "", "", "", fmt.Errorf("project, zone, and instance are all required")
	}
	return project, zone, instance, nil
}

// runProdSecretInteractive is the menu-driven flow: pick a secret, masked-prompt
// its value (twice), and push it to the prod VM's docker/.env over gcloud SSH —
// the value never touches chat, shell history, or argv — then recreate api.
func (c *CLI) runProdSecretInteractive() {
	fmt.Println(ui.SectionHeader("Push production secret"))
	fmt.Println()

	reader := bufio.NewReader(os.Stdin)

	project, zone, instance, err := resolveProdGCPTarget()
	if err != nil {
		// No active deployment profile — fall back to entering the target by hand.
		project, zone, instance, err = promptGCPTarget(reader)
		if err != nil {
			fmt.Println(ui.ErrorMessage(err.Error()))
			return
		}
		fmt.Println()
	}
	fmt.Printf("  Target: project=%s  zone=%s  instance=%s\n\n", project, zone, instance)

	for i, p := range prodSecretPresets {
		fmt.Printf("  %d) %-32s %s\n", i+1, p.Key, p.Label)
	}
	fmt.Printf("  %d) Custom key\n\n", len(prodSecretPresets)+1)

	fmt.Print("  Select secret to set: ")
	choiceRaw, _ := reader.ReadString('\n')
	n, perr := strconv.Atoi(strings.TrimSpace(choiceRaw))
	if perr != nil || n < 1 || n > len(prodSecretPresets)+1 {
		fmt.Println(ui.ErrorMessage("Invalid selection."))
		return
	}

	var key string
	if n <= len(prodSecretPresets) {
		key = prodSecretPresets[n-1].Key
	} else {
		fmt.Print("  Env var name (e.g. STRIPE_SECRET_KEY): ")
		kRaw, _ := reader.ReadString('\n')
		key = strings.TrimSpace(kRaw)
	}
	if err := gcp.ValidateEnvKey(key); err != nil {
		fmt.Println(ui.ErrorMessage(err.Error()))
		return
	}

	value, err := promptMaskedValueTwice(key)
	if err != nil {
		fmt.Println(ui.ErrorMessage(err.Error() + "; aborted."))
		return
	}

	restart := []string{"api"} // Stripe + email keys are read by the api container.
	fmt.Printf("\n  Will set %s on %s and recreate: %s\n", key, instance, strings.Join(restart, ", "))
	fmt.Print("  Proceed? (y/N): ")
	yn, _ := reader.ReadString('\n')
	if s := strings.TrimSpace(strings.ToLower(yn)); s != "y" && s != "yes" {
		fmt.Println(ui.WarningMessage("Cancelled."))
		return
	}

	if err := pushProdSecret(project, zone, instance, key, value, restart); err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("Push failed: %v", err)))
		return
	}
	fmt.Println(ui.SuccessMessage(fmt.Sprintf("%s set on %s (value hidden) and api recreated.", key, instance)))
}

// newProdSecretCommand exposes the same push as a scriptable subcommand. The
// value is still read via a masked prompt — it is never accepted as a flag or
// argument, so it can't leak into shell history.
func (c *CLI) newProdSecretCommand() *cobra.Command {
	var project, zone, instance, key string
	var noRestart bool

	cmd := &cobra.Command{
		Use:   "prod-secret",
		Short: "Securely push a secret to the production VM's docker/.env (masked prompt; never echoed)",
		Long: `Masked-prompts for a secret VALUE and writes it to the production VM's
docker/.env over gcloud SSH, then recreates the api service. The value is read
with terminal echo off — it never appears in your shell history, process
arguments, chat, or logs. Only the env-var name is ever shown.

Target (project/zone/instance) defaults to the active deployment profile;
override with flags.

Examples:
  lf prod-secret --key STRIPE_SECRET_KEY
  lf prod-secret --key STRIPE_DONATION_WEBHOOK_SECRET --no-restart`,
		RunE: func(cmd *cobra.Command, args []string) error {
			if project == "" || zone == "" || instance == "" {
				p, z, i, err := resolveProdGCPTarget()
				if err != nil {
					return err
				}
				if project == "" {
					project = p
				}
				if zone == "" {
					zone = z
				}
				if instance == "" {
					instance = i
				}
			}
			if key == "" {
				return fmt.Errorf("--key is required (e.g. STRIPE_SECRET_KEY)")
			}
			if err := gcp.ValidateEnvKey(key); err != nil {
				return err
			}
			value, err := promptMaskedValueTwice(key)
			if err != nil {
				return err
			}
			restart := []string{"api"}
			if noRestart {
				restart = nil
			}
			if err := pushProdSecret(project, zone, instance, key, value, restart); err != nil {
				return err
			}
			fmt.Println(ui.SuccessMessage(fmt.Sprintf("%s set on %s (value hidden).", key, instance)))
			return nil
		},
	}

	cmd.Flags().StringVar(&project, "project", "", "GCP project (default: active profile)")
	cmd.Flags().StringVar(&zone, "zone", "", "GCP zone (default: active profile)")
	cmd.Flags().StringVar(&instance, "instance", "", "VM instance name (default: active profile)")
	cmd.Flags().StringVar(&key, "key", "", "Env var name to set (e.g. STRIPE_SECRET_KEY)")
	cmd.Flags().BoolVar(&noRestart, "no-restart", false, "Do not recreate the api service after setting")
	return cmd
}
