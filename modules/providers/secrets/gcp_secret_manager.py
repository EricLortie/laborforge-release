"""
GCP Secret Manager Provider

Google Cloud Secret Manager backend for LaborForge secrets storage.
Provides persistent, secure secrets storage that survives database resets
and VM instance changes.

Features:
- Automatic encryption at rest (Google-managed or customer-managed keys)
- IAM-based access control
- Secret versioning and rotation
- Cross-region replication
- Audit logging via Cloud Audit Logs

Configuration:
    {
        "project_id": "my-gcp-project",  # Required (or from GOOGLE_CLOUD_PROJECT env)
        "credentials_path": "/path/to/service-account.json",  # Optional
        "prefix": "laborforge",  # Secret name prefix (default: "laborforge")
        "labels": {"env": "production"},  # Labels applied to all secrets
        "replication": "automatic"  # or {"user_managed": {"replicas": [{"location": "us-central1"}]}}
    }

Secret Naming Convention:
    projects/{project}/secrets/{prefix}-eco{ecosystem_id}-{key_with_dashes}

    Example: projects/my-project/secrets/laborforge-eco1-api-openai-api_key
"""

import logging
import os
import re
import time
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone

from .base import BaseSecretsProvider, SecretMetadata

logger = logging.getLogger(__name__)

# GCP Secret Manager has naming restrictions
SECRET_NAME_PATTERN = re.compile(r'^[a-zA-Z][a-zA-Z0-9_-]*$')
MAX_SECRET_NAME_LENGTH = 255


