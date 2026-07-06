package cli

import (
	"errors"
	"fmt"
	"sort"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/detect"
	"github.com/laborforge/cli/internal/gitsync"
	"github.com/laborforge/cli/internal/tools"
	"github.com/laborforge/cli/internal/tools/lifecycle"
	"github.com/laborforge/cli/internal/tools/rebuildtools"
	"github.com/laborforge/cli/internal/tui"
	"github.com/laborforge/cli/internal/ui"
	"github.com/spf13/cobra"
)

// newSyncCommand registers `lf sync` (alias `resync`): the stepped wizard that
// checks out a branch on the LOCAL dev stack, selectively rebuilds the affected
// containers, runs pending migrations, and verifies health.
func (c *CLI) newSyncCommand() *cobra.Command {
	return &cobra.Command{
		Use:           "sync",
		Aliases:       []string{"resync"},
		Short:         "Switch branch, rebuild changed services, run migrations",
		Long:          `Sync the local dev stack to a chosen git branch: checkout + pull, rebuild only the services whose source changed, apply pending DB migrations, restart, and verify health.`,
		SilenceUsage:  true,
		SilenceErrors: true,
		RunE: func(cmd *cobra.Command, args []string) error {
			return c.runSync()
		},
	}
}

const (
	syncStepDetect = iota
	syncStepBranch
	syncStepDirty
	syncStepConfirm
	syncStepDone
)

const fetchActionKey = "__fetch__"

// runSync drives the wizard screen sequence (Detect → Branch → Dirty → Confirm),
// then hands off to executeSync. Selections live in locals so back/forward
// preserves them.
func (c *CLI) runSync() error {
	composeFile := lifecycle.ResolveComposeFile()
	if composeFile == "" {
		fmt.Println(ui.ErrorMessage("Could not find a docker-compose file — run `lf sync` from a LaborForge checkout."))
		return nil
	}
	repoRoot, err := gitsync.RepoRoot(composeFile)
	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("Not a git checkout: %v", err)))
		return nil
	}

	startCommit, _ := gitsync.CurrentCommit(repoRoot)
	curBranch, _ := gitsync.CurrentBranch(repoRoot)
	curShort, _ := gitsync.CurrentCommitShort(repoRoot)
	warning := syncWorktreeWarning(repoRoot)

	branches, _ := gitsync.ListBranches(repoRoot)
	var selected gitsync.BranchInfo
	dirtyPolicy := ""

	step := syncStepDetect
	for step != syncStepDone {
		switch step {
		case syncStepDetect:
			state := detect.NewDetector().Quick()
			m := tui.NewSyncDetectModel(syncDetectLines(curBranch, curShort, state), warning)
			fm, rerr := runScreen(m)
			if rerr != nil {
				return rerr
			}
			if fm.(*tui.SyncDetectModel).Outcome().Cancelled() {
				return cancelSync()
			}
			step = syncStepBranch

		case syncStepBranch:
			m := tui.NewListSelect("SELECT BRANCH", "Choose the branch to sync the stack to. Type to filter.", branchListItems(branches), curBranch)
			fm, rerr := runScreen(m)
			if rerr != nil {
				return rerr
			}
			lm := fm.(*tui.ListSelectModel)
			oc := lm.Outcome()
			if oc.Cancelled() {
				return cancelSync()
			}
			if oc.Back() {
				step = syncStepDetect
				continue
			}
			key := lm.Selected().Key
			if key == fetchActionKey {
				fmt.Println("Fetching origin...")
				if ferr := gitsync.Fetch(repoRoot); ferr != nil {
					fmt.Println(ui.WarningMessage(fmt.Sprintf("Fetch failed: %v", ferr)))
				}
				branches, _ = gitsync.ListBranches(repoRoot)
				continue // re-enter the branch picker with refreshed list
			}
			selected = findBranch(branches, key)
			step = syncStepDirty

		case syncStepDirty:
			dirty, files, _ := gitsync.IsDirty(repoRoot)
			if !dirty {
				dirtyPolicy = ""
				step = syncStepConfirm
				continue
			}
			m := tui.NewListSelect("UNCOMMITTED CHANGES", syncDirtySubtitle(files), dirtyChoiceItems(), "stash")
			fm, rerr := runScreen(m)
			if rerr != nil {
				return rerr
			}
			lm := fm.(*tui.ListSelectModel)
			oc := lm.Outcome()
			if oc.Cancelled() {
				return cancelSync()
			}
			if oc.Back() {
				step = syncStepBranch
				continue
			}
			switch lm.Selected().Key {
			case "abort":
				return cancelSync()
			case "stash", "continue":
				dirtyPolicy = lm.Selected().Key
				step = syncStepConfirm
			}

		case syncStepConfirm:
			targetCommit := syncTargetCommit(repoRoot, selected)
			targetShort := targetCommit
			if len(targetShort) > 8 {
				targetShort = targetShort[:8]
			}
			changed, _ := rebuildtools.GetChangedFiles(repoRoot, startCommit, targetCommit)
			buildList, restartList := syncAffected(repoRoot, changed)
			summary := syncConfirmSummary(selected, curShort, targetShort, buildList, restartList, dirtyPolicy)
			m := tui.NewSyncConfirmModel("CONFIRM SYNC & REBUILD", "  SYNC  ", summary)
			fm, rerr := runScreen(m)
			if rerr != nil {
				return rerr
			}
			oc := fm.(*tui.SyncConfirmModel).Outcome()
			if oc.Cancelled() {
				return cancelSync()
			}
			if oc.Back() {
				step = syncStepBranch
				continue
			}
			return c.executeSync(repoRoot, composeFile, startCommit, selected, dirtyPolicy)
		}
	}
	return nil
}

