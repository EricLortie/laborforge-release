package installspec

import (
	"strings"
	"testing"

	apikeys "github.com/laborforge/cli/internal/tools/config"
)

func envFrom(m map[string]string) func(string) string {
	return func(k string) string { return m[k] }
}

func TestRequirementsEmpty(t *testing.T) {
	if !(Requirements{}).Empty() {
		t.Fatal("zero Requirements should be Empty")
	}
	if (Requirements{Capabilities: []string{"text"}}).Empty() {
		t.Fatal("Requirements with a capability should not be Empty")
	}
	if (Requirements{Providers: []string{"openrouter"}}).Empty() {
		t.Fatal("Requirements with a provider should not be Empty")
	}
}

func TestDeriveRequirements(t *testing.T) {
	base := DeriveRequirements(nil)
	if !contains(base.Capabilities, "text") || !contains(base.Capabilities, "embedding") {
		t.Fatalf("baseline must include text+embedding, got %v", base.Capabilities)
	}
	if contains(base.Capabilities, "tts") {
		t.Fatalf("baseline must not include tts without voice, got %v", base.Capabilities)
	}

	voice := DeriveRequirements([]string{"voice"})
	if !contains(voice.Capabilities, "tts") || !contains(voice.Capabilities, "stt") {
		t.Fatalf("voice profile must add tts+stt, got %v", voice.Capabilities)
	}

	vid := DeriveRequirements([]string{"video-production"})
	if !contains(vid.Capabilities, "video") {
		t.Fatalf("video-production must add video, got %v", vid.Capabilities)
	}
}

func TestHasKeyFromEnv(t *testing.T) {
	r := newResolver(nil, envFrom(map[string]string{"OPENROUTER_API_KEY": "sk-or-real"}))
	if !r.HasKey("openrouter") {
		t.Fatal("expected env key to satisfy openrouter")
	}
	if r.HasKey("anthropic") {
		t.Fatal("anthropic has no key; should be false")
	}
}

func TestHasKeyPlaceholderIgnored(t *testing.T) {
	r := newResolver(nil, envFrom(map[string]string{"OPENAI_API_KEY": "placeholder"}))
	if r.HasKey("openai") {
		t.Fatal("placeholder env value must not count as a key")
	}
}

func TestHasKeyGoogleAliases(t *testing.T) {
	r := newResolver(nil, envFrom(map[string]string{"GEMINI_API_KEY": "g-real"}))
	if !r.HasKey("gemini") || !r.HasKey("google") {
		t.Fatal("GEMINI_API_KEY should satisfy both gemini and google aliases")
	}
}

func TestHasKeyFromFile(t *testing.T) {
	cfg := &apikeys.APIKeysConfig{
		Providers: map[string]apikeys.ProviderConfig{
			"anthropic": {APIKey: "sk-ant-real"},
			"openai":    {APIKey: "placeholder"},
		},
	}
	r := newResolver(cfg, envFrom(nil))
	if !r.HasKey("anthropic") {
		t.Fatal("file key should satisfy anthropic")
	}
	if r.HasKey("openai") {
		t.Fatal("placeholder file key must not satisfy openai")
	}
}

func TestPreflightCapabilitySatisfied(t *testing.T) {
	r := newResolver(nil, envFrom(map[string]string{"OPENROUTER_API_KEY": "sk-or"}))
	res := r.Preflight(Requirements{Capabilities: []string{"text", "embedding"}})
	if !res.OK() {
		t.Fatalf("openrouter should satisfy text+embedding, got missing: %+v", res.Missing)
	}
}

func TestPreflightCapabilityMissing(t *testing.T) {
	r := newResolver(nil, envFrom(nil))
	res := r.Preflight(Requirements{Capabilities: []string{"tts"}})
	if res.OK() {
		t.Fatal("tts with no elevenlabs key should be missing")
	}
	if len(res.Missing) != 1 || res.Missing[0].Name != "tts" {
		t.Fatalf("expected one missing tts, got %+v", res.Missing)
	}
	if !strings.Contains(res.Missing[0].Remediation, "elevenlabs") {
		t.Fatalf("remediation should mention elevenlabs, got %q", res.Missing[0].Remediation)
	}
}

