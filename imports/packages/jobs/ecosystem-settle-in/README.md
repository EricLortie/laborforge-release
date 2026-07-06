# Ecosystem Settle-In

A one-time settling pulse every agent runs shortly after coming online: a brief
grounding pass that captures first priorities as memory, then the schedule
self-retires (`max_runs: 1`). **Cascaded to all ecosystems** — each ecosystem's
`job_schedule_runner` retires its own copy independently.

Pairs with the assistant-orientation bootstrap task (#863): orientation is the
one-shot bootstrap; this is the temporary-schedule counterpart, fanned out
platform-wide.

## Caveats

- A seeded cascade reaches only ecosystems that exist at seed time; ecosystems
  created later won't get it unless re-applied.
- Cost shape: one short background run per agent, once, then retired forever.

## Installation

Installed in: all 9 ecosystems (`match_all`). owner_scope/visibility: system.