class GCPSecretManagerProvider(BaseSecretsProvider):
    """
    Google Cloud Secret Manager secrets provider.

    This provider stores secrets in GCP Secret Manager, providing:
    - Persistence across database resets and VM instances
    - Enterprise-grade encryption and access control
    - Native integration with GCP infrastructure
    - Automatic replication and high availability

    Authentication (in order of precedence):
    1. Explicit credentials_path in provider_config
    2. GOOGLE_APPLICATION_CREDENTIALS environment variable
    3. Default service account (when running on GCP)

    Configuration example:
        {
            "project_id": "laborforge-prod",
            "prefix": "laborforge",
            "labels": {"env": "production", "app": "laborforge"}
        }
    """

    def __init__(self, ecosystem_id: int, provider_config: Dict[str, Any]):
        self._client = None
        self._project_id = None
        self._prefix = None
        self._labels = {}
        self._replication_policy = None
        super().__init__(ecosystem_id, provider_config)

    def _initialize_client(self):
        """Initialize GCP Secret Manager client."""
        try:
            from google.cloud import secretmanager
            from google.api_core import exceptions as gcp_exceptions
        except ImportError:
            raise ImportError(
                "google-cloud-secret-manager package is required. "
                "Install with: pip install google-cloud-secret-manager"
            )

        # Store exceptions module for later use
        self._gcp_exceptions = gcp_exceptions

        # Get project ID
        self._project_id = (
            self.provider_config.get("project_id") or
            os.environ.get("GOOGLE_CLOUD_PROJECT") or
            os.environ.get("GCP_PROJECT_ID") or
            os.environ.get("GCLOUD_PROJECT")
        )

        if not self._project_id:
            raise ValueError(
                "GCP project_id is required. Set via provider_config['project_id'], "
                "GOOGLE_CLOUD_PROJECT, or GCP_PROJECT_ID environment variable."
            )

        # Configuration
        self._prefix = self.provider_config.get("prefix", "laborforge")
        self._labels = self.provider_config.get("labels", {})
        self._labels["managed_by"] = "laborforge"
        self._labels["ecosystem_id"] = str(self.ecosystem_id)

        # Replication policy
        replication_config = self.provider_config.get("replication", "automatic")
        if replication_config == "automatic":
            self._replication_policy = {"automatic": {}}
        elif isinstance(replication_config, dict):
            self._replication_policy = replication_config
        else:
            self._replication_policy = {"automatic": {}}

        # Initialize client
        credentials_path = self.provider_config.get("credentials_path")
        if credentials_path:
            os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = credentials_path

        self._client = secretmanager.SecretManagerServiceClient()

        logger.info(
            f"GCPSecretManagerProvider initialized for ecosystem {self.ecosystem_id} "
            f"(project={self._project_id}, prefix={self._prefix})"
        )

    def _sanitize_key_for_gcp(self, key: str) -> str:
        """
        Convert a LaborForge secret key to a valid GCP secret name.

        LaborForge key: "api:openai:api_key"
        GCP name: "laborforge-eco1-api-openai-api_key"
        """
        # Replace colons with dashes
        sanitized = key.replace(":", "-")
        # Replace any other invalid characters
        sanitized = re.sub(r'[^a-zA-Z0-9_-]', '_', sanitized)
        # Ensure it starts with a letter
        if sanitized and not sanitized[0].isalpha():
            sanitized = "s" + sanitized
        # Build full name
        full_name = f"{self._prefix}-eco{self.ecosystem_id}-{sanitized}"
        # Truncate if too long
        if len(full_name) > MAX_SECRET_NAME_LENGTH:
            full_name = full_name[:MAX_SECRET_NAME_LENGTH]
        return full_name

    def _key_from_gcp_name(self, gcp_name: str) -> Optional[str]:
        """
        Convert a GCP secret name back to a LaborForge key.

        GCP name: "laborforge-eco1-api-openai-api_key"
        LaborForge key: "api:openai:api_key"
        """
        prefix = f"{self._prefix}-eco{self.ecosystem_id}-"
        if not gcp_name.startswith(prefix):
            return None
        key_part = gcp_name[len(prefix):]
        # Convert dashes back to colons (approximate - may not be perfect)
        # This is lossy but works for standard key patterns
        parts = key_part.split("-")
        if len(parts) >= 2:
            # Assume format like "api-openai-api_key" -> "api:openai:api_key"
            return ":".join(parts)
        return key_part

    def _get_secret_path(self, gcp_name: str) -> str:
        """Get the full resource path for a secret."""
        return f"projects/{self._project_id}/secrets/{gcp_name}"

    def _get_version_path(self, gcp_name: str, version: str = "latest") -> str:
        """Get the full resource path for a secret version."""
        return f"projects/{self._project_id}/secrets/{gcp_name}/versions/{version}"

    def store_secret(
        self,
        key: str,
        value: str,
        metadata: Optional[Dict[str, Any]] = None,
        expires_at: Optional[datetime] = None,
        created_by_user_id: Optional[int] = None
    ) -> bool:
        """Store a secret in GCP Secret Manager."""
        gcp_name = self._sanitize_key_for_gcp(key)

        try:
            # Prepare labels
            labels = dict(self._labels)
            if metadata:
                # Add metadata as labels (GCP labels have restrictions)
                for k, v in metadata.items():
                    if isinstance(v, (str, int, bool)):
                        label_key = re.sub(r'[^a-z0-9_-]', '_', str(k).lower())[:63]
                        label_val = re.sub(r'[^a-z0-9_-]', '_', str(v).lower())[:63]
                        if label_key and label_val:
                            labels[label_key] = label_val

            if created_by_user_id:
                labels["created_by_user_id"] = str(created_by_user_id)

            if expires_at:
                labels["expires_at"] = expires_at.isoformat()

            # Check if secret exists
            secret_path = self._get_secret_path(gcp_name)

            try:
                existing = self._client.get_secret(request={"name": secret_path})
                # Secret exists - add a new version
                self._client.add_secret_version(
                    request={
                        "parent": secret_path,
                        "payload": {"data": value.encode("utf-8")}
                    }
                )

                # Update labels if needed
                if labels != existing.labels:
                    existing.labels.update(labels)
                    self._client.update_secret(
                        request={
                            "secret": existing,
                            "update_mask": {"paths": ["labels"]}
                        }
                    )

                logger.info(f"Secret updated in GCP: {gcp_name}")

            except self._gcp_exceptions.NotFound:
                # Secret doesn't exist - create it
                parent = f"projects/{self._project_id}"

                secret = {
                    "replication": self._replication_policy,
                    "labels": labels
                }

                self._client.create_secret(
                    request={
                        "parent": parent,
                        "secret_id": gcp_name,
                        "secret": secret
                    }
                )

                # Add the secret value as first version
                self._client.add_secret_version(
                    request={
                        "parent": self._get_secret_path(gcp_name),
                        "payload": {"data": value.encode("utf-8")}
                    }
                )

                logger.info(f"Secret created in GCP: {gcp_name}")

            return True

        except Exception as e:
            logger.error(f"Failed to store secret {key} in GCP: {e}")
            return False

    def get_secret(self, key: str, version: Optional[int] = None) -> Optional[str]:
        """Retrieve a secret from GCP Secret Manager."""
        gcp_name = self._sanitize_key_for_gcp(key)
        version_str = str(version) if version else "latest"

        try:
            version_path = self._get_version_path(gcp_name, version_str)
            response = self._client.access_secret_version(
                request={"name": version_path}
            )

            # Check expiration from labels
            secret_path = self._get_secret_path(gcp_name)
            secret = self._client.get_secret(request={"name": secret_path})
            expires_at_str = secret.labels.get("expires_at")
            if expires_at_str:
                try:
                    expires_at = datetime.fromisoformat(expires_at_str)
                    if datetime.now(timezone.utc) > expires_at:
                        logger.warning(f"Secret {key} has expired")
                        return None
                except ValueError:
                    pass

            return response.payload.data.decode("utf-8")

        except self._gcp_exceptions.NotFound:
            logger.debug(f"Secret not found in GCP: {gcp_name}")
            return None
        except Exception as e:
            logger.error(f"Failed to get secret {key} from GCP: {e}")
            return None

    def delete_secret(self, key: str) -> bool:
        """Delete a secret from GCP Secret Manager."""
        gcp_name = self._sanitize_key_for_gcp(key)

        try:
            secret_path = self._get_secret_path(gcp_name)
            self._client.delete_secret(request={"name": secret_path})
            logger.info(f"Secret deleted from GCP: {gcp_name}")
            return True

        except self._gcp_exceptions.NotFound:
            logger.debug(f"Secret not found for deletion: {gcp_name}")
            return True  # Already deleted
        except Exception as e:
            logger.error(f"Failed to delete secret {key} from GCP: {e}")
            return False

    def list_secrets(
        self,
        prefix: Optional[str] = None,
        include_metadata: bool = False
    ) -> List[Dict[str, Any]]:
        """List secrets for this ecosystem."""
        try:
            parent = f"projects/{self._project_id}"

            # Build filter for this ecosystem
            ecosystem_prefix = f"{self._prefix}-eco{self.ecosystem_id}-"
            filter_str = f'labels.ecosystem_id="{self.ecosystem_id}"'

            request = {
                "parent": parent,
                "filter": filter_str
            }

            results = []
            for secret in self._client.list_secrets(request=request):
                # Extract secret name from full path
                gcp_name = secret.name.split("/")[-1]

                # Skip if doesn't match our prefix
                if not gcp_name.startswith(ecosystem_prefix):
                    continue

                # Apply additional prefix filter if specified
                lf_key = self._key_from_gcp_name(gcp_name)
                if prefix and lf_key and not lf_key.startswith(prefix):
                    continue

                info = {
                    "key": lf_key or gcp_name,
                    "gcp_name": gcp_name,
                    "created_at": secret.create_time.isoformat() if secret.create_time else None,
                }

                if include_metadata:
                    info["labels"] = dict(secret.labels)
                    info["replication"] = str(secret.replication)

                    # Get version info
                    try:
                        versions = list(self._client.list_secret_versions(
                            request={"parent": secret.name, "filter": "state:ENABLED"}
                        ))
                        info["version"] = len(versions)
                        if versions:
                            latest = max(versions, key=lambda v: v.create_time)
                            info["updated_at"] = latest.create_time.isoformat()
                    except Exception:
                        info["version"] = 1

                results.append(info)

            return results

        except Exception as e:
            logger.error(f"Failed to list secrets from GCP: {e}")
            return []

    def rotate_secret(
        self,
        key: str,
        new_value: str,
        created_by_user_id: Optional[int] = None
    ) -> bool:
        """Rotate a secret by adding a new version."""
        gcp_name = self._sanitize_key_for_gcp(key)

        try:
            secret_path = self._get_secret_path(gcp_name)

            # Verify secret exists
            secret = self._client.get_secret(request={"name": secret_path})

            # Add new version
            self._client.add_secret_version(
                request={
                    "parent": secret_path,
                    "payload": {"data": new_value.encode("utf-8")}
                }
            )

            # Update rotation metadata
            labels = dict(secret.labels)
            labels["last_rotated_at"] = datetime.now(timezone.utc).isoformat()
            if created_by_user_id:
                labels["last_rotated_by"] = str(created_by_user_id)

            secret.labels.update(labels)
            self._client.update_secret(
                request={
                    "secret": secret,
                    "update_mask": {"paths": ["labels"]}
                }
            )

            logger.info(f"Secret rotated in GCP: {gcp_name}")
            return True

        except self._gcp_exceptions.NotFound:
            logger.warning(f"Cannot rotate non-existent secret: {key}")
            return False
        except Exception as e:
            logger.error(f"Failed to rotate secret {key} in GCP: {e}")
            return False

    def get_secret_metadata(self, key: str) -> Optional[SecretMetadata]:
        """Get metadata for a secret without retrieving the value."""
        gcp_name = self._sanitize_key_for_gcp(key)

        try:
            secret_path = self._get_secret_path(gcp_name)
            secret = self._client.get_secret(request={"name": secret_path})

            # Get version count
            versions = list(self._client.list_secret_versions(
                request={"parent": secret_path, "filter": "state:ENABLED"}
            ))
            version_count = len(versions)

            # Parse dates from labels
            labels = dict(secret.labels)
            expires_at = None
            if "expires_at" in labels:
                try:
                    expires_at = datetime.fromisoformat(labels["expires_at"])
                except ValueError:
                    pass

            created_by = None
            if "created_by_user_id" in labels:
                try:
                    created_by = int(labels["created_by_user_id"])
                except ValueError:
                    pass

            # Get latest version time
            updated_at = None
            if versions:
                latest = max(versions, key=lambda v: v.create_time)
                updated_at = latest.create_time.replace(tzinfo=None) if latest.create_time else None

            return SecretMetadata(
                key=key,
                version=version_count,
                created_at=secret.create_time.replace(tzinfo=None) if secret.create_time else None,
                updated_at=updated_at,
                accessed_at=None,  # GCP doesn't track this
                expires_at=expires_at,
                created_by_user_id=created_by,
                tags={k: v for k, v in labels.items() if not k.startswith("managed_")},
                description=labels.get("description")
            )

        except self._gcp_exceptions.NotFound:
            return None
        except Exception as e:
            logger.error(f"Failed to get secret metadata for {key}: {e}")
            return None

    def get_health_status(self) -> Dict[str, Any]:
        """Get health status of the GCP Secret Manager provider."""
        try:
            start_time = time.time()

            # List secrets to verify connectivity
            parent = f"projects/{self._project_id}"
            filter_str = f'labels.ecosystem_id="{self.ecosystem_id}"'

            secrets = list(self._client.list_secrets(
                request={"parent": parent, "filter": filter_str}
            ))

            latency_ms = (time.time() - start_time) * 1000

            # Count secrets for this ecosystem
            ecosystem_prefix = f"{self._prefix}-eco{self.ecosystem_id}-"
            count = sum(1 for s in secrets if s.name.split("/")[-1].startswith(ecosystem_prefix))

            return {
                "status": "healthy",
                "provider": "gcp",
                "ecosystem_id": self.ecosystem_id,
                "project_id": self._project_id,
                "prefix": self._prefix,
                "latency_ms": round(latency_ms, 2),
                "secrets_count": count,
                "last_check": datetime.now(timezone.utc).isoformat()
            }

        except Exception as e:
            logger.error(f"GCP Secret Manager health check failed: {e}")
            return {
                "status": "unhealthy",
                "provider": "gcp",
                "ecosystem_id": self.ecosystem_id,
                "project_id": self._project_id,
                "error": str(e),
                "last_check": datetime.now(timezone.utc).isoformat()
            }

    def close(self):
        """Clean up resources."""
        # GCP client doesn't need explicit cleanup
        pass


