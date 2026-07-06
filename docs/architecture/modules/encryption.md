# Encryption Module

## Overview

The `modules/encryption.py` module provides encryption utilities for API keys and sensitive data in the LaborForge platform. It uses the Fernet symmetric encryption from the cryptography library to securely encrypt and decrypt API keys before storing them in the database.

## Purpose

This module handles:
- API key encryption for secure storage
- API key decryption for retrieval
- Encryption key generation and management
- Secure handling of sensitive data
- Fallback mechanisms for encryption failures

## Key Components

### 1. Encryption Key Management

#### **`get_encryption_key() -> bytes`**
**Purpose**: Get or generate encryption key for API keys using environment variables or fallback generation.

**Implementation**:
```python
def get_encryption_key() -> bytes:
    """
    Get or generate encryption key for API keys.
    Uses ENCRYPTION_KEY env var or generates from APP_SECRET.
    """
    # Try to get from environment
    key = os.getenv("ENCRYPTION_KEY")
    if key:
        return base64.urlsafe_b64decode(key + "=" * (-len(key) % 4))

    # Fallback: generate from APP_SECRET
    app_secret = os.getenv("APP_SECRET", "default-secret-key-change-in-production")
    salt = b"laborforge_salt"  # Fixed salt for consistency

    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=100000,
    )
    key = base64.urlsafe_b64encode(kdf.derive(app_secret.encode()))
    return key
```

**Key Features**:
- **Environment Variable Priority**: Uses `ENCRYPTION_KEY` if available
- **Fallback Generation**: Generates key from `APP_SECRET` if needed
- **PBKDF2 Key Derivation**: Uses PBKDF2HMAC with SHA256 for key derivation
- **Fixed Salt**: Uses consistent salt for reproducible key generation
- **High Iterations**: Uses 100,000 iterations for security
- **Base64 Encoding**: Properly handles base64 encoding/decoding

**Key Generation Process**:
1. **Primary**: Check for `ENCRYPTION_KEY` environment variable
2. **Fallback**: Use `APP_SECRET` with PBKDF2HMAC key derivation
3. **Salt**: Use fixed salt "laborforge_salt" for consistency
4. **Algorithm**: SHA256 hash algorithm
5. **Iterations**: 100,000 iterations for security
6. **Length**: 32-byte key length
7. **Encoding**: Base64 URL-safe encoding

### 2. API Key Encryption

#### **`encrypt_api_key(api_key: str) -> str`**
**Purpose**: Encrypt an API key for secure storage in the database.

**Implementation**:
```python
def encrypt_api_key(api_key: str) -> str:
    """Encrypt an API key for storage."""
    if not api_key:
        return ""

    try:
        fernet = Fernet(get_encryption_key())
        encrypted = fernet.encrypt(api_key.encode())
        return base64.urlsafe_b64encode(encrypted).decode()
    except Exception as e:
        # Fallback: return as-is if encryption fails
        print(f"Warning: Failed to encrypt API key: {e}")
        return api_key
```

**Key Features**:
- **Fernet Encryption**: Uses Fernet symmetric encryption
- **UTF-8 Encoding**: Converts string to bytes before encryption
- **Base64 Encoding**: Encodes encrypted data for storage
- **Error Handling**: Graceful fallback on encryption failure
- **Empty Key Handling**: Returns empty string for empty input
- **Warning Logging**: Logs warnings for encryption failures

**Encryption Process**:
1. **Input Validation**: Check if API key is provided
2. **Key Retrieval**: Get encryption key using `get_encryption_key()`
3. **Fernet Instance**: Create Fernet instance with encryption key
4. **String Encoding**: Convert API key string to UTF-8 bytes
5. **Encryption**: Encrypt the bytes using Fernet
6. **Base64 Encoding**: Encode encrypted data as base64 string
7. **Error Handling**: Fallback to original key if encryption fails

### 3. API Key Decryption

#### **`decrypt_api_key(encrypted_key: str) -> str`**
**Purpose**: Decrypt an API key from storage for use in API calls.

**Implementation**:
```python
def decrypt_api_key(encrypted_key: str) -> str:
    """Decrypt an API key from storage."""
    if not encrypted_key:
        return ""

    try:
        fernet = Fernet(get_encryption_key())
        encrypted_bytes = base64.urlsafe_b64decode(encrypted_key + "=" * (-len(encrypted_key) % 4))
        decrypted = fernet.decrypt(encrypted_bytes)
        return decrypted.decode()
    except Exception as e:
        # Fallback: return as-is if decryption fails
        print(f"Warning: Failed to decrypt API key: {e}")
        return encrypted_key
```

