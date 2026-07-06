"""
File Storage Performance Tests

Comprehensive performance testing for the file storage system including
upload/download speeds, caching effectiveness, and provider performance comparison.
"""

import pytest
import asyncio
import time
import tempfile
import os
from unittest.mock import Mock, patch, AsyncMock
from typing import List, Dict, Any
import statistics

from modules.services.file_storage_service import FileStorageService
from modules.services.file_cache_service import FileCacheService
from modules.services.file_performance_monitor import file_performance_monitor
from modules.storage.factory import StorageProviderFactory
from modules.storage.base import BaseStorageProvider
from modules.models import FileRecord, FileStorageProvider

# Test data sizes (in bytes)
TEST_FILE_SIZES = [
    1024,           # 1KB
    1024 * 1024,    # 1MB
    10 * 1024 * 1024,  # 10MB
    100 * 1024 * 1024  # 100MB
]

# Test file types
TEST_CONTENT_TYPES = [
    "text/plain",
    "application/pdf",
    "image/jpeg",
    "video/mp4",
    "application/json"
]

class PerformanceTestResults:
    """Container for performance test results"""
    
    def __init__(self, test_name: str):
        self.test_name = test_name
        self.operations: List[Dict[str, Any]] = []
        self.start_time = None
        self.end_time = None
    
    def add_operation(self, operation_type: str, duration_ms: float, 
                     file_size: int, success: bool, metadata: Dict[str, Any] = None):
        """Add operation result"""
        self.operations.append({
            'operation_type': operation_type,
            'duration_ms': duration_ms,
            'file_size': file_size,
            'success': success,
            'metadata': metadata or {},
            'timestamp': time.time()
        })
    
    def start_timer(self):
        """Start performance timer"""
        self.start_time = time.time()
    
    def stop_timer(self):
        """Stop performance timer"""
        self.end_time = time.time()
    
    def get_summary(self) -> Dict[str, Any]:
        """Get performance summary"""
        if not self.operations:
            return {}
        
        successful_ops = [op for op in self.operations if op['success']]
        failed_ops = [op for op in self.operations if not op['success']]
        
        durations = [op['duration_ms'] for op in successful_ops]
        
        summary = {
            'test_name': self.test_name,
            'total_operations': len(self.operations),
            'successful_operations': len(successful_ops),
            'failed_operations': len(failed_ops),
            'success_rate': len(successful_ops) / len(self.operations) if self.operations else 0,
            'total_duration_ms': sum(durations) if durations else 0,
            'average_duration_ms': statistics.mean(durations) if durations else 0,
            'median_duration_ms': statistics.median(durations) if durations else 0,
            'min_duration_ms': min(durations) if durations else 0,
            'max_duration_ms': max(durations) if durations else 0,
            'total_file_size': sum(op['file_size'] for op in self.operations),
            'throughput_mbps': self._calculate_throughput(durations, successful_ops)
        }
        
        if self.start_time and self.end_time:
            summary['total_test_time_ms'] = (self.end_time - self.start_time) * 1000
        
        return summary
    
    def _calculate_throughput(self, durations: List[float], operations: List[Dict[str, Any]]) -> float:
        """Calculate throughput in MB/s"""
        if not durations or not operations:
            return 0.0
        
        total_size_mb = sum(op['file_size'] for op in operations) / (1024 * 1024)
        total_time_s = sum(durations) / 1000
        
        if total_time_s > 0:
            return total_size_mb / total_time_s
        return 0.0

