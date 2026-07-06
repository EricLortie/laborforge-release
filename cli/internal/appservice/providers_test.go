package appservice

import (
	"strings"
	"testing"
)

const sampleAPIKeys = `# header comment
openai:
  api_key: "placeholder"
  organization: "placeholder"

anthropic:
  api_key: "placeholder"

openrouter:
  api_key: "placeholder"
  webhook_token: "placeholder"

gemini:
  api_key: "placeholder"

# openai_api_key is a decoy top-level key that must NOT match "openai"
openai_api_key:
  api_key: "should-not-touch"
`

func TestSetProviderAPIKey_SurgicalAndBounded(t *testing.T) {
	out, ok := setProviderAPIKey(sampleAPIKeys, "openrouter", "sk-or-real-123")
	if !ok {
		t.Fatal("openrouter block not found")
	}
	if !strings.Contains(out, `api_key: "sk-or-real-123"`) {
		t.Errorf("openrouter key not written:\n%s", out)
	}
	// Only the openrouter api_key changed — other providers stay placeholder,
	// comments and the webhook_token line survive.
	if strings.Count(out, `api_key: "placeholder"`) != 3 { // openai, anthropic, gemini
		t.Errorf("expected 3 remaining placeholders, got %d", strings.Count(out, `api_key: "placeholder"`))
	}
	if !strings.Contains(out, "webhook_token:") || !strings.Contains(out, "# header comment") {
		t.Error("surgical edit dropped comments or sibling keys")
	}
	if !strings.Contains(out, `api_key: "should-not-touch"`) {
		t.Error("boundary check failed — matched a decoy top-level key")
	}
}

func TestSetProviderAPIKey_EscapesQuotes(t *testing.T) {
	out, ok := setProviderAPIKey("anthropic:\n  api_key: \"placeholder\"\n", "anthropic", `ab"cd`)
	if !ok || !strings.Contains(out, `api_key: "ab\"cd"`) {
		t.Errorf("quote not escaped: %q", out)
	}
}

func TestSetProviderAPIKey_MissingBlock(t *testing.T) {
	if _, ok := setProviderAPIKey("openai:\n  api_key: \"x\"\n", "gemini", "k"); ok {
		t.Error("expected not-ok when the provider block is absent")
	}
}

func TestIsRealKey(t *testing.T) {
	for _, v := range []string{"", "placeholder", "PLACEHOLDER", "  placeholder "} {
		if isRealKey(v) {
			t.Errorf("isRealKey(%q) = true, want false", v)
		}
	}
	if !isRealKey("sk-real") {
		t.Error("isRealKey(sk-real) = false")
	}
}
