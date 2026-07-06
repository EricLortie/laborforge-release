#!/usr/bin/env bash
set -euo pipefail

# -----------------------------------------------------------------------------
# LaborForge GCP deploy (single VM, docker compose on-host)
#
# This script is intended to run inside the google/cloud-sdk container.
# It uses your mounted gcloud credentials (~/.config/gcloud) for auth.
# -----------------------------------------------------------------------------

require() {
  if [[ -z "${!1:-}" ]]; then
    echo "[X] Missing required env var: $1" >&2
    exit 2
  fi
}

PROJECT_ID="${PROJECT_ID:-}"
ZONE="${ZONE:-}"
REGION="${REGION:-}"
INSTANCE_NAME="${INSTANCE_NAME:-laborforge-prod}"
MACHINE_TYPE="${MACHINE_TYPE:-e2-standard-4}"
NETWORK_TAG="${NETWORK_TAG:-laborforge-prod}"

# Optional: enable verbose logging (prints gcloud/ssh output and bash tracing)
DEPLOY_DEBUG="${DEPLOY_DEBUG:-false}"

# Repo to clone on the VM (must be reachable from VM)
REPO_URL="${REPO_URL:-}"
REPO_REF="${REPO_REF:-main}"
REPO_TRANSFER_MODE="${REPO_TRANSFER_MODE:-upload}"  # upload|clone

# Optional: restrict SSH to your IP/CIDR (recommended)
SSH_SOURCE_RANGES="${SSH_SOURCE_RANGES:-0.0.0.0/0}"

# Optional: post-deploy actions
RUN_MIGRATIONS="${RUN_MIGRATIONS:-false}"
RUN_SEED="${RUN_SEED:-false}"
DEPLOY_BASE_URL="${DEPLOY_BASE_URL:-}"            # Optional, e.g. https://app.example.com
AUTO_SET_BASE_URL="${AUTO_SET_BASE_URL:-true}"    # If true and DEPLOY_BASE_URL empty, use http://<static_ip>

require PROJECT_ID
require ZONE
if [[ "${REPO_TRANSFER_MODE}" == "clone" ]]; then
  require REPO_URL
fi

if [[ "${DEPLOY_DEBUG}" == "true" || "${DEPLOY_DEBUG}" == "1" ]]; then
  set -x
fi

if [[ -z "$REGION" ]]; then
  # Derive region from zone (e.g. us-central1-a -> us-central1)
  REGION="$(echo "$ZONE" | awk -F- '{print $1"-"$2}')"
fi

echo "[i] Using:"
echo "    PROJECT_ID=$PROJECT_ID"
echo "    REGION=$REGION"
echo "    ZONE=$ZONE"
echo "    INSTANCE_NAME=$INSTANCE_NAME"
echo "    MACHINE_TYPE=$MACHINE_TYPE"
echo "    NETWORK_TAG=$NETWORK_TAG"
echo "    REPO_URL=$REPO_URL"
echo "    REPO_REF=$REPO_REF"
echo "    SSH_SOURCE_RANGES=$SSH_SOURCE_RANGES"

# Ensure this container has an SSH keypair so gcloud doesn't prompt interactively.
mkdir -p /root/.ssh
chmod 700 /root/.ssh
if [[ ! -f /root/.ssh/google_compute_engine ]]; then
  ssh-keygen -t ed25519 -N "" -f /root/.ssh/google_compute_engine >/dev/null 2>&1 || true
fi

# Make gcloud non-interactive by default
export CLOUDSDK_CORE_DISABLE_PROMPTS=1

gcloud config set project "$PROJECT_ID" >/dev/null

echo "[i] Enabling required APIs (best-effort)..."
gcloud services enable compute.googleapis.com >/dev/null || true

ADDR_NAME="${INSTANCE_NAME}-ip"
FW_HTTP="${INSTANCE_NAME}-allow-http"
FW_HTTPS="${INSTANCE_NAME}-allow-https"
FW_SSH="${INSTANCE_NAME}-allow-ssh"

echo "[i] Reserving static IP (if missing): $ADDR_NAME"
if ! gcloud compute addresses describe "$ADDR_NAME" --region "$REGION" >/dev/null 2>&1; then
  gcloud compute addresses create "$ADDR_NAME" --region "$REGION" >/dev/null
fi
PUBLIC_IP="$(gcloud compute addresses describe "$ADDR_NAME" --region "$REGION" --format='value(address)')"
echo "[OK] Static IP: $PUBLIC_IP"

echo "[i] Creating firewall rules (if missing)..."
if ! gcloud compute firewall-rules describe "$FW_HTTP" >/dev/null 2>&1; then
  gcloud compute firewall-rules create "$FW_HTTP" \
    --direction=INGRESS \
    --action=ALLOW \
    --rules=tcp:80 \
    --source-ranges=0.0.0.0/0 \
    --target-tags="$NETWORK_TAG" >/dev/null
