package cli

import (
	"encoding/json"
	"errors"
	"fmt"

	"github.com/laborforge/cli/internal/tools"
	"github.com/spf13/cobra"
)

func (c *CLI) newPackageCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "package",
		Short: "Package signature audit and recovery tools",
		Long: `Manage package signing security:
- Audit manifest signature health
- Recover unsigned or invalid manifests
- Generate and verify signing keys`,
	}

	cmd.AddCommand(c.newPackageStatusCommand())
	cmd.AddCommand(c.newPackageAuditCommand())
	cmd.AddCommand(c.newPackageRecoverCommand())
	cmd.AddCommand(c.newPackageSignAllCommand())
	cmd.AddCommand(c.newPackageSignManifestCommand())
	cmd.AddCommand(c.newPackageVerifyManifestCommand())
	cmd.AddCommand(c.newPackageGenerateKeysCommand())
	cmd.AddCommand(c.newPackageFederationKeysCommand())
	cmd.AddCommand(c.newPackageVerifyFederatedCommand())

	return cmd
}

func (c *CLI) newPackageStatusCommand() *cobra.Command {
	var jsonOutput bool
	cmd := &cobra.Command{
		Use:   "status",
		Short: "Show package signing status",
		RunE: func(cmd *cobra.Command, args []string) error {
			return c.runPackageTool("package_signing_status", nil, jsonOutput)
		},
	}
	cmd.Flags().BoolVar(&jsonOutput, "json", false, "Output full tool result as JSON")
	return cmd
}

func (c *CLI) newPackageAuditCommand() *cobra.Command {
	var pathPrefix string
	var jsonOutput bool

	cmd := &cobra.Command{
		Use:   "audit",
		Short: "Audit package manifest signatures",
		RunE: func(cmd *cobra.Command, args []string) error {
			toolArgs := map[string]any{
				"recover": false,
				"dry_run": true,
			}
			if pathPrefix != "" {
				toolArgs["path_prefix"] = pathPrefix
			}
			return c.runPackageTool("package_audit_recover", toolArgs, jsonOutput)
		},
	}

	cmd.Flags().StringVar(&pathPrefix, "path-prefix", "", "Optional path under imports/packages/")
	cmd.Flags().BoolVar(&jsonOutput, "json", false, "Output full tool result as JSON")
	return cmd
}

func (c *CLI) newPackageRecoverCommand() *cobra.Command {
	var pathPrefix string
	var dryRun bool
	var yes bool
	var jsonOutput bool

	cmd := &cobra.Command{
		Use:   "recover",
		Short: "Recover unsigned or invalid package manifests",
		Long:  "Re-sign manifests that are unsigned or invalid. Defaults to dry-run for safety.",
		RunE: func(cmd *cobra.Command, args []string) error {
			if !dryRun && !yes {
				return errors.New("refusing mutating recovery without --yes (or run with --dry-run)")
			}

			toolArgs := map[string]any{
				"recover": true,
				"dry_run": dryRun,
			}
			if pathPrefix != "" {
				toolArgs["path_prefix"] = pathPrefix
			}
			return c.runPackageTool("package_audit_recover", toolArgs, jsonOutput)
		},
	}

	cmd.Flags().StringVar(&pathPrefix, "path-prefix", "", "Optional path under imports/packages/")
	cmd.Flags().BoolVar(&dryRun, "dry-run", true, "Preview recoverable manifests without changes")
	cmd.Flags().BoolVar(&yes, "yes", false, "Confirm manifest mutation when --dry-run=false")
	cmd.Flags().BoolVar(&jsonOutput, "json", false, "Output full tool result as JSON")
	return cmd
}

func (c *CLI) newPackageSignAllCommand() *cobra.Command {
	var force bool
	var dryRun bool
	var jsonOutput bool

	cmd := &cobra.Command{
		Use:   "sign-all",
		Short: "Sign all package manifests",
		RunE: func(cmd *cobra.Command, args []string) error {
			return c.runPackageTool("package_sign_all", map[string]any{
				"force":   force,
				"dry_run": dryRun,
			}, jsonOutput)
		},
	}

	cmd.Flags().BoolVar(&force, "force", false, "Re-sign already signed manifests")
	cmd.Flags().BoolVar(&dryRun, "dry-run", false, "Show what would be signed")
	cmd.Flags().BoolVar(&jsonOutput, "json", false, "Output full tool result as JSON")
	return cmd
}

