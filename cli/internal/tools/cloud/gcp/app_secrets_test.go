package gcp

import (
	"encoding/base64"
	"os"
	"strings"
	"testing"
)

func TestValidateEnvKey(t *testing.T) {
	good := []string{"STRIPE_SECRET_KEY", "A", "FOO_BAR_2", "STRIPE_DONATION_WEBHOOK_SECRET"}
	for _, k := range good {
		if err := ValidateEnvKey(k); err != nil {
			t.Errorf("expected %q valid, got %v", k, err)
		}
	}
	bad := []string{"", "lower", "1ABC", "A-B", "A B", "A;rm -rf /", "A$X", "A`id`", "A=B"}
	for _, k := range bad {
		if err := ValidateEnvKey(k); err == nil {
			t.Errorf("expected %q invalid", k)
		}
	}
}

func TestBuildSetEnvScript_TransportsBase64NotPlaintext(t *testing.T) {
	secret := "sk_test_SUPERSECRETvalue+/=with$pecial`chars\""
	script := buildSetEnvScript(map[string]string{"STRIPE_SECRET_KEY": secret}, []string{"api"})

	if strings.Contains(script, secret) {
		t.Fatal("plaintext secret must NOT appear in the script")
	}
	b64 := base64.StdEncoding.EncodeToString([]byte(secret))
	if !strings.Contains(script, b64) {
		t.Fatal("base64-encoded secret should be present")
	}
	if !strings.Contains(script, `upsert "STRIPE_SECRET_KEY"`) {
		t.Fatalf("expected upsert call for the key; got:\n%s", script)
	}
	if !strings.Contains(script, "base64 -d") {
		t.Fatal("expected base64 decode on the host")
	}
	if !strings.Contains(script, "--force-recreate api") {
		t.Fatal("expected restart of api service")
	}
}

func TestBuildSetEnvScript_NoRestartWhenEmpty(t *testing.T) {
	script := buildSetEnvScript(map[string]string{"FOO": "bar"}, nil)
	if strings.Contains(script, "force-recreate") {
		t.Fatal("should not restart when no services given")
	}
}

func TestBuildSetEnvScript_Deterministic(t *testing.T) {
	secrets := map[string]string{"B_KEY": "1", "A_KEY": "2", "C_KEY": "3"}
	s1 := buildSetEnvScript(secrets, nil)
	s2 := buildSetEnvScript(secrets, nil)
	if s1 != s2 {
		t.Fatal("script should be deterministic for the same input")
	}
	// A_KEY upsert must precede B_KEY (sorted).
	if strings.Index(s1, `upsert "A_KEY"`) > strings.Index(s1, `upsert "B_KEY"`) {
		t.Fatal("keys should be emitted in sorted order")
	}
}

func TestPushEnvSecretsToVM_RejectsBadInput(t *testing.T) {
	if _, err := PushEnvSecretsToVM("", "", "p", "z", "i", map[string]string{}, nil, 10); err == nil {
		t.Error("expected error for empty secrets")
	}
	if _, err := PushEnvSecretsToVM("", "", "p", "z", "i", map[string]string{"bad key": "v"}, nil, 10); err == nil {
		t.Error("expected error for invalid key name")
	}
	if _, err := PushEnvSecretsToVM("", "", "p", "z", "i", map[string]string{"OK_KEY": "v"}, []string{"bad;svc"}, 10); err == nil {
		t.Error("expected error for invalid service name")
	}
}

func TestSSHLoginUser(t *testing.T) {
	origUser, hadUser := os.LookupEnv("USER")
	origName, hadName := os.LookupEnv("USERNAME")
	defer func() {
		restore("USER", origUser, hadUser)
		restore("USERNAME", origName, hadName)
	}()

	os.Setenv("USER", "alice")
	os.Setenv("USERNAME", "")
	if got := sshLoginUser(); got != "alice" {
		t.Errorf("USER should win: got %q", got)
	}

	os.Setenv("USER", "")
	os.Setenv("USERNAME", "bob")
	if got := sshLoginUser(); got != "bob" {
		t.Errorf("USERNAME fallback: got %q", got)
	}

	os.Setenv("USER", "root")
	os.Setenv("USERNAME", "carol")
	if got := sshLoginUser(); got != "carol" {
		t.Errorf("root should be skipped: got %q", got)
	}

	os.Setenv("USER", "")
	os.Setenv("USERNAME", "")
	if got := sshLoginUser(); got != "" {
		t.Errorf("empty when nothing set: got %q", got)
	}
}

func restore(key, val string, had bool) {
	if had {
		os.Setenv(key, val)
	} else {
		os.Unsetenv(key)
	}
}

func TestParseInstanceList(t *testing.T) {
	one := parseInstanceList("laborforge\tnorthamerica-northeast2-a\n")
	if len(one) != 1 || one[0].Name != "laborforge" || one[0].Zone != "northamerica-northeast2-a" {
		t.Fatalf("unexpected single-instance parse: %+v", one)
	}
	multi := parseInstanceList("a\tzone-1\nb\tzone-2\n")
	if len(multi) != 2 {
		t.Fatalf("expected 2 instances, got %d", len(multi))
	}
	if got := parseInstanceList("  \n\n"); len(got) != 0 {
		t.Fatalf("expected 0 for blank input, got %d", len(got))
	}
}
