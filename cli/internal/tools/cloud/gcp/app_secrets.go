package gcp

import (
	"context"
	"encoding/base64"
	"fmt"
	"os"
	"regexp"
	"sort"
	"strings"
)

// envKeyPattern validates an env-var NAME before it is interpolated into a
// remote shell script (a grep pattern + printf). Restricting to
// [A-Z][A-Z0-9_]* makes shell injection via the key name impossible.
var envKeyPattern = regexp.MustCompile(`^[A-Z][A-Z0-9_]*$`)

// serviceNamePattern validates a compose service name before it is placed into
// the remote `docker compose ... up` command.
var serviceNamePattern = regexp.MustCompile(`^[a-z0-9][a-z0-9_-]*$`)

// ValidateEnvKey reports whether name is a safe env-var key to push.
func ValidateEnvKey(name string) error {
	if !envKeyPattern.MatchString(name) {
		return fmt.Errorf("invalid env key %q (must match [A-Z][A-Z0-9_]*)", name)
	}
	return nil
}

// buildSetEnvScript builds a bash script that idempotently upserts each
// KEY=VALUE into /opt/laborforge/docker/.env on the VM.
//
// Values are transported base64-encoded and decoded on the host, so:
//   - arbitrary characters survive intact (no shell-quoting hazards),
//   - the plaintext never appears in the script body, argv, or this process's
//     logs/output,
//   - nothing echoes the value back (only the key name is printed).
//
// Existing keys are replaced via a temp file (not sed), which keeps values with
// regex/sed metacharacters safe. Optionally recreates the named compose
// services so they pick up the new env. Keys are emitted in sorted order so the
// script is deterministic (stable tests, reproducible diffs).
func buildSetEnvScript(secrets map[string]string, restartServices []string) string {
	var b strings.Builder
	b.WriteString("set -euo pipefail\n")
	b.WriteString("cd /opt/laborforge\n")
	b.WriteString("touch docker/.env\n")
	b.WriteString(`upsert() {
  local key="$1" b64="$2" val
  val="$(printf '%s' "$b64" | base64 -d)"
  if grep -q "^${key}=" docker/.env; then
    grep -v "^${key}=" docker/.env > docker/.env.tmp && mv docker/.env.tmp docker/.env
  fi
  printf '%s=%s\n' "$key" "$val" >> docker/.env
  echo "[OK] ${key} set (value hidden)"
}
`)

	keys := make([]string, 0, len(secrets))
	for k := range secrets {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	for _, k := range keys {
		b64 := base64.StdEncoding.EncodeToString([]byte(secrets[k]))
		// %q-quoting is safe here: keys are validated [A-Z0-9_] and the base64
		// alphabet ([A-Za-z0-9+/=]) contains no shell-special characters.
		b.WriteString(fmt.Sprintf("upsert %q %q\n", k, b64))
	}

	for _, svc := range restartServices {
		b.WriteString(fmt.Sprintf("echo 'Recreating %s ...'\n", svc))
		b.WriteString(fmt.Sprintf("docker compose -f docker/docker-compose.yml up -d --force-recreate %s\n", svc))
	}
	b.WriteString("echo 'Done.'\n")
	return b.String()
}

// PushEnvSecretsToVM writes the given secrets into the VM's docker/.env over
// gcloud SSH and optionally recreates services. Values are never logged; on
// success the (value-free) remote stdout is returned.
func PushEnvSecretsToVM(
	projectRoot, gcloudDir, projectID, zone, instance string,
	secrets map[string]string,
	restartServices []string,
	timeoutSeconds int,
) (string, error) {
	if len(secrets) == 0 {
		return "", fmt.Errorf("no secrets to push")
	}
	for k := range secrets {
		if err := ValidateEnvKey(k); err != nil {
			return "", err
		}
	}
	for _, svc := range restartServices {
		if !serviceNamePattern.MatchString(svc) {
			return "", fmt.Errorf("invalid service name %q", svc)
		}
	}
	if timeoutSeconds <= 0 {
		timeoutSeconds = 120
	}

	script := buildSetEnvScript(secrets, restartServices)
	result, err := runSSHCommand(projectRoot, gcloudDir, projectID, zone, instance, script, timeoutSeconds)
	if err != nil {
		return "", fmt.Errorf("ssh push failed: %w", err)
	}
	if result.ExitCode != 0 {
		return "", fmt.Errorf("remote script failed: %s", strings.TrimSpace(result.Stderr))
	}
	return result.Stdout, nil
}

// gcpInstance is a (name, zone) pair from `gcloud compute instances list`.
type gcpInstance struct {
	Name string
	Zone string
}

// parseInstanceList parses the whitespace/tab-separated output of
// `gcloud compute instances list --format=value(name,zone)`.
func parseInstanceList(stdout string) []gcpInstance {
	var out []gcpInstance
	for _, line := range strings.Split(strings.TrimSpace(stdout), "\n") {
		fields := strings.Fields(line)
		switch len(fields) {
		case 0:
			continue
		case 1:
			out = append(out, gcpInstance{Name: fields[0]})
		default:
			out = append(out, gcpInstance{Name: fields[0], Zone: fields[len(fields)-1]})
		}
	}
	return out
}

// DiscoverDefaultTarget infers the deployment VM target from the local gcloud
// environment — the active project plus the sole compute instance (the common
// single-VM deployment) — so operator flows resolve the target from data that
// already exists rather than asking. Errors if the project is unset or the
// instance is ambiguous (zero or multiple).
func DiscoverDefaultTarget() (project, zone, instance string, err error) {
	gcloudDir, err := DefaultGCloudConfigDir()
	if err != nil {
		return "", "", "", err
	}
	projectRoot, _ := os.Getwd()
	ctx := context.Background()

	pr, err := runGCloudCommand(ctx, projectRoot, gcloudDir,
		[]string{"config", "get-value", "project"}, 30)
	if err != nil {
		return "", "", "", fmt.Errorf("could not read active gcloud project: %w", err)
	}
	project = strings.TrimSpace(pr.Stdout)
	if project == "" || project == "(unset)" {
		return "", "", "", fmt.Errorf("no active gcloud project (run: gcloud config set project <id>)")
	}

	ir, err := runGCloudCommand(ctx, projectRoot, gcloudDir,
		[]string{"compute", "instances", "list", "--project", project, "--format=value(name,zone)"}, 60)
	if err != nil {
		return "", "", "", fmt.Errorf("could not list instances in %s: %w", project, err)
	}
	if ir.ExitCode != 0 {
		return "", "", "", fmt.Errorf("could not list instances in %s: %s", project, strings.TrimSpace(ir.Stderr))
	}

	instances := parseInstanceList(ir.Stdout)
	switch len(instances) {
	case 0:
		return "", "", "", fmt.Errorf("no compute instances found in %s", project)
	case 1:
		if instances[0].Zone == "" {
			return "", "", "", fmt.Errorf("instance %q has no zone in listing", instances[0].Name)
		}
		return project, instances[0].Zone, instances[0].Name, nil
	default:
		return "", "", "", fmt.Errorf("%d instances in %s — target is ambiguous", len(instances), project)
	}
}