func (c *CLI) newPackageSignManifestCommand() *cobra.Command {
	var jsonOutput bool
	cmd := &cobra.Command{
		Use:   "sign-manifest <manifest-path>",
		Short: "Sign one manifest",
		Args:  cobra.ExactArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			return c.runPackageTool("package_sign_manifest", map[string]any{
				"manifest_path": args[0],
			}, jsonOutput)
		},
	}
	cmd.Flags().BoolVar(&jsonOutput, "json", false, "Output full tool result as JSON")
	return cmd
}

func (c *CLI) newPackageVerifyManifestCommand() *cobra.Command {
	var jsonOutput bool
	cmd := &cobra.Command{
		Use:   "verify-manifest <manifest-path>",
		Short: "Verify one manifest signature",
		Args:  cobra.ExactArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			return c.runPackageTool("package_verify_manifest", map[string]any{
				"manifest_path": args[0],
			}, jsonOutput)
		},
	}
	cmd.Flags().BoolVar(&jsonOutput, "json", false, "Output full tool result as JSON")
	return cmd
}

func (c *CLI) newPackageGenerateKeysCommand() *cobra.Command {
	var force bool
	var jsonOutput bool
	cmd := &cobra.Command{
		Use:   "generate-keys",
		Short: "Generate package signing keys",
		RunE: func(cmd *cobra.Command, args []string) error {
			return c.runPackageTool("package_generate_keys", map[string]any{
				"force": force,
			}, jsonOutput)
		},
	}
	cmd.Flags().BoolVar(&force, "force", false, "Overwrite existing signing keys")
	cmd.Flags().BoolVar(&jsonOutput, "json", false, "Output full tool result as JSON")
	return cmd
}

func (c *CLI) newPackageFederationKeysCommand() *cobra.Command {
	var jsonOutput bool
	cmd := &cobra.Command{
		Use:   "federation-keys",
		Short: "Show package federation signing key status",
		RunE: func(cmd *cobra.Command, args []string) error {
			return c.runPackageTool("package_federation_keys", nil, jsonOutput)
		},
	}
	cmd.Flags().BoolVar(&jsonOutput, "json", false, "Output full tool result as JSON")
	return cmd
}

func (c *CLI) newPackageVerifyFederatedCommand() *cobra.Command {
	var instanceID string
	var jsonOutput bool
	cmd := &cobra.Command{
		Use:   "verify-federated <manifest-path>",
		Short: "Verify federated package signature",
		Args:  cobra.ExactArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			toolArgs := map[string]any{
				"manifest_path": args[0],
			}
			if instanceID != "" {
				toolArgs["instance_id"] = instanceID
			}
			return c.runPackageTool("package_verify_federated", toolArgs, jsonOutput)
		},
	}
	cmd.Flags().StringVar(&instanceID, "instance-id", "", "Expected federation instance id")
	cmd.Flags().BoolVar(&jsonOutput, "json", false, "Output full tool result as JSON")
	return cmd
}

func (c *CLI) runPackageTool(toolName string, args map[string]any, jsonOutput bool) error {
	registry := tools.Global()
	result, err := registry.Execute(toolName, args)
	if err != nil {
		return err
	}

	if jsonOutput {
		payload, marshalErr := json.MarshalIndent(result, "", "  ")
		if marshalErr != nil {
			return fmt.Errorf("failed to marshal tool result to JSON: %w", marshalErr)
		}
		fmt.Println(string(payload))
		if !result.Success {
			if result.Error != "" {
				return errors.New(result.Error)
			}
			return fmt.Errorf("tool %s failed", toolName)
		}
		return nil
	}

	if result.Message != "" {
		fmt.Print(result.Message)
		if result.Message[len(result.Message)-1] != '\n' {
			fmt.Println()
		}
	}

	if !result.Success {
		if result.Error != "" {
			return errors.New(result.Error)
		}
		return fmt.Errorf("tool %s failed", toolName)
	}
	return nil
}
