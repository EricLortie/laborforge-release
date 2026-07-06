# Release stage (Beta)

LaborForge and the LaborForge Console ship as **Beta**. This is deliberate and
honest: the platform is feature-complete and self-hosting, but much of its
surface is wired ahead of being exercised at scale. The Beta label sets
expectations, suits the AI-safety posture (supervise autonomous agents; don't
overclaim), and is *more* credible to serious/institutional evaluators than a
"1.0 production" claim we can't yet back.

This doc is the contract for how the label is surfaced and how to remove it.

## Single sources of truth (two artifacts, two constants)

The platform (Python/React) and the Console (Go) are separate artifacts, so each
has one constant. **To leave beta, flip both** (and nothing else):

| Artifact | Flip this | From → to |
|---|---|---|
| Platform (site) | [`frontend/src/constants/release.ts`](../frontend/src/constants/release.ts) — `RELEASE_STAGE` | `'beta'` → `'ga'` |
| Console (desktop) | [`cli/internal/appservice/version.go`](../cli/internal/appservice/version.go) — `const ReleaseStage` | `"beta"` → `""` |

Every badge below reads from these; nothing else hardcodes "Beta". Flipping the
constant makes the marks disappear with no other edits.

## Where it surfaces

### Platform
- **`BetaBadge`** ([`frontend/src/components/common/BetaBadge.tsx`](../frontend/src/components/common/BetaBadge.tsx))
  — the reusable tag. Renders nothing once `IS_BETA` is false, so call sites need
  no gating. `overlay` mode = absolutely-positioned corner tag (parent must be
  `position: relative`); default = inline pill.
- **`LaborForgeWordmark`** rides a `BetaBadge overlay` on the top-right of the
  wordmark. So the tag appears wherever the LaborForge logotype renders — today
  the **landing header** and the **loading shell**. Pass `beta={false}` to
  suppress it on a given instance.

**Design rule — Beta brands LaborForge surfaces, not tenant brands.** The marker
lives on the *LaborForge wordmark*, which only appears on LaborForge's own
surfaces. It is deliberately NOT placed on tenant-branded chrome (e.g. the public
heartbeat footer shows the *ecosystem's* name) — tagging that would mislabel a
tenant's ecosystem as "beta". New placements should follow the same rule: tag the
LaborForge mark, never a tenant's.

### Console (desktop)
- The Go const surfaces through `Service.Version()` as `release_stage` on the
  version view. The embedded UI ([`cli/desktop/frontend/dist/main.js`](../cli/desktop/frontend/dist/main.js))
  toggles a `body.is-beta` class and renders:
  - a **`Beta` tag** over the `LaborForge` wordmark in the sidebar brand
    (`.beta-tag`, CSS-gated by `.is-beta`), and
  - a **`Beta` chip** beside the version in the sidebar footer (`.beta-chip`).

## How to leave beta

1. Platform: set `RELEASE_STAGE = 'ga'` in `release.ts`.
2. Console: set `const ReleaseStage = ""` in `version.go`, rebuild the exe.

No component edits required — the badges self-hide. (A future `'rc'` stage, etc.,
would extend the `ReleaseStage` union + the label, but the gating stays the same.)
