package cli

import (
	"encoding/json"
	"fmt"
	"os"
	"sort"
	"strconv"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/compose"
	"github.com/laborforge/cli/internal/tools/cloud/gcp"
	"github.com/laborforge/cli/internal/ui"
	"github.com/spf13/cobra"
)

// provisionPySnippet is the fixed Python driver run inside the api container.
// All operator inputs arrive via LF_PIA_* env vars (never interpolated into
// this code), so there is no eval/shell-injection surface. It calls the
// prod-safe, least-privilege provisioner and prints a single JSON result line.
//
// INVARIANT: this snippet must contain NO single-quote characters — the prod
// path base64-transports it, but keeping it single-quote-free also keeps the
// local `docker exec ... python -c` argv robust.
const provisionPySnippet = `
import json, os
from modules.database import AdminSessionLocal
from modules.services.prod_integration_agent_service import provision_prod_integration_agent

def _csv(name):
    raw = (os.environ.get(name) or "").strip()
    return [x.strip() for x in raw.split(",") if x.strip()]

db = AdminSessionLocal()
try:
    kwargs = dict(
        name=os.environ.get("LF_PIA_NAME") or "Production Integration Agent",
        slug=os.environ.get("LF_PIA_SLUG") or "prod-integration-agent",
        force=os.environ.get("LF_PIA_FORCE") == "1",
    )
    ttl_raw = (os.environ.get("LF_PIA_TTL_DAYS") or "").strip()
    if ttl_raw:
        kwargs["ttl_days"] = int(ttl_raw)
    categories = _csv("LF_PIA_CATEGORIES")
    if categories:
        kwargs["categories"] = categories
    servers = _csv("LF_PIA_SERVERS")
    if servers:
        kwargs["allowed_mcp_servers"] = servers
    denylist = _csv("LF_PIA_DENYLIST")
    if denylist:
        kwargs["tool_denylist"] = denylist
    ips = _csv("LF_PIA_IPS")
    if ips:
        kwargs["allowed_ip_ranges"] = ips
    r = provision_prod_integration_agent(db, **kwargs)
    print(json.dumps(r))
except Exception as e:
    print(json.dumps({"success": False, "error": str(e)}))
finally:
    db.close()
`

// provisionDockerArgs builds the local `docker exec` argv for a dev provision.
// Operator inputs ride -e env vars (no shell), so the snippet stays a fixed
// constant. Pure + testable.
func provisionDockerArgs(container string, env map[string]string) []string {
	argv := []string{"exec", "-i"}
	keys := make([]string, 0, len(env))
	for k := range env {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	for _, k := range keys {
		argv = append(argv, "-e", k+"="+env[k])
	}
	argv = append(argv, container, "python", "-c", provisionPySnippet)
	return argv
}

// newAgentCommand registers `lf agent` — operations on platform agent
// integrations. Today it carries the production provisioning of a
// least-privilege external "integration agent": the prod-safe analog of the
// dev local coding agent.
func (c *CLI) newAgentCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "agent",
		Short: "Manage platform agent integrations",
		Long:  "Operations on platform agent integrations, including provisioning the production integration agent.",
	}
	cmd.AddCommand(c.newAgentProvisionCommand())
	return cmd
}

