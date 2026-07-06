package cli

import (
	"strings"
	"testing"

	"github.com/laborforge/cli/internal/gitsync"
	"github.com/laborforge/cli/internal/tui"
)

func TestSortedKeys(t *testing.T) {
	got := sortedKeys(map[string]bool{"worker": true, "api": true, "mcp-admin": true})
	if strings.Join(got, ",") != "api,mcp-admin,worker" {
		t.Fatalf("sortedKeys = %v, want sorted", got)
	}
}

func TestUnionStrings(t *testing.T) {
	got := unionStrings([]string{"a", "b"}, []string{"b", "c", ""})
	if strings.Join(got, ",") != "a,b,c" {
		t.Fatalf("unionStrings = %v, want a,b,c (deduped, no empties)", got)
	}
}

func TestSyncCoreUpSetAddsPhoenixForAPIAndExcludesMCP(t *testing.T) {
	got := syncCoreUpSet([]string{"api", "mcp-admin"}, []string{"worker"})
	if containsStr(got, "mcp-admin") {
		t.Errorf("core up set must exclude mcp servers (recovered separately): %v", got)
	}
	if !containsStr(got, "api") || !containsStr(got, "worker") {
		t.Errorf("core up set should include api + worker: %v", got)
	}
	if !containsStr(got, "phoenix") {
		t.Errorf("api in the set should pull in phoenix: %v", got)
	}
}

func TestSyncCoreUpSetNoPhoenixWithoutAPI(t *testing.T) {
	if got := syncCoreUpSet([]string{"frontend"}, nil); containsStr(got, "phoenix") {
		t.Errorf("no api → no phoenix: %v", got)
	}
}

func TestSyncConfirmSummary(t *testing.T) {
	lines := syncConfirmSummary(
		gitsync.BranchInfo{Name: "feature-x", Remote: true},
		"aaaa1111", "bbbb2222",
		[]string{"api"}, []string{"worker"}, "stash",
	)
	joined := strings.Join(lines, "\n")
	for _, want := range []string{"feature-x", "tracking branch", "aaaa1111 → bbbb2222", "stash", "api", "worker", "Migrations"} {
		if !strings.Contains(joined, want) {
			t.Errorf("summary missing %q:\n%s", want, joined)
		}
	}
}

func TestBranchListItems(t *testing.T) {
	items := branchListItems([]gitsync.BranchInfo{
		{Name: "main", Current: true},
		{Name: "feature-x", Remote: true},
	})
	if len(items) != 3 || items[0].Key != fetchActionKey {
		t.Fatalf("first item should be the fetch action, got %+v", items)
	}
	byKey := map[string]tui.ListItem{}
	for _, it := range items {
		byKey[it.Key] = it
	}
	if byKey["main"].Desc != "current" {
		t.Errorf("main should be marked current, got %q", byKey["main"].Desc)
	}
	if byKey["feature-x"].Desc != "remote-only" {
		t.Errorf("feature-x should be remote-only, got %q", byKey["feature-x"].Desc)
	}
}

func TestFindBranch(t *testing.T) {
	branches := []gitsync.BranchInfo{{Name: "main"}, {Name: "dev"}}
	if findBranch(branches, "dev").Name != "dev" {
		t.Error("findBranch should find dev")
	}
	if got := findBranch(branches, "ghost"); got.Name != "ghost" {
		t.Errorf("findBranch on unknown should synthesize, got %+v", got)
	}
}

func TestJoinOrNone(t *testing.T) {
	if joinOrNone(nil) != "(none)" {
		t.Error("nil should render (none)")
	}
	if joinOrNone([]string{"a", "b"}) != "a, b" {
		t.Error("should join with comma")
	}
}
