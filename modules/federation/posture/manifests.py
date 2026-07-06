"""
On-disk signed-manifest provenance.

Given an agent slug, locate its canonical package ``manifest.json`` on disk and
verify the platform Ed25519 signature with ``keys/manifest_public.pem`` (the
same well-known key every LaborForge install ships). The full signed manifest
is returned so it can be embedded as evidence in the posture document for peers
to re-verify independently.

Why this works even though the Agent DB row keeps no back-link to its package:
the canonical signed package is on disk, addressable by ``agent_slug``, and the
signature is mandatory + verified at seed time (see ``import_package``).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Dict, Optional, Tuple

from modules.federation.posture._paths import (
    PACKAGES_DIR,
    PLATFORM_PUBLIC_KEY_PATH,
)
from modules.federation.posture.schema import AgentProvenance

logger = logging.getLogger(__name__)


class ManifestIndex:
    """Indexes agent package manifests by slug and verifies their signatures.

    Cheap to keep around; the index is built lazily on first use and cached.
    Construct a fresh instance (or call ``reset()``) to pick up new packages.
    """

    def __init__(
        self,
        packages_dir: Optional[Path] = None,
        public_key_path: Optional[Path] = None,
    ):
        self._packages_dir = Path(packages_dir) if packages_dir else PACKAGES_DIR
        self._public_key_path = (
            Path(public_key_path) if public_key_path else PLATFORM_PUBLIC_KEY_PATH
        )
        self._by_slug: Optional[Dict[str, Tuple[Path, Dict]]] = None
        self._verifier = None
        self._verifier_loaded = False

    def reset(self) -> None:
        self._by_slug = None
        self._verifier = None
        self._verifier_loaded = False

    def _ensure_index(self) -> None:
        if self._by_slug is not None:
            return
        idx: Dict[str, Tuple[Path, Dict]] = {}
        if self._packages_dir.exists():
            for manifest_path in self._packages_dir.rglob("manifest.json"):
                # Skip templates / hidden dirs (mirrors sign_all_packages).
                if any(
                    part.startswith("_") or part.startswith(".")
                    for part in manifest_path.parts
                ):
                    continue
                try:
                    with open(manifest_path, "r", encoding="utf-8") as f:
                        manifest = json.load(f)
                except Exception:
                    continue
                if manifest.get("package_type") != "agent":
                    continue
                slug = manifest.get("agent_slug") or manifest.get("package_id")
                if slug and slug not in idx:
                    idx[slug] = (manifest_path, manifest)
        self._by_slug = idx

    def _get_verifier(self):
        if self._verifier_loaded:
            return self._verifier
        self._verifier_loaded = True
        if self._public_key_path.exists():
            try:
                from modules.import_package.signature_verifier import (
                    ManifestSignatureVerifier,
                )

                self._verifier = ManifestSignatureVerifier(
                    public_key_path=self._public_key_path
                )
            except Exception as e:  # pragma: no cover - defensive
                logger.warning("Could not load manifest verifier: %s", e)
                self._verifier = None
        return self._verifier

    def provenance(self, slug: str) -> AgentProvenance:
        self._ensure_index()
        entry = (self._by_slug or {}).get(slug)
        if not entry:
            return AgentProvenance(
                found=False,
                self_verification_error="no canonical package on disk for slug",
            )

        _, manifest = entry
        signed = bool(manifest.get("signature"))
        meta = manifest.get("signature_metadata") or {}

        self_verified = False
        error: Optional[str] = None
        if not signed:
            error = "manifest unsigned"
        else:
            verifier = self._get_verifier()
            if verifier is None:
                error = "platform public key unavailable"
            else:
                ok, err = verifier.verify_manifest_dict(manifest)
                self_verified = ok
                error = err

        return AgentProvenance(
            found=True,
            package_id=manifest.get("package_id"),
            version=manifest.get("version"),
            signed=signed,
            signer=meta.get("signer"),
            key_fingerprint=meta.get("key_fingerprint"),
            self_verified=self_verified,
            self_verification_error=error,
            content_digest=manifest.get("content_digest"),
            manifest=manifest,
        )
