"""
Package Manifest Signature Verification

Ed25519 cryptographic signature verification for package manifests.
MANDATORY for all imports - no unsigned packages allowed.

Security Model:
- All packages must have valid signatures
- Signatures are Ed25519 (fast, secure, small)
- Platform maintains signing keypair
- Signature covers canonical JSON (sorted keys, no signature field)
"""

import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger(__name__)

# Try to import ed25519 libraries
try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey,
        Ed25519PublicKey,
    )
    from cryptography.hazmat.backends import default_backend
    HAS_CRYPTOGRAPHY = True
except ImportError:
    HAS_CRYPTOGRAPHY = False
    logger.warning("cryptography library not installed - signature verification disabled")


class SignatureVerificationError(Exception):
    """Raised when signature verification fails."""
    pass


class ManifestSignatureVerifier:
    """
    Verify Ed25519 signatures on package manifests.

    Usage:
        verifier = ManifestSignatureVerifier(public_key_path)
        is_valid, error = verifier.verify_manifest(manifest_path)
        if not is_valid:
            raise SecurityError(f"Invalid signature: {error}")
    """

    def __init__(self, public_key_path: Optional[Path] = None, public_key_bytes: Optional[bytes] = None):
        """
        Initialize verifier with public key.

        Args:
            public_key_path: Path to PEM-encoded public key file
            public_key_bytes: Raw public key bytes (alternative to path)
        """
        if not HAS_CRYPTOGRAPHY:
            raise ImportError("cryptography library required for signature verification")

        if public_key_path:
            self.public_key = self._load_public_key_from_file(public_key_path)
        elif public_key_bytes:
            self.public_key = self._load_public_key_from_bytes(public_key_bytes)
        else:
            raise ValueError("Must provide either public_key_path or public_key_bytes")

    def _load_public_key_from_file(self, path: Path) -> Ed25519PublicKey:
        """Load Ed25519 public key from PEM file."""
        with open(path, 'rb') as f:
            pem_data = f.read()
        return serialization.load_pem_public_key(pem_data, backend=default_backend())

    def _load_public_key_from_bytes(self, key_bytes: bytes) -> Ed25519PublicKey:
        """Load Ed25519 public key from raw bytes."""
        return Ed25519PublicKey.from_public_bytes(key_bytes)

    def verify_manifest(self, manifest_path: Path) -> Tuple[bool, Optional[str]]:
        """
        Verify manifest signature.

        Args:
            manifest_path: Path to manifest.json file

        Returns:
            (is_valid, error_message) - error_message is None if valid
        """
        try:
            with open(manifest_path, 'r', encoding='utf-8') as f:
                manifest = json.load(f)
        except json.JSONDecodeError as e:
            return (False, f"Invalid JSON in manifest: {e}")
        except FileNotFoundError:
            return (False, f"Manifest not found: {manifest_path}")

        return self.verify_manifest_dict(manifest)

    def verify_manifest_dict(self, manifest: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
        """
        Verify signature on manifest dictionary.

        Args:
            manifest: Parsed manifest dictionary

        Returns:
            (is_valid, error_message)
        """
        # Check signature field exists
        signature_hex = manifest.get('signature')
        if not signature_hex:
            return (False, "UNSIGNED: No signature field in manifest")

        # Check signature metadata
        sig_meta = manifest.get('signature_metadata', {})
        if not sig_meta:
            return (False, "No signature_metadata in manifest")

        # Extract signature bytes
        try:
            signature = bytes.fromhex(signature_hex)
        except ValueError:
            return (False, "Invalid signature format (not hex)")

        # Create canonical content (remove signature fields for verification)
        manifest_copy = manifest.copy()
        manifest_copy.pop('signature', None)
        manifest_copy.pop('signature_metadata', None)
        canonical_content = json.dumps(manifest_copy, sort_keys=True, separators=(',', ':'))

        # Verify signature
        try:
            self.public_key.verify(signature, canonical_content.encode('utf-8'))
            return (True, None)
        except Exception as e:
            return (False, f"INVALID SIGNATURE: {str(e)}")

    def get_signer_info(self, manifest: Dict[str, Any]) -> Dict[str, Any]:
        """Extract signer metadata from manifest."""
        return manifest.get('signature_metadata', {})

    def get_key_fingerprint(self) -> str:
        """Get SHA256 fingerprint of public key."""
        pubkey_bytes = self.public_key.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw
        )
        return hashlib.sha256(pubkey_bytes).hexdigest()[:16]