// executeSync runs the assembled sync against the local stack (streamed output).
func (c *CLI) executeSync(repoRoot, composeFile, startCommit string, target gitsync.BranchInfo, dirtyPolicy string) error {
	section := func(s string) { fmt.Println("\n" + ui.SectionHeader(s)) }

	// 0. Snapshot running MCP servers before any build (shared image).
	runningMCP, _ := lifecycle.SnapshotRunningMCPServers()

	// 1. Stash if requested.
	stashed := false
	if dirtyPolicy == "stash" {
		if created, serr := gitsync.Stash(repoRoot); serr != nil {
			fmt.Println(ui.WarningMessage(fmt.Sprintf("Stash failed: %v", serr)))
		} else {
			stashed = created
		}
	}

	// 2. Fetch (non-fatal — offline keeps local branches usable).
	section("Fetching origin")
	if ferr := gitsync.Fetch(repoRoot); ferr != nil {
		fmt.Println(ui.WarningMessage(fmt.Sprintf("Fetch failed (continuing): %v", ferr)))
	}

	// 3. Checkout.
	section(fmt.Sprintf("Checking out %s", target.Name))
	if cerr := gitsync.Checkout(repoRoot, target); cerr != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("Checkout failed: %v", cerr)))
		if stashed {
			if perr := gitsync.StashPop(repoRoot); perr != nil {
				fmt.Println(ui.WarningMessage(fmt.Sprintf("Could not restore your stash automatically: %v (run `git stash pop`)", perr)))
			}
		}
		return nil
	}

	// 4. Pull fast-forward only.
	if perr := gitsync.PullFFOnly(repoRoot); perr != nil {
		if errors.Is(perr, gitsync.ErrNonFastForward) {
			fmt.Println(ui.WarningMessage("Local branch has diverged from upstream — keeping your local commits (no pull)."))
		} else {
			fmt.Println(ui.WarningMessage(fmt.Sprintf("Pull failed (continuing): %v", perr)))
		}
	}

	// 5. Compute the real plan now HEAD is final.
	newHEAD, _ := gitsync.CurrentCommit(repoRoot)
	changed, _ := rebuildtools.GetChangedFiles(repoRoot, startCommit, newHEAD)
	buildList, restartList := syncAffected(repoRoot, changed)

	if len(buildList) == 0 && len(restartList) == 0 {
		fmt.Println("\nNo service source changed — checking migrations and health only.")
	} else {
		// 6. Build the affected (toBuild) set once. Shared mcp image builds once.
		section(fmt.Sprintf("Building %d service(s)", len(buildList)))
		if len(buildList) > 0 {
			if berr := lifecycle.BuildServices(composeFile, buildList, false); berr != nil {
				fmt.Println(ui.ErrorMessage(fmt.Sprintf("Build failed: %v", berr)))
				return nil
			}
		}
		// 7. Bring up the affected non-MCP services (+ phoenix when api moves).
		coreUp := syncCoreUpSet(buildList, restartList)
		section(fmt.Sprintf("Starting %d service(s)", len(coreUp)))
		if uerr := lifecycle.UpServices(composeFile, coreUp); uerr != nil {
			fmt.Println(ui.ErrorMessage(fmt.Sprintf("Failed to start services: %v", uerr)))
			return nil
		}
	}

	// 8. Gate on API Docker-health BEFORE migrations (migrations run via the api
	// container; the new migration files only exist in the rebuilt image).
	section("Waiting for API health")
	apiHealthy := lifecycle.WaitForServiceHealthy(composeFile, "api", 120)
	if !apiHealthy {
		fmt.Println(ui.WarningMessage("API did not become healthy — skipping migrations. Investigate with `lf doctor`."))
	} else {
		fmt.Println("API healthy.")
		// 9. Migrations (no-op if already at head; else safe upgrade bounces workers).
		section("Checking migrations")
		if res, merr := tools.Global().Execute("db_migrate", map[string]any{"action": "safe_upgrade"}); merr != nil {
			fmt.Println(ui.WarningMessage(fmt.Sprintf("Migration step error: %v", merr)))
		} else if res != nil {
			if res.Message != "" {
				fmt.Println(res.Message)
			}
			if !res.Success && res.Error != "" {
				fmt.Println(ui.WarningMessage(res.Error))
			}
		}
	}

	// 10. Recover MCP servers if any mcp source was rebuilt (shared image).
	if _, mcpAffected := lifecycle.SplitSyncServices(unionStrings(buildList, restartList)); len(mcpAffected) > 0 && len(runningMCP) > 0 {
		section(fmt.Sprintf("Recovering %d MCP server(s)", len(runningMCP)))
		if healthy, unhealthy, rerr := lifecycle.RecoverMCPServers(composeFile, runningMCP, 90); rerr != nil {
			fmt.Println(ui.WarningMessage(fmt.Sprintf("MCP recovery error: %v", rerr)))
		} else if len(unhealthy) > 0 {
			fmt.Println(ui.WarningMessage(fmt.Sprintf("%d MCP server(s) unhealthy: %s", len(unhealthy), strings.Join(unhealthy, ", "))))
		} else {
			fmt.Printf("All %d MCP server(s) recovered.\n", len(healthy))
		}
	}

	// 11. Verify + record baseline.
	section("Verifying")
	final := detect.NewDetector().Quick()
	if final != nil && final.Summary != "" {
		fmt.Println(final.Summary)
	}
	_ = rebuildtools.SaveDeploymentState(repoRoot, &rebuildtools.DeploymentState{
		LastDeployedCommit: newHEAD,
		LastDeployTime:     time.Now().Format(time.RFC3339),
	})

	// Summary.
	newShort := newHEAD
	if len(newShort) > 8 {
		newShort = newShort[:8]
	}
	fmt.Println("\n" + ui.SuccessMessage(fmt.Sprintf("Synced to %s @ %s — built %s, restart %s.",
		target.Name, newShort, joinOrNone(buildList), joinOrNone(restartList))))
	if stashed {
		fmt.Println(ui.WarningMessage("Your earlier changes are stashed — run `git stash pop` to restore them."))
	}
	return nil
}