func (c *CLI) newAgentProvisionCommand() *cobra.Command {
	var (
		env        string
		name       string
		slug       string
		categories string
		servers    string
		denylist   string
		ips        []string
		ttlDays    int
		force      bool
		// prod target overrides (default: active deployment profile)
		project  string
		zone     string
		instance string
	)

	cmd := &cobra.Command{
		Use:   "provision",
		Short: "Provision the least-privilege production integration agent (prod-safe analog of the dev local coding agent)",
		Long: `Mint (or rotate) a least-privilege ExternalAgentAccess credential so an
external operator agent can call the platform's MCP tools and connect with
platform agents IN PRODUCTION.

Unlike the dev local coding agent (broad admin-tier, dev-only), this credential
is scoped: explicit categories (default read,agent,workflow — never admin), a
curated MCP-server allowlist (never "*"), a tool denylist, a mandatory token
expiry, and an optional source-IP allowlist. It is consumed by the same
/api/external/tools/* gateway, which is mounted in prod and enforces every
scope per request.

The raw token is printed ONCE on a fresh mint (and on --force). Store it in a
gitignored config/prod_agent_access.json or the LABORFORGE_PROD_AGENT_TOKEN env
var — it is never recoverable afterward.

Examples:
  lf agent provision --ip auto                 # bind to your current public IP
  lf agent provision --ip 203.0.113.7 --ip 10.0.0.0/8
  lf agent provision --env dev                 # against the local dev stack
  lf agent provision --force                   # rotate the token`,
		SilenceUsage:  true,
		SilenceErrors: true,
		RunE: func(cmd *cobra.Command, args []string) error {
			// Expand a special "auto" IP entry to the detected public IP (/32).
			resolvedIPs := make([]string, 0, len(ips))
			for _, ip := range ips {
				ip = strings.TrimSpace(ip)
				if ip == "" {
					continue
				}
				if strings.EqualFold(ip, "auto") {
					detected := gcp.TryDetectPublicIP()
					if detected == "" {
						return fmt.Errorf("--ip auto: could not detect public IP; pass an explicit address")
					}
					resolvedIPs = append(resolvedIPs, detected)
					continue
				}
				resolvedIPs = append(resolvedIPs, ip)
			}

			envVars := map[string]string{
				"LF_PIA_NAME":       name,
				"LF_PIA_SLUG":       slug,
				"LF_PIA_CATEGORIES": categories,
				"LF_PIA_SERVERS":    servers,
				"LF_PIA_DENYLIST":   denylist,
				"LF_PIA_IPS":        strings.Join(resolvedIPs, ","),
				"LF_PIA_TTL_DAYS":   strconv.Itoa(ttlDays),
				"LF_PIA_FORCE":      boolFlag(force),
			}

			if len(resolvedIPs) == 0 {
				fmt.Println(ui.WarningMessage(
					"No --ip given: this credential will accept requests from ANY source IP. " +
						"Re-run with --ip auto or --ip <addr/CIDR> to bind it."))
			}

			switch strings.ToLower(strings.TrimSpace(env)) {
			case "", "prod", "production":
				return c.runAgentProvisionProd(project, zone, instance, envVars)
			case "dev", "local":
				return c.runAgentProvisionDev(envVars)
			default:
				return fmt.Errorf("invalid --env %q (use dev or prod)", env)
			}
		},
	}

	cmd.Flags().StringVar(&env, "env", "prod", "Target environment: prod (gcloud SSH to the VM) or dev (local docker)")
	cmd.Flags().StringVar(&name, "name", "Production Integration Agent", "Display name for the integration agent")
	cmd.Flags().StringVar(&slug, "slug", "prod-integration-agent", "Stable slug (the agent identity is keyed by this in the admin ecosystem)")
	cmd.Flags().StringVar(&categories, "categories", "", "Comma-separated tool categories (default: read,agent,workflow — 'admin' is rejected)")
	cmd.Flags().StringVar(&servers, "servers", "", "Comma-separated MCP-server allowlist override (default: curated integration-safe set; '*' is rejected)")
	cmd.Flags().StringVar(&denylist, "deny", "", "Comma-separated tool denylist override (default: recovery/integrity-run/test-run)")
	cmd.Flags().StringArrayVar(&ips, "ip", nil, "Source IP or CIDR allowed to use the token (repeatable; 'auto' = your detected public IP)")
	cmd.Flags().IntVar(&ttlDays, "ttl-days", 90, "Token lifetime in days (must be positive)")
	cmd.Flags().BoolVar(&force, "force", false, "Rotate: re-mint the token even if the row already exists")
	cmd.Flags().StringVar(&project, "project", "", "GCP project (prod only; default: active deployment profile)")
	cmd.Flags().StringVar(&zone, "zone", "", "GCP zone (prod only; default: active deployment profile)")
	cmd.Flags().StringVar(&instance, "instance", "", "VM instance name (prod only; default: active deployment profile)")

	return cmd
}

