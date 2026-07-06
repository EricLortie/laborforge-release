package instance

import (
	"os"
	"path/filepath"
	"testing"
)

func TestDefaultInstance(t *testing.T) {
	d := Default("/repo")
	if !d.IsDefault() {
		t.Fatal("Default() must report IsDefault")
	}
	if d.ProjectName() != "laborforge-dev" {
		t.Errorf("ProjectName = %q, want laborforge-dev", d.ProjectName())
	}
	if d.PortOffset() != 0 {
		t.Errorf("default PortOffset = %d, want 0", d.PortOffset())
	}
	if d.ContainerName("api") != "laborforge-dev-api-1" {
		t.Errorf("ContainerName = %q, want laborforge-dev-api-1", d.ContainerName("api"))
	}
	if d.APIPort() != 17000 {
		t.Errorf("default APIPort = %d, want 17000", d.APIPort())
	}
	if d.APIHealthURL() != "http://localhost:17000/health" {
		t.Errorf("APIHealthURL = %q", d.APIHealthURL())
	}
}

func TestSecondaryInstanceDerivations(t *testing.T) {
	in := &Instance{Name: "scratch", Index: 2}
	if in.ProjectName() != "laborforge-scratch" {
		t.Errorf("ProjectName = %q", in.ProjectName())
	}
	if in.PortOffset() != 2000 {
		t.Errorf("PortOffset = %d, want 2000", in.PortOffset())
	}
	if in.ContainerName("postgres") != "laborforge-scratch-postgres-1" {
		t.Errorf("ContainerName = %q", in.ContainerName("postgres"))
	}
	if in.APIPort() != 19000 {
		t.Errorf("APIPort = %d, want 19000", in.APIPort())
	}
	if in.FrontendPort() != 19003 {
		t.Errorf("FrontendPort = %d, want 19003", in.FrontendPort())
	}
}

func TestValidateName(t *testing.T) {
	good := []string{"scratch", "test2", "a", "feature-x", "x9"}
	for _, n := range good {
		if err := ValidateName(n); err != nil {
			t.Errorf("ValidateName(%q) = %v, want nil", n, err)
		}
	}
	bad := []string{"", "dev", "prod", "admin", "Test", "has space", "-leading", "way-too-long-instance-name-exceeding-limit"}
	for _, n := range bad {
		if err := ValidateName(n); err == nil {
			t.Errorf("ValidateName(%q) = nil, want error", n)
		}
	}
}

func TestPortEnvParsesCompose(t *testing.T) {
	dir := t.TempDir()
	compose := filepath.Join(dir, "docker-compose.dev.yml")
	body := `services:
  postgres:
    ports:
      - "127.0.0.1:${LF_PORT_17432:-17432}:5432"
  api:
    ports:
      - "127.0.0.1:${LF_PORT_17000:-17000}:8000"
  nginx:
    ports:
      - "${LF_PORT_80:-80}:80"
      - "${LF_PORT_443:-443}:443"
  livekit:
    ports:
      - "127.0.0.1:${LF_PORT_17882:-17882}:7882/udp"
  dup:
    ports:
      - "127.0.0.1:${LF_PORT_17000:-17000}:8000"
`
	if err := os.WriteFile(compose, []byte(body), 0o644); err != nil {
		t.Fatal(err)
	}

	// Default instance (offset 0) -> no overrides.
	def, err := Default(dir).PortEnv(compose)
	if err != nil {
		t.Fatal(err)
	}
	if len(def) != 0 {
		t.Errorf("default PortEnv should be empty, got %v", def)
	}

	// Secondary (index 1, offset 1000) -> every base + 1000, deduped.
	in := &Instance{Name: "two", Index: 1}
	env, err := in.PortEnv(compose)
	if err != nil {
		t.Fatal(err)
	}
	want := map[string]string{
		"LF_PORT_17432": "18432",
		"LF_PORT_17000": "18000",
		"LF_PORT_80":    "1080",
		"LF_PORT_443":   "1443",
		"LF_PORT_17882": "18882",
	}
	if len(env) != len(want) {
		t.Fatalf("PortEnv size = %d, want %d (%v)", len(env), len(want), env)
	}
	for k, v := range want {
		if env[k] != v {
			t.Errorf("PortEnv[%q] = %q, want %q", k, env[k], v)
		}
	}
}