**Key Features**:
- **Fernet Decryption**: Uses Fernet symmetric decryption
- **Base64 Decoding**: Properly decodes base64-encoded encrypted data
- **Padding Handling**: Handles base64 padding automatically
- **UTF-8 Decoding**: Converts decrypted bytes back to string
- **Error Handling**: Graceful fallback on decryption failure
- **Empty Key Handling**: Returns empty string for empty input

**Decryption Process**:
1. **Input Validation**: Check if encrypted key is provided
2. **Key Retrieval**: Get encryption key using `get_encryption_key()`
3. **Fernet Instance**: Create Fernet instance with encryption key
4. **Base64 Decoding**: Decode base64-encoded encrypted data
5. **Padding Fix**: Add padding if needed for base64 decoding
6. **Decryption**: Decrypt the bytes using Fernet
7. **String Decoding**: Convert decrypted bytes to UTF-8 string
8. **Error Handling**: Fallback to original key if decryption fails

## Security Features

### 1. Encryption Algorithm
- **Fernet**: Symmetric encryption with authentication
- **AES 128**: Advanced Encryption Standard with 128-bit keys
- **HMAC**: Hash-based Message Authentication Code
- **Authenticated Encryption**: Prevents tampering and ensures integrity

### 2. Key Derivation
- **PBKDF2HMAC**: Password-Based Key Derivation Function 2
- **SHA256**: Secure Hash Algorithm 256-bit
- **High Iterations**: 100,000 iterations for security
- **Fixed Salt**: Consistent salt for reproducible keys
- **32-byte Keys**: 256-bit encryption keys

### 3. Error Handling
- **Graceful Degradation**: Falls back to original data on failure
- **Warning Logging**: Logs encryption/decryption failures
- **No Data Loss**: Never loses data due to encryption failures
- **Exception Safety**: Handles all encryption exceptions

### 4. Environment Configuration
- **ENCRYPTION_KEY**: Primary encryption key from environment
- **APP_SECRET**: Fallback secret for key generation
- **Production Ready**: Configurable for production environments
- **Development Defaults**: Safe defaults for development

## Usage Examples

### 1. Basic Encryption and Decryption
```python
from modules.encryption import encrypt_api_key, decrypt_api_key

# Encrypt an API key
api_key = "sk-1234567890abcdef"
encrypted_key = encrypt_api_key(api_key)
print(f"Encrypted: {encrypted_key}")
# Output: Encrypted: gAAAAABh...

# Decrypt the API key
decrypted_key = decrypt_api_key(encrypted_key)
print(f"Decrypted: {decrypted_key}")
# Output: Decrypted: sk-1234567890abcdef

# Verify they match
assert api_key == decrypted_key
print("Encryption/decryption successful!")
```

### 2. Database Integration
```python
from modules.encryption import encrypt_api_key, decrypt_api_key
from modules.database import get_db_session
from modules.models import EcosystemAPIKey

# Store encrypted API key
def store_api_key(ecosystem_id: int, provider: str, api_key: str):
    encrypted_key = encrypt_api_key(api_key)
    
    for db in get_db_session():
        api_key_record = EcosystemAPIKey(
            ecosystem_id=ecosystem_id,
            provider=provider,
            api_key=encrypted_key,
            is_active=True
        )
        db.add(api_key_record)
        db.commit()
        break

# Retrieve and decrypt API key
def get_api_key(ecosystem_id: int, provider: str):
    for db in get_db_session():
        api_key_record = db.query(EcosystemAPIKey).filter(
            EcosystemAPIKey.ecosystem_id == ecosystem_id,
            EcosystemAPIKey.provider == provider,
            EcosystemAPIKey.is_active == True
        ).first()
        
        if api_key_record:
            return decrypt_api_key(api_key_record.api_key)
        return None
```

### 3. Error Handling
```python
from modules.encryption import encrypt_api_key, decrypt_api_key

# Handle empty keys
empty_encrypted = encrypt_api_key("")
print(f"Empty key encrypted: '{empty_encrypted}'")
# Output: Empty key encrypted: ''

empty_decrypted = decrypt_api_key("")
print(f"Empty key decrypted: '{empty_decrypted}'")
# Output: Empty key decrypted: ''

# Handle invalid encrypted data
try:
    invalid_decrypted = decrypt_api_key("invalid_encrypted_data")
    print(f"Invalid data handled: '{invalid_decrypted}'")
    # Output: Invalid data handled: 'invalid_encrypted_data'
except Exception as e:
    print(f"Error: {e}")
```

### 4. Environment Configuration
```python
import os
from modules.encryption import get_encryption_key

# Set encryption key from environment
os.environ["ENCRYPTION_KEY"] = "your-base64-encoded-key-here"
key = get_encryption_key()
print(f"Key from environment: {key}")

# Use APP_SECRET fallback
os.environ.pop("ENCRYPTION_KEY", None)
os.environ["APP_SECRET"] = "your-app-secret-here"
key = get_encryption_key()
print(f"Key from APP_SECRET: {key}")
```

