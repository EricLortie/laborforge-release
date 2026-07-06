package appservice

import (
	"context"
	"testing"
)

type stubRunner struct {
	out []byte
	err error
}

func (r stubRunner) Look(name string) (string, error) { return name, nil }
func (r stubRunner) Run(_ context.Context, _ string, _ ...string) ([]byte, error) {
	return r.out, r.err
}

func TestStackServicesParse(t *testing.T) {
	out := "api|created|Created\n" +
		"frontend|created|Created\n" +
		"nginx|running|Up 9 hours (healthy)\n" +
		"worker|running|Up 2 minutes (health: starting)\n" +
		"chroma|exited|Exited (1) 3 minutes ago\n" +
		"|running|orphan with no service label\n" // dropped: empty service name
	s := &Service{runner: stubRunner{out: []byte(out)}}
	svcs := s.stackServices(context.Background())

	if len(svcs) != 5 {
		t.Fatalf("want 5 services (orphan dropped), got %d", len(svcs))
	}
	if svcs[0].Name != "api" { // sorted by name
		t.Errorf("not sorted: first = %q", svcs[0].Name)
	}
	by := map[string]ServiceStat{}
	for _, sv := range svcs {
		by[sv.Name] = sv
	}
	if by["nginx"].Health != "healthy" {
		t.Errorf("nginx health = %q, want healthy", by["nginx"].Health)
	}
	if by["worker"].Health != "starting" {
		t.Errorf("worker health = %q, want starting", by["worker"].Health)
	}
	if by["api"].State != "created" || by["api"].Health != "" {
		t.Errorf("api = %+v, want created/no-health", by["api"])
	}
	if by["chroma"].State != "exited" {
		t.Errorf("chroma state = %q, want exited", by["chroma"].State)
	}
}

func TestParseHealth(t *testing.T) {
	cases := map[string]string{
		"Up 9 hours (healthy)":           "healthy",
		"Up 2 minutes (unhealthy)":       "unhealthy",
		"Up 1 minute (health: starting)": "starting",
		"Created":                        "",
		"Exited (1) 3 minutes ago":       "",
	}
	for in, want := range cases {
		if got := parseHealth(in); got != want {
			t.Errorf("parseHealth(%q) = %q, want %q", in, got, want)
		}
	}
}

func TestSnapshotCountsAndDegradesWithoutAPI(t *testing.T) {
	out := "api|running|Up (healthy)\nfrontend|created|Created\n"
	// apiURL points at a closed port → Stats/Ecosystems fail fast, API marked unreachable.
	s := &Service{runner: stubRunner{out: []byte(out)}, apiURL: "http://127.0.0.1:1"}
	snap, err := s.Snapshot(context.Background())
	if err != nil {
		t.Fatalf("snapshot: %v", err)
	}
	if snap.Total != 2 || snap.Running != 1 {
		t.Errorf("running=%d total=%d, want 1/2", snap.Running, snap.Total)
	}
	if snap.APIReachable {
		t.Errorf("APIReachable should be false when the API is down")
	}
}
