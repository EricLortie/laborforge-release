# Schedule Retirement Canary

Platform self-test for the temporary / self-retiring schedule machinery
(`until` / `expires_at` / `max_runs`). Admin-internal.

## Scheduled tasks

- **canary_max_runs** (`max_runs: 1`) — fires once, writes a marker memory, then
  the schedule retires on the next runner tick.
- **canary_expires** (`expires_at` in the past) — retires on the first tick
  without ever firing. If it fires, the bound is broken.

After a reseed, one runner cycle retires both and populates each install's
`install_config_overrides.retired_schedules` + the runner's `schedules_retired`
counter — a deterministic proof the mechanism works in this environment.

## Installation

Installed in: admin (assigned to the `admin` agent). owner_scope/visibility: system.
