# GCP VM Deployment (One Command)

This deploy flow provisions a single Google Compute Engine VM and launches the LaborForge production stack using `docker/docker-compose.yml`.

It is designed to be:
- Fast (get a functional prod online quickly)
- Reproducible (idempotent-ish `gcloud` operations)
- Docker-first (runs `gcloud` in a container, using your local credentials)

## Prerequisites (one-time)

1) Install Docker Desktop (Windows/macOS/Linux).
2) Authenticate `gcloud` locally (stored in your user profile):
- Install Google Cloud SDK, then run:
  - `gcloud auth login`
  - `gcloud auth application-default login`
  - `gcloud config set project <PROJECT_ID>`

3) Create local config files (gitignored):
- Copy `docker/env.template` → `docker/.env` and set real values
- Copy `config/api_keys_template.yaml` → `config/api_keys.yaml` and set keys you actually have

## Quick Start (Windows PowerShell)

From repo root:

- `powershell -ExecutionPolicy Bypass -File scripts/deploy/gcp/deploy.ps1 -ProjectId "<PROJECT_ID>" -Zone "us-central1-a" -InstanceName "laborforge-prod"`

## What this does

- Creates firewall rules (HTTP/HTTPS + SSH) scoped to a network tag (default: `laborforge-prod`)
- Reserves a static external IP
- Creates a VM (Ubuntu)
- Installs Docker + Docker Compose plugin on the VM
- Clones this repo onto the VM (requires a reachable repo URL)
- Uploads `docker/.env` and `config/api_keys.yaml`
- Runs `docker compose -f docker/docker-compose.yml up -d --build`

## Subdomain-Based Multi-Tenancy

For production deployments with a custom domain (e.g., `laborforge.io`):

1. **DNS Setup**: Point `*.laborforge.io` and `laborforge.io` to the static IP
2. **SSL Certificate**: Configure a wildcard certificate in `docker/nginx-https.conf`
3. **Deploy with domain**:
   ```bash
   DEPLOY_BASE_URL=https://laborforge.io \
   powershell -ExecutionPolicy Bypass -File scripts/deploy/gcp/deploy.ps1 ...
   ```

The deploy script auto-configures:
- `BASE_URL` - Set from `DEPLOY_BASE_URL`
- `CORS_ALLOW_ORIGINS` - Set to match `BASE_URL`
- `COOKIE_DOMAIN` - Auto-extracted from domain (e.g., `.laborforge.io`) for cross-subdomain session sharing

This enables subdomain routing:
- `admin.laborforge.io` → Admin ecosystem
- `brand.laborforge.io` → Brand ecosystem
- `social.laborforge.io` → Social ecosystem
- `{tenant}.laborforge.io` → Tenant ecosystems
- `laborforge.io/discover` → Public discovery (no ecosystem context)

## Notes / Security

- This is an MVP deploy flow. For public production, consider:
  - Terminating TLS (Load Balancer w/ managed certs)
  - Cloud SQL + Memorystore + GCS (managed state)
  - SSH restricted to your IP (not 0.0.0.0/0)



