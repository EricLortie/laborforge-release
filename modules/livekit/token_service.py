"""
LiveKit Token Service for LaborForge.

Generates JWT access tokens for LiveKit room access with:
- Room-specific grants
- Participant identity
- Multi-tenant room naming convention

Room Naming Convention:
    {ecosystem_slug}:{agent_slug}:{session_id}

    Examples:
    - admin:concierge:sess_abc123
    - laborforge:assistant:sess_def456
    - the-lofts:social-coordinator:sess_ghi789

SECURITY:
- Requires explicit LIVEKIT_API_KEY and LIVEKIT_API_SECRET configuration
- Fails loudly in production if credentials are missing or invalid
- Mock tokens are NOT generated in production
"""

import logging
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any

logger = logging.getLogger(__name__)


def _is_production() -> bool:
    """Check if running in production environment."""
    environment = os.environ.get("ENVIRONMENT", "").lower()
    if environment in ("production", "prod", "live"):
        return True

    # Check for common production indicators
    return any([
        os.environ.get("KUBERNETES_SERVICE_HOST"),  # K8s
        os.environ.get("GAE_APPLICATION"),          # Google App Engine
        os.environ.get("AWS_EXECUTION_ENV"),        # AWS Lambda
        os.environ.get("DYNO"),                     # Heroku
        os.environ.get("GCP_PROJECT"),              # GCP
    ])


def _validate_livekit_credentials(api_key: str, api_secret: str) -> None:
    """
    Validate LiveKit credentials format.

    Raises ValueError if credentials appear invalid.
    """
    # Check for obvious placeholder values
    placeholders = [
        "devkey", "testkey", "placeholder", "your-api-key", "xxx",
        "apikey", "api-key", "changeme", "example"
    ]

    if api_key.lower() in placeholders:
        raise ValueError(f"LiveKit API key appears to be a placeholder value: {api_key}")

    # Secret must be at least 32 characters for security
    if len(api_secret) < 32:
        raise ValueError(
            f"LiveKit API secret must be at least 32 characters (got {len(api_secret)}). "
            "Generate a secure secret: livekit-server generate-keys"
        )

    # Check for dev secret patterns
    dev_secret_patterns = ["devsecret", "testsecret", "placeholder", "changeme"]
    for pattern in dev_secret_patterns:
        if pattern in api_secret.lower():
            raise ValueError(
                f"LiveKit API secret contains development pattern '{pattern}'. "
                "Use a secure random secret in production."
            )


