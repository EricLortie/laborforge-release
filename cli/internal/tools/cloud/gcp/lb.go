package gcp

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"strings"

	"github.com/laborforge/cli/internal/tools"
)

// backendTimeoutSeconds is the GCP backend-service response timeout.
//
// GCP's default is 30s, which is the maximum duration for the ENTIRE backend
// response — including a Server-Sent-Events chat stream. Any agent turn that
// takes longer than this is cut by the load balancer and surfaced to the
// visitor as a 503, which the frontend mislabels as "check your internet".
// Interactive chat turns routinely exceed 30s (model latency + per-turn
// embedding), so we raise the cap well past the worst realistic turn. Leaving
// this unset is what broke public chat on the first prod launch (2026-06-16).
const backendTimeoutSeconds = "300"

// LoadBalancerSetupTool sets up a GCP HTTPS load balancer with managed SSL
type LoadBalancerSetupTool struct{}

func (t *LoadBalancerSetupTool) Name() string {
	return "gcp_lb_setup"
}

func (t *LoadBalancerSetupTool) Description() string {
	return "Set up a GCP external HTTPS Load Balancer with managed SSL certificate. Creates global IP, health check, backend service, and forwarding rules."
}

func (t *LoadBalancerSetupTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"project_id": map[string]any{
				"type":        "string",
				"description": "GCP Project ID",
			},
			"zone": map[string]any{
				"type":        "string",
				"description": "GCP zone where the backend VM is located",
			},
			"instance_name": map[string]any{
				"type":        "string",
				"description": "Backend VM instance name",
			},
			"domain": map[string]any{
				"type":        "string",
				"description": "Domain name for SSL certificate (e.g., app.example.com)",
			},
			"lb_name": map[string]any{
				"type":        "string",
				"description": "Load balancer name prefix",
				"default":     "laborforge",
			},
			"create_http_frontend": map[string]any{
				"type":        "boolean",
				"description": "Create HTTP (port 80) frontend too (for redirects)",
				"default":     true,
			},
		},
		"required": []string{"project_id", "zone", "instance_name", "domain"},
	}
}

func (t *LoadBalancerSetupTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryCloud,
		RequiresDocker: true,
	}
}

