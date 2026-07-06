package secrets

import (
	"strings"
	"testing"
)

func TestLocalFileBackendRoundtrip(t *testing.T) {
	dir := t.TempDir()
	b, err := New(Config{Kind: "local", Dir: dir})
	if err != nil {
		t.Fatalf("New: %v", err)
	}
	if b.Kind() != "local" {
		t.Fatalf("Kind = %q", b.Kind())
	}

	exists, err := b.Exists("k.pem")
	if err != nil || exists {
		t.Fatalf("Exists before put = %v, %v", exists, err)
	}

	ref, err := b.Put("k.pem", []byte("secret-bytes"))
	if err != nil {
		t.Fatalf("Put: %v", err)
	}
	if !strings.HasSuffix(ref, "k.pem") {
		t.Fatalf("ref = %q", ref)
	}

	exists, err = b.Exists("k.pem")
	if err != nil || !exists {
		t.Fatalf("Exists after put = %v, %v", exists, err)
	}

	got, err := b.Get("k.pem")
	if err != nil || string(got) != "secret-bytes" {
		t.Fatalf("Get = %q, %v", got, err)
	}
}

func TestNewRejectsUnknownAndMissingProject(t *testing.T) {
	if _, err := New(Config{Kind: "nope"}); err == nil {
		t.Fatal("expected error for unknown backend")
	}
	if _, err := New(Config{Kind: "gcp"}); err == nil {
		t.Fatal("expected error for gcp without project")
	}
}

// fakeGcloud records invocations and simulates a secret store.
type fakeGcloud struct {
	calls   [][]string
	stdins  [][]byte
	created map[string][]byte
}

func (f *fakeGcloud) run(stdin []byte, args ...string) ([]byte, error) {
	f.calls = append(f.calls, args)
	f.stdins = append(f.stdins, stdin)
	if len(args) >= 3 && args[0] == "secrets" && args[1] == "describe" {
		name := args[2]
		if _, ok := f.created[name]; ok {
			return []byte("name: " + name), nil
		}
		return nil, &gcloudErr{"ERROR: NOT_FOUND: Secret [" + name + "] not found"}
	}
	if len(args) >= 3 && args[0] == "secrets" && args[1] == "create" {
		f.created[args[2]] = stdin
		return nil, nil
	}
	if len(args) >= 4 && args[0] == "secrets" && args[1] == "versions" && args[2] == "add" {
		f.created[args[3]] = stdin
		return nil, nil
	}
	if len(args) >= 4 && args[0] == "secrets" && args[1] == "versions" && args[2] == "access" {
		// args: versions access latest --secret <name> --project <p>
		for i, a := range args {
			if a == "--secret" && i+1 < len(args) {
				return f.created[args[i+1]], nil
			}
		}
	}
	return nil, &gcloudErr{"unexpected: " + strings.Join(args, " ")}
}

type gcloudErr struct{ msg string }

func (e *gcloudErr) Error() string { return e.msg }

func TestGCPSecretManagerCreateThenUpdate(t *testing.T) {
	f := &fakeGcloud{created: map[string][]byte{}}
	b := NewGCPSecretManager("proj-ca", "northamerica-northeast1").WithRunner(f.run)

	// First Put → create with user-managed replication in the Canadian region.
	ref, err := b.Put("manifest-root-private", []byte("PRIV-V1"))
	if err != nil {
		t.Fatalf("Put create: %v", err)
	}
	if !strings.Contains(ref, "proj-ca") {
		t.Fatalf("ref = %q", ref)
	}
	var sawCreate, sawRegion bool
	for _, c := range f.calls {
		joined := strings.Join(c, " ")
		if strings.Contains(joined, "secrets create") {
			sawCreate = true
			if strings.Contains(joined, "user-managed") && strings.Contains(joined, "northamerica-northeast1") {
				sawRegion = true
			}
		}
	}
	if !sawCreate || !sawRegion {
		t.Fatalf("expected create with user-managed Canadian region; calls=%v", f.calls)
	}

	// Second Put → add a new version (not create).
	if _, err := b.Put("manifest-root-private", []byte("PRIV-V2")); err != nil {
		t.Fatalf("Put update: %v", err)
	}
	got, err := b.Get("manifest-root-private")
	if err != nil || string(got) != "PRIV-V2" {
		t.Fatalf("Get = %q, %v", got, err)
	}
}