class LiveKitTokenService:
    """
    Service for generating LiveKit access tokens.

    Tokens are JWTs that authorize participants to join specific rooms
    with configured permissions (publish, subscribe, data channels).

    SECURITY:
    - Requires explicit credentials in production
    - Validates credential format
    - No mock tokens in production
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        api_secret: Optional[str] = None,
    ):
        """
        Initialize the token service.

        Args:
            api_key: LiveKit API key (defaults to LIVEKIT_API_KEY env var)
            api_secret: LiveKit API secret (defaults to LIVEKIT_API_SECRET env var)

        Raises:
            ValueError: If credentials are missing or invalid in production
        """
        self.api_key = api_key or os.getenv("LIVEKIT_API_KEY")
        self.api_secret = api_secret or os.getenv("LIVEKIT_API_SECRET")
        self._is_production = _is_production()

        # Validate credentials
        if self._is_production:
            if not self.api_key or not self.api_secret:
                raise ValueError(
                    "SECURITY ERROR: LIVEKIT_API_KEY and LIVEKIT_API_SECRET "
                    "must be set in production. Voice services are disabled."
                )
            _validate_livekit_credentials(self.api_key, self.api_secret)
            logger.info("LiveKit token service initialized with production credentials")
        else:
            # Development mode - use defaults but warn
            if not self.api_key:
                self.api_key = "devkey"
                logger.warning(
                    "LiveKit API key not configured, using 'devkey'. "
                    "Set LIVEKIT_API_KEY for production."
                )
            if not self.api_secret:
                self.api_secret = "development-secret-key-min-32-chars!"
                logger.warning(
                    "LiveKit API secret not configured, using development default. "
                    "Set LIVEKIT_API_SECRET for production."
                )

    def generate_room_name(
        self,
        ecosystem_slug: str,
        agent_slug: str,
        session_id: Optional[str] = None,
    ) -> str:
        """
        Generate a room name following the multi-tenant convention.

        Args:
            ecosystem_slug: Ecosystem identifier
            agent_slug: Agent identifier
            session_id: Optional session ID (generated if not provided)

        Returns:
            Room name in format: {ecosystem_slug}:{agent_slug}:{session_id}
        """
        if not session_id:
            session_id = f"sess_{secrets.token_urlsafe(16)}"

        return f"{ecosystem_slug}:{agent_slug}:{session_id}"

    def parse_room_name(self, room_name: str) -> Dict[str, str]:
        """
        Parse a room name to extract ecosystem, agent, and session info.

        Args:
            room_name: Room name to parse

        Returns:
            Dict with ecosystem_slug, agent_slug, session_id
        """
        parts = room_name.split(":")
        if len(parts) >= 3:
            return {
                "ecosystem_slug": parts[0],
                "agent_slug": parts[1],
                "session_id": ":".join(parts[2:]),  # Handle session IDs with colons
            }
        elif len(parts) == 2:
            return {
                "ecosystem_slug": parts[0],
                "agent_slug": parts[1],
                "session_id": "",
            }
        else:
            return {
                "ecosystem_slug": "",
                "agent_slug": "",
                "session_id": room_name,
            }

    def create_participant_token(
        self,
        room_name: str,
        participant_identity: str,
        participant_name: Optional[str] = None,
        ttl: timedelta = timedelta(hours=1),
        can_publish: bool = True,
        can_subscribe: bool = True,
        can_publish_data: bool = True,
        metadata: Optional[str] = None,
    ) -> str:
        """
        Create a JWT access token for a participant to join a room.

        Args:
            room_name: Name of the room to join
            participant_identity: Unique identifier for this participant
            participant_name: Display name for the participant
            ttl: Token time-to-live (default: 1 hour)
            can_publish: Allow publishing audio/video tracks
            can_subscribe: Allow subscribing to other participants
            can_publish_data: Allow sending data messages
            metadata: Optional JSON metadata to attach to participant

        Returns:
            JWT access token string
        """
        try:
            from livekit import api

            # The current livekit-api SDK uses chainable ``with_*`` methods
            # to attach claims. The legacy attribute-assignment pattern
            # (``token.identity = ...``, ``token.video_grants = ...``,
            # ``token.ttl = ...``) silently no-ops, producing tokens with
            # only the default ``iss``/``nbf``/``exp`` claims and NO
            # ``video`` grant — LiveKit then rejects connect() with
            # ``401 Unauthorized — no permissions to access the room``.
            video_grants = api.VideoGrants(
                room=room_name,
                room_join=True,
                can_publish=can_publish,
                can_subscribe=can_subscribe,
                can_publish_data=can_publish_data,
            )

            token = (
                api.AccessToken(api_key=self.api_key, api_secret=self.api_secret)
                .with_identity(participant_identity)
                .with_grants(video_grants)
                .with_ttl(ttl)
            )
            if participant_name:
                token = token.with_name(participant_name)
            if metadata:
                token = token.with_metadata(metadata)

            jwt_token = token.to_jwt()
            logger.debug(
                "Created LiveKit token for %s in room %s",
                participant_identity, room_name,
            )
            return jwt_token

        except ImportError as e:
            # In production, we MUST have the livekit package
            if self._is_production:
                logger.error(
                    "CRITICAL: livekit package not installed in production. "
                    "Voice services are unavailable."
                )
                raise RuntimeError(
                    "LiveKit package not installed. Voice services require "
                    "the livekit package. Install with: pip install livekit"
                ) from e

            # Development only - create mock token with warning
            logger.warning(
                "livekit package not installed, using mock token. "
                "This is ONLY acceptable in development."
            )
            return self._create_mock_token(
                room_name, participant_identity, participant_name, ttl
            )
        except Exception as e:
            logger.error(f"Error creating LiveKit token: {e}")
            raise

    def _create_mock_token(
        self,
        room_name: str,
        participant_identity: str,
        participant_name: Optional[str],
        ttl: timedelta,
    ) -> str:
        """
        Create a mock token for development when livekit SDK is not available.

        SECURITY: This is NOT cryptographically secure and should NEVER be
        used in production. The token can be forged by anyone.

        Raises:
            RuntimeError: If called in production environment
        """
        if self._is_production:
            raise RuntimeError(
                "SECURITY ERROR: Mock tokens cannot be generated in production. "
                "Install the livekit package: pip install livekit"
            )

        import base64
        import json

        logger.warning(
            "=" * 50 + "\n"
            "DEVELOPMENT MODE: Generating mock LiveKit token.\n"
            "This token is NOT cryptographically signed!\n"
            "DO NOT use in production.\n"
            "=" * 50
        )

        # Create a mock JWT-like structure
        header = {"alg": "HS256", "typ": "JWT", "mock": True}
        payload = {
            "iss": self.api_key,
            "sub": participant_identity,
            "name": participant_name or participant_identity,
            "video": {
                "room": room_name,
                "roomJoin": True,
                "canPublish": True,
                "canSubscribe": True,
            },
            "exp": int((datetime.now(timezone.utc) + ttl).timestamp()),
            "iat": int(datetime.now(timezone.utc).timestamp()),
            "_warning": "MOCK TOKEN - NOT FOR PRODUCTION",
        }

        # Base64 encode (not cryptographically secure - dev only)
        header_b64 = base64.urlsafe_b64encode(
            json.dumps(header).encode()
        ).decode().rstrip("=")
        payload_b64 = base64.urlsafe_b64encode(
            json.dumps(payload).encode()
        ).decode().rstrip("=")
        sig = "mock_signature_not_secure"

        return f"{header_b64}.{payload_b64}.{sig}"

    def get_livekit_url(self) -> str:
        """
        Get the LiveKit server URL for client connections.

        Returns the external URL for browser clients (via nginx proxy).
        """
        return os.getenv("LIVEKIT_EXTERNAL_URL", "wss://laborforge.localhost/livekit")

    def get_internal_url(self) -> str:
        """
        Get the internal LiveKit server URL for server-to-server connections.
        """
        return os.getenv("LIVEKIT_URL", "ws://livekit:7880")