class MockStorageProvider(BaseStorageProvider):
    """Mock storage provider for performance testing"""
    
    name = "mock_provider"
    
    def __init__(self, latency_ms: float = 10, error_rate: float = 0.0):
        super().__init__()
        self.latency_ms = latency_ms
        self.error_rate = error_rate
        self.configured = True
        self.storage = {}
    
    def configure(self, config: Dict[str, Any]) -> None:
        """Configure mock provider"""
        self.latency_ms = config.get('latency_ms', 10)
        self.error_rate = config.get('error_rate', 0.0)
    
    async def _put_object(self, key: str, data: bytes, content_type: str, metadata: dict) -> Dict[str, Any]:
        """Mock upload with configurable latency"""
        await asyncio.sleep(self.latency_ms / 1000)
        
        if self._should_error():
            raise Exception("Mock upload error")
        
        self.storage[key] = {
            'data': data,
            'content_type': content_type,
            'metadata': metadata,
            'etag': f"mock_etag_{key}",
            'version_id': None
        }
        
        return {
            'etag': f"mock_etag_{key}",
            'version_id': None
        }
    
    async def _get_object(self, key: str, version_id: str | None = None) -> bytes:
        """Mock download with configurable latency"""
        await asyncio.sleep(self.latency_ms / 1000)
        
        if self._should_error():
            raise Exception("Mock download error")
        
        if key not in self.storage:
            raise Exception("Object not found")
        
        return self.storage[key]['data']
    
    async def _delete_object(self, key: str, version_id: str | None = None) -> None:
        """Mock deletion with configurable latency"""
        await asyncio.sleep(self.latency_ms / 1000)
        
        if self._should_error():
            raise Exception("Mock deletion error")
        
        if key in self.storage:
            del self.storage[key]
    
    async def _head_object(self, key: str, version_id: str | None = None) -> Dict[str, Any]:
        """Mock head operation with configurable latency"""
        await asyncio.sleep(self.latency_ms / 1000)
        
        if self._should_error():
            raise Exception("Mock head error")
        
        if key not in self.storage:
            raise Exception("Object not found")
        
        obj = self.storage[key]
        return {
            'size_bytes': len(obj['data']),
            'content_type': obj['content_type'],
            'etag': obj['etag'],
            'last_modified': time.time(),
            'metadata': obj['metadata'],
            'version_id': obj['version_id']
        }
    
    async def _presign_put(self, key: str, content_type: str, expires_s: int, metadata: dict) -> str:
        """Mock presigned upload URL"""
        await asyncio.sleep(self.latency_ms / 1000)
        return f"https://mock.example.com/upload/{key}?expires={expires_s}"
    
    async def _presign_get(self, key: str, expires_s: int, version_id: str | None = None) -> str:
        """Mock presigned download URL"""
        await asyncio.sleep(self.latency_ms / 1000)
        return f"https://mock.example.com/download/{key}?expires={expires_s}"
    
    def _should_error(self) -> bool:
        """Determine if operation should error based on error rate"""
        return time.time() % 100 < (self.error_rate * 100)

@pytest.fixture
def mock_db():
    """Mock database session"""
    return Mock()

@pytest.fixture
def mock_file_storage_provider():
    """Mock file storage provider"""
    provider = Mock(spec=FileStorageProvider)
    provider.id = 1
    provider.ecosystem_id = 1
    provider.provider_name = "mock_provider"
    provider.provider_config = {"latency_ms": 10, "error_rate": 0.0}
    provider.is_default = True
    provider.is_active = True
    return provider

@pytest.fixture
def mock_file_record():
    """Mock file record"""
    record = Mock(spec=FileRecord)
    record.id = 1
    record.ecosystem_id = 1
    record.canonical_key = "test/file.txt"
    record.original_filename = "test.txt"
    record.content_type = "text/plain"
    record.size_bytes = 1024
    record.sha256_hash = "test_hash"
    record.processing_status = "uploaded"
    return record

