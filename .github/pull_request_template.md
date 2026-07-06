<!--
  PR template for laborforge.

  Keep it short. The Summary and Test plan sections are required; everything
  else is optional. The Merge strategy callout exists because squash merges of
  multi-commit branches collapse history we want to keep — see CLAUDE.md →
  "Commit & Merge Granularity" for the why.
-->

## Summary

<!-- 1-3 bullets. What changed and why. Cite issue/incident if applicable. -->

-

## Test plan

<!--
  Bulleted checklist of how this was verified or how a reviewer can verify.
  Use `[x]` for done, `[ ]` for to-do.
-->

- [ ]

## Merge strategy

<!--
  Pick one. Default is REBASE so each commit on this branch lands on `main`
  as a separately revertable entry. Squash only when the branch is a single
  logical change.

  See CLAUDE.md → "Commit & Merge Granularity".
-->

- [ ] **Rebase and merge** (default) — branch has multiple distinct commits
      and each should land on `main` as its own entry
- [ ] **Squash and merge** — branch is a single logical change (or messy WIP
      that should be flattened); the squash commit message will come from this
      PR's title + body
- [ ] **Create a merge commit** — branch shape should remain visible in the
      graph

## Notes for reviewer

<!-- Anything reviewer-specific: areas to scrutinize, known limitations, follow-ups. -->
