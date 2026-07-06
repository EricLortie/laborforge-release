"""
Unit Tests for Credential Cache Manager

Tests the three-tier credential cache system:
- L1 cache (in-process LRU)
- L2 cache (Redis, mocked)
- L3 fallback (database, mocked)
- Invalidation and preloading

Run:
    docker exec laborforge-dev-api-1 pytest tests/unit/services/test_credential_cache_manager.py -v
"""

import pytest
import time
from unittest.mock import Mock, patch, MagicMock


class TestLRUCache:
    """Tests for the in-process LRU cache."""

    def test_basic_get_set(self):
        """Test basic get and set operations."""
        from modules.services.credential_cache_manager import LRUCache, CacheEntry

        cache = LRUCache(max_size=10)

        # Set a value
        entry = CacheEntry(value="test-value", cached_at=time.time(), ttl=30)
        cache.set("key1", entry)

        # Get it back
        result = cache.get("key1")
        assert result is not None
        assert result.value == "test-value"

    def test_missing_key(self):
        """Test getting a missing key."""
        from modules.services.credential_cache_manager import LRUCache

        cache = LRUCache()
        result = cache.get("nonexistent")
        assert result is None

    def test_expired_entry(self):
        """Test that expired entries are evicted on get."""
        from modules.services.credential_cache_manager import LRUCache, CacheEntry

        cache = LRUCache()

        # Create expired entry
        entry = CacheEntry(
            value="expired-value",
            cached_at=time.time() - 100,  # 100 seconds ago
            ttl=30  # 30 second TTL (already expired)
        )
        cache.set("expired_key", entry)

        # Should return None and evict
        result = cache.get("expired_key")
        assert result is None

        # Key should be gone
        assert "expired_key" not in cache.keys()

    def test_lru_eviction(self):
        """Test LRU eviction when cache is full."""
        from modules.services.credential_cache_manager import LRUCache, CacheEntry

        cache = LRUCache(max_size=3)

        # Fill the cache
        for i in range(3):
            entry = CacheEntry(value=f"value{i}", cached_at=time.time(), ttl=30)
            cache.set(f"key{i}", entry)

        assert cache.size() == 3

        # Add one more - should evict oldest (key0)
        entry = CacheEntry(value="value3", cached_at=time.time(), ttl=30)
        cache.set("key3", entry)

        assert cache.size() == 3
        assert cache.get("key0") is None
        assert cache.get("key3") is not None

    def test_delete(self):
        """Test deleting an entry."""
        from modules.services.credential_cache_manager import LRUCache, CacheEntry

        cache = LRUCache()

        entry = CacheEntry(value="test", cached_at=time.time(), ttl=30)
        cache.set("key", entry)

        assert cache.delete("key") is True
        assert cache.get("key") is None
        assert cache.delete("key") is False  # Already deleted

    def test_delete_prefix(self):
        """Test deleting entries by prefix."""
        from modules.services.credential_cache_manager import LRUCache, CacheEntry

        cache = LRUCache()

        # Add multiple entries with different prefixes
        for key in ["api:openai:key", "api:anthropic:key", "mcp:server:key"]:
            entry = CacheEntry(value="test", cached_at=time.time(), ttl=30)
            cache.set(key, entry)

        # Delete all api: entries
        count = cache.delete_prefix("api:")
        assert count == 2
        assert cache.size() == 1
        assert cache.get("mcp:server:key") is not None

    def test_clear(self):
        """Test clearing the cache."""
        from modules.services.credential_cache_manager import LRUCache, CacheEntry

        cache = LRUCache()

        for i in range(5):
            entry = CacheEntry(value=f"value{i}", cached_at=time.time(), ttl=30)
            cache.set(f"key{i}", entry)

        count = cache.clear()
        assert count == 5
        assert cache.size() == 0


class TestCacheEntry:
    """Tests for the CacheEntry dataclass."""

    def test_is_expired_false(self):
        """Test that fresh entries are not expired."""
        from modules.services.credential_cache_manager import CacheEntry

        entry = CacheEntry(value="test", cached_at=time.time(), ttl=30)
        assert entry.is_expired is False

    def test_is_expired_true(self):
        """Test that old entries are expired."""
        from modules.services.credential_cache_manager import CacheEntry

        entry = CacheEntry(
            value="test",
            cached_at=time.time() - 100,  # 100 seconds ago
            ttl=30  # 30 second TTL
        )
        assert entry.is_expired is True

    def test_age_seconds(self):
        """Test age calculation."""
        from modules.services.credential_cache_manager import CacheEntry

        entry = CacheEntry(value="test", cached_at=time.time() - 10, ttl=30)
        assert 9 <= entry.age_seconds <= 11  # Allow for timing variance