func TestPreflightExplicitProvider(t *testing.T) {
	r := newResolver(nil, envFrom(map[string]string{"TAVILY_API_KEY": "tv"}))
	res := r.Preflight(Requirements{Providers: []string{"tavily", "brave"}})
	if res.OK() {
		t.Fatal("brave is unkeyed; preflight should not be OK")
	}
	if len(res.Missing) != 1 || res.Missing[0].Name != "brave" {
		t.Fatalf("expected brave missing, got %+v", res.Missing)
	}
}

func TestPreflightUnknownCapability(t *testing.T) {
	r := newResolver(nil, envFrom(nil))
	res := r.Preflight(Requirements{Capabilities: []string{"telepathy"}})
	if res.OK() || res.Missing[0].Kind != "capability" {
		t.Fatalf("unknown capability should surface as missing, got %+v", res.Missing)
	}
}

func TestPreflightEmptyIsOK(t *testing.T) {
	r := newResolver(nil, envFrom(nil))
	if !r.Preflight(Requirements{}).OK() {
		t.Fatal("empty requirements (keyless deterministic seed) must preflight OK")
	}
}

func TestHasKeyMultiCredentialTwilio(t *testing.T) {
	partial := newResolver(nil, envFrom(map[string]string{"TWILIO_ACCOUNT_SID": "AC123"}))
	if partial.HasKey("twilio") {
		t.Fatal("twilio needs both SID and auth token; SID alone must not satisfy")
	}
	full := newResolver(nil, envFrom(map[string]string{
		"TWILIO_ACCOUNT_SID": "AC123",
		"TWILIO_AUTH_TOKEN":  "tok",
	}))
	if !full.HasKey("twilio") {
		t.Fatal("twilio with both SID and auth token should be configured")
	}
}

func TestHasKeyNonStandardEnvNames(t *testing.T) {
	// provider -> the real env var name (which is NOT <PROVIDER>_API_KEY).
	cases := map[string]string{
		"firecrawl_mcp": "FIRECRAWL_API_KEY",
		"postmark":      "POSTMARK_SERVER_TOKEN",
		"github_issues": "GITHUB_TOKEN",
		"slack":         "SLACK_BOT_TOKEN",
		"jina_search":   "JINA_API_KEY",
	}
	for prov, env := range cases {
		if !newResolver(nil, envFrom(map[string]string{env: "real"})).HasKey(prov) {
			t.Errorf("%s should be satisfied by %s", prov, env)
		}
		// The default <PROVIDER>_API_KEY convention must NOT satisfy these.
		wrongEnv := strings.ToUpper(prov) + "_API_KEY"
		if newResolver(nil, envFrom(map[string]string{wrongEnv: "real"})).HasKey(prov) {
			t.Errorf("%s must not be satisfied by the default %s convention", prov, wrongEnv)
		}
	}
}

func TestOAuthIdentityDistinctFromLLMKey(t *testing.T) {
	// An LLM Google key must NOT satisfy the SSO/OAuth Google identity.
	r := newResolver(nil, envFrom(map[string]string{"GOOGLE_API_KEY": "llm-key"}))
	if r.Preflight(Requirements{Capabilities: []string{"sso"}}).OK() {
		t.Fatal("GOOGLE_API_KEY (LLM) must not satisfy the sso capability")
	}
	// The OAuth client id+secret pair does.
	r2 := newResolver(nil, envFrom(map[string]string{
		"GOOGLE_OAUTH_CLIENT_ID":     "id",
		"GOOGLE_OAUTH_CLIENT_SECRET": "secret",
	}))
	if !r2.Preflight(Requirements{Capabilities: []string{"sso"}}).OK() {
		t.Fatal("google OAuth client id+secret should satisfy sso")
	}
}

