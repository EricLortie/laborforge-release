"""Filesystem paths used by the posture subsystem.

Resolved relative to the project root so the same code works in the container
(``/app``) and on a host checkout. ``LABORFORGE_PROJECT_ROOT`` overrides for
unusual layouts / tests.
"""

from __future__ import annotations

import os
from pathlib import Path


def project_root() -> Path:
    override = os.environ.get("LABORFORGE_PROJECT_ROOT")
    if override:
        return Path(override)
    # .../modules/federation/posture/_paths.py -> parents[3] == project root
    return Path(__file__).resolve().parents[3]


PACKAGES_DIR = project_root() / "imports" / "packages"

# Per-environment manifest key. `lf reset` mints this locally if absent and
# re-signs the bundle with it, so in dev it is a throwaway key — NOT a stable
# cross-node identity. Used to verify *local* manifests (loopback self-test,
# integrity).
PLATFORM_PUBLIC_KEY_PATH = project_root() / "keys" / "manifest_public.pem"

# Pinned platform RELEASE ROOT key (trust model B). When present, embedded
# manifest signatures are verified against THIS key — establishing "genuine
# canonical platform agent" provenance federation-wide, independent of any
# single node. The matching private key is a release secret held off-box (never
# on prod VMs, never in the repo); the canonical bundle is signed with it at
# release and this public half is pinned/distributed. When absent (e.g. dev),
# verification falls back to the per-env key and is reported root_pinned=False
# (integrity only, not canonical authenticity).
PLATFORM_ROOT_PUBLIC_KEY_PATH = project_root() / "keys" / "manifest_root_public.pem"
FEDERATION_POSTURE_CONFIG = (
    project_root()
    / "imports"
    / "packages"
    / "platform"
    / "system"
    / "federation_posture.yaml"
)