# Convenience function for migration
def migrate_from_database(
    ecosystem_id: int,
    gcp_config: Dict[str, Any],
    db_session=None,
    dry_run: bool = False
) -> Dict[str, Any]:
    """
    Migrate secrets from database provider to GCP Secret Manager.

    Args:
        ecosystem_id: Ecosystem to migrate
        gcp_config: GCP provider configuration
        db_session: Optional database session
        dry_run: If True, only report what would be migrated

    Returns:
        Migration results with counts and any errors
    """
    from .database import DatabaseSecretsProvider

    results = {
        "ecosystem_id": ecosystem_id,
        "dry_run": dry_run,
        "migrated": 0,
        "skipped": 0,
        "errors": [],
        "secrets": []
    }

    try:
        # Initialize providers
        db_provider = DatabaseSecretsProvider(ecosystem_id, {})
        gcp_provider = GCPSecretManagerProvider(ecosystem_id, gcp_config)

        # List all secrets from database
        db_secrets = db_provider.list_secrets(include_metadata=True)

        for secret_info in db_secrets:
            key = secret_info["key"]

            try:
                # Get the secret value
                value = db_provider.get_secret(key)
                if not value:
                    results["skipped"] += 1
                    continue

                if dry_run:
                    results["secrets"].append({
                        "key": key,
                        "action": "would_migrate"
                    })
                    results["migrated"] += 1
                else:
                    # Store in GCP
                    metadata = secret_info.get("metadata", {})
                    success = gcp_provider.store_secret(key, value, metadata=metadata)

                    if success:
                        results["secrets"].append({
                            "key": key,
                            "action": "migrated"
                        })
                        results["migrated"] += 1
                    else:
                        results["errors"].append({
                            "key": key,
                            "error": "Failed to store in GCP"
                        })

            except Exception as e:
                results["errors"].append({
                    "key": key,
                    "error": str(e)
                })

        gcp_provider.close()
        db_provider.close()

    except Exception as e:
        results["errors"].append({
            "key": "_initialization_",
            "error": str(e)
        })

    return results
