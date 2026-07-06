#!/usr/bin/env python3
"""
Sign all package manifests with the platform signing key.

This script finds all manifest.json files in imports/packages/ and signs them
with the platform Ed25519 private key. Signed manifests are required for all
imports.

Usage:
    python -m modules.scripts.sign_all_packages [--dry-run]

Options:
    --dry-run    Show what would be signed without actually signing

Prerequisites:
    - Generate signing keys first: python -m modules.scripts.generate_signing_keys
"""

import argparse
import json
import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root))


def find_all_manifests(packages_dir: Path) -> list[Path]:
    """Find all manifest.json files in packages directory."""
    manifests = []

    # Recursively find all manifest.json files
    for manifest_path in packages_dir.rglob("manifest.json"):
        # Skip templates and hidden directories
        if any(part.startswith('_') or part.startswith('.') for part in manifest_path.parts):
            continue
        manifests.append(manifest_path)

    return sorted(manifests)


def check_needs_signing(manifest_path: Path, verifier) -> tuple[bool, str]:
    """
    Check if manifest needs signing.

    Returns:
        (needs_signing, reason)
    """
    try:
        with open(manifest_path, 'r', encoding='utf-8') as f:
            manifest = json.load(f)

        # No signature at all
        if 'signature' not in manifest:
            return (True, "unsigned")

        # Invalid signature
        is_valid, error = verifier.verify_manifest_dict(manifest)
        if not is_valid:
            return (True, f"invalid: {error}")

        # Signature is valid
        return (False, "already signed")

    except json.JSONDecodeError:
        return (True, "invalid JSON")
    except Exception as e:
        return (True, f"error: {e}")


def main():
    """Sign all package manifests."""
    parser = argparse.ArgumentParser(description="Sign all package manifests")
    parser.add_argument('--dry-run', action='store_true', help='Show what would be signed')
    parser.add_argument('--force', action='store_true', help='Re-sign even if already signed')
    args = parser.parse_args()

    from modules.import_package.signature_verifier import (
        ManifestSigner,
        ManifestSignatureVerifier,
    )

    # Paths
    packages_dir = project_root / "imports" / "packages"
    private_key_path = project_root / "keys" / "manifest_private.pem"
    public_key_path = project_root / "keys" / "manifest_public.pem"

    # Check prerequisites
    if not packages_dir.exists():
        print(f"ERROR: Packages directory not found: {packages_dir}")
        return 1

    if not private_key_path.exists():
        print(f"ERROR: Private key not found: {private_key_path}")
        print("Run: python -m modules.scripts.generate_signing_keys")
        return 1

    if not public_key_path.exists():
        print(f"ERROR: Public key not found: {public_key_path}")
        print("Run: python -m modules.scripts.generate_signing_keys")
        return 1

    # Initialize signer and verifier
    try:
        signer = ManifestSigner(private_key_path)
        verifier = ManifestSignatureVerifier(public_key_path)
    except Exception as e:
        print(f"ERROR: Failed to initialize signing/verification: {e}")
        return 1

    print(f"Key fingerprint: {signer.get_key_fingerprint()}")
    print()

    # Find all manifests
    manifests = find_all_manifests(packages_dir)
    print(f"Found {len(manifests)} manifest files")
    print()

    # Process each manifest
    signed_count = 0
    skipped_count = 0
    error_count = 0
    errors = []

    for manifest_path in manifests:
        relative_path = manifest_path.relative_to(packages_dir)

        # Check if needs signing
        if not args.force:
            needs_signing, reason = check_needs_signing(manifest_path, verifier)
            if not needs_signing:
                print(f"  SKIP: {relative_path} ({reason})")
                skipped_count += 1
                continue

        # Sign manifest
        if args.dry_run:
            print(f"  WOULD SIGN: {relative_path}")
            signed_count += 1
        else:
            try:
                signer.sign_manifest(
                    manifest_path,
                    signer_name="LaborForge Platform <platform@laborforge.com>"
                )
                print(f"  SIGNED: {relative_path}")
                signed_count += 1
            except Exception as e:
                print(f"  ERROR: {relative_path} - {e}")
                errors.append((relative_path, str(e)))
                error_count += 1

    # Summary
    print()
    print("=" * 60)
    if args.dry_run:
        print("DRY RUN SUMMARY")
    else:
        print("SIGNING COMPLETE")
    print("=" * 60)
    print(f"  Total manifests: {len(manifests)}")
    print(f"  Signed: {signed_count}")
    print(f"  Skipped: {skipped_count}")
    print(f"  Errors: {error_count}")

    if errors:
        print()
        print("ERRORS:")
        for path, error in errors:
            print(f"  - {path}: {error}")

    if not args.dry_run and signed_count > 0:
        print()
        print("Next steps:")
        print("  1. git add imports/packages/*/manifest.json")
        print("  2. git commit -m 'Sign package manifests'")

    return 1 if error_count > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