fi

if ! gcloud compute firewall-rules describe "$FW_HTTPS" >/dev/null 2>&1; then
  gcloud compute firewall-rules create "$FW_HTTPS" \
    --direction=INGRESS \
    --action=ALLOW \
    --rules=tcp:443 \
    --source-ranges=0.0.0.0/0 \
    --target-tags="$NETWORK_TAG" >/dev/null
fi

if ! gcloud compute firewall-rules describe "$FW_SSH" >/dev/null 2>&1; then
  gcloud compute firewall-rules create "$FW_SSH" \
    --direction=INGRESS \
    --action=ALLOW \
    --rules=tcp:22 \
    --source-ranges="$SSH_SOURCE_RANGES" \
    --target-tags="$NETWORK_TAG" >/dev/null
fi

echo "[i] Creating VM (if missing): $INSTANCE_NAME"
if ! gcloud compute instances describe "$INSTANCE_NAME" --zone "$ZONE" >/dev/null 2>&1; then
  gcloud compute instances create "$INSTANCE_NAME" \
    --zone "$ZONE" \
    --machine-type "$MACHINE_TYPE" \
    --tags "$NETWORK_TAG" \
    --address "$PUBLIC_IP" \
    --image-family ubuntu-2204-lts \
    --image-project ubuntu-os-cloud \
    --boot-disk-size 50GB \
    --scopes=https://www.googleapis.com/auth/cloud-platform >/dev/null
fi

echo "[i] Verifying local config files exist..."
if [[ ! -f docker/.env ]]; then
  echo "[X] Missing docker/.env. Copy docker/env.template -> docker/.env and set real values." >&2
  exit 2
fi
if [[ ! -f config/api_keys.yaml ]]; then
  echo "[X] Missing config/api_keys.yaml. Copy config/api_keys_template.yaml -> config/api_keys.yaml and set real values." >&2
  exit 2
fi

echo "[i] Running production environment preflight checks..."
python3 scripts/security/validate_production_env.py --env-file docker/.env
echo "[OK] Production environment preflight passed"

