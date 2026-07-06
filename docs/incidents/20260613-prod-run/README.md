# Prod run forensics — June 2026

Incident write-ups from production `prod_launch` seed runs. Raw CSV/tgz dumps
stay local under `prod-forensics/` (gitignored).

| Doc | Run |
|-----|-----|
| [SYNTHESIS.md](./SYNTHESIS.md) | 2026-06-13 — broken degradation cascade, $5.44 spend breakdown |
| [PRE_RESET_ACTIONS.md](./PRE_RESET_ACTIONS.md) | 2026-06-14 — healthier pre-reset sweep, merge checklist |

## Read-only probes (on prod VM)

```bash
cd /opt/laborforge
docker compose -f docker/docker-compose.yml exec -T api python scripts/debug/live_forensic.py
docker compose -f docker/docker-compose.yml exec -T postgres psql -U postgres -d app_db -f - < scripts/debug/pass2.sql
bash scripts/debug/log_sweep.sh
bash scripts/debug/worker_check.sh
```

See also [`scripts/debug/README.md`](../../scripts/debug/README.md) for the full operator toolkit.
