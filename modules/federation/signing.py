"""
Federation Request Signing and Verification

Utilities for signing outgoing federation requests and verifying
incoming requests using Instance Card Ed25519 keys.
"""

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple
import uuid

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
import base64

logger = logging.getLogger(__name__)

# Maximum age for request timestamps (prevents replay attacks)
MAX_REQUEST_AGE_SECONDS = 300  # 5 minutes

# Maximum hops to prevent infinite loops
MAX_HOP_COUNT = 10


from modules.federation.doc_signing import b64decode_any as _b64decode_any  # noqa: E402


def sign_federation_request(
    payload: Dict[str, Any],
    instance_service,  # PlatformInstanceService
    trace_id: Optional[str] = None,
    hop_number: int = 0,
) -> Dict[str, Any]:
    """
    Sign a federation request with our Instance Card keys.

    Adds federation headers to the payload:
    - X-Federation-Instance-ID: Our instance ID
    - X-Federation-Timestamp: ISO timestamp
    - X-Federation-Trace-ID: Correlation ID for the request chain
    - X-Federation-Hop: Current hop number
    - X-Federation-Signature: Ed25519 signature of the payload

    Args:
        payload: The request payload to sign
        instance_service: PlatformInstanceService instance
        trace_id: Optional trace ID (generated if not provided)
        hop_number: Current hop number in the invocation chain

    Returns:
        Dict with federation headers added
    """
    identity = instance_service.ensure_instance_identity()

    # Generate trace ID if not provided
    if not trace_id:
        trace_id = str(uuid.uuid4())

    # Build signed request
    timestamp = datetime.now(timezone.utc).isoformat()

    federation_headers = {
        "federation": {
            "instance_id": identity.instance_id,
            "timestamp": timestamp,
            "trace_id": trace_id,
            "hop": hop_number,
            "protocol_version": "1.0",
        }
    }

    # Combine payload with federation headers for signing
    signable = {
        **payload,
        **federation_headers,
    }

    # Sign the combined payload
    signature = instance_service._sign_payload(identity, signable)

    # Add signature to federation headers
    federation_headers["federation"]["signature"] = signature

    return {
        **payload,
        **federation_headers,
    }


def verify_federation_request(
    payload: Dict[str, Any],
    expected_public_key: str,
    expected_instance_id: Optional[str] = None,
) -> Tuple[bool, Optional[str], Optional[Dict[str, Any]]]:
    """
    Verify a federation request signature.

    Args:
        payload: The request payload including federation headers
        expected_public_key: Base64-encoded Ed25519 public key to verify against
        expected_instance_id: Optional instance ID to verify (from FederatedPeer)

    Returns:
        Tuple of (is_valid, error_message, federation_info)
        If valid: (True, None, {"instance_id": ..., "trace_id": ..., "hop": ...})
        If invalid: (False, "error description", None)
    """
    try:
        # Extract federation headers
        federation = payload.get("federation")
        if not federation:
            return False, "Missing federation headers", None

        instance_id = federation.get("instance_id")
        timestamp = federation.get("timestamp")
        trace_id = federation.get("trace_id")
        hop = federation.get("hop", 0)
        signature_b64 = federation.get("signature")

        # Validate required fields
        if not instance_id:
            return False, "Missing instance_id in federation headers", None
        if not timestamp:
            return False, "Missing timestamp in federation headers", None
        if not signature_b64:
            return False, "Missing signature in federation headers", None

        # Check instance ID if expected
        if expected_instance_id and instance_id != expected_instance_id:
            return False, f"Instance ID mismatch: expected {expected_instance_id}, got {instance_id}", None

        # Check timestamp freshness
        try:
            request_time = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
            age = (datetime.now(timezone.utc) - request_time).total_seconds()
            if abs(age) > MAX_REQUEST_AGE_SECONDS:
                return False, f"Request timestamp too old: {age:.0f}s", None
        except (ValueError, TypeError) as e:
            return False, f"Invalid timestamp format: {e}", None

        # Check hop count
        if hop >= MAX_HOP_COUNT:
            return False, f"Max hop count exceeded: {hop} >= {MAX_HOP_COUNT}", None

        # Reconstruct signable payload (everything except signature)
        federation_without_sig = {k: v for k, v in federation.items() if k != "signature"}
        payload_without_federation = {k: v for k, v in payload.items() if k != "federation"}
        signable = {
            **payload_without_federation,
            "federation": federation_without_sig,
        }

        # Verify signature
        canonical = _canonical_json(signable)
        signature_bytes = _b64decode_any(signature_b64)
        public_key_bytes = _b64decode_any(expected_public_key)
        public_key = Ed25519PublicKey.from_public_bytes(public_key_bytes)

        public_key.verify(signature_bytes, canonical)

        # Signature valid
        return True, None, {
            "instance_id": instance_id,
            "trace_id": trace_id,
            "hop": hop,
            "timestamp": timestamp,
        }

    except Exception as e:
        logger.warning(f"Federation request verification failed: {e}")
        return False, f"Signature verification failed: {e}", None


def extract_federation_headers(request_headers: Dict[str, str]) -> Optional[Dict[str, Any]]:
    """
    Extract federation info from HTTP headers.

    For cases where federation info is passed in headers rather than body.

    Expected headers:
    - X-Federation-Instance-ID
    - X-Federation-Timestamp
    - X-Federation-Trace-ID
    - X-Federation-Hop
    - X-Federation-Signature

    Returns:
        Dict with federation info, or None if headers not present
    """
    instance_id = request_headers.get("X-Federation-Instance-ID")
    if not instance_id:
        return None

    return {
        "instance_id": instance_id,
        "timestamp": request_headers.get("X-Federation-Timestamp"),
        "trace_id": request_headers.get("X-Federation-Trace-ID"),
        "hop": int(request_headers.get("X-Federation-Hop", 0)),
        "signature": request_headers.get("X-Federation-Signature"),
    }


def build_federation_headers(
    instance_id: str,
    signature: str,
    trace_id: str,
    hop: int = 0,
) -> Dict[str, str]:
    """
    Build HTTP headers for a federation request.

    Returns:
        Dict of header name -> value
    """
    return {
        "X-Federation-Instance-ID": instance_id,
        "X-Federation-Timestamp": datetime.now(timezone.utc).isoformat(),
        "X-Federation-Trace-ID": trace_id,
        "X-Federation-Hop": str(hop),
        "X-Federation-Signature": signature,
    }


def _canonical_json(obj: Any) -> bytes:
    """Delegate to the canonical federation signing encoder."""
    from modules.federation.doc_signing import canonical_json
    return canonical_json(obj)