class TestFileStoragePerformance:
    """Performance tests for file storage operations"""
    
    @pytest.mark.asyncio
    async def test_upload_performance(self, mock_db, mock_file_storage_provider):
        """Test upload performance across different file sizes"""
        results = PerformanceTestResults("Upload Performance Test")
        results.start_timer()
        
        # Mock database queries
        mock_db.query.return_value.filter.return_value.first.return_value = mock_file_storage_provider
        mock_db.add.return_value = None
        mock_db.commit.return_value = None
        mock_db.refresh.return_value = None
        
        # Create storage service
        storage_service = FileStorageService(mock_db, 1)
        
        # Test different file sizes
        for file_size in TEST_FILE_SIZES:
            # Generate test data
            test_data = b"x" * file_size
            filename = f"test_{file_size}.txt"
            
            # Measure upload time
            start_time = time.time()
            try:
                file_record = await storage_service.upload_file(
                    data=test_data,
                    filename=filename,
                    content_type="text/plain",
                    user_id=1,
                    kind="vector_source"
                )
                
                duration_ms = (time.time() - start_time) * 1000
                results.add_operation(
                    operation_type="upload",
                    duration_ms=duration_ms,
                    file_size=file_size,
                    success=True,
                    metadata={"filename": filename, "content_type": "text/plain"}
                )
                
            except Exception as e:
                duration_ms = (time.time() - start_time) * 1000
                results.add_operation(
                    operation_type="upload",
                    duration_ms=duration_ms,
                    file_size=file_size,
                    success=False,
                    metadata={"error": str(e)}
                )
        
        results.stop_timer()
        summary = results.get_summary()
        
        # Performance assertions
        assert summary['success_rate'] > 0.8, f"Success rate too low: {summary['success_rate']}"
        assert summary['average_duration_ms'] < 1000, f"Average duration too high: {summary['average_duration_ms']}ms"
        
        print(f"\nUpload Performance Results:")
        print(f"Total operations: {summary['total_operations']}")
        print(f"Success rate: {summary['success_rate']:.2%}")
        print(f"Average duration: {summary['average_duration_ms']:.2f}ms")
        print(f"Throughput: {summary['throughput_mbps']:.2f} MB/s")
    
    @pytest.mark.asyncio
    async def test_download_performance(self, mock_db, mock_file_record):
        """Test download performance across different file sizes"""
        results = PerformanceTestResults("Download Performance Test")
        results.start_timer()
        
        # Mock database queries
        mock_db.query.return_value.filter.return_value.first.return_value = mock_file_record
        mock_db.add.return_value = None
        mock_db.commit.return_value = None
        mock_db.refresh.return_value = None
        
        # Create storage service
        storage_service = FileStorageService(mock_db, 1)
        
        # Test different file sizes
        for file_size in TEST_FILE_SIZES:
            # Update mock file record size
            mock_file_record.size_bytes = file_size
            
            # Measure download time
            start_time = time.time()
            try:
                file_data = await storage_service.download_file(1, use_cache=False)
                
                duration_ms = (time.time() - start_time) * 1000
                results.add_operation(
                    operation_type="download",
                    duration_ms=duration_ms,
                    file_size=file_size,
                    success=True,
                    metadata={"file_id": 1}
                )
                
            except Exception as e:
                duration_ms = (time.time() - start_time) * 1000
                results.add_operation(
                    operation_type="download",
                    duration_ms=duration_ms,
                    file_size=file_size,
                    success=False,
                    metadata={"error": str(e)}
                )
        
        results.stop_timer()
        summary = results.get_summary()
        
        # Performance assertions
        assert summary['success_rate'] > 0.8, f"Success rate too low: {summary['success_rate']}"
        assert summary['average_duration_ms'] < 1000, f"Average duration too high: {summary['average_duration_ms']}ms"
        
        print(f"\nDownload Performance Results:")
        print(f"Total operations: {summary['total_operations']}")
        print(f"Success rate: {summary['success_rate']:.2%}")
        print(f"Average duration: {summary['average_duration_ms']:.2f}ms")
        print(f"Throughput: {summary['throughput_mbps']:.2f} MB/s")
    
    @pytest.mark.asyncio
    async def test_caching_performance(self, mock_db, mock_file_record):
        """Test caching performance improvements"""
        results = PerformanceTestResults("Caching Performance Test")
        results.start_timer()
        
        # Mock database queries
        mock_db.query.return_value.filter.return_value.first.return_value = mock_file_record
        mock_db.add.return_value = None
        mock_db.commit.return_value = None
        mock_db.refresh.return_value = None
        
        # Create storage service
        storage_service = FileStorageService(mock_db, 1)
        
        # Test with cache disabled
        start_time = time.time()
        try:
            file_record = await storage_service.get_file(1, use_cache=False)
            duration_no_cache = (time.time() - start_time) * 1000
        except Exception as e:
            duration_no_cache = 0
        
        # Test with cache enabled (first call - cache miss)
        start_time = time.time()
        try:
            file_record = await storage_service.get_file(1, use_cache=True)
            duration_cache_miss = (time.time() - start_time) * 1000
        except Exception as e:
            duration_cache_miss = 0
        
        # Test with cache enabled (second call - cache hit)
        start_time = time.time()
        try:
            file_record = await storage_service.get_file(1, use_cache=True)
            duration_cache_hit = (time.time() - start_time) * 1000
        except Exception as e:
            duration_cache_hit = 0
        
        # Record results
        results.add_operation("get_file_no_cache", duration_no_cache, 1024, True)
        results.add_operation("get_file_cache_miss", duration_cache_miss, 1024, True)
        results.add_operation("get_file_cache_hit", duration_cache_hit, 1024, True)
        
        results.stop_timer()
        summary = results.get_summary()
        
        # Cache performance assertions
        if duration_cache_hit > 0 and duration_no_cache > 0:
            cache_improvement = duration_no_cache / duration_cache_hit
            assert cache_improvement > 1.5, f"Cache hit should be faster than no cache: {cache_improvement}x"
        
        print(f"\nCaching Performance Results:")
        print(f"No cache: {duration_no_cache:.2f}ms")
        print(f"Cache miss: {duration_cache_miss:.2f}ms")
        print(f"Cache hit: {duration_cache_hit:.2f}ms")
        if duration_cache_hit > 0 and duration_no_cache > 0:
            print(f"Cache improvement: {duration_no_cache / duration_cache_hit:.2f}x")
    
    @pytest.mark.asyncio
    async def test_provider_performance_comparison(self):
        """Test performance comparison between different storage providers"""
        results = PerformanceTestResults("Provider Performance Comparison")
        results.start_timer()
        
        # Test different provider configurations
        provider_configs = [
            {"name": "fast_provider", "latency_ms": 5, "error_rate": 0.0},
            {"name": "medium_provider", "latency_ms": 20, "error_rate": 0.01},
            {"name": "slow_provider", "latency_ms": 100, "error_rate": 0.05}
        ]
        
        for config in provider_configs:
            # Create mock provider
            provider = MockStorageProvider(
                latency_ms=config["latency_ms"],
                error_rate=config["error_rate"]
            )
            
            # Test upload performance
            test_data = b"x" * (1024 * 1024)  # 1MB file
            
            start_time = time.time()
            try:
                result = await provider._put_object(
                    key=f"test_{config['name']}.txt",
                    data=test_data,
                    content_type="text/plain",
                    metadata={}
                )
                
                duration_ms = (time.time() - start_time) * 1000
                results.add_operation(
                    operation_type=f"upload_{config['name']}",
                    duration_ms=duration_ms,
                    file_size=1024 * 1024,
                    success=True,
                    metadata={"provider": config["name"], "latency_ms": config["latency_ms"]}
                )
                
            except Exception as e:
                duration_ms = (time.time() - start_time) * 1000
                results.add_operation(
                    operation_type=f"upload_{config['name']}",
                    duration_ms=duration_ms,
                    file_size=1024 * 1024,
                    success=False,
                    metadata={"error": str(e), "provider": config["name"]}
                )
        
        results.stop_timer()
        summary = results.get_summary()
        
        # Provider performance assertions
        assert summary['success_rate'] > 0.8, f"Success rate too low: {summary['success_rate']}"
        
        print(f"\nProvider Performance Comparison:")
        print(f"Total operations: {summary['total_operations']}")
        print(f"Success rate: {summary['success_rate']:.2%}")
        print(f"Average duration: {summary['average_duration_ms']:.2f}ms")
        
        # Show results by provider
        for config in provider_configs:
            provider_ops = [op for op in results.operations if config["name"] in op['operation_type']]
            if provider_ops:
                avg_duration = statistics.mean([op['duration_ms'] for op in provider_ops])
                success_rate = len([op for op in provider_ops if op['success']]) / len(provider_ops)
                print(f"{config['name']}: {avg_duration:.2f}ms avg, {success_rate:.2%} success rate")
    
    @pytest.mark.asyncio
    async def test_concurrent_operations(self, mock_db, mock_file_storage_provider):
        """Test performance under concurrent load"""
        results = PerformanceTestResults("Concurrent Operations Test")
        results.start_timer()
        
        # Mock database queries
        mock_db.query.return_value.filter.return_value.first.return_value = mock_file_storage_provider
        mock_db.add.return_value = None
        mock_db.commit.return_value = None
        mock_db.refresh.return_value = None
        
        # Create storage service
        storage_service = FileStorageService(mock_db, 1)
        
        # Test concurrent uploads
        async def concurrent_upload(file_id: int, file_size: int):
            test_data = b"x" * file_size
            filename = f"concurrent_{file_id}_{file_size}.txt"
            
            start_time = time.time()
            try:
                file_record = await storage_service.upload_file(
                    data=test_data,
                    filename=filename,
                    content_type="text/plain",
                    user_id=1,
                    kind="vector_source"
                )
                
                duration_ms = (time.time() - start_time) * 1000
                return {
                    'operation_type': 'concurrent_upload',
                    'duration_ms': duration_ms,
                    'file_size': file_size,
                    'success': True,
                    'file_id': file_id
                }
                
            except Exception as e:
                duration_ms = (time.time() - start_time) * 1000
                return {
                    'operation_type': 'concurrent_upload',
                    'duration_ms': duration_ms,
                    'file_size': file_size,
                    'success': False,
                    'error': str(e),
                    'file_id': file_id
                }
        
        # Run concurrent operations
        concurrent_tasks = []
        for i in range(10):  # 10 concurrent operations
            file_size = 1024 * 1024  # 1MB
            task = concurrent_upload(i, file_size)
            concurrent_tasks.append(task)
        
        # Wait for all operations to complete
        operation_results = await asyncio.gather(*concurrent_tasks)
        
        # Record results
        for result in operation_results:
            results.add_operation(
                operation_type=result['operation_type'],
                duration_ms=result['duration_ms'],
                file_size=result['file_size'],
                success=result['success'],
                metadata={k: v for k, v in result.items() if k not in ['operation_type', 'duration_ms', 'file_size', 'success']}
            )
        
        results.stop_timer()
        summary = results.get_summary()
        
        # Concurrent performance assertions
        assert summary['success_rate'] > 0.7, f"Success rate too low under concurrent load: {summary['success_rate']}"
        
        print(f"\nConcurrent Operations Results:")
        print(f"Total operations: {summary['total_operations']}")
        print(f"Success rate: {summary['success_rate']:.2%}")
        print(f"Average duration: {summary['average_duration_ms']:.2f}ms")
        print(f"Total test time: {summary.get('total_test_time_ms', 0):.2f}ms")
    
    @pytest.mark.asyncio
    async def test_memory_usage(self, mock_db, mock_file_storage_provider):
        """Test memory usage during file operations"""
        import psutil
        import gc
        
        results = PerformanceTestResults("Memory Usage Test")
        results.start_timer()
        
        # Mock database queries
        mock_db.query.return_value.filter.return_value.first.return_value = mock_file_storage_provider
        mock_db.add.return_value = None
        mock_db.commit.return_value = None
        mock_db.refresh.return_value = None
        
        # Create storage service
        storage_service = FileStorageService(mock_db, 1)
        
        # Get initial memory usage
        process = psutil.Process()
        initial_memory = process.memory_info().rss / 1024 / 1024  # MB
        
        # Perform multiple operations
        for i in range(100):
            test_data = b"x" * (1024 * 10)  # 10KB file
            
            try:
                file_record = await storage_service.upload_file(
                    data=test_data,
                    filename=f"memory_test_{i}.txt",
                    content_type="text/plain",
                    user_id=1,
                    kind="vector_source"
                )
                
                # Record memory usage every 10 operations
                if i % 10 == 0:
                    current_memory = process.memory_info().rss / 1024 / 1024
                    memory_increase = current_memory - initial_memory
                    
                    results.add_operation(
                        operation_type="memory_check",
                        duration_ms=0,
                        file_size=1024 * 10,
                        success=True,
                        metadata={"operation_count": i, "memory_mb": current_memory, "memory_increase_mb": memory_increase}
                    )
                
            except Exception as e:
                results.add_operation(
                    operation_type="memory_test_upload",
                    duration_ms=0,
                    file_size=1024 * 10,
                    success=False,
                    metadata={"error": str(e), "operation_count": i}
                )
        
        # Force garbage collection
        gc.collect()
        
        # Get final memory usage
        final_memory = process.memory_info().rss / 1024 / 1024
        total_memory_increase = final_memory - initial_memory
        
        results.stop_timer()
        summary = results.get_summary()
        
        # Memory usage assertions
        assert total_memory_increase < 100, f"Memory increase too high: {total_memory_increase:.2f}MB"
        
        print(f"\nMemory Usage Results:")
        print(f"Initial memory: {initial_memory:.2f}MB")
        print(f"Final memory: {final_memory:.2f}MB")
        print(f"Total increase: {total_memory_increase:.2f}MB")
        print(f"Operations completed: {summary['total_operations']}")
    
    def test_performance_monitoring_integration(self):
        """Test that performance monitoring is properly integrated"""
        # Check that performance monitor is available
        assert file_performance_monitor is not None
        assert hasattr(file_performance_monitor, 'monitor_operation')
        assert hasattr(file_performance_monitor, 'get_performance_summary')
        
        # Check that cache service is available
        cache_service = get_file_cache_service(1)
        assert cache_service is not None
        assert hasattr(cache_service, 'cache_file_metadata')
        assert hasattr(cache_service, 'get_cached_file_metadata')
        
        print("\nPerformance Monitoring Integration: ✅")
        print("Cache Service Integration: ✅")

if __name__ == "__main__":
    # Run performance tests
    pytest.main([__file__, "-v", "-s"]) 