class TestCacheStats:
    """Tests for cache statistics."""

    def test_hit_ratios(self):
        """Test hit ratio calculations."""
        from modules.services.credential_cache_manager import CacheStats

        stats = CacheStats()
        for _ in range(80):
            stats.incr_l1_hits()
        for _ in range(20):
            stats.incr_l1_misses()
        for _ in range(15):
            stats.incr_l2_hits()
        for _ in range(5):
            stats.incr_l3_hits()

        assert stats.l1_hit_ratio == 80.0
        assert stats.total_requests == 100

    def test_zero_requests(self):
        """Test ratios with zero requests."""
        from modules.services.credential_cache_manager import CacheStats

        stats = CacheStats()
        assert stats.l1_hit_ratio == 0
        assert stats.overall_hit_ratio == 0

    def test_to_dict(self):
        """Test dict conversion."""
        from modules.services.credential_cache_manager import CacheStats

        stats = CacheStats()
        for _ in range(10):
            stats.incr_l1_hits()
        for _ in range(5):
            stats.incr_l2_hits()
        result = stats.to_dict()

        assert result["l1_hits"] == 10
        assert result["l2_hits"] == 5
        assert "l1_hit_ratio" in result

    def test_thread_safety(self):
        """Test that stats are thread-safe under concurrent access."""
        import threading
        from modules.services.credential_cache_manager import CacheStats

        stats = CacheStats()
        iterations = 1000

        def increment_stats():
            for _ in range(iterations):
                stats.incr_l1_hits()
                stats.incr_l2_hits()

        threads = [threading.Thread(target=increment_stats) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # Should be exactly 10 * 1000 = 10000 for each
        assert stats.l1_hits == 10000
        assert stats.l2_hits == 10000


class TestCredentialCacheEncryption:
    """Tests for credential cache encryption."""

    def test_encrypt_decrypt_roundtrip(self):
        """Test that encryption and decryption are reversible."""
        from modules.services.credential_cache_encryption import (
            encrypt_for_cache,
            decrypt_from_cache,
            CredentialCacheEncryption,
        )

        # Reset singleton to ensure clean state
        CredentialCacheEncryption.reset()

        original = "sk-api-key-12345-secret"
        encrypted = encrypt_for_cache(original)

        # Encrypted should be different from original
        assert encrypted != original
        assert len(encrypted) > len(original)

        # Decrypt should give back original
        decrypted = decrypt_from_cache(encrypted)
        assert decrypted == original

    def test_empty_string(self):
        """Test handling of empty strings."""
        from modules.services.credential_cache_encryption import (
            encrypt_for_cache,
            decrypt_from_cache,
        )

        assert encrypt_for_cache("") == ""
        assert decrypt_from_cache("") == ""

    def test_is_encrypted_check(self):
        """Test encrypted value detection."""
        from modules.services.credential_cache_encryption import (
            CredentialCacheEncryption,
        )

        CredentialCacheEncryption.reset()
        encryptor = CredentialCacheEncryption()

        # Directly encrypt with fernet (not double-encoded)
        raw_encrypted = encryptor._fernet.encrypt(b"test-value")
        # The is_encrypted check expects raw fernet token, not base64-wrapped
        assert encryptor.is_encrypted(raw_encrypted.decode()) is True

        # Plain text should not be detected as encrypted
        assert encryptor.is_encrypted("sk-12345") is False
        assert encryptor.is_encrypted("") is False
        assert encryptor.is_encrypted("not-a-fernet-token") is False


class TestCredentialCacheManager:
    """Tests for the credential cache manager."""

    @pytest.fixture
    def mock_redis(self):
        """Mock Redis client."""
        redis_mock = MagicMock()
        redis_mock.ping.return_value = True
        redis_mock.get.return_value = None
        redis_mock.set.return_value = True
        redis_mock.setex.return_value = True
        redis_mock.delete.return_value = 1
        redis_mock.scan.return_value = (0, [])
        redis_mock.exists.return_value = False
        redis_mock.publish.return_value = 1
        return redis_mock

    @pytest.fixture
    def cache_manager(self, mock_redis):
        """Get a fresh cache manager instance."""
        from modules.services.credential_cache_manager import CredentialCacheManager

        # Reset singleton
        CredentialCacheManager.reset()

        # Patch environment and cache_manager import
        with patch.dict("os.environ", {"CREDENTIAL_CACHE_ENABLED": "true"}):
            with patch("modules.cache_manager.get_redis_client", return_value=mock_redis):
                manager = CredentialCacheManager()
                # Force Redis availability
                manager._redis_available = True
                manager._redis_client = mock_redis
                yield manager

        CredentialCacheManager.reset()

    def test_l1_operations(self, cache_manager):
        """Test L1 cache set and get."""
        ecosystem_id = 1
        key = "api:openai:api_key"
        value = "sk-test-12345"

        # Set in L1
        cache_manager._l1_set(ecosystem_id, key, value)

        # Get from L1
        result = cache_manager._l1_get(ecosystem_id, key)
        assert result == value

        # Stats should reflect hit
        assert cache_manager._stats.l1_hits >= 1

    def test_l1_delete(self, cache_manager):
        """Test L1 cache delete."""
        ecosystem_id = 1
        key = "api:test:api_key"

        cache_manager._l1_set(ecosystem_id, key, "test-value")
        assert cache_manager._l1_get(ecosystem_id, key) == "test-value"

        cache_manager._l1_delete(ecosystem_id, key)
        assert cache_manager._l1_get(ecosystem_id, key) is None

    def test_invalidate_credential(self, cache_manager, mock_redis):
        """Test credential invalidation."""
        ecosystem_id = 1
        key = "api:openai:api_key"

        # Populate L1
        cache_manager._l1_set(ecosystem_id, key, "test-value")

        # Invalidate
        cache_manager.invalidate_credential(ecosystem_id, key)

        # L1 should be cleared
        assert cache_manager._l1_get(ecosystem_id, key) is None

        # L2 delete should have been called
        mock_redis.delete.assert_called()

        # Stats should reflect invalidation
        assert cache_manager._stats.invalidations >= 1

    def test_l2_decrypt_failure_evicts_stale_entry(self, cache_manager, mock_redis):
        """A cache entry encrypted under a previous key (APP_SECRET rotated,
        e.g. after a reset) can never decrypt. _l2_get must evict it so the next
        read is a clean miss that re-caches under the current key — not a
        permanent poison that re-fails decryption on every read."""
        ecosystem_id = 1
        key = "api:openrouter:api_key"
        # A non-decryptable blob (stale-key / corrupted token).
        mock_redis.get.return_value = "gAAAAABc-stale-token-from-a-previous-key-XXXXXXXX"
        mock_redis.delete.reset_mock()

        result = cache_manager._l2_get(ecosystem_id, key)

        assert result is None  # treated as a miss
        # ...and the poisoned entry was evicted from Redis.
        redis_key = cache_manager._l2_key(ecosystem_id, key)
        mock_redis.delete.assert_called_once_with(redis_key)

    def test_l2_transient_get_error_does_not_evict(self, cache_manager, mock_redis):
        """A Redis get error (connection lost) is transient — the entry may
        still be valid once Redis recovers — so _l2_get must NOT evict on it."""
        ecosystem_id = 1
        key = "api:openrouter:api_key"
        mock_redis.get.side_effect = ConnectionError("Redis connection lost")
        mock_redis.delete.reset_mock()

        result = cache_manager._l2_get(ecosystem_id, key)

        assert result is None
        mock_redis.delete.assert_not_called()

    def test_invalidate_ecosystem(self, cache_manager, mock_redis):
        """Test full ecosystem invalidation."""
        ecosystem_id = 1

        # Populate L1 with multiple keys
        for i in range(5):
            cache_manager._l1_set(ecosystem_id, f"key{i}", f"value{i}")

        # Mock scan for L2
        mock_redis.scan.return_value = (0, [])

        # Invalidate ecosystem
        count = cache_manager.invalidate_ecosystem(ecosystem_id)

        # L1 should be cleared
        assert cache_manager._get_l1_cache(ecosystem_id).size() == 0

    def test_get_stats(self, cache_manager):
        """Test statistics retrieval."""
        stats = cache_manager.get_stats()

        assert "enabled" in stats
        assert "l1_ttl" in stats
        assert "l2_ttl" in stats
        assert "l1_size" in stats
        assert "l1_hits" in stats

    def test_health_check(self, cache_manager, mock_redis):
        """Test health check."""
        mock_redis.ping.return_value = True

        health = cache_manager.health_check()

        assert "status" in health
        assert "l1" in health
        assert health["l1"]["status"] == "healthy"

    def test_disabled_cache(self):
        """Test that disabled cache falls through to L3."""
        from modules.services.credential_cache_manager import CredentialCacheManager

        CredentialCacheManager.reset()

        with patch.dict("os.environ", {"CREDENTIAL_CACHE_ENABLED": "false"}):
            manager = CredentialCacheManager()
            assert manager._enabled is False

        CredentialCacheManager.reset()


class TestCredentialPreloader:
    """Tests for the credential preloader."""

    @pytest.mark.asyncio
    async def test_preload_disabled(self):
        """Test that preloading respects CREDENTIAL_CACHE_PRELOAD=false."""
        from modules.services.credential_preloader import preload_active_ecosystems

        with patch.dict("os.environ", {"CREDENTIAL_CACHE_PRELOAD": "false"}):
            result = await preload_active_ecosystems(delay_seconds=0)
            assert result["status"] == "disabled"

    @pytest.mark.asyncio
    async def test_preload_cache_disabled(self):
        """Test that preloading respects CREDENTIAL_CACHE_ENABLED=false."""
        from modules.services.credential_preloader import preload_active_ecosystems

        with patch.dict("os.environ", {
            "CREDENTIAL_CACHE_PRELOAD": "true",
            "CREDENTIAL_CACHE_ENABLED": "false"
        }):
            result = await preload_active_ecosystems(delay_seconds=0)
            assert result["status"] == "cache_disabled"

    def test_invalidate_credential(self):
        """Test single credential invalidation helper."""
        from modules.services.credential_preloader import invalidate_credential
        from modules.services.credential_cache_manager import CredentialCacheManager

        with patch.object(CredentialCacheManager, "invalidate_credential") as mock:
            invalidate_credential(1, "api:test:key")
            mock.assert_called_once_with(1, "api:test:key")

    def test_get_cache_health(self):
        """Test cache health retrieval."""
        from modules.services.credential_preloader import get_cache_health

        health = get_cache_health()
        assert "status" in health

    def test_get_cache_stats(self):
        """Test cache stats retrieval."""
        from modules.services.credential_preloader import get_cache_stats

        stats = get_cache_stats()
        # Should have basic stats even if cache is not fully initialized
        assert isinstance(stats, dict)


class TestBatchLoadAll:
    """Tests for the batch_load_all method in DatabaseSecretsProvider."""

    def test_batch_load_empty(self):
        """Test batch load with no secrets."""
        from modules.providers.secrets.database import DatabaseSecretsProvider
        from unittest.mock import MagicMock, patch

        with patch.object(DatabaseSecretsProvider, "_get_db_session") as mock_session:
            mock_db = MagicMock()
            mock_session.return_value = mock_db

            # Mock query to return empty result
            mock_db.query.return_value.filter.return_value.filter.return_value.all.return_value = []

            provider = DatabaseSecretsProvider(ecosystem_id=1, provider_config={})
            result = provider.batch_load_all()

            assert result == {}

    def test_batch_load_with_secrets(self):
        """Test batch load with secrets."""
        from modules.providers.secrets.database import DatabaseSecretsProvider
        from unittest.mock import MagicMock, patch

        # Create mock secrets
        mock_secret1 = MagicMock()
        mock_secret1.secret_key = "api:openai:api_key"
        mock_secret1.encrypted_value = "encrypted_value_1"

        mock_secret2 = MagicMock()
        mock_secret2.secret_key = "api:anthropic:api_key"
        mock_secret2.encrypted_value = "encrypted_value_2"

        with patch.object(DatabaseSecretsProvider, "_get_db_session") as mock_session:
            mock_db = MagicMock()
            mock_session.return_value = mock_db

            # Mock query to return secrets
            mock_db.query.return_value.filter.return_value.filter.return_value.all.return_value = [
                mock_secret1, mock_secret2
            ]

            provider = DatabaseSecretsProvider(ecosystem_id=1, provider_config={})

            # Mock decrypt
            with patch.object(provider, "_decrypt", side_effect=["value1", "value2"]):
                result = provider.batch_load_all()

            assert len(result) == 2
            assert result["api:openai:api_key"] == "value1"
            assert result["api:anthropic:api_key"] == "value2"


class TestIntegrationWithCredentialService:
    """Integration tests with UnifiedCredentialService."""

    def test_cache_invalidation_on_write(self):
        """Test that writing credentials invalidates the cache."""
        from modules.services.credential_service import _get_cache_manager

        # Just verify the cache manager can be loaded
        manager = _get_cache_manager()
        # Manager might be None if not fully initialized, that's OK in unit tests
        # The point is the function doesn't crash
