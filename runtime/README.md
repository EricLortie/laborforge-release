# Runtime entrypoints: `runtime/`

This folder contains the **backend entrypoints** (the FastAPI application and startup/bootstrap wiring).

## Key files

- `runtime/api.py`
  - Creates the FastAPI app
  - Registers routers from `modules/api/`
  - Wires middleware and logging
  - Hosts health endpoints used by Docker healthchecks
- `runtime/bootstrap.py`
  - Startup/bootstrap helpers (DB/provider registration and other init wiring)
  - CLI-style entrypoint (used by some scripts and operational flows)
- `runtime/runloop.py`
  - Runloop utilities (runtime orchestration)

## Where to look next

- Backend app code: `modules/README.md`
- Docker wiring: `docker/README.md`

