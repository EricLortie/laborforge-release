import pytest
import asyncio
from io import BytesIO
from datetime import datetime
from typing import BinaryIO, Dict, Any, List, Optional
from unittest.mock import Mock, AsyncMock
from modules.storage.base import BaseStorageProvider, StorageObjectRef, UploadResult
from modules.storage.factory import StorageProviderFactory


class MockStorageProvider(BaseStorageProvider):
    """Mock provider for testing interface compliance"""
    name = "mock"

    def __init__(self):
        super().__init__()
        self.mock = Mock()
        self.configured = True

    async def configure(self, config: Dict[str, Any]) -> None:
        """Configure the storage provider with connection details"""
        pass

    async def upload_file(self, file_data: BinaryIO, key: str,
                         content_type: str = None, metadata: Dict[str, str] = None) -> UploadResult:
        """Upload a file to storage"""
        data = file_data.read()
        return self.mock.upload_file(data, key, content_type, metadata)

    async def download_file(self, key: str) -> Optional[BinaryIO]:
        """Download a file from storage"""
        data = self.mock.download_file(key)
        if data:
            return BytesIO(data)
        return None

    async def delete_file(self, key: str) -> bool:
        """Delete a file from storage"""
        return self.mock.delete_file(key)

    async def file_exists(self, key: str) -> bool:
        """Check if a file exists in storage"""
        return self.mock.file_exists(key)

    async def get_file_info(self, key: str) -> Optional[StorageObjectRef]:
        """Get metadata for a file"""
        return self.mock.get_file_info(key)

    async def list_files(self, prefix: str = "", limit: int = 1000) -> List[StorageObjectRef]:
        """List files with optional prefix filtering"""
        return self.mock.list_files(prefix, limit)

    async def copy_file(self, source_key: str, dest_key: str) -> bool:
        """Copy a file within the same storage"""
        return self.mock.copy_file(source_key, dest_key)

    async def move_file(self, source_key: str, dest_key: str) -> bool:
        """Move a file within the same storage"""
        return self.mock.move_file(source_key, dest_key)

    # Methods for the tests (implementing mock behavior)
    async def put_bytes(self, data: bytes, key: str, content_type: str = None,
                       metadata: Dict[str, str] = None) -> UploadResult:
        """Put raw bytes to storage"""
        result = self.mock._put_object(key, data, content_type, metadata)
        return UploadResult(
            success=True,
            key=key,
            size=len(data),
            etag=result.get('etag'),
            version_id=result.get('version_id'),
            metadata=metadata
        )

    async def get_bytes(self, key: str, version_id: str = None) -> Optional[bytes]:
        """Get raw bytes from storage"""
        return self.mock._get_object(key, version_id)

    async def head(self, key: str, version_id: str = None) -> Optional[Dict[str, Any]]:
        """Get object metadata without downloading content"""
        return self.mock._head_object(key, version_id)

    async def presign_put(self, key: str, content_type: str, expires_s: int,
                         metadata: Dict[str, str] = None) -> str:
        """Generate a presigned URL for PUT"""
        return self.mock._presign_put(key, content_type, expires_s, metadata)

    async def presign_get(self, key: str, expires_s: int, version_id: str = None) -> str:
        """Generate a presigned URL for GET"""
        return self.mock._presign_get(key, expires_s, version_id)

    async def copy(self, src: StorageObjectRef, dest_key: str) -> UploadResult:
        """Copy an object within the same storage"""
        self.mock.copy_file(src.key, dest_key)
        return UploadResult(
            success=True,
            key=dest_key,
            size=src.size,
            etag='mock-etag'
        )


@pytest.fixture
def mock_provider():
    provider = MockStorageProvider()
    provider.mock._put_object.return_value = {'etag': 'mock-etag', 'version_id': None}
    provider.mock._get_object.return_value = b'test data'
    provider.mock._head_object.return_value = {
        'size_bytes': 9,
        'content_type': 'text/plain',
        'etag': 'mock-etag',
        'last_modified': '2024-01-01T00:00:00',
        'metadata': {},
        'version_id': None
    }
    provider.mock._presign_put.return_value = 'https://mock-upload-url'
    provider.mock._presign_get.return_value = 'https://mock-download-url'
    provider.mock.upload_file.return_value = UploadResult(
        success=True,
        key='test.txt',
        size=9,
        etag='abc123'
    )
    provider.mock.download_file.return_value = b'test data'
    provider.mock.delete_file.return_value = True
    provider.mock.file_exists.return_value = True
    provider.mock.copy_file.return_value = True
    provider.mock.move_file.return_value = True
    provider.mock.list_files.return_value = []
    return provider


@pytest.mark.asyncio
async def test_put_bytes_contract(mock_provider):
    """Test put_bytes method contract"""
    result = await mock_provider.put_bytes(
        data=b'test data',
        key='test.txt',
        content_type='text/plain',
        metadata={'test': 'value'}
    )

    assert isinstance(result, UploadResult)
    assert result.success == True
    assert result.key == 'test.txt'
    assert result.size == 9


@pytest.mark.asyncio
async def test_get_bytes_contract(mock_provider):
    """Test get_bytes method contract"""
    data = await mock_provider.get_bytes(key='test.txt')
    assert data == b'test data'


@pytest.mark.asyncio
async def test_head_contract(mock_provider):
    """Test head method contract"""
    metadata = await mock_provider.head(key='test.txt')
    assert metadata['size_bytes'] == 9
    assert metadata['content_type'] == 'text/plain'


@pytest.mark.asyncio
async def test_presign_contracts(mock_provider):
    """Test presigned URL contracts"""
    put_url = await mock_provider.presign_put(
        key='test.txt',
        content_type='text/plain',
        expires_s=3600,
        metadata={}
    )
    assert put_url == 'https://mock-upload-url'

    get_url = await mock_provider.presign_get(
        key='test.txt',
        expires_s=3600
    )
    assert get_url == 'https://mock-download-url'


@pytest.mark.asyncio
async def test_copy_contract(mock_provider):
    """Test copy method contract"""
    src = StorageObjectRef(
        key='source.txt',
        size=100,
        content_type='text/plain',
        last_modified=datetime.now()
    )

    result = await mock_provider.copy(src=src, dest_key='dest.txt')
    assert isinstance(result, UploadResult)
    assert result.key == 'dest.txt'


def test_storage_factory_registration():
    """Test provider registration and retrieval"""
    # Test available providers
    providers = StorageProviderFactory.get_available_providers()
    assert 'local' in providers
    assert 'aws_s3' in providers
    assert 'minio' in providers
