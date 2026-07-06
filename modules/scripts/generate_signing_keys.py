#!/usr/bin/env python3
"""
Generate Ed25519 signing keypair for package manifest signing.

This script generates a new Ed25519 keypair and saves it to the keys/ directory.
The private key should be kept secure and never committed to version control.
The public key can be distributed and is used to verify package signatures.

Usage:
    python -m modules.scripts.generate_signing_keys [--force]

Options:
    --force    Overwrite existing keypair without prompting (Docker-exec safe).

Output:
    keys/manifest_private.pem  - Private signing key (KEEP SECURE!)
    keys/manifest_public.pem   - Public verification key
"""

import argparse
import os
import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root))


def main():
    """Generate signing keypair."""
    parser = argparse.ArgumentParser(description="Generate Ed25519 signing keypair")
    parser.add_argument(
        '--force',
        action='store_true',
        help='Overwrite existing keypair without prompting (Docker-exec safe).',
    )
    args = parser.parse_args()

    from modules.import_package.signature_verifier import generate_signing_keypair

    # Default paths
    keys_dir = project_root / "keys"
    private_key_path = keys_dir / "manifest_private.pem"
    public_key_path = keys_dir / "manifest_public.pem"

    # Check if keys already exist. --force skips the prompt for automation paths
    # (the reset CLI surfaces the exact command when it detects a key mismatch).
    if private_key_path.exists() and not args.force:
        print(f"WARNING: Private key already exists at {private_key_path}")
        try:
            response = input("Overwrite? (yes/no): ")
        except EOFError:
            print("ERROR: stdin not available. Re-run with --force to overwrite.")
            return 1
        if response.lower() != 'yes':
            print("Aborted. Existing keys preserved.")
            return 1

    # Generate keys
    print("Generating Ed25519 signing keypair...")
    try:
        fingerprint, _ = generate_signing_keypair(private_key_path, public_key_path)
        print()
        print("=" * 60)
        print("SUCCESS: Signing keypair generated")
        print("=" * 60)
        print()
        print(f"  Private key: {private_key_path}")
        print(f"  Public key:  {public_key_path}")
        print(f"  Fingerprint: {fingerprint}")
        print()
        print("IMPORTANT:")
        print("  - Keep the private key secure!")
        print("  - Never commit the private key to version control")
        print("  - Add 'keys/manifest_private.pem' to .gitignore")
        print()
        print("Next steps:")
        print("  1. Run: python -m modules.scripts.sign_all_packages")
        print("  2. Commit signed manifests to git")
        print()

        # Check .gitignore
        gitignore_path = project_root / ".gitignore"
        if gitignore_path.exists():
            with open(gitignore_path, 'r') as f:
                gitignore_content = f.read()
            if 'manifest_private' not in gitignore_content:
                print("WARNING: Private key not in .gitignore!")
                print("Add this line to .gitignore:")
                print("  keys/manifest_private.pem")

        return 0

    except Exception as e:
        print(f"ERROR: Failed to generate keys: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
