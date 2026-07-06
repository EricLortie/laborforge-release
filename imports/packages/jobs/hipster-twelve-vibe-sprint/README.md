# Twelve-Vibe Sprint (Hipster Energy)

Interrogate one topic through each of the twelve vibe registers — Hipster
Energy's signature method — one register per run, building the reading up in
memory, retiring after the twelfth pass (`max_runs: 12`). Tenant-specific;
`max_runs` maps 1:1 to a real count.

## Scheduled tasks

- **twelve_vibe_pass** (`cron: 0 */6 * * *`, `max_runs: 12`) — one vibe-register
  pass every 6h (≈3 days total), then the schedule retires. Each pass recalls
  prior passes to pick the next register and grounds in the corpus via RAG.

## Installation

Installed in: hipster-energy (assigned to `hipster-harmonizer`).