func (t *LoadBalancerSetupTool) Execute(args map[string]any) (*tools.Result, error) {
	projectID := getStringArg(args, "project_id", "")
	zone := getStringArg(args, "zone", "")
	instanceName := getStringArg(args, "instance_name", "")
	domain := getStringArg(args, "domain", "")
	lbName := getStringArg(args, "lb_name", "laborforge")
	createHTTPFrontend := getBoolArg(args, "create_http_frontend", true)

	if projectID == "" || zone == "" || instanceName == "" || domain == "" {
		return &tools.Result{
			Success: false,
			Error:   "project_id, zone, instance_name, and domain are required",
		}, nil
	}

	if !strings.Contains(domain, ".") {
		return &tools.Result{
			Success: false,
			Error:   "domain must be a valid FQDN (e.g., app.example.com)",
		}, nil
	}

	gcloudDir, err := DefaultGCloudConfigDir()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "GCloud credentials not found",
		}, nil
	}

	projectRoot, _ := os.Getwd()
	ctx := context.Background()

	// Resource names
	ipName := fmt.Sprintf("%s-lb-ip", lbName)
	hcName := fmt.Sprintf("%s-hc", lbName)
	igName := fmt.Sprintf("%s-ig", lbName)
	bsName := fmt.Sprintf("%s-bs", lbName)
	umName := fmt.Sprintf("%s-um", lbName)
	httpProxy := fmt.Sprintf("%s-http-proxy", lbName)
	httpsProxy := fmt.Sprintf("%s-https-proxy", lbName)
	httpFR := fmt.Sprintf("%s-fr-http", lbName)
	httpsFR := fmt.Sprintf("%s-fr-https", lbName)
	certName := fmt.Sprintf("%s-cert", lbName)
	fwName := fmt.Sprintf("%s-allow-lb", lbName)
	targetTag := fmt.Sprintf("%s-lb-backend", lbName)

	var sb strings.Builder
	sb.WriteString("GCP HTTPS Load Balancer Setup\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")

	// 1. Create global static IP
	sb.WriteString("Creating global static IP...\n")
	if err := ensureResource(ctx, projectRoot, gcloudDir,
		[]string{"compute", "addresses", "describe", ipName, "--global", "--project", projectID, "--quiet"},
		[]string{"compute", "addresses", "create", ipName, "--global", "--project", projectID, "--quiet"},
	); err != nil {
		return &tools.Result{
			Success: false,
			Message: sb.String(),
			Error:   fmt.Sprintf("Failed to create IP: %v", err),
		}, nil
	}

	// Get the IP address
	result, err := runGCloudCommand(ctx, projectRoot, gcloudDir, []string{
		"compute", "addresses", "describe", ipName,
		"--global", "--project", projectID,
		"--format", "value(address)",
	}, 30)
	if err != nil || result.ExitCode != 0 {
		return &tools.Result{
			Success: false,
			Message: sb.String(),
			Error:   "Failed to get IP address",
		}, nil
	}
	lbIP := strings.TrimSpace(result.Stdout)
	sb.WriteString(fmt.Sprintf("Global IP: %s\n\n", lbIP))

	// 2. Tag instance for LB firewall
	sb.WriteString("Tagging instance for load balancer...\n")
	runGCloudCommand(ctx, projectRoot, gcloudDir, []string{
		"compute", "instances", "add-tags", instanceName,
		"--project", projectID,
		"--zone", zone,
		"--tags", targetTag,
		"--quiet",
	}, 40)

	// 3. Create firewall rule for LB health checks
	sb.WriteString("Creating firewall rule...\n")
	ensureResource(ctx, projectRoot, gcloudDir,
		[]string{"compute", "firewall-rules", "describe", fwName, "--project", projectID, "--quiet"},
		[]string{
			"compute", "firewall-rules", "create", fwName,
			"--project", projectID,
			"--network", "default",
			"--direction", "INGRESS",
			"--action", "ALLOW",
			"--rules", "tcp:80",
			"--source-ranges", "35.191.0.0/16,130.211.0.0/22",
			"--target-tags", targetTag,
			"--quiet",
		},
	)

	// 4. Create health check
	sb.WriteString("Creating health check...\n")
	if err := ensureResource(ctx, projectRoot, gcloudDir,
		[]string{"compute", "health-checks", "describe", hcName, "--project", projectID, "--quiet"},
		[]string{
			"compute", "health-checks", "create", "http", hcName,
			"--project", projectID,
			"--port", "80",
			"--request-path", "/healthz",
			"--check-interval", "10s",
			"--timeout", "5s",
			"--healthy-threshold", "2",
			"--unhealthy-threshold", "3",
			"--quiet",
		},
	); err != nil {
		return &tools.Result{
			Success: false,
			Message: sb.String(),
			Error:   fmt.Sprintf("Failed to create health check: %v", err),
		}, nil
	}

	// 5. Create instance group
	sb.WriteString("Creating instance group...\n")
	ensureResource(ctx, projectRoot, gcloudDir,
		[]string{"compute", "instance-groups", "unmanaged", "describe", igName, "--project", projectID, "--zone", zone, "--quiet"},
		[]string{"compute", "instance-groups", "unmanaged", "create", igName, "--project", projectID, "--zone", zone, "--quiet"},
	)

	// Add instance to group
	runGCloudCommand(ctx, projectRoot, gcloudDir, []string{
		"compute", "instance-groups", "unmanaged", "add-instances", igName,
		"--project", projectID,
		"--zone", zone,
		"--instances", instanceName,
		"--quiet",
	}, 60)

	// Set named ports
	runGCloudCommand(ctx, projectRoot, gcloudDir, []string{
		"compute", "instance-groups", "set-named-ports", igName,
		"--project", projectID,
		"--zone", zone,
		"--named-ports", "http:80",
		"--quiet",
	}, 40)

	// 6. Create backend service
	sb.WriteString("Creating backend service...\n")
	ensureResource(ctx, projectRoot, gcloudDir,
		[]string{"compute", "backend-services", "describe", bsName, "--project", projectID, "--global", "--quiet"},
		[]string{
			"compute", "backend-services", "create", bsName,
			"--project", projectID,
			"--protocol", "HTTP",
			"--port-name", "http",
			"--health-checks", hcName,
			"--timeout", backendTimeoutSeconds,
			"--global",
			"--quiet",
		},
	)

	// Enforce the streaming-safe response timeout even when the backend service
	// already existed. ensureResource above is create-only, so a backend created
	// before this flag was added (or by an earlier launch) would keep GCP's 30s
	// default and keep cutting chat streams. This update is idempotent.
	runGCloudCommand(ctx, projectRoot, gcloudDir, []string{
		"compute", "backend-services", "update", bsName,
		"--project", projectID,
		"--global",
		"--timeout", backendTimeoutSeconds,
		"--quiet",
	}, 40)

	// Add backend
	runGCloudCommand(ctx, projectRoot, gcloudDir, []string{
		"compute", "backend-services", "add-backend", bsName,
		"--project", projectID,
		"--global",
		"--instance-group", igName,
		"--instance-group-zone", zone,
		"--balancing-mode", "UTILIZATION",
		"--max-utilization", "0.8",
		"--quiet",
	}, 60)

	// 7. Create URL map
	sb.WriteString("Creating URL map...\n")
	ensureResource(ctx, projectRoot, gcloudDir,
		[]string{"compute", "url-maps", "describe", umName, "--project", projectID, "--global", "--quiet"},
		[]string{
			"compute", "url-maps", "create", umName,
			"--project", projectID,
			"--default-service", bsName,
			"--global",
			"--quiet",
		},
	)

	// 8. Create HTTP frontend (optional)
	if createHTTPFrontend {
		sb.WriteString("Creating HTTP frontend...\n")
		ensureResource(ctx, projectRoot, gcloudDir,
			[]string{"compute", "target-http-proxies", "describe", httpProxy, "--project", projectID, "--quiet"},
			[]string{
				"compute", "target-http-proxies", "create", httpProxy,
				"--project", projectID,
				"--url-map", umName,
				"--quiet",
			},
		)

		ensureResource(ctx, projectRoot, gcloudDir,
			[]string{"compute", "forwarding-rules", "describe", httpFR, "--project", projectID, "--global", "--quiet"},
			[]string{
				"compute", "forwarding-rules", "create", httpFR,
				"--project", projectID,
				"--global",
				"--address", ipName,
				"--target-http-proxy", httpProxy,
				"--ports", "80",
				"--quiet",
			},
		)
	}

	// 9. Create managed SSL certificate
	sb.WriteString("Creating managed SSL certificate...\n")
	ensureResource(ctx, projectRoot, gcloudDir,
		[]string{"compute", "ssl-certificates", "describe", certName, "--project", projectID, "--global", "--quiet"},
		[]string{
			"compute", "ssl-certificates", "create", certName,
			"--project", projectID,
			"--domains", domain,
			"--global",
			"--quiet",
		},
	)

	// 10. Create HTTPS proxy and frontend
	sb.WriteString("Creating HTTPS frontend...\n")
	ensureResource(ctx, projectRoot, gcloudDir,
		[]string{"compute", "target-https-proxies", "describe", httpsProxy, "--project", projectID, "--quiet"},
		[]string{
			"compute", "target-https-proxies", "create", httpsProxy,
			"--project", projectID,
			"--url-map", umName,
			"--ssl-certificates", certName,
			"--quiet",
		},
	)

	ensureResource(ctx, projectRoot, gcloudDir,
		[]string{"compute", "forwarding-rules", "describe", httpsFR, "--project", projectID, "--global", "--quiet"},
		[]string{
			"compute", "forwarding-rules", "create", httpsFR,
			"--project", projectID,
			"--global",
			"--address", ipName,
			"--target-https-proxy", httpsProxy,
			"--ports", "443",
			"--quiet",
		},
	)

	sb.WriteString("\n" + strings.Repeat("=", 50) + "\n")
	sb.WriteString("Load Balancer Setup Complete!\n\n")
	sb.WriteString("Next steps:\n")
	sb.WriteString(fmt.Sprintf("1. Create DNS A record:\n"))
	sb.WriteString(fmt.Sprintf("   Name: %s\n", domain))
	sb.WriteString(fmt.Sprintf("   Type: A\n"))
	sb.WriteString(fmt.Sprintf("   Value: %s\n\n", lbIP))
	sb.WriteString("2. Wait for managed certificate to become ACTIVE (10-60 minutes after DNS)\n\n")
	sb.WriteString("3. Update BASE_URL on the VM:\n")
	sb.WriteString(fmt.Sprintf("   BASE_URL=https://%s\n\n", domain))
	sb.WriteString("Check certificate status:\n")
	sb.WriteString(fmt.Sprintf("   gcloud compute ssl-certificates describe %s --global --project %s\n", certName, projectID))

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data: map[string]any{
			"lb_ip":       lbIP,
			"domain":      domain,
			"cert_name":   certName,
			"lb_prefix":   lbName,
			"backend_tag": targetTag,
		},
	}, nil
}

