"""
Database Secrets Provider

PostgreSQL-backed secrets storage with Fernet encryption.
This is the DEFAULT provider for LaborForge, seeded for internal system use.

Features:
- AES-256 encryption via Fernet (AES-128-CBC + HMAC-SHA256)
- Key derivation from APP_SECRET via PBKDF2
- Per-ecosystem isolation
- Version tracking for rotation
- Audit logging of access
- Expiration support
"""

import logging
import json
import time
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone

from .base import BaseSecretsProvider, SecretMetadata

logger = logging.getLogger(__name__)


class DatabaseSecretsProvider(BaseSecretsProvider):
    """
    PostgreSQL-backed secrets provider with Fernet encryption.
    
    This provider stores secrets in the `ecosystem_secrets` table with:
    - Full encryption of secret values using Fernet
    - Per-ecosystem isolation via ecosystem_id
    - Version tracking for secret rotation
    - Access audit logging
    - Optional expiration
    
    Configuration options:
        {
            "audit_logging": True,      # Log all access
            "cache_ttl_seconds": 0,     # Cache TTL (0 = no cache)
            "auto_expire_check": True   # Check expiration on get
        }
    """
    
    def __init__(self, ecosystem_id: int, provider_config: Dict[str, Any]):
        self._cache: Dict[str, tuple] = {}  # key -> (value, expiry_time)
        super().__init__(ecosystem_id, provider_config)
    
    def _initialize_client(self):
        """Initialize encryption and verify database connectivity."""
        from modules.encryption import get_encryption_key
        from cryptography.fernet import Fernet
        
        # Initialize Fernet cipher
        self._encryption_key = get_encryption_key()
        self._fernet = Fernet(self._encryption_key)
        
        # Configuration
        self._audit_logging = self.provider_config.get("audit_logging", True)
        self._cache_ttl = self.provider_config.get("cache_ttl_seconds", 0)
        self._auto_expire_check = self.provider_config.get("auto_expire_check", True)
        
        logger.info(
            f"DatabaseSecretsProvider initialized for ecosystem {self.ecosystem_id} "
            f"(audit={self._audit_logging}, cache_ttl={self._cache_ttl})"
        )
    
    def _encrypt(self, plaintext: str) -> str:
        """Encrypt a string value."""
        import base64
        encrypted = self._fernet.encrypt(plaintext.encode('utf-8'))
        return base64.urlsafe_b64encode(encrypted).decode('utf-8')
    
    def _decrypt(self, ciphertext: str) -> str:
        """Decrypt an encrypted value."""
        import base64
        try:
            encrypted_bytes = base64.urlsafe_b64decode(ciphertext.encode('utf-8'))
            decrypted = self._fernet.decrypt(encrypted_bytes)
            return decrypted.decode('utf-8')
        except Exception as e:
            logger.error(f"Decryption failed: {e}")
            raise ValueError("Failed to decrypt secret") from e
    
    def _get_db_session(self):
        """Get a database session."""
        from modules.database import SessionLocal
        return SessionLocal()
    
    def _get_secret_model(self):
        """Get the EcosystemSecret model class."""
        from modules.models import EcosystemSecret
        return EcosystemSecret
    
    def store_secret(
        self,
        key: str,
        value: str,
        metadata: Optional[Dict[str, Any]] = None,
        expires_at: Optional[datetime] = None,
        created_by_user_id: Optional[int] = None
    ) -> bool:
        """Store an encrypted secret in the database."""
        db = self._get_db_session()
        EcosystemSecret = self._get_secret_model()
        
        try:
            # Encrypt the value
            encrypted_value = self._encrypt(value)
            
            # Check if secret exists
            existing = db.query(EcosystemSecret).filter(
                EcosystemSecret.ecosystem_id == self.ecosystem_id,
                EcosystemSecret.secret_key == key
            ).first()
            
            if existing:
                # Update existing secret (increment version)
                existing.encrypted_value = encrypted_value
                existing.version = existing.version + 1
                existing.updated_at = datetime.now(timezone.utc)
                existing.expires_at = expires_at
                if metadata:
                    existing.secret_metadata = {**(existing.secret_metadata or {}), **metadata}
                if created_by_user_id:
                    existing.created_by_user_id = created_by_user_id
                
                db.commit()
                
                if self._audit_logging:
                    logger.info(
                        f"Secret updated: key={key}, ecosystem={self.ecosystem_id}, "
                        f"version={existing.version}, user={created_by_user_id}"
                    )
            else:
                # Create new secret
                new_secret = EcosystemSecret(
                    ecosystem_id=self.ecosystem_id,
                    secret_key=key,
                    encrypted_value=encrypted_value,
                    secret_metadata=metadata or {},
                    version=1,
                    expires_at=expires_at,
                    created_by_user_id=created_by_user_id,
                    created_at=datetime.now(timezone.utc),
                    updated_at=datetime.now(timezone.utc)
                )
                db.add(new_secret)
                db.commit()
                
                if self._audit_logging:
                    logger.info(
                        f"Secret created: key={key}, ecosystem={self.ecosystem_id}, "
                        f"user={created_by_user_id}"
                    )
            
            # Invalidate cache
            self._cache.pop(key, None)
            
            return True
            
        except Exception as e:
            logger.error(f"Failed to store secret {key}: {e}")
            db.rollback()
            return False
        finally:
            db.close()
    
    def get_secret(self, key: str, version: Optional[int] = None) -> Optional[str]:
        """Retrieve and decrypt a secret from the database."""
        # Check cache first (only for latest version)
        if version is None and self._cache_ttl > 0:
            cached = self._cache.get(key)
            if cached:
                value, expiry_time = cached
                if time.time() < expiry_time:
                    return value
                else:
                    self._cache.pop(key, None)
        
        db = self._get_db_session()
        EcosystemSecret = self._get_secret_model()
        
        try:
            query = db.query(EcosystemSecret).filter(
                EcosystemSecret.ecosystem_id == self.ecosystem_id,
                EcosystemSecret.secret_key == key
            )
            
            if version is not None:
                query = query.filter(EcosystemSecret.version == version)
            
            secret = query.first()
            
            if not secret:
                return None
            
            # Check expiration
            if self._auto_expire_check and secret.expires_at:
                if datetime.now(timezone.utc) > secret.expires_at:
                    logger.warning(f"Secret {key} has expired")
                    return None
            
            # Decrypt value
            decrypted_value = self._decrypt(secret.encrypted_value)
            
            # Update access timestamp
            secret.accessed_at = datetime.now(timezone.utc)
            db.commit()
            
            if self._audit_logging:
                logger.debug(f"Secret accessed: key={key}, ecosystem={self.ecosystem_id}")
            
            # Cache the result
            if version is None and self._cache_ttl > 0:
                self._cache[key] = (decrypted_value, time.time() + self._cache_ttl)
            
            return decrypted_value
            
        except Exception as e:
            logger.error(f"Failed to get secret {key}: {e}")
            return None
        finally:
            db.close()
    
    def delete_secret(self, key: str) -> bool:
        """Delete a secret from the database."""
        db = self._get_db_session()
        EcosystemSecret = self._get_secret_model()
        
        try:
            result = db.query(EcosystemSecret).filter(
                EcosystemSecret.ecosystem_id == self.ecosystem_id,
                EcosystemSecret.secret_key == key
            ).delete()
            
            db.commit()
            
            # Invalidate cache
            self._cache.pop(key, None)
            
            if self._audit_logging and result > 0:
                logger.info(f"Secret deleted: key={key}, ecosystem={self.ecosystem_id}")
            
            return result > 0
            
        except Exception as e:
            logger.error(f"Failed to delete secret {key}: {e}")
            db.rollback()
            return False
        finally:
            db.close()
    
    def list_secrets(
        self,
        prefix: Optional[str] = None,
        include_metadata: bool = False
    ) -> List[Dict[str, Any]]:
        """List secrets for this ecosystem."""
        db = self._get_db_session()
        EcosystemSecret = self._get_secret_model()
        
        try:
            query = db.query(EcosystemSecret).filter(
                EcosystemSecret.ecosystem_id == self.ecosystem_id
            )
            
            if prefix:
                query = query.filter(EcosystemSecret.secret_key.startswith(prefix))
            
            secrets = query.all()
            
            results = []
            for secret in secrets:
                info = {
                    "key": secret.secret_key,
                    "version": secret.version,
                    "created_at": secret.created_at.isoformat() if secret.created_at else None,
                    "updated_at": secret.updated_at.isoformat() if secret.updated_at else None,
                    "expires_at": secret.expires_at.isoformat() if secret.expires_at else None,
                }
                
                if include_metadata:
                    info["metadata"] = secret.secret_metadata
                    info["accessed_at"] = secret.accessed_at.isoformat() if secret.accessed_at else None
                    info["created_by_user_id"] = secret.created_by_user_id
                
                results.append(info)
            
            return results
            
        except Exception as e:
            logger.error(f"Failed to list secrets: {e}")
            return []
        finally:
            db.close()
    
    def rotate_secret(
        self,
        key: str,
        new_value: str,
        created_by_user_id: Optional[int] = None
    ) -> bool:
        """Rotate a secret to a new value with version increment."""
        db = self._get_db_session()
        EcosystemSecret = self._get_secret_model()
        
        try:
            secret = db.query(EcosystemSecret).filter(
                EcosystemSecret.ecosystem_id == self.ecosystem_id,
                EcosystemSecret.secret_key == key
            ).first()
            
            if not secret:
                logger.warning(f"Cannot rotate non-existent secret: {key}")
                return False
            
            # Encrypt new value
            encrypted_value = self._encrypt(new_value)
            
            # Update with new value and increment version
            old_version = secret.version
            secret.encrypted_value = encrypted_value
            secret.version = old_version + 1
            secret.updated_at = datetime.now(timezone.utc)
            if created_by_user_id:
                secret.created_by_user_id = created_by_user_id
            
            # Add rotation info to metadata
            secret_meta = secret.secret_metadata or {}
            rotation_history = secret_meta.get("rotation_history", [])
            rotation_history.append({
                "from_version": old_version,
                "to_version": secret.version,
                "rotated_at": datetime.now(timezone.utc).isoformat(),
                "rotated_by": created_by_user_id
            })
            # Keep only last 10 rotations
            secret_meta["rotation_history"] = rotation_history[-10:]
            secret.secret_metadata = secret_meta
            
            db.commit()
            
            # Invalidate cache
            self._cache.pop(key, None)
            
            if self._audit_logging:
                logger.info(
                    f"Secret rotated: key={key}, ecosystem={self.ecosystem_id}, "
                    f"version={old_version}->{secret.version}, user={created_by_user_id}"
                )
            
            return True
            
        except Exception as e:
            logger.error(f"Failed to rotate secret {key}: {e}")
            db.rollback()
            return False
        finally:
            db.close()
    
    def get_secret_metadata(self, key: str) -> Optional[SecretMetadata]:
        """Get metadata for a secret without retrieving the value."""
        db = self._get_db_session()
        EcosystemSecret = self._get_secret_model()
        
        try:
            secret = db.query(EcosystemSecret).filter(
                EcosystemSecret.ecosystem_id == self.ecosystem_id,
                EcosystemSecret.secret_key == key
            ).first()
            
            if not secret:
                return None
            
            return SecretMetadata(
                key=secret.secret_key,
                version=secret.version,
                created_at=secret.created_at,
                updated_at=secret.updated_at,
                accessed_at=secret.accessed_at,
                expires_at=secret.expires_at,
                created_by_user_id=secret.created_by_user_id,
                tags=secret.secret_metadata.get("tags") if secret.secret_metadata else None,
                description=secret.secret_metadata.get("description") if secret.secret_metadata else None
            )
            
        except Exception as e:
            logger.error(f"Failed to get secret metadata for {key}: {e}")
            return None
        finally:
            db.close()
    
    def get_health_status(self) -> Dict[str, Any]:
        """Get health status of the database secrets provider."""
        db = self._get_db_session()
        EcosystemSecret = self._get_secret_model()
        
        try:
            start_time = time.time()
            
            # Count secrets for this ecosystem
            count = db.query(EcosystemSecret).filter(
                EcosystemSecret.ecosystem_id == self.ecosystem_id
            ).count()
            
            latency_ms = (time.time() - start_time) * 1000
            
            # Check for expired secrets
            expired_count = db.query(EcosystemSecret).filter(
                EcosystemSecret.ecosystem_id == self.ecosystem_id,
                EcosystemSecret.expires_at < datetime.now(timezone.utc)
            ).count()
            
            return {
                "status": "healthy",
                "provider": "database",
                "ecosystem_id": self.ecosystem_id,
                "latency_ms": round(latency_ms, 2),
                "secrets_count": count,
                "expired_count": expired_count,
                "cache_enabled": self._cache_ttl > 0,
                "cache_size": len(self._cache),
                "last_check": datetime.now(timezone.utc).isoformat()
            }
            
        except Exception as e:
            logger.error(f"Health check failed: {e}")
            return {
                "status": "unhealthy",
                "provider": "database",
                "ecosystem_id": self.ecosystem_id,
                "error": str(e),
                "last_check": datetime.now(timezone.utc).isoformat()
            }
        finally:
            db.close()
    
    def clear_cache(self):
        """Clear the in-memory cache."""
        self._cache.clear()
        logger.debug(f"Cache cleared for ecosystem {self.ecosystem_id}")
    
    def batch_load_all(self) -> Dict[str, str]:
        """
        Load all non-expired credentials for this ecosystem in a single query.

        This is optimized for cache preloading scenarios where we want to
        fetch all credentials at once rather than one-by-one.

        Returns:
            Dict mapping secret_key to decrypted value
        """
        db = self._get_db_session()
        EcosystemSecret = self._get_secret_model()

        try:
            # Build query with expiration filter
            query = db.query(EcosystemSecret).filter(
                EcosystemSecret.ecosystem_id == self.ecosystem_id
            )

            # Filter out expired secrets
            from datetime import datetime, timezone
            now = datetime.now(timezone.utc)
            query = query.filter(
                (EcosystemSecret.expires_at == None) |  # noqa: E711
                (EcosystemSecret.expires_at > now)
            )

            secrets = query.all()

            result = {}
            for secret in secrets:
                try:
                    decrypted_value = self._decrypt(secret.encrypted_value)
                    result[secret.secret_key] = decrypted_value
                except Exception as e:
                    logger.warning(
                        f"Failed to decrypt secret {secret.secret_key} "
                        f"for ecosystem {self.ecosystem_id}: {e}"
                    )
                    # Skip this secret but continue with others

            if self._audit_logging:
                logger.info(
                    f"Batch loaded {len(result)} secrets for ecosystem {self.ecosystem_id}"
                )

            return result

        except Exception as e:
            logger.error(f"Failed to batch load secrets: {e}")
            return {}
        finally:
            db.close()

    def close(self):
        """Clean up resources."""
        self.clear_cache()