echo "[i] Bootstrapping VM (docker + git + repo checkout)..."
gcloud compute ssh "$INSTANCE_NAME" --zone "$ZONE" --quiet --command "
  set -euo pipefail
  sudo apt-get update -y
  sudo apt-get install -y ca-certificates curl gnupg git
  if ! command -v docker >/dev/null 2>&1; then
    echo '[i] Installing Docker...'

    # Attempt 1: Docker official install (fast path)
    if ! (curl -fsSL https://get.docker.com | sudo sh); then
      echo '[!] Docker official install failed. Retrying once...'
      sudo apt-get update -y
      if ! (curl -fsSL https://get.docker.com | sudo sh); then
        echo '[!] Docker official install failed again. Falling back to Ubuntu packages...'
        sudo apt-get update -y
        sudo apt-get install -y docker.io docker-compose-plugin || sudo apt-get install -y docker.io docker-compose
      fi
    fi

    # Ensure compose plugin exists (best-effort)
    sudo apt-get install -y docker-compose-plugin || true
    sudo usermod -aG docker \$USER || true
  fi
  sudo mkdir -p /opt/laborforge
  sudo chown \$USER:\$USER /opt/laborforge
"

if [[ "${REPO_TRANSFER_MODE}" == "upload" ]]; then
  echo "[i] Uploading local workspace snapshot to VM (avoids Git auth)..."
  # Create tarball from the local workspace mounted at /workspace
  TMP_TGZ="/tmp/laborforge-src.tgz"
  rm -f "$TMP_TGZ"
  tar \
    --exclude=".git" \
    --exclude="**/.git/**" \
    --exclude="node_modules" \
    --exclude="**/node_modules/**" \
    --exclude="frontend/dist" \
    --exclude="**/.vite/**" \
    --exclude="data" \
    --exclude="logs" \
    --exclude="docker/data" \
    -czf "$TMP_TGZ" -C /workspace .

  gcloud compute scp --zone "$ZONE" "$TMP_TGZ" "$INSTANCE_NAME:/tmp/laborforge-src.tgz" >/dev/null
  gcloud compute ssh "$INSTANCE_NAME" --zone "$ZONE" --quiet --command "
    set -euo pipefail
    sudo mkdir -p /opt/laborforge
    sudo chown \$USER:\$USER /opt/laborforge
    rm -rf /opt/laborforge/*
    tar -xzf /tmp/laborforge-src.tgz -C /opt/laborforge
  "
else
  echo "[i] Cloning repo on VM..."
  gcloud compute ssh "$INSTANCE_NAME" --zone "$ZONE" --quiet --command "
    set -euo pipefail
    if [[ ! -d /opt/laborforge/.git ]]; then
      git clone \"$REPO_URL\" /opt/laborforge
    fi
    cd /opt/laborforge
    git fetch --all --prune
    git checkout \"$REPO_REF\"
    git pull --ff-only || true
  "
fi

echo "[i] Uploading docker/.env and config/api_keys.yaml ..."
gcloud compute scp --zone "$ZONE" docker/.env "$INSTANCE_NAME:/opt/laborforge/docker/.env" >/dev/null
gcloud compute scp --zone "$ZONE" config/api_keys.yaml "$INSTANCE_NAME:/opt/laborforge/config/api_keys.yaml" >/dev/null

echo "[i] Setting BASE_URL / CORS_ALLOW_ORIGINS / COOKIE_DOMAIN on VM (best-effort)..."
gcloud compute ssh "$INSTANCE_NAME" --zone "$ZONE" --quiet --command "
  set -euo pipefail
  cd /opt/laborforge
  if [[ \"${AUTO_SET_BASE_URL}\" == \"true\" || \"${AUTO_SET_BASE_URL}\" == \"1\" ]]; then
    base=\"${DEPLOY_BASE_URL}\"
    if [[ -z \"\$base\" ]]; then
      base=\"http://${PUBLIC_IP}\"
    fi
    # Upsert BASE_URL in docker/.env (replace if exists, else append).
    if grep -q '^BASE_URL=' docker/.env; then
      sed -i \"s|^BASE_URL=.*|BASE_URL=\$base|\" docker/.env
    else
      printf \"\nBASE_URL=%s\n\" \"\$base\" >> docker/.env
    fi

    # Upsert CORS_ALLOW_ORIGINS to match BASE_URL by default.
    # Comma-separated list is supported by the backend config (env-driven).
    if grep -q '^CORS_ALLOW_ORIGINS=' docker/.env; then
      sed -i \"s|^CORS_ALLOW_ORIGINS=.*|CORS_ALLOW_ORIGINS=\$base|\" docker/.env
    else
      printf \"\nCORS_ALLOW_ORIGINS=%s\n\" \"\$base\" >> docker/.env
    fi

    # Auto-configure COOKIE_DOMAIN for subdomain-based multi-tenancy.
    # If BASE_URL is a domain (not IP), extract root domain for cookie sharing.
    # e.g., https://laborforge.io -> .laborforge.io
    # e.g., https://admin.laborforge.io -> .laborforge.io
    cookie_domain=\"\"
    domain=\$(echo \"\$base\" | sed -E 's|^https?://||' | sed -E 's|[:/].*||')
    if [[ ! \"\$domain\" =~ ^[0-9]+\\.[0-9]+\\.[0-9]+\\.[0-9]+\$ ]]; then
      # Not an IP address - extract root domain (last two segments)
      # Handle both apex (laborforge.io) and subdomain (admin.laborforge.io)
      root_domain=\$(echo \"\$domain\" | awk -F. '{if(NF>=2) print \$(NF-1)\".\"$NF; else print \$0}')
      cookie_domain=\".\$root_domain\"
    fi

    if [[ -n \"\$cookie_domain\" ]]; then
      if grep -q '^COOKIE_DOMAIN=' docker/.env; then
        sed -i \"s|^COOKIE_DOMAIN=.*|COOKIE_DOMAIN=\$cookie_domain|\" docker/.env
      else
        printf \"\nCOOKIE_DOMAIN=%s\n\" \"\$cookie_domain\" >> docker/.env
      fi
      echo \"[i] COOKIE_DOMAIN set to: \$cookie_domain\"
    fi
  fi
"

echo "[i] Starting stack..."
gcloud compute ssh "$INSTANCE_NAME" --zone "$ZONE" --quiet --command "
  set -euo pipefail
  cd /opt/laborforge
  docker compose -f docker/docker-compose.yml up -d --build
"

if [[ "${RUN_MIGRATIONS}" == "true" || "${RUN_MIGRATIONS}" == "1" ]]; then
  echo "[i] Running migrations (alembic upgrade head) ..."
  gcloud compute ssh "$INSTANCE_NAME" --zone "$ZONE" --quiet --command "
    set -euo pipefail
    cd /opt/laborforge
    docker compose -f docker/docker-compose.yml exec -T api alembic upgrade head
  "
fi

if [[ "${RUN_SEED}" == "true" || "${RUN_SEED}" == "1" ]]; then
  echo "[i] Seeding database (scripts/seed/run_seed.py) ..."
  gcloud compute ssh "$INSTANCE_NAME" --zone "$ZONE" --quiet --command "
    set -euo pipefail
    cd /opt/laborforge
    docker compose -f docker/docker-compose.yml exec -T api python scripts/seed/run_seed.py
  "
fi

echo "[OK] Deployment complete."
echo "     URL: http://$PUBLIC_IP/"
echo "     Health: http://$PUBLIC_IP/healthz"