// ---- pure helpers (unit-tested) ----

// syncAffected resolves the build + restart service lists for a set of changed
// files, sorted for stable display.
func syncAffected(repoRoot string, changed []string) (buildList, restartList []string) {
	services, err := rebuildtools.DiscoverServices(repoRoot)
	if err != nil || len(services) == 0 || len(changed) == 0 {
		return nil, nil
	}
	toBuild, toRestart := rebuildtools.GetAffectedServicesDynamic(services, changed)
	return sortedKeys(toBuild), sortedKeys(toRestart)
}

// syncCoreUpSet is the non-MCP services to bring up: the union of the build and
// restart sets minus MCP servers (handled by recovery), plus phoenix when api
// is involved (the OTLP receiver should be up alongside a rebuilt api).
func syncCoreUpSet(buildList, restartList []string) []string {
	nonMCP, _ := lifecycle.SplitSyncServices(unionStrings(buildList, restartList))
	if containsStr(nonMCP, "api") && !containsStr(nonMCP, "phoenix") {
		nonMCP = append(nonMCP, "phoenix")
	}
	return nonMCP
}

func syncWorktreeWarning(repoRoot string) string {
	if linked, _ := gitsync.IsLinkedWorktree(repoRoot); linked {
		return fmt.Sprintf("Operating on %s (a linked worktree). The running stack is usually mounted from the main checkout — verify this is the tree you intend to rebuild.", repoRoot)
	}
	return ""
}