func (c *CLI) runAgentProvisionDev(envVars map[string]string) error {
	container := compose.DefaultContainerName("api")
	fmt.Println(infoLine("Target: dev (local docker, " + container + ")"))
	out, err := executil.Command("docker", provisionDockerArgs(container, envVars)...).CombinedOutput()
	text := strings.TrimSpace(string(out))
	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("agent provision failed: %v\n%s", err, text)))
		return nil
	}
	return renderProvisionResult(text)
}

func (c *CLI) runAgentProvisionProd(project, zone, instance string, envVars map[string]string) error {
	if project == "" || zone == "" || instance == "" {
		p, z, i, err := resolveProdGCPTarget()
		if err != nil {
			return fmt.Errorf("could not resolve prod GCP target (pass --project/--zone/--instance): %w", err)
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
	gcloudDir, err := gcp.DefaultGCloudConfigDir()
	if err != nil {
		return fmt.Errorf("gcloud credentials not found (run 'gcloud auth login'): %w", err)
	}
	projectRoot, _ := os.Getwd()
	fmt.Println(infoLine(fmt.Sprintf("Target: prod  project=%s  zone=%s  instance=%s", project, zone, instance)))

	out, err := gcp.ProvisionAgentOnVM(projectRoot, gcloudDir, project, zone, instance, provisionPySnippet, envVars, 180)
	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("agent provision failed: %v", err)))
		return nil
	}
	return renderProvisionResult(strings.TrimSpace(out))
}

// renderProvisionResult parses the JSON result line and prints a human summary,
// revealing the one-time token only when it was actually minted.
func renderProvisionResult(text string) error {
	line := lastJSONLine(text)
	if line == "" {
		fmt.Println(ui.WarningMessage("agent provision: could not parse result"))
		if text != "" {
			fmt.Println(text)
		}
		return nil
	}
	var res map[string]any
	if err := json.Unmarshal([]byte(line), &res); err != nil {
		fmt.Println(ui.WarningMessage("agent provision: could not parse result"))
		fmt.Println(line)
		return nil
	}
	if ok, _ := res["success"].(bool); !ok {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("agent provision: %v", res["error"])))
		return nil
	}

	slug, _ := res["agent_slug"].(string)
	action, _ := res["action"].(string)
	expires, _ := res["expires_at"].(string)
	fmt.Println(ui.SuccessMessage(fmt.Sprintf("Production integration agent %s (%s).", slug, action)))
	if id, ok := res["agent_id"]; ok {
		fmt.Println(infoLine(fmt.Sprintf("agent_id: %v", id)))
	}
	fmt.Println(infoLine("categories: " + joinAny(res["categories"])))
	fmt.Println(infoLine(fmt.Sprintf("mcp servers: %d allowed", lenAny(res["allowed_mcp_servers"]))))
	if ipr := joinAny(res["allowed_ip_ranges"]); ipr != "" {
		fmt.Println(infoLine("ip allowlist: " + ipr))
	} else {
		fmt.Println(infoLine("ip allowlist: (none — any source IP)"))
	}
	if expires != "" {
		fmt.Println(infoLine("expires: " + expires))
	}

	minted, _ := res["token_minted"].(bool)
	token, _ := res["token"].(string)
	if minted && token != "" {
		fmt.Println()
		fmt.Println(ui.SuccessMessage("Access token (shown once — store it now):"))
		fmt.Println("  " + token)
		fmt.Println()
		fmt.Println(infoLine("Store it for the platform skill, e.g.:"))
		fmt.Println("    export LABORFORGE_PROD_AGENT_TOKEN=" + token)
		fmt.Println(infoLine("or write config/prod_agent_access.json (gitignored):"))
		fmt.Printf("    {\"access_token\": \"%s\", \"agent_slug\": \"%s\", \"base_url\": \"https://laborforge.io\"}\n", token, slug)
	} else {
		fmt.Println(infoLine("Token unchanged (scopes updated). Use --force to rotate the token."))
	}
	return nil
}

// lenAny returns the length of a JSON array value, or 0.
func lenAny(v any) int {
	if items, ok := v.([]any); ok {
		return len(items)
	}
	return 0
}
