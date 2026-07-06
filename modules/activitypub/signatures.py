"""
HTTP Signatures for ActivityPub

Implements HTTP Signature creation and verification for ActivityPub federation.
Supports RSA-SHA256 (legacy) and hs2019 (modern) algorithms.

References:
- https://datatracker.ietf.org/doc/html/draft-cavage-http-signatures
- https://docs.joinmastodon.org/spec/security/
"""

import base64
import hashlib
import logging
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urlparse

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.backends import default_backend

logger = logging.getLogger(__name__)


class SignatureService:
    """HTTP Signature creation and verification for ActivityPub."""

    # Headers to include in signature (order matters)
    SIGNATURE_HEADERS = ["(request-target)", "host", "date", "digest"]

    def __init__(self, redis_client=None):
        """Initialize signature service.

        Args:
            redis_client: Optional Redis client for caching remote keys.
        """
        self._redis = redis_client
        self._http_client: Optional[httpx.AsyncClient] = None

    @property
    def http_client(self) -> httpx.AsyncClient:
        """Lazy-initialize HTTP client."""
        if self._http_client is None:
            self._http_client = httpx.AsyncClient(
                timeout=30.0,
                follow_redirects=True,
                headers={
                    "Accept": "application/activity+json, application/ld+json",
                    "User-Agent": "LaborForge/1.0 (ActivityPub)",
                },
            )
        return self._http_client

    @staticmethod
    def generate_keypair() -> tuple[str, str]:
        """Generate RSA keypair for HTTP Signatures.

        Returns:
            Tuple of (public_key_pem, private_key_pem)
        """
        private_key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=2048,
            backend=default_backend()
        )

        private_pem = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption()
        ).decode("utf-8")

        public_pem = private_key.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo
        ).decode("utf-8")

        return public_pem, private_pem

    def sign_request(
        self,
        private_key_pem: str,
        key_id: str,
        method: str,
        url: str,
        headers: dict,
        body: Optional[bytes] = None,
    ) -> dict:
        """Create HTTP Signature headers for a request.

        Args:
            private_key_pem: PEM-encoded RSA private key.
            key_id: Key ID URI (actor#main-key).
            method: HTTP method (POST, GET).
            url: Target URL.
            headers: Existing request headers.
            body: Request body (for digest).

        Returns:
            Dict of headers to add to request (Signature, Date, Digest).
        """
        parsed_url = urlparse(url)
        host = parsed_url.netloc
        path = parsed_url.path
        if parsed_url.query:
            path += f"?{parsed_url.query}"

        # Generate date if not provided
        date_str = headers.get("Date")
        if not date_str:
            date_str = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")

        # Build headers dict
        sig_headers = {
            "(request-target)": f"{method.lower()} {path}",
            "host": host,
            "date": date_str,
        }

        # Add digest for POST requests with body
        digest = None
        if body and method.upper() in ("POST", "PUT", "PATCH"):
            digest = "SHA-256=" + base64.b64encode(
                hashlib.sha256(body).digest()
            ).decode("utf-8")
            sig_headers["digest"] = digest

        # Build signing string
        signing_string = self._build_signing_string(sig_headers)

        # Sign
        private_key = serialization.load_pem_private_key(
            private_key_pem.encode("utf-8"),
            password=None,
            backend=default_backend()
        )

        signature = private_key.sign(
            signing_string.encode("utf-8"),
            padding.PKCS1v15(),
            hashes.SHA256()
        )

        signature_b64 = base64.b64encode(signature).decode("utf-8")

        # Build Signature header
        header_names = " ".join(sig_headers.keys())
        signature_header = (
            f'keyId="{key_id}",'
            f'algorithm="rsa-sha256",'
            f'headers="{header_names}",'
            f'signature="{signature_b64}"'
        )

        result = {
            "Signature": signature_header,
            "Date": date_str,
        }

        if digest:
            result["Digest"] = digest

        return result

    async def verify_request(
        self,
        method: str,
        path: str,
        headers: dict,
        body: Optional[bytes] = None,
    ) -> tuple[bool, Optional[str], Optional[str]]:
        """Verify incoming request HTTP Signature.

        Args:
            method: HTTP method.
            path: Request path (including query string).
            headers: Request headers.
            body: Request body.

        Returns:
            Tuple of (valid, key_id, error_message).
        """
        # Parse Signature header
        signature_header = headers.get("Signature") or headers.get("signature")
        if not signature_header:
            return False, None, "Missing Signature header"

        try:
            sig_parts = self._parse_signature_header(signature_header)
        except ValueError as e:
            return False, None, f"Invalid Signature header: {e}"

        key_id = sig_parts.get("keyId")
        algorithm = sig_parts.get("algorithm", "rsa-sha256")
        signed_headers = sig_parts.get("headers", "(request-target) date").split()
        signature_b64 = sig_parts.get("signature")

        if not key_id or not signature_b64:
            return False, None, "Missing keyId or signature in Signature header"

        # Verify digest if present
        if "digest" in signed_headers:
            digest_header = headers.get("Digest") or headers.get("digest")
            if not digest_header:
                return False, key_id, "Missing Digest header"

            if body:
                expected_digest = "SHA-256=" + base64.b64encode(
                    hashlib.sha256(body).digest()
                ).decode("utf-8")

                if digest_header != expected_digest:
                    return False, key_id, "Digest mismatch"

        # Build signing string for verification
        sig_headers = {}
        for header_name in signed_headers:
            if header_name == "(request-target)":
                sig_headers[header_name] = f"{method.lower()} {path}"
            else:
                # Case-insensitive header lookup
                value = None
                for k, v in headers.items():
                    if k.lower() == header_name.lower():
                        value = v
                        break
                if value is None:
                    return False, key_id, f"Missing signed header: {header_name}"
                sig_headers[header_name] = value

        signing_string = self._build_signing_string(sig_headers)

        # Fetch public key
        try:
            public_key_pem = await self.fetch_remote_actor_key(key_id)
        except Exception as e:
            logger.error(f"Failed to fetch key {key_id}: {e}")
            return False, key_id, f"Failed to fetch key: {e}"

        if not public_key_pem:
            return False, key_id, "Could not fetch public key"

        # Verify signature
        try:
            public_key = serialization.load_pem_public_key(
                public_key_pem.encode("utf-8"),
                backend=default_backend()
            )

            signature = base64.b64decode(signature_b64)

            public_key.verify(
                signature,
                signing_string.encode("utf-8"),
                padding.PKCS1v15(),
                hashes.SHA256()
            )

            return True, key_id, None

        except Exception as e:
            logger.warning(f"Signature verification failed: {e}")
            return False, key_id, f"Signature verification failed: {e}"

    async def fetch_remote_actor_key(self, key_id: str) -> Optional[str]:
        """Fetch and cache remote actor's public key.

        Args:
            key_id: Key ID URI (usually actor_uri#main-key).

        Returns:
            PEM-encoded public key or None.
        """
        # Check cache first
        if self._redis:
            cache_key = f"ap_pubkey:{key_id}"
            cached = await self._redis.get(cache_key)
            if cached:
                return cached

        # Parse key_id to get actor URI
        actor_uri = key_id.split("#")[0]

        try:
            response = await self.http_client.get(
                actor_uri,
                headers={"Accept": "application/activity+json"},
            )
            response.raise_for_status()

            actor_data = response.json()
            public_key = actor_data.get("publicKey", {})
            public_key_pem = public_key.get("publicKeyPem")

            if public_key_pem and self._redis:
                # Cache for 24 hours
                await self._redis.setex(
                    f"ap_pubkey:{key_id}",
                    86400,
                    public_key_pem
                )

            return public_key_pem

        except Exception as e:
            logger.error(f"Failed to fetch actor key from {actor_uri}: {e}")
            return None

    def _build_signing_string(self, headers: dict) -> str:
        """Build the signing string from headers.

        Args:
            headers: Dict of header name -> value.

        Returns:
            Signing string for signature.
        """
        lines = []
        for name, value in headers.items():
            lines.append(f"{name}: {value}")
        return "\n".join(lines)

    def _parse_signature_header(self, header: str) -> dict:
        """Parse Signature header into components.

        Args:
            header: Signature header value.

        Returns:
            Dict with keyId, algorithm, headers, signature.
        """
        result = {}
        # Handle both quoted and unquoted values
        parts = header.split(",")

        for part in parts:
            part = part.strip()
            if "=" not in part:
                continue

            key, _, value = part.partition("=")
            key = key.strip()
            value = value.strip().strip('"')
            result[key] = value

        return result

    async def close(self):
        """Close HTTP client."""
        if self._http_client:
            await self._http_client.aclose()
            self._http_client = None