func syncDetectLines(branch, short string, state *detect.SystemState) []string {
	lines := []string{
		"Branch:  " + branch,
		"Commit:  " + short,
	}
	if state != nil {
		lines = append(lines, "Stack:   "+state.State.String())
		if state.Summary != "" {
			lines = append(lines, "         "+state.Summary)
		}
	}
	return lines
}

func branchListItems(branches []gitsync.BranchInfo) []tui.ListItem {
	items := []tui.ListItem{{Key: fetchActionKey, Label: "↻ Fetch origin", Desc: "refresh the remote branch list"}}
	for _, b := range branches {
		label, desc := b.Name, ""
		switch {
		case b.Current:
			label, desc = "● "+b.Name, "current"
		case b.Remote:
			desc = "remote-only"
		}
		items = append(items, tui.ListItem{Key: b.Name, Label: label, Desc: desc})
	}
	return items
}

func dirtyChoiceItems() []tui.ListItem {
	return []tui.ListItem{
		{Key: "stash", Label: "Stash & continue", Desc: "git stash push -u (restore later with git stash pop)"},
		{Key: "continue", Label: "Continue anyway", Desc: "keep uncommitted changes (checkout fails on conflict)"},
		{Key: "abort", Label: "Abort", Desc: "cancel the sync"},
	}
}

func syncDirtySubtitle(files []string) string {
	n := len(files)
	preview := files
	if len(preview) > 5 {
		preview = preview[:5]
	}
	return fmt.Sprintf("%d uncommitted change(s): %s", n, strings.Join(preview, "  "))
}

func syncConfirmSummary(target gitsync.BranchInfo, fromShort, toShort string, buildList, restartList []string, dirtyPolicy string) []string {
	name := target.Name
	if target.Remote {
		name += " (remote-only → creates a tracking branch)"
	}
	lines := []string{
		"Branch:     " + name,
		fmt.Sprintf("Commits:    %s → %s", fromShort, toShort),
	}
	switch dirtyPolicy {
	case "stash":
		lines = append(lines, "Dirty tree: stash & continue")
	case "continue":
		lines = append(lines, "Dirty tree: continue (uncommitted kept)")
	}
	lines = append(lines,
		"Build:      "+joinOrNone(buildList),
		"Restart:    "+joinOrNone(restartList),
		"Migrations: checked after API is healthy",
	)
	return lines
}

func findBranch(branches []gitsync.BranchInfo, name string) gitsync.BranchInfo {
	for _, b := range branches {
		if b.Name == name {
			return b
		}
	}
	return gitsync.BranchInfo{Name: name, Ref: name}
}

func syncTargetCommit(repoRoot string, b gitsync.BranchInfo) string {
	ref := b.Ref
	if b.Upstream != "" {
		ref = b.Upstream // preview against where we'll end up after pull
	}
	if sha, err := gitsync.RevParse(repoRoot, ref); err == nil {
		return sha
	}
	if sha, err := gitsync.RevParse(repoRoot, b.Name); err == nil {
		return sha
	}
	return ""
}

func sortedKeys(m map[string]bool) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	sort.Strings(out)
	return out
}

func unionStrings(a, b []string) []string {
	seen := make(map[string]bool, len(a)+len(b))
	var out []string
	for _, s := range append(append([]string{}, a...), b...) {
		if s != "" && !seen[s] {
			seen[s] = true
			out = append(out, s)
		}
	}
	return out
}

func containsStr(s []string, x string) bool {
	for _, v := range s {
		if v == x {
			return true
		}
	}
	return false
}

func joinOrNone(items []string) string {
	if len(items) == 0 {
		return "(none)"
	}
	return strings.Join(items, ", ")
}

func cancelSync() error {
	fmt.Println(ui.ErrorMessage("Sync cancelled."))
	return nil
}
