#!/usr/bin/env bash
# Generate a self-signed TLS certificate for local HTTPS (laborforge.localhost).
#
# The committed dev cert/key were removed for the source-available release —
# private keys must never be shipped. This regenerates an equivalent local
# cert into docker/ssl/. The dev compose stack also does this automatically
# via the `cert-init` service, so you normally do not need to run this by hand.
#
# Implementation note: generation is delegated to the same `alpine/openssl`
# image the `cert-init` compose service uses, rather than the host `openssl`.
# This keeps the output identical across platforms and avoids two Windows /
# Git Bash failure modes: host-openssl version differences (e.g. `-addext`
# support) and MSYS path conversion mangling the `-subj` argument. Docker is
# already a prerequisite for the platform, so no new dependency is introduced.
set -euo pipefail

SSL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/docker/ssl"
mkdir -p "$SSL_DIR"

if [ -s "$SSL_DIR/server-cert.pem" ] && [ -s "$SSL_DIR/server-key.pem" ]; then
  echo "Dev cert already present in $SSL_DIR — nothing to do."
  exit 0
fi

# MSYS_NO_PATHCONV=1 stops Git Bash (Windows) from rewriting the container-side
# paths ("/ssl", "/C=US/...") into host paths. It is a no-op on Linux/macOS.
MSYS_NO_PATHCONV=1 docker run --rm -v "$SSL_DIR:/ssl" alpine/openssl:latest \
  req -x509 -nodes -newkey rsa:2048 \
  -keyout /ssl/server-key.pem -out /ssl/server-cert.pem \
  -days 825 \
  -subj "/C=US/ST=CA/L=San Francisco/O=LaborForge/CN=laborforge.localhost" \
  -addext "subjectAltName=DNS:laborforge.localhost,DNS:*.laborforge.localhost,DNS:localhost,IP:127.0.0.1"

echo "Wrote self-signed dev cert to $SSL_DIR"