// LoadBalancerStatusTool checks the status of an HTTPS load balancer
type LoadBalancerStatusTool struct{}

func (t *LoadBalancerStatusTool) Name() string {
	return "gcp_lb_status"
}

func (t *LoadBalancerStatusTool) Description() string {
	return "Check the status of a GCP HTTPS Load Balancer including certificate status."
}

func (t *LoadBalancerStatusTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"project_id": map[string]any{
				"type":        "string",
				"description": "GCP Project ID",
			},
			"lb_name": map[string]any{
				"type":        "string",
				"description": "Load balancer name prefix",
				"default":     "laborforge",
			},
		},
		"required": []string{"project_id"},
	}
}

func (t *LoadBalancerStatusTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryCloud,
		RequiresDocker: true,
	}
}

func (t *LoadBalancerStatusTool) Execute(args map[string]any) (*tools.Result, error) {
	projectID := getStringArg(args, "project_id", "")
	lbName := getStringArg(args, "lb_name", "laborforge")

	if projectID == "" {
		return &tools.Result{
			Success: false,
			Error:   "project_id is required",
		}, nil
	}

	gcloudDir, err := DefaultGCloudConfigDir()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "GCloud credentials not found",
		}, nil
	}

	projectRoot, _ := os.Getwd()
	ctx := context.Background()

	ipName := fmt.Sprintf("%s-lb-ip", lbName)
	certName := fmt.Sprintf("%s-cert", lbName)
	bsName := fmt.Sprintf("%s-bs", lbName)

	var sb strings.Builder
	sb.WriteString("Load Balancer Status\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")

	// Get IP
	result, _ := runGCloudCommand(ctx, projectRoot, gcloudDir, []string{
		"compute", "addresses", "describe", ipName,
		"--global", "--project", projectID,
		"--format", "value(address)",
	}, 30)
	if result != nil && result.ExitCode == 0 {
		sb.WriteString(fmt.Sprintf("Global IP: %s\n", strings.TrimSpace(result.Stdout)))
	} else {
		sb.WriteString("Global IP: Not found\n")
	}

	// Get certificate status
	result, _ = runGCloudCommand(ctx, projectRoot, gcloudDir, []string{
		"compute", "ssl-certificates", "describe", certName,
		"--global", "--project", projectID,
		"--format", "json",
	}, 30)
	if result != nil && result.ExitCode == 0 {
		var cert struct {
			Managed struct {
				Status       string            `json:"status"`
				DomainStatus map[string]string `json:"domainStatus"`
				Domains      []string          `json:"domains"`
			} `json:"managed"`
		}
		if err := json.Unmarshal([]byte(result.Stdout), &cert); err == nil {
			sb.WriteString(fmt.Sprintf("Certificate: %s\n", cert.Managed.Status))
			for domain, status := range cert.Managed.DomainStatus {
				sb.WriteString(fmt.Sprintf("  %s: %s\n", domain, status))
			}
		}
	} else {
		sb.WriteString("Certificate: Not found\n")
	}

	// Get backend health
	result, _ = runGCloudCommand(ctx, projectRoot, gcloudDir, []string{
		"compute", "backend-services", "get-health", bsName,
		"--global", "--project", projectID,
		"--format", "json",
	}, 30)
	if result != nil && result.ExitCode == 0 {
		sb.WriteString("\nBackend Health:\n")
		var health []struct {
			Status struct {
				HealthStatus []struct {
					Instance    string `json:"instance"`
					HealthState string `json:"healthState"`
				} `json:"healthStatus"`
			} `json:"status"`
		}
		if err := json.Unmarshal([]byte(result.Stdout), &health); err == nil {
			for _, h := range health {
				for _, hs := range h.Status.HealthStatus {
					// Extract instance name from full URL
					parts := strings.Split(hs.Instance, "/")
					instanceName := parts[len(parts)-1]
					icon := "✓"
					if hs.HealthState != "HEALTHY" {
						icon = "✗"
					}
					sb.WriteString(fmt.Sprintf("  %s %s: %s\n", icon, instanceName, hs.HealthState))
				}
			}
		}
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
	}, nil
}

func ensureResource(ctx context.Context, projectRoot, gcloudDir string, describeArgs, createArgs []string) error {
	// Check if exists
	result, _ := runGCloudCommand(ctx, projectRoot, gcloudDir, describeArgs, 30)
	if result != nil && result.ExitCode == 0 {
		return nil // Already exists
	}

	// Create
	result, err := runGCloudCommand(ctx, projectRoot, gcloudDir, createArgs, 60)
	if err != nil {
		return err
	}
	if result.ExitCode != 0 {
		return fmt.Errorf("create failed: %s", result.Stderr)
	}
	return nil
}

func init() {
	tools.Register(&LoadBalancerSetupTool{})
	tools.Register(&LoadBalancerStatusTool{})
}
