"""
File Cache Service

Provides caching for file metadata and storage provider capabilities.
"""

import logging
from typing import Dict, Any, Optional
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

class FileCacheService:
    """Basic file cache service for storage operations"""
    
    def __init__(self, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id
        self.metadata_ttl = 3600  # 1 hour for file metadata
        self.provider_ttl = 1800  # 30 minutes for provider capabilities

        # Prefer Redis (shared across workers); fall back to in-memory.
        try:
            from modules.cache_manager import cache_manager
            self._redis_cache = cache_manager
        except Exception:
            self._redis_cache = None
        
        # In-memory cache (in production, this would use Redis)
        self._metadata_cache = {}
        self._provider_cache = {}
        self._cache_timestamps = {}
    
    def _generate_cache_key(self, prefix: str, key: str) -> str:
        """Generate a cache key with ecosystem isolation"""
        return f"file_cache:{prefix}:{self.ecosystem_id}:{key}"
    
    async def cache_file_metadata(self, file_id: int, metadata: Dict[str, Any], ttl: int = None) -> bool:
        """Cache file metadata"""
        try:
            cache_key = self._generate_cache_key("file_metadata", str(file_id))
            ttl_seconds = int(ttl or self.metadata_ttl)

            # Redis first
            if self._redis_cache is not None:
                try:
                    if self._redis_cache.set_json(cache_key, metadata, ttl=ttl_seconds):
                        return True
                except Exception as e:
                    logger.debug("File cache: Redis set failed for %s: %s", cache_key, e)

            # Fallback to in-memory
            self._metadata_cache[cache_key] = metadata
            self._cache_timestamps[cache_key] = datetime.now(timezone.utc)
            return True
        except Exception as e:
            logger.error(f"Failed to cache file metadata: {e}")
            return False
    
    async def get_cached_file_metadata(self, file_id: int) -> Optional[Dict[str, Any]]:
        """Get cached file metadata"""
        try:
            cache_key = self._generate_cache_key("file_metadata", str(file_id))

            # Redis first
            if self._redis_cache is not None:
                try:
                    cached = self._redis_cache.get_json(cache_key)
                    if cached is not None:
                        return cached
                except Exception as e:
                    logger.debug("File cache: Redis get failed for %s: %s", cache_key, e)
            
            if cache_key not in self._metadata_cache:
                return None
            
            # Check TTL
            timestamp = self._cache_timestamps.get(cache_key)
            if timestamp and datetime.now(timezone.utc) - timestamp > timedelta(seconds=self.metadata_ttl):
                # Expired, remove from cache
                del self._metadata_cache[cache_key]
                del self._cache_timestamps[cache_key]
                return None
            
            return self._metadata_cache[cache_key]
            
        except Exception as e:
            logger.error(f"Failed to get cached file metadata: {e}")
            return None
    
    async def cache_provider_capabilities(self, provider_name: str, capabilities: Dict[str, Any], ttl: int = None) -> bool:
        """Cache storage provider capabilities"""
        try:
            cache_key = self._generate_cache_key("provider_capabilities", provider_name)
            ttl_seconds = int(ttl or self.provider_ttl)

            # Redis first
            if self._redis_cache is not None:
                try:
                    if self._redis_cache.set_json(cache_key, capabilities, ttl=ttl_seconds):
                        return True
                except Exception as e:
                    logger.debug("File cache: Redis set failed for %s: %s", cache_key, e)

            # Fallback to in-memory
            self._provider_cache[cache_key] = capabilities
            self._cache_timestamps[cache_key] = datetime.now(timezone.utc)
            return True
        except Exception as e:
            logger.error(f"Failed to cache provider capabilities: {e}")
            return False
    
    async def get_cached_provider_capabilities(self, provider_name: str) -> Optional[Dict[str, Any]]:
        """Get cached storage provider capabilities"""
        try:
            cache_key = self._generate_cache_key("provider_capabilities", provider_name)

            # Redis first
            if self._redis_cache is not None:
                try:
                    cached = self._redis_cache.get_json(cache_key)
                    if cached is not None:
                        return cached
                except Exception as e:
                    logger.debug("File cache: Redis get failed for %s: %s", cache_key, e)
            
            if cache_key not in self._provider_cache:
                return None
            
            # Check TTL
            timestamp = self._cache_timestamps.get(cache_key)
            if timestamp and datetime.now(timezone.utc) - timestamp > timedelta(seconds=self.provider_ttl):
                # Expired, remove from cache
                del self._provider_cache[cache_key]
                del self._cache_timestamps[cache_key]
                return None
            
            return self._provider_cache[cache_key]
            
        except Exception as e:
            logger.error(f"Failed to get cached provider capabilities: {e}")
            return None
    
    async def invalidate_file_cache(self, file_id: int) -> bool:
        """Invalidate cache for a specific file"""
        try:
            cache_key = self._generate_cache_key("file_metadata", str(file_id))

            if self._redis_cache is not None:
                try:
                    self._redis_cache.delete(cache_key)
                except Exception:
                    pass

            if cache_key in self._metadata_cache:
                del self._metadata_cache[cache_key]
            if cache_key in self._cache_timestamps:
                del self._cache_timestamps[cache_key]
            return True
        except Exception as e:
            logger.error(f"Failed to invalidate file cache: {e}")
            return False
    
    async def clear_ecosystem_cache(self) -> bool:
        """Clear all cache for this ecosystem"""
        try:
            if self._redis_cache is not None:
                try:
                    # Clear both metadata and provider capability caches for this ecosystem.
                    self._redis_cache.delete_pattern(f"file_cache:*:{self.ecosystem_id}:*")
                except Exception:
                    pass

            # Remove all cache entries for this ecosystem
            keys_to_remove = [k for k in self._metadata_cache.keys() if f":{self.ecosystem_id}:" in k]
            for key in keys_to_remove:
                del self._metadata_cache[key]
                if key in self._cache_timestamps:
                    del self._cache_timestamps[key]
            
            provider_keys_to_remove = [k for k in self._provider_cache.keys() if f":{self.ecosystem_id}:" in k]
            for key in provider_keys_to_remove:
                del self._provider_cache[key]
                if key in self._cache_timestamps:
                    del self._cache_timestamps[key]
            
            return True
        except Exception as e:
            logger.error(f"Failed to clear ecosystem cache: {e}")
            return False
    
    def get_cache_stats(self) -> Dict[str, Any]:
        """Get cache statistics"""
        try:
            ecosystem_metadata_keys = [k for k in self._metadata_cache.keys() if f":{self.ecosystem_id}:" in k]
            ecosystem_provider_keys = [k for k in self._provider_cache.keys() if f":{self.ecosystem_id}:" in k]
            
            return {
                'ecosystem_id': self.ecosystem_id,
                'metadata_cache_size': len(ecosystem_metadata_keys),
                'provider_cache_size': len(ecosystem_provider_keys),
                'total_cache_size': len(self._metadata_cache) + len(self._provider_cache),
                'metadata_ttl': self.metadata_ttl,
                'provider_ttl': self.provider_ttl
            }
        except Exception as e:
            logger.error(f"Failed to get cache stats: {e}")
            return {}

# Factory function to get cache service instance
def get_file_cache_service(ecosystem_id: int) -> FileCacheService:
    """Get file cache service instance for ecosystem"""
    return FileCacheService(ecosystem_id) 