class ManifestSigner:
    """
    Sign package manifests with Ed25519 private key.

    Usage:
        signer = ManifestSigner(private_key_path)
        signer.sign_manifest(manifest_path, signer_name="platform@laborforge.com")
    """

    def __init__(self, private_key_path: Optional[Path] = None, private_key_bytes: Optional[bytes] = None):
        """
        Initialize signer with private key.

        Args:
            private_key_path: Path to PEM-encoded private key file
            private_key_bytes: Raw private key bytes (alternative to path)
        """
        if not HAS_CRYPTOGRAPHY:
            raise ImportError("cryptography library required for signing")

        if private_key_path:
            self.signing_key = self._load_private_key_from_file(private_key_path)
        elif private_key_bytes:
            self.signing_key = self._load_private_key_from_bytes(private_key_bytes)
        else:
            raise ValueError("Must provide either private_key_path or private_key_bytes")

    def _load_private_key_from_file(self, path: Path) -> Ed25519PrivateKey:
        """Load Ed25519 private key from PEM file."""
        with open(path, 'rb') as f:
            pem_data = f.read()
        return serialization.load_pem_private_key(pem_data, password=None, backend=default_backend())

    def _load_private_key_from_bytes(self, key_bytes: bytes) -> Ed25519PrivateKey:
        """Load Ed25519 private key from raw bytes."""
        return Ed25519PrivateKey.from_private_bytes(key_bytes)

    def sign_manifest(
        self,
        manifest_path: Path,
        signer_name: str,
        instance_id: Optional[str] = None
    ) -> None:
        """
        Sign manifest in-place.

        Args:
            manifest_path: Path to manifest.json file
            signer_name: Name/email of signer for metadata
            instance_id: Federation instance ID (for multi-tenant environments)
        """
        with open(manifest_path, 'r', encoding='utf-8') as f:
            manifest = json.load(f)

        # Remove existing signature fields
        manifest.pop('signature', None)
        manifest.pop('signature_metadata', None)

        # Create canonical content for signing
        canonical_content = json.dumps(manifest, sort_keys=True, separators=(',', ':'))

        # Sign
        signature = self.signing_key.sign(canonical_content.encode('utf-8'))

        # Add signature and metadata
        manifest['signature'] = signature.hex()
        metadata = {
            'signer': signer_name,
            'signed_at': datetime.now(timezone.utc).isoformat(),
            'algorithm': 'Ed25519',
            'key_fingerprint': self.get_key_fingerprint()
        }

        # Add federation instance_id if provided
        if instance_id:
            metadata['instance_id'] = instance_id

        manifest['signature_metadata'] = metadata

        # Write back with proper formatting.
        #
        # ensure_ascii=False preserves non-ASCII characters (em-dashes, curly
        # quotes, etc.) on disk instead of escaping them to \uXXXX. Without
        # this, every re-sign would mutate the on-disk bytes for any manifest
        # containing such characters — turning the reset's signing step into
        # a recurring source of dirty-file noise that operators can't escape
        # without committing the escape transform.
        #
        # The signature itself is computed over the canonical form (sort_keys
        # + compact separators), which is order- and formatting-independent,
        # so the on-disk encoding choice doesn't affect signature correctness.
        with open(manifest_path, 'w', encoding='utf-8') as f:
            json.dump(manifest, f, indent=2, ensure_ascii=False)

        logger.info(f"Signed manifest: {manifest_path}")

    def sign_manifest_dict(
        self,
        manifest: Dict[str, Any],
        signer_name: str,
        instance_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Sign manifest dictionary and return signed version.

        Args:
            manifest: Manifest dictionary to sign
            signer_name: Name/email of signer
            instance_id: Federation instance ID (for multi-tenant environments)

        Returns:
            Signed manifest dictionary
        """
        # Remove existing signature fields
        manifest_copy = manifest.copy()
        manifest_copy.pop('signature', None)
        manifest_copy.pop('signature_metadata', None)

        # Create canonical content for signing
        canonical_content = json.dumps(manifest_copy, sort_keys=True, separators=(',', ':'))

        # Sign
        signature = self.signing_key.sign(canonical_content.encode('utf-8'))

        # Build metadata
        metadata = {
            'signer': signer_name,
            'signed_at': datetime.now(timezone.utc).isoformat(),
            'algorithm': 'Ed25519',
            'key_fingerprint': self.get_key_fingerprint()
        }

        # Add federation instance_id if provided
        if instance_id:
            metadata['instance_id'] = instance_id

        # Add signature and metadata
        manifest_copy['signature'] = signature.hex()
        manifest_copy['signature_metadata'] = metadata

        return manifest_copy

    def get_key_fingerprint(self) -> str:
        """Get SHA256 fingerprint of public key."""
        pubkey = self.signing_key.public_key()
        pubkey_bytes = pubkey.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw
        )
        return hashlib.sha256(pubkey_bytes).hexdigest()[:16]

    def get_public_key_pem(self) -> bytes:
        """Get PEM-encoded public key (for distribution)."""
        return self.signing_key.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo
        )


def generate_signing_keypair(
    private_key_path: Path,
    public_key_path: Path
) -> Tuple[str, str]:
    """
    Generate new Ed25519 keypair for manifest signing.

    Args:
        private_key_path: Where to save private key (keep secure!)
        public_key_path: Where to save public key (can distribute)

    Returns:
        (private_key_fingerprint, public_key_fingerprint)
    """
    if not HAS_CRYPTOGRAPHY:
        raise ImportError("cryptography library required for key generation")

    # Generate keypair
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key()

    # Serialize private key
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption()
    )

    # Serialize public key
    public_pem = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo
    )

    # Create directories if needed
    private_key_path.parent.mkdir(parents=True, exist_ok=True)
    public_key_path.parent.mkdir(parents=True, exist_ok=True)

    # Write keys
    with open(private_key_path, 'wb') as f:
        f.write(private_pem)

    with open(public_key_path, 'wb') as f:
        f.write(public_pem)

    # Calculate fingerprint
    pubkey_bytes = public_key.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw
    )
    fingerprint = hashlib.sha256(pubkey_bytes).hexdigest()[:16]

    logger.info(f"Generated signing keypair with fingerprint: {fingerprint}")
    logger.info(f"Private key: {private_key_path}")
    logger.info(f"Public key: {public_key_path}")

    return (fingerprint, fingerprint)


def verify_manifest_in_zip(zip_path: Path, public_key_path: Path) -> Tuple[bool, Optional[str]]:
    """
    Verify manifest signature inside a ZIP file.

    Args:
        zip_path: Path to ZIP file containing manifest.json
        public_key_path: Path to public key for verification

    Returns:
        (is_valid, error_message)
    """
    import zipfile

    try:
        with zipfile.ZipFile(zip_path, 'r') as zf:
            # Find manifest.json
            manifest_files = [
                f for f in zf.namelist()
                if f.endswith('manifest.json') and '/' not in f.replace('manifest.json', '')
            ]

            if not manifest_files:
                # Try root-level manifest
                root_manifests = [f for f in zf.namelist() if f == 'manifest.json' or f.endswith('/manifest.json')]
                if root_manifests:
                    manifest_files = [root_manifests[0]]

            if not manifest_files:
                return (False, "No manifest.json found in ZIP")

            # Read and parse manifest
            manifest_content = zf.read(manifest_files[0])
            manifest = json.loads(manifest_content.decode('utf-8'))

            # Verify signature
            verifier = ManifestSignatureVerifier(public_key_path=public_key_path)
            return verifier.verify_manifest_dict(manifest)

    except zipfile.BadZipFile:
        return (False, "Invalid ZIP file")
    except json.JSONDecodeError as e:
        return (False, f"Invalid JSON in manifest: {e}")
    except Exception as e:
        return (False, f"Verification error: {e}")