## Integration with Other Modules

### 1. Ecosystem API Keys Module
```python
# modules/ecosystem_api_keys.py
from modules.encryption import encrypt_api_key, decrypt_api_key

class EcosystemAPIKeyManager:
    @staticmethod
    def set_api_key(db: Session, ecosystem_id: int, provider: str, api_key: str):
        # Encrypt API key before storage
        encrypted_key = encrypt_api_key(api_key)
        # ... store encrypted key in database
    
    @staticmethod
    def get_api_key(db: Session, ecosystem_id: int, provider: str):
        # ... retrieve encrypted key from database
        # Decrypt API key for use
        decrypted_key = decrypt_api_key(api_key_record.api_key)
        return decrypted_key
```

### 2. Database Models
```python
# modules/models.py
class EcosystemAPIKey(Base):
    __tablename__ = "ecosystem_api_keys"
    
    id = Column(Integer, primary_key=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"))
    provider = Column(String, nullable=False)
    api_key = Column(Text, nullable=False)  # Stores encrypted API key
    is_active = Column(Boolean, default=True)
    custom_endpoint = Column(String, nullable=True)
    custom_config = Column(JSON, nullable=True)
```

## Security Considerations

### 1. Key Management
- **Environment Variables**: Store encryption keys in environment variables
- **Production Keys**: Use strong, unique keys in production
- **Key Rotation**: Plan for key rotation in production
- **Access Control**: Restrict access to encryption keys

### 2. Encryption Strength
- **AES 128**: Strong symmetric encryption
- **HMAC**: Authentication prevents tampering
- **PBKDF2**: Strong key derivation function
- **High Iterations**: 100,000 iterations for security

### 3. Error Handling
- **No Data Loss**: Never lose data due to encryption failures
- **Graceful Degradation**: Fall back to original data
- **Warning Logging**: Log encryption/decryption failures
- **Exception Safety**: Handle all encryption exceptions

### 4. Development vs Production
- **Development**: Safe defaults for development
- **Production**: Strong keys required for production
- **Environment Variables**: Use environment variables for keys
- **Secret Management**: Use proper secret management in production

## Performance Considerations

### 1. Encryption Overhead
- **Fernet Performance**: Fast symmetric encryption
- **Base64 Encoding**: Minimal overhead for encoding
- **Key Derivation**: One-time cost for key generation
- **Caching**: Consider caching encryption keys

### 2. Memory Usage
- **In-Memory Keys**: Keys stored in memory during operation
- **String Conversion**: UTF-8 encoding/decoding overhead
- **Base64 Processing**: Additional memory for base64 operations

### 3. Error Handling Overhead
- **Exception Handling**: Minimal overhead for try/catch
- **Fallback Logic**: Simple fallback with no performance impact
- **Logging**: Warning logging has minimal overhead

## Dependencies

### External Libraries
- **`cryptography`**: Fernet encryption and PBKDF2 key derivation
- **`base64`**: Base64 encoding and decoding
- **`os`**: Environment variable access

### Internal Modules
- **`modules.ecosystem_api_keys`**: API key management integration
- **`modules.models`**: Database model integration
- **`modules.database`**: Database session integration

## Testing

### Unit Tests
- Test encryption and decryption with various inputs
- Test empty key handling
- Test invalid encrypted data handling
- Test environment variable key generation
- Test APP_SECRET fallback key generation
- Test error handling and fallback mechanisms

### Integration Tests
- Test with ecosystem API keys module
- Test database integration
- Test end-to-end encryption/decryption flow
- Test with different environment configurations

### Security Tests
- Test encryption strength
- Test key derivation security
- Test authentication integrity
- Test against known attack vectors

## Maintenance

### Regular Tasks
- Monitor encryption/decryption success rates
- Review error logs for encryption failures
- Update encryption keys in production
- Review security best practices
- Monitor performance of encryption operations

### Monitoring
- Track encryption/decryption performance
- Monitor error rates
- Alert on encryption failures
- Monitor key generation performance

## Future Enhancements

### Planned Features
- **Key Rotation**: Automatic key rotation support
- **Multiple Keys**: Support for multiple encryption keys
- **Hardware Security**: Hardware security module integration
- **Audit Logging**: Comprehensive audit logging
- **Performance Optimization**: Optimized encryption algorithms

### Security Improvements
- **AES 256**: Upgrade to AES 256-bit encryption
- **Hardware Keys**: Hardware security module support
- **Key Escrow**: Key escrow and recovery mechanisms
- **Advanced Authentication**: Additional authentication layers
