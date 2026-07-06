"""
Organization Identity Service

Manages multi-environment federation through organization-level identity:
- Organization identity initialization (root instance)
- Enrollment token generation and validation
- Environment enrollment and membership signing
- Instance Card organization block construction
- Linked environment trust verification

Security model:
- Root instance holds org_private_key (encrypted in DB)
- Other environments only have org_public_key + membership signature
- Enrollment requires pre-shared token or approval
- All signatures use Ed25519
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)
from sqlalchemy.orm import Session

from modules.models import (
    OrganizationIdentity,
    EnvironmentEnrollment,
    EnrollmentToken,
    FederatedPeer,
)
from modules.services.platform_instance_service import PlatformInstanceService
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OrganizationMembership:
    """Proof of organization membership for an instance."""
    org_id: str
    org_public_key_b64: str
    instance_id: str
    instance_public_key_b64: str
    environment_role: str
    environment_name: str
    enrolled_at: datetime
    enrolled_by_instance_id: str
    signature_b64: str


@dataclass(frozen=True)
class EnrollmentResult:
    """Result of an enrollment operation."""
    success: bool
    membership: Optional[OrganizationMembership]
    error: Optional[str]
    linked_environments: List[Dict[str, Any]]


class OrganizationIdentityService:
    """
    Manages organization identity for multi-environment federation.

    An organization spans multiple LaborForge instances (dev/staging/prod).
    The root instance (typically prod) holds the org private key and can
    sign membership certificates for other environments.
    """

    TOKEN_PREFIX = "lf_enroll_"
    TOKEN_BYTES = 32  # 256-bit tokens
    SIGNATURE_ALGORITHM = "ed25519"

    def __init__(self, db: Session):
        self.db = db
        self._platform_service = PlatformInstanceService(db)

    # -------------------------------------------------------------------------
    # Organization Initialization (Root Instance)
    # -------------------------------------------------------------------------

    def initialize_organization(
        self,
        org_id: str,
        display_name: Optional[str] = None,
        domain: Optional[str] = None,
        environment_role: str = "production",
        environment_name: str = "Production",
    ) -> Tuple[bool, Optional[OrganizationIdentity], Optional[str]]:
        """
        Initialize this instance as the root of a new organization.

        This should only be called once, typically on the production instance.
        Generates the organization keypair and self-signs as the first member.

        Args:
            org_id: Short unique identifier (e.g., "laborforge")
            display_name: Human-readable name
            domain: Primary domain for DNS verification
            environment_role: Role of this instance (production, staging, development)
            environment_name: Human-readable environment name

        Returns:
            Tuple of (success, organization, error_message)
        """
        # Check if org already exists
        existing = self.db.query(OrganizationIdentity).first()
        if existing:
            return False, None, f"Organization already initialized: {existing.org_id}"

        # Validate org_id format
        if not self._validate_org_id(org_id):
            return False, None, "Invalid org_id: must be 3-64 alphanumeric/hyphen characters"

        # Get this instance's identity
        instance_identity = self._platform_service.ensure_instance_identity()

        # Generate organization keypair
        private_key = Ed25519PrivateKey.generate()
        public_key = private_key.public_key()

        public_key_b64 = self._b64(
            public_key.public_bytes(encoding=Encoding.Raw, format=PublicFormat.Raw)
        )
        private_key_b64 = self._b64(
            private_key.private_bytes(
                encoding=Encoding.Raw,
                format=PrivateFormat.Raw,
                encryption_algorithm=NoEncryption(),
            )
        )

        # Create membership payload for self-signing
        now = datetime.now(timezone.utc)
        membership_payload = {
            "org_id": org_id,
            "instance_id": instance_identity.instance_id,
            "instance_public_key": instance_identity.public_key_b64,
            "environment_role": environment_role,
            "environment_name": environment_name,
            "enrolled_at": now.isoformat(),
            "enrolled_by_instance_id": instance_identity.instance_id,  # Self-enrolled
        }

        # Sign membership with org private key
        signature = private_key.sign(self._canonical_json(membership_payload))
        membership_signature = self._b64(signature)

        # Create organization record
        org = OrganizationIdentity(
            org_id=org_id,
            display_name=display_name or org_id,
            domain=domain,
            domain_verified=False,
            public_key_b64=public_key_b64,
            private_key_b64=private_key_b64,  # Only root has this
            is_root_instance=True,
            root_instance_id=instance_identity.instance_id,
            our_instance_id=instance_identity.instance_id,
            our_env_role=environment_role,
            our_env_name=environment_name,
            our_membership_signature=membership_signature,
            enrolled_at=now,
            enrolled_by_instance_id=instance_identity.instance_id,
        )

        self.db.add(org)
        self.db.flush()  # Get org.id for the enrollment FK

        # Create self-enrollment record with correct column names
        enrollment = EnvironmentEnrollment(
            organization_id=org.id,
            instance_id=instance_identity.instance_id,
            instance_public_key=instance_identity.public_key_b64,
            environment_role=environment_role,
            environment_name=environment_name,
            enrollment_method="self",
            is_active=True,
            membership_signature=membership_signature,
        )
        self.db.add(enrollment)

        try:
            self.db.commit()
            logger.info(f"Initialized organization '{org_id}' on instance {instance_identity.instance_id}")
            return True, org, None
        except Exception as e:
            self.db.rollback()
            logger.error(f"Failed to initialize organization: {e}")
            return False, None, str(e)

    def get_organization(self) -> Optional[OrganizationIdentity]:
        """Get the current organization identity, if any."""
        return self.db.query(OrganizationIdentity).first()

    def is_organization_member(self) -> bool:
        """Check if this instance is a member of an organization."""
        org = self.get_organization()
        return org is not None and org.our_membership_signature is not None

    def is_organization_root(self) -> bool:
        """Check if this instance is the root (has org private key)."""
        org = self.get_organization()
        return org is not None and org.is_root_instance and org.private_key_b64 is not None

    # -------------------------------------------------------------------------
    # Enrollment Token Management (Root Instance Only)
    # -------------------------------------------------------------------------

    def create_enrollment_token(
        self,
        intended_role: str,
        intended_name: Optional[str] = None,
        expires_in_hours: int = 24,
        created_by_user_id: Optional[int] = None,
        max_uses: int = 1,
    ) -> Tuple[bool, Optional[str], Optional[str]]:
        """
        Generate an enrollment token for a new environment.

        Only callable on root instance.

        Args:
            intended_role: Role for the enrolling instance (development, staging, etc.)
            intended_name: Optional name hint for the environment
            expires_in_hours: Token validity period
            created_by_user_id: User who created the token (for audit)
            max_uses: Number of times token can be used (default 1)

        Returns:
            Tuple of (success, token_string, error_message)
        """
        org = self.get_organization()
        if not org:
            return False, None, "No organization initialized"
        if not org.is_root_instance:
            return False, None, "Only root instance can create enrollment tokens"

        # Generate cryptographically secure token
        token_bytes = secrets.token_bytes(self.TOKEN_BYTES)
        token_string = self.TOKEN_PREFIX + base64.urlsafe_b64encode(token_bytes).decode("ascii").rstrip("=")
        token_hash = hashlib.sha256(token_string.encode("utf-8")).hexdigest()

        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(hours=expires_in_hours)

        # Extract token prefix for identification (e.g., "lf_enroll_ab")
        # Column is 16 chars max, TOKEN_PREFIX is 10, so 6 more chars
        token_prefix = token_string[:16]

        token = EnrollmentToken(
            organization_id=org.id,
            token_hash=token_hash,
            token_prefix=token_prefix,
            environment_role=intended_role,
            environment_name=intended_name,
            expires_at=expires_at,
            max_uses=max_uses,
            uses_count=0,
            is_revoked=False,
        )

        self.db.add(token)

        try:
            self.db.commit()
            logger.info(f"Created enrollment token for role '{intended_role}', expires {expires_at}")
            return True, token_string, None
        except Exception as e:
            self.db.rollback()
            logger.error(f"Failed to create enrollment token: {e}")
            return False, None, str(e)

    def list_enrollment_tokens(self, include_expired: bool = False) -> List[EnrollmentToken]:
        """List enrollment tokens (root only)."""
        org = self.get_organization()
        if not org or not org.is_root_instance:
            return []

        query = self.db.query(EnrollmentToken).filter(
            EnrollmentToken.organization_id == org.id,
            EnrollmentToken.is_revoked == False,
        )

        if not include_expired:
            query = query.filter(EnrollmentToken.expires_at > datetime.now(timezone.utc))

        return query.all()

    def revoke_enrollment_token(self, token_id: int, revoked_by_user_id: Optional[int] = None) -> bool:
        """Revoke an enrollment token."""
        org = self.get_organization()
        if not org or not org.is_root_instance:
            return False

        token = self.db.query(EnrollmentToken).filter(
            EnrollmentToken.id == token_id,
            EnrollmentToken.organization_id == org.id,
        ).first()

        if not token:
            return False

        token.is_revoked = True
        token.revoked_at = datetime.now(timezone.utc)
        token.revoked_by_user_id = revoked_by_user_id

        self.db.commit()
        logger.info(f"Revoked enrollment token {token_id}")
        return True

    def _validate_enrollment_token(self, token_string: str) -> Tuple[bool, Optional[EnrollmentToken], Optional[str]]:
        """Validate an enrollment token."""
        if not token_string.startswith(self.TOKEN_PREFIX):
            return False, None, "Invalid token format"

        token_hash = hashlib.sha256(token_string.encode("utf-8")).hexdigest()

        org = self.get_organization()
        if not org:
            return False, None, "No organization on this instance"

        token = self.db.query(EnrollmentToken).filter(
            EnrollmentToken.token_hash == token_hash,
            EnrollmentToken.organization_id == org.id,
        ).first()

        if not token:
            return False, None, "Token not found"

        if token.is_revoked:
            return False, None, "Token has been revoked"

        now = datetime.now(timezone.utc)
        if token.expires_at < now:
            return False, None, "Token has expired"

        if token.uses_count >= token.max_uses:
            return False, None, "Token has reached maximum uses"

        return True, token, None

    # -------------------------------------------------------------------------
    # Enrollment Process
    # -------------------------------------------------------------------------

    def process_enrollment_request(
        self,
        requesting_instance_id: str,
        requesting_public_key_b64: str,
        token_string: str,
        requested_name: Optional[str] = None,
    ) -> EnrollmentResult:
        """
        Process an enrollment request from another instance (root only).

        Validates the token, creates membership certificate, and records enrollment.

        Args:
            requesting_instance_id: Instance ID of the requesting environment
            requesting_public_key_b64: Public key of the requesting instance
            token_string: Enrollment token provided by requesting instance
            requested_name: Optional name override from requesting instance

        Returns:
            EnrollmentResult with membership or error
        """
        org = self.get_organization()
        if not org:
            return EnrollmentResult(False, None, "No organization initialized", [])
        if not org.is_root_instance:
            return EnrollmentResult(False, None, "Only root can process enrollment", [])

        # Validate token
        valid, token, error = self._validate_enrollment_token(token_string)
        if not valid:
            return EnrollmentResult(False, None, error, [])

        # Check if already enrolled
        existing = self.db.query(EnvironmentEnrollment).filter(
            EnvironmentEnrollment.instance_id == requesting_instance_id,
            EnvironmentEnrollment.organization_id == org.id,
            EnvironmentEnrollment.is_active == True,
        ).first()

        if existing:
            return EnrollmentResult(False, None, "Instance already enrolled", [])

        # Create membership payload
        now = datetime.now(timezone.utc)
        our_instance = self._platform_service.ensure_instance_identity()

        environment_name = requested_name or token.environment_name or f"{token.environment_role.title()} Environment"

        membership_payload = {
            "org_id": org.org_id,
            "instance_id": requesting_instance_id,
            "instance_public_key": requesting_public_key_b64,
            "environment_role": token.environment_role,
            "environment_name": environment_name,
            "enrolled_at": now.isoformat(),
            "enrolled_by_instance_id": our_instance.instance_id,
        }

        # Sign membership with org private key
        private_key = self._load_private_key(org.private_key_b64)
        signature = private_key.sign(self._canonical_json(membership_payload))
        signature_b64 = self._b64(signature)

        # Record enrollment
        enrollment = EnvironmentEnrollment(
            organization_id=org.id,
            instance_id=requesting_instance_id,
            instance_public_key=requesting_public_key_b64,
            environment_role=token.environment_role,
            environment_name=environment_name,
            enrollment_method="token",
            token_id=token.id,
            is_active=True,
            membership_signature=signature_b64,
        )

        # Increment token use count
        token.uses_count += 1

        self.db.add(enrollment)

        try:
            self.db.commit()
        except Exception as e:
            self.db.rollback()
            logger.error(f"Failed to record enrollment: {e}")
            return EnrollmentResult(False, None, str(e), [])

        # Create/update FederatedPeer for the newly enrolled environment on root's side
        self._create_peer_for_enrolled_environment(
            org_id=org.org_id,
            instance_id=requesting_instance_id,
            public_key=requesting_public_key_b64,
            environment_role=token.environment_role,
            environment_name=environment_name,
            membership_signature=signature_b64,
        )

        # Build membership object
        membership = OrganizationMembership(
            org_id=org.org_id,
            org_public_key_b64=org.public_key_b64,
            instance_id=requesting_instance_id,
            instance_public_key_b64=requesting_public_key_b64,
            environment_role=token.environment_role,
            environment_name=environment_name,
            enrolled_at=now,
            enrolled_by_instance_id=our_instance.instance_id,
            signature_b64=signature_b64,
        )

        # Get list of linked environments for the new member
        linked = self._get_linked_environments_for_member(requesting_instance_id)

        logger.info(f"Enrolled instance {requesting_instance_id} as {token.environment_role}")
        return EnrollmentResult(True, membership, None, linked)

    def enroll_with_token(
        self,
        prod_base_url: str,
        token_string: str,
        environment_name: Optional[str] = None,
        timeout: float = 30.0,
    ) -> EnrollmentResult:
        """
        Enroll this instance into an organization using a token.

        Contacts the root instance, validates token, receives membership certificate.

        Args:
            prod_base_url: Base URL of the root instance
            token_string: Enrollment token received out-of-band
            environment_name: Optional name for this environment
            timeout: HTTP timeout

        Returns:
            EnrollmentResult with membership or error
        """
        import urllib.request
        import urllib.error

        # Check if already enrolled
        existing = self.get_organization()
        if existing and existing.our_membership_signature:
            return EnrollmentResult(False, None, "Already enrolled in an organization", [])

        # Get our instance identity
        instance_identity = self._platform_service.ensure_instance_identity()

        # Build enrollment request
        request_payload = {
            "instance_id": instance_identity.instance_id,
            "public_key": instance_identity.public_key_b64,
            "token": token_string,
            "requested_name": environment_name,
        }

        # Call enrollment endpoint on root
        url = f"{prod_base_url.rstrip('/')}/api/federation/v1/org/enroll"

        try:
            data = json.dumps(request_payload).encode("utf-8")
            req = urllib.request.Request(
                url=url,
                method="POST",
                data=data,
                headers={"Content-Type": "application/json"},
            )

            with urllib.request.urlopen(req, timeout=timeout) as resp:
                response = json.loads(resp.read().decode("utf-8"))

                if not response.get("success"):
                    return EnrollmentResult(False, None, response.get("error", "Unknown error"), [])

                # Store membership
                membership_data = response.get("membership", {})
                linked_envs = response.get("linked_environments", [])

                return self._store_membership(membership_data, linked_envs)

        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace") if e.fp else ""
            try:
                error_data = json.loads(body)
                return EnrollmentResult(False, None, error_data.get("error", str(e)), [])
            except json.JSONDecodeError:
                return EnrollmentResult(False, None, f"HTTP {e.code}: {body[:200]}", [])
        except urllib.error.URLError as e:
            return EnrollmentResult(False, None, f"Connection error: {e}", [])
        except Exception as e:
            logger.error(f"Enrollment error: {e}", exc_info=True)
            return EnrollmentResult(False, None, str(e), [])

    def _store_membership(
        self,
        membership_data: Dict[str, Any],
        linked_environments: List[Dict[str, Any]],
    ) -> EnrollmentResult:
        """Store membership certificate received from root instance."""
        try:
            org_id = membership_data["org_id"]
            org_public_key_b64 = membership_data["org_public_key"]
            environment_role = membership_data["environment_role"]
            environment_name = membership_data["environment_name"]
            signature_b64 = membership_data["signature"]
            enrolled_at = datetime.fromisoformat(membership_data["enrolled_at"].replace("Z", "+00:00"))
            enrolled_by = membership_data["enrolled_by_instance_id"]

            instance_identity = self._platform_service.ensure_instance_identity()

            # Verify the signature
            membership_payload = {
                "org_id": org_id,
                "instance_id": instance_identity.instance_id,
                "instance_public_key": instance_identity.public_key_b64,
                "environment_role": environment_role,
                "environment_name": environment_name,
                "enrolled_at": enrolled_at.isoformat(),
                "enrolled_by_instance_id": enrolled_by,
            }

            public_key = Ed25519PublicKey.from_public_bytes(self._b64decode(org_public_key_b64))
            signature_bytes = self._b64decode(signature_b64)

            try:
                public_key.verify(signature_bytes, self._canonical_json(membership_payload))
            except InvalidSignature:
                return EnrollmentResult(False, None, "Invalid membership signature from root", [])

            # Check for existing org record
            existing_org = self.db.query(OrganizationIdentity).first()
            if existing_org:
                # Update existing record
                existing_org.org_id = org_id
                existing_org.public_key_b64 = org_public_key_b64
                existing_org.is_root_instance = False
                existing_org.private_key_b64 = None  # Not root
                existing_org.our_instance_id = instance_identity.instance_id
                existing_org.our_env_role = environment_role
                existing_org.our_env_name = environment_name
                existing_org.our_membership_signature = signature_b64
                existing_org.enrolled_at = enrolled_at
                existing_org.enrolled_by_instance_id = enrolled_by
                org = existing_org
            else:
                # Create new org record
                org = OrganizationIdentity(
                    org_id=org_id,
                    public_key_b64=org_public_key_b64,
                    private_key_b64=None,  # Not root
                    is_root_instance=False,
                    root_instance_id=enrolled_by,  # Root enrolled us
                    our_instance_id=instance_identity.instance_id,
                    our_env_role=environment_role,
                    our_env_name=environment_name,
                    our_membership_signature=signature_b64,
                    enrolled_at=enrolled_at,
                    enrolled_by_instance_id=enrolled_by,
                )
                self.db.add(org)

            self.db.commit()

            # Store linked environment info as FederatedPeers
            self._store_linked_environments(org_id, org_public_key_b64, linked_environments)

            membership = OrganizationMembership(
                org_id=org_id,
                org_public_key_b64=org_public_key_b64,
                instance_id=instance_identity.instance_id,
                instance_public_key_b64=instance_identity.public_key_b64,
                environment_role=environment_role,
                environment_name=environment_name,
                enrolled_at=enrolled_at,
                enrolled_by_instance_id=enrolled_by,
                signature_b64=signature_b64,
            )

            logger.info(f"Enrolled in organization '{org_id}' as {environment_role}")
            return EnrollmentResult(True, membership, None, linked_environments)

        except KeyError as e:
            return EnrollmentResult(False, None, f"Missing membership field: {e}", [])
        except Exception as e:
            self.db.rollback()
            logger.error(f"Failed to store membership: {e}", exc_info=True)
            return EnrollmentResult(False, None, str(e), [])

    def _create_peer_for_enrolled_environment(
        self,
        org_id: str,
        instance_id: str,
        public_key: str,
        environment_role: str,
        environment_name: str,
        membership_signature: str,
        base_url: Optional[str] = None,
    ) -> Optional[FederatedPeer]:
        """
        Create or update a FederatedPeer for a newly enrolled environment.

        Called on the ROOT instance when processing enrollment requests.
        This ensures the root has peer records for all linked environments.
        """
        now = datetime.now(timezone.utc)

        # Check if peer already exists
        peer = self.db.query(FederatedPeer).filter(
            FederatedPeer.instance_id == instance_id
        ).first()

        if peer:
            # Update existing peer with linked env info
            peer.is_linked_environment = True
            peer.linked_org_id = org_id
            peer.linked_env_role = environment_role
            peer.linked_env_name = environment_name
            peer.linked_env_verified_at = now
            peer.linked_org_signature = membership_signature
            peer.trust_level = "trusted"
            peer.linked_allow_agent_migration = True
            peer.linked_allow_data_sync = True
            peer.linked_allow_config_push = True
            peer.linked_allow_schema_compare = True
            if public_key:
                peer.public_key = public_key
            if base_url:
                peer.base_url = base_url
            peer.updated_at = now
        else:
            # Create new peer - note base_url may be None initially
            # It will be updated when the peer contacts us
            peer = FederatedPeer(
                instance_id=instance_id,
                base_url=base_url or f"https://{instance_id}.unknown",  # Placeholder
                public_key=public_key,
                display_name=environment_name,
                trust_level="trusted",
                is_linked_environment=True,
                linked_org_id=org_id,
                linked_env_role=environment_role,
                linked_env_name=environment_name,
                linked_env_verified_at=now,
                linked_org_signature=membership_signature,
                linked_allow_agent_migration=True,
                linked_allow_data_sync=True,
                linked_allow_config_push=True,
                linked_allow_schema_compare=True,
                added_by="organization_enrollment",
            )
            self.db.add(peer)

        try:
            self.db.commit()
            logger.info(f"Created/updated FederatedPeer for linked environment: {instance_id}")
            return peer
        except Exception as e:
            self.db.rollback()
            logger.error(f"Failed to create peer for enrolled environment: {e}")
            return None

    def _store_linked_environments(
        self,
        org_id: str,
        org_public_key_b64: str,
        linked_environments: List[Dict[str, Any]],
    ) -> None:
        """Store linked environment info as trusted FederatedPeers."""
        for env in linked_environments:
            instance_id = env.get("instance_id")
            if not instance_id:
                continue

            # Check if peer already exists
            peer = self.db.query(FederatedPeer).filter(
                FederatedPeer.instance_id == instance_id
            ).first()

            if peer:
                # Update existing peer with linked env info
                peer.is_linked_environment = True
                peer.linked_org_id = org_id
                peer.linked_env_role = env.get("role")
                peer.linked_env_name = env.get("name")
                peer.linked_env_verified_at = datetime.now(timezone.utc)
                peer.linked_org_signature = env.get("membership_signature")
                peer.trust_level = "trusted"  # Auto-trust linked environments
            else:
                # Create new peer
                peer = FederatedPeer(
                    instance_id=instance_id,
                    base_url=env.get("base_url"),
                    public_key=env.get("public_key"),
                    display_name=env.get("name"),
                    trust_level="trusted",
                    is_linked_environment=True,
                    linked_org_id=org_id,
                    linked_env_role=env.get("role"),
                    linked_env_name=env.get("name"),
                    linked_env_verified_at=datetime.now(timezone.utc),
                    linked_org_signature=env.get("membership_signature"),
                    linked_allow_agent_migration=True,
                    linked_allow_data_sync=True,
                    linked_allow_config_push=True,
                    linked_allow_schema_compare=True,
                )
                self.db.add(peer)

        self.db.commit()

    def _get_linked_environments_for_member(self, exclude_instance_id: str) -> List[Dict[str, Any]]:
        """Get list of linked environments to share with a newly enrolled member."""
        org = self.get_organization()
        if not org:
            return []

        enrollments = self.db.query(EnvironmentEnrollment).filter(
            EnvironmentEnrollment.organization_id == org.id,
            EnvironmentEnrollment.is_active == True,
            EnvironmentEnrollment.instance_id != exclude_instance_id,
        ).all()

        result = []
        for e in enrollments:
            # Try to find peer record for base_url
            peer = self.db.query(FederatedPeer).filter(
                FederatedPeer.instance_id == e.instance_id
            ).first()

            result.append({
                "instance_id": e.instance_id,
                "role": e.environment_role,
                "name": e.environment_name,
                "base_url": peer.base_url if peer else None,
                "public_key": e.instance_public_key,
                "membership_signature": e.membership_signature,
            })

        return result

    # -------------------------------------------------------------------------
    # Instance Card Organization Block
    # -------------------------------------------------------------------------

    def get_organization_block(self) -> Optional[Dict[str, Any]]:
        """
        Build the organization block for inclusion in Instance Cards.

        Returns None if not a member of any organization.
        """
        org = self.get_organization()
        if not org or not org.our_membership_signature:
            return None

        instance_identity = self._platform_service.ensure_instance_identity()

        block = {
            "org_id": org.org_id,
            "org_public_key": org.public_key_b64,
            "environment_role": org.our_env_role,
            "environment_name": org.our_env_name,
            "enrolled_at": org.enrolled_at.isoformat() if org.enrolled_at else None,
            "enrolled_by_instance": org.enrolled_by_instance_id,
            "org_signature": org.our_membership_signature,
        }

        # Include linked environments if root
        if org.is_root_instance:
            enrollments = self.db.query(EnvironmentEnrollment).filter(
                EnvironmentEnrollment.organization_id == org.id,
                EnvironmentEnrollment.is_active == True,
                EnvironmentEnrollment.instance_id != instance_identity.instance_id,
            ).all()

            block["linked_environments"] = [
                {
                    "instance_id": e.instance_id,
                    "role": e.environment_role,
                    "name": e.environment_name,
                }
                for e in enrollments
            ]

        return block

    # -------------------------------------------------------------------------
    # Verification
    # -------------------------------------------------------------------------

    def verify_organization_membership(
        self,
        instance_card: Dict[str, Any],
    ) -> Tuple[bool, Optional[str], Optional[str]]:
        """
        Verify an Instance Card's organization membership.

        Checks if the card contains valid organization membership that matches
        our organization (if we're a member).

        Args:
            instance_card: Instance Card with organization block

        Returns:
            Tuple of (is_linked, env_role, error_message)
            If linked: (True, "development", None)
            If not linked: (False, None, "reason")
        """
        org_block = instance_card.get("organization")
        if not org_block:
            return False, None, "No organization block in Instance Card"

        our_org = self.get_organization()
        if not our_org:
            return False, None, "We are not a member of any organization"

        # Check org_id matches
        card_org_id = org_block.get("org_id")
        if card_org_id != our_org.org_id:
            return False, None, f"Different organization: {card_org_id} vs {our_org.org_id}"

        # Verify signature
        org_public_key_b64 = org_block.get("org_public_key")
        if org_public_key_b64 != our_org.public_key_b64:
            return False, None, "Organization public key mismatch"

        # Reconstruct membership payload and verify signature
        try:
            membership_payload = {
                "org_id": org_block["org_id"],
                "instance_id": instance_card["instance_id"],
                "instance_public_key": instance_card["public_key"],
                "environment_role": org_block["environment_role"],
                "environment_name": org_block["environment_name"],
                "enrolled_at": org_block["enrolled_at"],
                "enrolled_by_instance_id": org_block["enrolled_by_instance"],
            }

            public_key = Ed25519PublicKey.from_public_bytes(
                self._b64decode(org_public_key_b64)
            )
            signature_bytes = self._b64decode(org_block["org_signature"])

            public_key.verify(signature_bytes, self._canonical_json(membership_payload))

            return True, org_block["environment_role"], None

        except InvalidSignature:
            return False, None, "Invalid organization signature"
        except KeyError as e:
            return False, None, f"Missing field in organization block: {e}"
        except Exception as e:
            return False, None, f"Verification error: {e}"

    def should_auto_trust(self, instance_card: Dict[str, Any]) -> Tuple[bool, Dict[str, bool]]:
        """
        Determine if an instance should be auto-trusted based on org membership.

        Returns:
            Tuple of (should_trust, permissions_dict)
        """
        is_linked, env_role, error = self.verify_organization_membership(instance_card)

        if not is_linked:
            return False, {}

        # Linked environments get elevated permissions
        permissions = {
            "allow_agent_migration": True,
            "allow_data_sync": True,
            "allow_config_push": True,
            "allow_schema_compare": True,
        }

        return True, permissions

    def update_peer_from_instance_card(
        self,
        instance_card: Dict[str, Any],
        auto_trust_if_linked: bool = True,
    ) -> Tuple[bool, Optional[FederatedPeer], Optional[str]]:
        """
        Update or create a FederatedPeer from an Instance Card.

        If the card contains valid organization membership for our org,
        and auto_trust_if_linked is True, the peer is auto-trusted.

        Args:
            instance_card: Instance Card with identity and optional org block
            auto_trust_if_linked: Whether to auto-trust linked environments

        Returns:
            Tuple of (updated, peer, error_message)
        """
        instance_id = instance_card.get("instance_id")
        if not instance_id:
            return False, None, "Instance Card missing instance_id"

        public_key = instance_card.get("public_key")
        base_url = instance_card.get("base_url")
        display_name = instance_card.get("display_name")

        # Check if this is a linked environment
        is_linked = False
        env_role = None
        env_name = None
        org_signature = None
        org_id = None

        if auto_trust_if_linked:
            is_linked, env_role, _ = self.verify_organization_membership(instance_card)
            if is_linked:
                org_block = instance_card.get("organization", {})
                env_name = org_block.get("environment_name")
                org_signature = org_block.get("org_signature")
                org_id = org_block.get("org_id")

        now = datetime.now(timezone.utc)

        # Find or create peer
        peer = self.db.query(FederatedPeer).filter(
            FederatedPeer.instance_id == instance_id
        ).first()

        if peer:
            # Update existing peer
            if base_url:
                peer.base_url = base_url
            if public_key:
                peer.public_key = public_key
            if display_name:
                peer.display_name = display_name
            peer.last_seen = now
            peer.updated_at = now

            if is_linked:
                peer.is_linked_environment = True
                peer.linked_org_id = org_id
                peer.linked_env_role = env_role
                peer.linked_env_name = env_name
                peer.linked_env_verified_at = now
                peer.linked_org_signature = org_signature
                peer.trust_level = "trusted"
                peer.linked_allow_agent_migration = True
                peer.linked_allow_data_sync = True
                peer.linked_allow_config_push = True
                peer.linked_allow_schema_compare = True
        else:
            # Create new peer
            peer = FederatedPeer(
                instance_id=instance_id,
                base_url=base_url or f"https://{instance_id}.unknown",
                public_key=public_key or "",
                display_name=display_name,
                trust_level="trusted" if is_linked else "unknown",
                is_linked_environment=is_linked,
                linked_org_id=org_id if is_linked else None,
                linked_env_role=env_role if is_linked else None,
                linked_env_name=env_name if is_linked else None,
                linked_env_verified_at=now if is_linked else None,
                linked_org_signature=org_signature if is_linked else None,
                linked_allow_agent_migration=is_linked,
                linked_allow_data_sync=is_linked,
                linked_allow_config_push=is_linked,
                linked_allow_schema_compare=is_linked,
                added_by="instance_card_discovery",
                last_seen=now,
            )
            self.db.add(peer)

        try:
            self.db.commit()
            action = "updated" if peer.id else "created"
            logger.info(f"FederatedPeer {action} from Instance Card: {instance_id}, linked={is_linked}")
            return True, peer, None
        except Exception as e:
            self.db.rollback()
            logger.error(f"Failed to update peer from Instance Card: {e}")
            return False, None, str(e)

    # -------------------------------------------------------------------------
    # Enrollment Management
    # -------------------------------------------------------------------------

    def list_enrolled_environments(self) -> List[Dict[str, Any]]:
        """List all enrolled environments (root only, or just self for others)."""
        org = self.get_organization()
        if not org:
            return []

        if org.is_root_instance:
            enrollments = self.db.query(EnvironmentEnrollment).filter(
                EnvironmentEnrollment.organization_id == org.id,
                EnvironmentEnrollment.is_active == True,
            ).all()

            return [
                {
                    "instance_id": e.instance_id,
                    "role": e.environment_role,
                    "name": e.environment_name,
                    "enrolled_at": e.enrolled_at.isoformat() if e.enrolled_at else None,
                    "enrollment_method": e.enrollment_method,
                    "is_current": e.instance_id == org.our_instance_id,
                }
                for e in enrollments
            ]
        else:
            # Non-root instances only know about themselves and cached peers
            return [
                {
                    "instance_id": org.our_instance_id,
                    "role": org.our_env_role,
                    "name": org.our_env_name,
                    "enrolled_at": org.enrolled_at.isoformat() if org.enrolled_at else None,
                    "enrollment_method": "token",
                    "is_current": True,
                }
            ]

    def revoke_environment(
        self,
        instance_id: str,
        revoked_by_user_id: Optional[int] = None,
    ) -> Tuple[bool, Optional[str]]:
        """Revoke an environment's enrollment (root only)."""
        org = self.get_organization()
        if not org or not org.is_root_instance:
            return False, "Only root instance can revoke environments"

        if instance_id == org.our_instance_id:
            return False, "Cannot revoke self"

        enrollment = self.db.query(EnvironmentEnrollment).filter(
            EnvironmentEnrollment.instance_id == instance_id,
            EnvironmentEnrollment.organization_id == org.id,
            EnvironmentEnrollment.is_active == True,
        ).first()

        if not enrollment:
            return False, "Environment not found"

        enrollment.is_active = False
        enrollment.revoked_at = datetime.now(timezone.utc)
        enrollment.revoked_by_user_id = revoked_by_user_id

        # Also update FederatedPeer if exists
        peer = self.db.query(FederatedPeer).filter(
            FederatedPeer.instance_id == instance_id
        ).first()

        if peer:
            peer.is_linked_environment = False
            peer.trust_level = "unknown"

        self.db.commit()

        logger.info(f"Revoked enrollment for instance {instance_id}")
        return True, None

    # -------------------------------------------------------------------------
    # Utilities
    # -------------------------------------------------------------------------

    def _validate_org_id(self, org_id: str) -> bool:
        """Validate organization ID format."""
        if not org_id or len(org_id) < 3 or len(org_id) > 64:
            return False
        return all(c.isalnum() or c == "-" for c in org_id)

    def _load_private_key(self, private_key_b64: str) -> Ed25519PrivateKey:
        raw = self._b64decode(private_key_b64)
        return Ed25519PrivateKey.from_private_bytes(raw)

    def _canonical_json(self, payload: Dict[str, Any]) -> bytes:
        from modules.federation.doc_signing import canonical_json
        return canonical_json(payload)

    def _b64(self, raw: bytes) -> str:
        from modules.federation.doc_signing import b64encode
        return b64encode(raw)

    def _b64decode(self, text: str) -> bytes:
        from modules.federation.doc_signing import b64decode
        return b64decode(text)