func TestPreflightNewCapabilities(t *testing.T) {
	if !newResolver(nil, envFrom(map[string]string{"OPENAI_API_KEY": "sk"})).
		Preflight(Requirements{Capabilities: []string{"vision"}}).OK() {
		t.Fatal("OPENAI_API_KEY should satisfy vision")
	}
	if !newResolver(nil, envFrom(map[string]string{"FIRECRAWL_API_KEY": "fc"})).
		Preflight(Requirements{Capabilities: []string{"web_extraction"}}).OK() {
		t.Fatal("FIRECRAWL_API_KEY should satisfy web_extraction")
	}
	if !newResolver(nil, envFrom(map[string]string{"TWILIO_ACCOUNT_SID": "AC", "TWILIO_AUTH_TOKEN": "t"})).
		Preflight(Requirements{Capabilities: []string{"phone"}}).OK() {
		t.Fatal("twilio creds should satisfy phone")
	}
	// S3 access key alone (no secret, no other cloud-storage provider) is not enough.
	if newResolver(nil, envFrom(map[string]string{"AWS_ACCESS_KEY_ID": "AK"})).
		Preflight(Requirements{Capabilities: []string{"file_storage"}}).OK() {
		t.Fatal("S3 access key without secret must not satisfy file_storage")
	}
}

func TestKnownCapabilitiesIncludesNewClasses(t *testing.T) {
	for _, want := range []string{"vision", "music", "web_extraction", "file_storage", "email", "phone", "sso", "memory"} {
		if len(ProvidersFor(want)) == 0 {
			t.Errorf("capability %q should be known with at least one provider", want)
		}
	}
}

func TestForStrategyMixedUnchanged(t *testing.T) {
	req := Requirements{Capabilities: []string{"text", "tts"}, Providers: []string{"openai"}}
	got, err := req.ForStrategy("mixed", "")
	if err != nil {
		t.Fatal(err)
	}
	if !contains(got.Capabilities, "text") || !contains(got.Capabilities, "tts") || !contains(got.Providers, "openai") {
		t.Fatalf("mixed must pass through unchanged, got %+v", got)
	}
	if _, err := (Requirements{Capabilities: []string{"text"}}).ForStrategy("", ""); err != nil {
		t.Fatalf("empty strategy should behave as mixed: %v", err)
	}
}

func TestForStrategyLocalOnly(t *testing.T) {
	req := Requirements{Capabilities: []string{"text", "embedding", "vision", "stt", "tts", "video"}}
	got, err := req.ForStrategy("local-only", "")
	if err != nil {
		t.Fatal(err)
	}
	for _, c := range []string{"text", "embedding", "vision", "stt"} {
		if contains(got.Capabilities, c) {
			t.Errorf("local-only should drop locally-served %q", c)
		}
	}
	for _, c := range []string{"tts", "video"} {
		if !contains(got.Capabilities, c) {
			t.Errorf("local-only should keep cloud-only %q (no local engine)", c)
		}
	}
	// A fully-local LLM capability set preflights OK with no cloud keys.
	localReq, _ := (Requirements{Capabilities: []string{"text", "embedding", "vision"}}).ForStrategy("local-only", "")
	if !newResolver(nil, envFrom(nil)).Preflight(localReq).OK() {
		t.Fatal("a local-only LLM stack must preflight OK with no cloud keys")
	}
}

func TestForStrategySingle(t *testing.T) {
	req := Requirements{Capabilities: []string{"text", "embedding", "vision"}, Providers: []string{"openrouter"}}
	got, err := req.ForStrategy("single", "openrouter")
	if err != nil {
		t.Fatalf("openrouter should serve text+embedding+vision: %v", err)
	}
	if len(got.Capabilities) != 0 || !contains(got.Providers, "openrouter") {
		t.Fatalf("single should reduce to the one provider requirement, got %+v", got)
	}
	if _, err := (Requirements{Capabilities: []string{"tts"}}).ForStrategy("single", "openrouter"); err == nil {
		t.Fatal("openrouter cannot serve tts under single strategy; expected error")
	}
	if _, err := (Requirements{Capabilities: []string{"text"}}).ForStrategy("single", ""); err == nil {
		t.Fatal("single strategy with no provider should error")
	}
}

func TestForStrategyUnknown(t *testing.T) {
	if _, err := (Requirements{}).ForStrategy("teleport", ""); err == nil {
		t.Fatal("unknown strategy should error")
	}
}

func contains(s []string, want string) bool {
	for _, v := range s {
		if v == want {
			return true
		}
	}
	return false
}
