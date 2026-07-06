package secrets

import (
	"bytes"
	"fmt"
	"strings"

	"github.com/laborforge/cli/internal/executil"
)

// GCloudRunner runs a `gcloud` invocation with optional stdin, returning
// stdout. It is injectable so the backend is unit-testable without a real
// gcloud/GCP project.
type GCloudRunner func(stdin []byte, args ...string) (stdout []byte, err error)

// GCPSecretManagerBackend stores secrets in Google Cloud Secret Manager — the
// model-B home for the release root private key (escrowed off-box, IAM-gated,
// never written to a VM disk or committed).
type GCPSecretManagerBackend struct {
	Project string
	// Region, if set, requests user-managed replication pinned to that location
	// (data residency — e.g. a Canadian region for the sovereignty objective).
	Region string
	run    GCloudRunner
}

// NewGCPSecretManager builds a backend; region "" → automatic replication.
func NewGCPSecretManager(project, region string) *GCPSecretManagerBackend {
	return &GCPSecretManagerBackend{Project: project, Region: region, run: defaultGCloud}
}

// WithRunner overrides the gcloud runner (tests).
func (b *GCPSecretManagerBackend) WithRunner(r GCloudRunner) *GCPSecretManagerBackend {
	b.run = r
	return b
}

func defaultGCloud(stdin []byte, args ...string) ([]byte, error) {
	cmd := executil.Command("gcloud", args...)
	if stdin != nil {
		cmd.Stdin = bytes.NewReader(stdin)
	}
	var out, errb bytes.Buffer
	cmd.Stdout = &out
	cmd.Stderr = &errb
	if err := cmd.Run(); err != nil {
		return nil, fmt.Errorf("gcloud %s: %w: %s", strings.Join(args, " "), err, strings.TrimSpace(errb.String()))
	}
	return out.Bytes(), nil
}

func (b *GCPSecretManagerBackend) Kind() string { return "gcp-secret-manager" }

func (b *GCPSecretManagerBackend) Exists(name string) (bool, error) {
	_, err := b.run(nil, "secrets", "describe", name, "--project", b.Project)
	if err == nil {
		return true, nil
	}
	// gcloud reports a NOT_FOUND for missing secrets — treat as "does not exist".
	if strings.Contains(err.Error(), "NOT_FOUND") || strings.Contains(err.Error(), "was not found") {
		return false, nil
	}
	return false, err
}

func (b *GCPSecretManagerBackend) Put(name string, value []byte) (string, error) {
	exists, err := b.Exists(name)
	if err != nil {
		return "", err
	}
	if !exists {
		createArgs := []string{"secrets", "create", name, "--project", b.Project, "--data-file", "-"}
		if b.Region != "" {
			createArgs = append(createArgs, "--replication-policy", "user-managed", "--locations", b.Region)
		} else {
			createArgs = append(createArgs, "--replication-policy", "automatic")
		}
		if _, err := b.run(value, createArgs...); err != nil {
			return "", fmt.Errorf("create secret %s: %w", name, err)
		}
	} else {
		if _, err := b.run(value, "secrets", "versions", "add", name, "--project", b.Project, "--data-file", "-"); err != nil {
			return "", fmt.Errorf("add secret version %s: %w", name, err)
		}
	}
	return fmt.Sprintf("gcp-secret-manager://%s/secrets/%s", b.Project, name), nil
}

func (b *GCPSecretManagerBackend) Get(name string) ([]byte, error) {
	out, err := b.run(nil, "secrets", "versions", "access", "latest", "--secret", name, "--project", b.Project)
	if err != nil {
		return nil, fmt.Errorf("access secret %s: %w", name, err)
	}
	return out, nil
}
