// Package installspec turns a declared set of desired capabilities/providers
// into a key-presence preflight, so both the interactive installer and a
// headless agent can confirm an instance can actually do what it is being asked
// to do before the stack is brought up.
//
// SECURITY CONTRACT: this package deals only in the NAMES of providers and
// capabilities. It never stores, persists, or returns a secret value. Key
// material is resolved at preflight time from the environment and the
// gitignored config/api_keys.yaml store and is only ever tested for presence.
// Nothing here is safe-to-commit by accident because nothing here is a secret.
package installspec

import (
	"fmt"
	"os"
	"sort"
	"strings"

	apikeys "github.com/laborforge/cli/internal/tools/config"
)

// capabilityProviders maps a functional outcome to the cloud providers that can
// satisfy it. ANY ONE configured provider satisfies the capability.
//
// Only KEYED (cloud) providers appear here. Keyless/local engines are
// intentionally excluded — they need a running endpoint, not a key, and are
// handled by detection plus compose profiles: ollama (text/embedding/vision),
// whisper (tts/stt), searxng / jina_reader / playwright (search/web_extraction),
// chroma & pgvector (vector), native (memory), local filesystem (file_storage),
// smtp (email), postgres/sqlite/etc. (database), obsidian (vault), davinci
// (video_editing). Infra classes that default to a local engine — database,
// vector, secrets, vault, video_editing — therefore carry NO install-time key
// preflight; a class appears below only for the cloud providers a deployment may
// OPT INTO. An all-local install simply declares no cloud capability (the
// keyless deterministic seed — see Requirements.Empty).
//
// Grounded in imports/packages/platform/system/*_providers.yaml — never add a
// provider name or env var that isn't backed by a real provider config.
var capabilityProviders = map[string][]string{
	// --- LLM / inference ---
	"text":      {"openrouter", "anthropic", "openai", "google", "gemini", "groq", "together", "mistral", "deepseek", "fireworks", "huggingface"},
	"embedding": {"openrouter", "openai", "gemini", "mistral", "huggingface"},
	"vision":    {"openrouter", "openai", "gemini", "anthropic", "huggingface"},
	"image":     {"openai", "gemini", "replicate", "huggingface"},
	"video":     {"heygen"},
	"tts":       {"elevenlabs", "deepgram"},
	"stt":       {"deepgram", "elevenlabs"},
	"music":     {"mubert"},
	// --- research / web ---
	"search":         {"tavily", "brave", "serper", "exa", "jina_search"},
	"web_extraction": {"firecrawl_mcp", "browserbase_mcp"},
	// --- integrations (cloud opt-ins; the local provider in each class is keyless) ---
	"file_storage":  {"aws_s3", "azure_blob", "google_cloud", "minio"},
	"email":         {"sendgrid", "mailgun", "postmark", "google_oauth", "microsoft_oauth"},
	"phone":         {"twilio"},
	"communication": {"slack"},
	"calendar":      {"google_oauth", "microsoft_oauth"},
	"sso":           {"google_oauth", "microsoft_oauth", "apple_oauth"},
	"project":       {"linear", "jira", "github_issues"},
	"memory":        {"mem0"},
}