func TestComposeEnv(t *testing.T) {
	dir := t.TempDir()
	compose := filepath.Join(dir, "docker-compose.dev.yml")
	if err := os.WriteFile(compose, []byte("services:\n  api:\n    ports:\n      - \"127.0.0.1:${LF_PORT_17000:-17000}:8000\"\n"), 0o644); err != nil {
		t.Fatal(err)
	}

	// The primary stack is off-limits to this path.
	if _, err := Default(dir).ComposeEnv(compose); err == nil {
		t.Error("ComposeEnv on the default instance should error")
	}

	in := &Instance{Name: "x", Index: 1, Secret: "abc"}
	env, err := in.ComposeEnv(compose)
	if err != nil {
		t.Fatal(err)
	}
	if env["LF_PORT_17000"] != "18000" {
		t.Errorf("LF_PORT_17000 = %q, want 18000", env["LF_PORT_17000"])
	}
	if env["BASE_URL"] != "http://localhost:18000" {
		t.Errorf("BASE_URL = %q, want http://localhost:18000", env["BASE_URL"])
	}
	if env["INTERNAL_SERVICE_JWT_SECRET"] != "abc" {
		t.Errorf("secret = %q, want abc (stored secret reused)", env["INTERNAL_SERVICE_JWT_SECRET"])
	}

	// A secondary with no stored secret still gets one generated.
	gen, err := (&Instance{Name: "y", Index: 2}).ComposeEnv(compose)
	if err != nil {
		t.Fatal(err)
	}
	if len(gen["INTERNAL_SERVICE_JWT_SECRET"]) < 16 {
		t.Errorf("generated secret too short: %q", gen["INTERNAL_SERVICE_JWT_SECRET"])
	}
}

func TestRegistryRoundTrip(t *testing.T) {
	path := filepath.Join(t.TempDir(), "instances.json")
	r, err := openAt(path)
	if err != nil {
		t.Fatal(err)
	}

	a, err := r.Create("alpha", "/repo")
	if err != nil {
		t.Fatal(err)
	}
	if a.Index != 1 {
		t.Errorf("first instance index = %d, want 1", a.Index)
	}
	b, err := r.Create("beta", "/repo")
	if err != nil {
		t.Fatal(err)
	}
	if b.Index != 2 {
		t.Errorf("second instance index = %d, want 2", b.Index)
	}

	// Duplicate create rejected.
	if _, err := r.Create("alpha", "/repo"); err == nil {
		t.Error("duplicate Create should error")
	}

	// Reload from disk and verify persistence.
	r2, err := openAt(path)
	if err != nil {
		t.Fatal(err)
	}
	if len(r2.List()) != 2 {
		t.Fatalf("reloaded list = %d, want 2", len(r2.List()))
	}
	if got, ok := r2.Get("beta"); !ok || got.Index != 2 {
		t.Errorf("reloaded beta = %+v, ok=%v", got, ok)
	}

	// Resolve default and secondary.
	d, err := r2.Resolve("", "/repo")
	if err != nil || !d.IsDefault() {
		t.Errorf("Resolve(\"\") = %+v, %v", d, err)
	}
	if _, err := r2.Resolve("nope", "/repo"); err == nil {
		t.Error("Resolve(unknown) should error")
	}

	// Remove and confirm index reuse.
	if err := r2.Remove("alpha"); err != nil {
		t.Fatal(err)
	}
	c, err := r2.Create("gamma", "/repo")
	if err != nil {
		t.Fatal(err)
	}
	if c.Index != 1 {
		t.Errorf("reused index = %d, want 1 (alpha's freed slot)", c.Index)
	}
}