// KnownCapabilities returns the supported capability keys, sorted.
func KnownCapabilities() []string {
	out := make([]string, 0, len(capabilityProviders))
	for k := range capabilityProviders {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

// ProvidersFor returns the providers that can satisfy a capability (nil if the
// capability is unknown).
func ProvidersFor(capability string) []string {
	return capabilityProviders[capability]
}

// ProviderServes reports whether a provider can satisfy a capability.
func ProviderServes(provider, capability string) bool {
	for _, p := range capabilityProviders[capability] {
		if p == provider {
			return true
		}
	}
	return false
}

// ProviderStrategy is the per-install posture for how capabilities map to
// providers. It is an early, first-class decision (host → STRATEGY → capabilities
// → key-bind) — not inferred from which services happen to be enabled.
type ProviderStrategy string

const (
	StrategyMixed     ProviderStrategy = "mixed"      // any provider per capability (default)
	StrategySingle    ProviderStrategy = "single"     // one provider serves every capability
	StrategyLocalOnly ProviderStrategy = "local-only" // local engines serve everything they can; no cloud keys
)

// localServableCapabilities maps a capability to the local/keyless engine that
// can serve it. Under local-only, these capabilities need no cloud key (an
// endpoint check for the engine is a later phase). Capabilities absent here have
// no local engine (tts, image, video, music, phone, email, …) and therefore still
// require a cloud provider even under local-only — surfaced honestly by preflight.
var localServableCapabilities = map[string]string{
	"text":           "ollama",
	"embedding":      "ollama",
	"vision":         "ollama",
	"stt":            "whisper",
	"search":         "searxng",
	"web_extraction": "playwright",
}

// LocalServableCapabilities returns the capabilities a local engine can serve,
// sorted — for picker/messaging use.
func LocalServableCapabilities() []string {
	out := make([]string, 0, len(localServableCapabilities))
	for k := range localServableCapabilities {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

// ForStrategy shapes a Requirements set per the provider strategy, returning the
// requirements the key-preflight should actually check:
//   - mixed / "" : unchanged (any provider per capability).
//   - local-only : capabilities a local engine serves are dropped (no cloud key);
//     any remaining capability that has no local engine stays as a cloud
//     requirement, and explicit providers are kept.
//   - single     : every declared capability must be servable by `single`;
//     returns the one provider as the requirement. Errors if `single` is empty or
//     cannot serve a declared capability.
func (req Requirements) ForStrategy(strategy, single string) (Requirements, error) {
	switch ProviderStrategy(strategy) {
	case "", StrategyMixed:
		return req, nil
	case StrategyLocalOnly:
		out := Requirements{Providers: req.Providers}
		for _, c := range req.Capabilities {
			if _, local := localServableCapabilities[c]; local {
				continue
			}
			out.Capabilities = append(out.Capabilities, c)
		}
		return out, nil
	case StrategySingle:
		if single == "" {
			return Requirements{}, fmt.Errorf("single-provider strategy needs a provider (set required_providers to one)")
		}
		for _, c := range req.Capabilities {
			if !ProviderServes(single, c) {
				return Requirements{}, fmt.Errorf("provider %q cannot serve capability %q under single-provider strategy (acceptable: %s)",
					single, c, strings.Join(capabilityProviders[c], ", "))
			}
		}
		return Requirements{Providers: dedupe(append([]string{single}, req.Providers...))}, nil
	default:
		return Requirements{}, fmt.Errorf("unknown provider strategy %q (want local-only|single|mixed)", strategy)
	}
}

// Requirements declares what an install needs working keys for. It carries no
// secrets — only the names of capabilities and providers.
type Requirements struct {
	// Capabilities are functional outcomes (text, embedding, tts, ...). Each is
	// satisfied by any one keyed provider in capabilityProviders[cap].
	Capabilities []string `json:"capabilities,omitempty" yaml:"capabilities,omitempty"`
	// Providers are required by name regardless of capability mapping.
	Providers []string `json:"providers,omitempty" yaml:"providers,omitempty"`
}

// Empty reports whether nothing is required — i.e. a keyless deterministic seed
// (admin-only / oss_minimal style) that needs no provider credentials.
func (r Requirements) Empty() bool {
	return len(r.Capabilities) == 0 && len(r.Providers) == 0
}

// DeriveRequirements infers a baseline from the chosen optional service
// profiles when the operator has not declared requirements explicitly. Every
// functional LaborForge install needs text generation + embeddings; the voice
// service additionally needs TTS + STT. Callers that want a keyless
// deterministic seed should pass an explicit empty Requirements instead.
func DeriveRequirements(composeProfiles []string) Requirements {
	req := Requirements{Capabilities: []string{"text", "embedding"}}
	for _, p := range composeProfiles {
		switch p {
		case "voice":
			req.Capabilities = append(req.Capabilities, "tts", "stt")
		case "video-production":
			req.Capabilities = append(req.Capabilities, "video")
		}
	}
	return req
}

// KeyResolver answers "does this provider have a usable key" by checking the
// environment first, then the gitignored config/api_keys.yaml store. A missing
// store is not an error — a fresh checkout simply has no file yet.
type KeyResolver struct {
	file   *apikeys.APIKeysConfig // nil when no api_keys.yaml is present
	getenv func(string) string
}

// NewKeyResolver builds a resolver from the real environment and the
// best-effort api_keys.yaml store (absent file → env-only resolution).
func NewKeyResolver() *KeyResolver {
	cfg, err := apikeys.LoadAPIKeysConfig("")
	if err != nil {
		cfg = nil
	}
	return newResolver(cfg, os.Getenv)
}

// newResolver is the injectable constructor used by tests.
func newResolver(file *apikeys.APIKeysConfig, getenv func(string) string) *KeyResolver {
	if getenv == nil {
		getenv = func(string) string { return "" }
	}
	return &KeyResolver{file: file, getenv: getenv}
}

// providerCredentials maps a provider to its credential requirements, grounded in
// imports/packages/platform/system/*_providers.yaml. Each inner slice is one
// requirement satisfied by ANY of its alternative env vars; a provider is
// configured only when ALL requirements are present. Providers absent here use
// the default convention: a single requirement, <PROVIDER>_API_KEY.
//
// The OAuth credential identities (google_oauth / microsoft_oauth / apple_oauth)
// are deliberately distinct from the LLM providers "google"/"gemini": the SSO,
// calendar and OAuth-email providers share one OAuth client per vendor, keyed by
// different env vars than the LLM API keys.
var providerCredentials = map[string][][]string{
	// aliases / non-standard single keys
	"google":          {{"GOOGLE_API_KEY", "GEMINI_API_KEY"}},
	"gemini":          {{"GEMINI_API_KEY", "GOOGLE_API_KEY"}},
	"jina_search":     {{"JINA_API_KEY"}},
	"firecrawl_mcp":   {{"FIRECRAWL_API_KEY"}},
	"browserbase_mcp": {{"BROWSERBASE_API_KEY"}},
	"postmark":        {{"POSTMARK_SERVER_TOKEN"}},
	"github_issues":   {{"GITHUB_TOKEN"}},
	"slack":           {{"SLACK_BOT_TOKEN"}},
	// multi-credential — every requirement must be satisfied
	"twilio":          {{"TWILIO_ACCOUNT_SID"}, {"TWILIO_AUTH_TOKEN"}},
	"aws_s3":          {{"AWS_ACCESS_KEY_ID"}, {"AWS_SECRET_ACCESS_KEY"}},
	"azure_blob":      {{"AZURE_STORAGE_ACCOUNT"}, {"AZURE_STORAGE_KEY"}},
	"google_cloud":    {{"GCS_PROJECT_ID"}, {"GOOGLE_APPLICATION_CREDENTIALS"}},
	"minio":           {{"MINIO_ROOT_USER"}, {"MINIO_ROOT_PASSWORD"}},
	"google_oauth":    {{"GOOGLE_OAUTH_CLIENT_ID"}, {"GOOGLE_OAUTH_CLIENT_SECRET"}},
	"microsoft_oauth": {{"MICROSOFT_OAUTH_CLIENT_ID"}, {"MICROSOFT_OAUTH_CLIENT_SECRET"}},
	"apple_oauth":     {{"APPLE_OAUTH_CLIENT_ID"}, {"APPLE_OAUTH_CLIENT_SECRET"}},
}

// credentialsFor returns the credential requirements for a provider. Unknown
// providers default to a single <PROVIDER>_API_KEY requirement.
func credentialsFor(provider string) [][]string {
	if reqs, ok := providerCredentials[provider]; ok {
		return reqs
	}
	return [][]string{{strings.ToUpper(provider) + "_API_KEY"}}
}

// envVarsFor returns the flat list of env vars that may hold credentials for a
// provider (for remediation display). For multi-credential providers this is
// every variable across all requirements.
func envVarsFor(provider string) []string {
	var out []string
	for _, req := range credentialsFor(provider) {
		out = append(out, req...)
	}
	return out
}

// HasKey reports whether a provider is configured: every credential requirement
// is satisfied by a non-placeholder env var, or — for single-key providers — a
// non-placeholder entry exists in api_keys.yaml.
func (r *KeyResolver) HasKey(provider string) bool {
	reqs := credentialsFor(provider)
	allPresent := true
	for _, alts := range reqs {
		if !r.anyEnvSet(alts) {
			allPresent = false
			break
		}
	}
	if allPresent {
		return true
	}
	// api_keys.yaml fallback only for single-key providers — the file store holds
	// one opaque string per provider and can't represent a multi-credential config
	// (e.g. Twilio SID+token, an OAuth client id+secret).
	if len(reqs) == 1 && r.file != nil {
		if k := apikeys.GetAPIKey(r.file, "", provider); !apikeys.IsPlaceholder(k) {
			return true
		}
	}
	return false
}

// anyEnvSet reports whether any of the alternative env vars holds a usable
// (non-placeholder) value.
func (r *KeyResolver) anyEnvSet(alts []string) bool {
	for _, ev := range alts {
		if v := r.getenv(ev); v != "" && !apikeys.IsPlaceholder(v) {
			return true
		}
	}
	return false
}

// Missing describes one unmet requirement together with how to resolve it.
type Missing struct {
	Kind        string   // "capability" or "provider"
	Name        string   // the capability or provider name
	Acceptable  []string // for a capability: providers that would satisfy it
	Remediation string   // human/agent-readable fix
}

// PreflightResult is the outcome of checking a Requirements set against
// available keys.
type PreflightResult struct {
	Satisfied []string  // human-readable satisfied lines
	Missing   []Missing // unmet requirements (empty == ready)
}

// OK reports whether every requirement is satisfied.
func (p PreflightResult) OK() bool { return len(p.Missing) == 0 }

// Preflight checks a Requirements set against the resolver's available keys.
func (r *KeyResolver) Preflight(req Requirements) PreflightResult {
	var res PreflightResult

	for _, prov := range dedupe(req.Providers) {
		if r.HasKey(prov) {
			res.Satisfied = append(res.Satisfied, fmt.Sprintf("provider %q", prov))
			continue
		}
		res.Missing = append(res.Missing, Missing{
			Kind:        "provider",
			Name:        prov,
			Remediation: remediationProvider(prov),
		})
	}

	for _, capn := range dedupe(req.Capabilities) {
		accept := capabilityProviders[capn]
		if len(accept) == 0 {
			res.Missing = append(res.Missing, Missing{
				Kind:        "capability",
				Name:        capn,
				Remediation: fmt.Sprintf("unknown capability %q (known: %s)", capn, strings.Join(KnownCapabilities(), ", ")),
			})
			continue
		}
		satisfiedBy := ""
		for _, prov := range accept {
			if r.HasKey(prov) {
				satisfiedBy = prov
				break
			}
		}
		if satisfiedBy != "" {
			res.Satisfied = append(res.Satisfied, fmt.Sprintf("capability %q via %q", capn, satisfiedBy))
			continue
		}
		res.Missing = append(res.Missing, Missing{
			Kind:        "capability",
			Name:        capn,
			Acceptable:  accept,
			Remediation: remediationCapability(capn, accept),
		})
	}

	return res
}

// Format renders a preflight result as a multi-line block suitable for either a
// human terminal or an agent's stderr.
func (p PreflightResult) Format() string {
	var b strings.Builder
	if p.OK() {
		b.WriteString("Key preflight: all requirements satisfied")
		for _, s := range p.Satisfied {
			b.WriteString("\n  ✓ " + s)
		}
		return b.String()
	}
	b.WriteString(fmt.Sprintf("Key preflight: %d requirement(s) not satisfied", len(p.Missing)))
	for _, m := range p.Missing {
		b.WriteString(fmt.Sprintf("\n  ✗ %s %q — %s", m.Kind, m.Name, m.Remediation))
	}
	return b.String()
}

func remediationProvider(provider string) string {
	ev := envVarsFor(provider)
	return fmt.Sprintf("set %s, or run: lf config set %s <key>", strings.Join(ev, " or "), provider)
}

func remediationCapability(capability string, accept []string) string {
	// Suggest the first (preferred) provider concretely, with its real env vars.
	preferred := accept[0]
	ev := strings.Join(envVarsFor(preferred), " + ")
	return fmt.Sprintf("needs a configured provider from [%s]; e.g. set %s, or run: lf config set %s <key>",
		strings.Join(accept, ", "), ev, preferred)
}

func dedupe(in []string) []string {
	seen := make(map[string]bool, len(in))
	out := make([]string, 0, len(in))
	for _, s := range in {
		s = strings.TrimSpace(s)
		if s == "" || seen[s] {
			continue
		}
		seen[s] = true
		out = append(out, s)
	}
	return out
}
