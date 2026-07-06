# Ecosystem API Keys Module

## Overview

The `modules/ecosystem_api_keys.py` module provides comprehensive API key management for the LaborForge platform. It handles storing, retrieving, and managing API keys per ecosystem with provider-specific configurations, encryption, and validation. This module is essential for multi-tenant API key management across different LLM providers.

## Purpose

This module handles:
- API key storage and retrieval per ecosystem and provider
- API key encryption and decryption for security
- Provider validation and configuration management
- API key validation and capability detection
- Custom endpoint and configuration management
- Provider capability and pricing information retrieval

## Key Components

### 1. EcosystemAPIKeyManager Class

#### **Purpose**
Centralized management of API keys stored per ecosystem with provider-specific configurations.

#### **Key Features**
- **Multi-tenant Support**: API keys isolated per ecosystem
- **Provider Integration**: Works with provider registry system
- **Encryption**: Secure storage of API keys using encryption module
- **Validation**: API key format and provider validation
- **Custom Configuration**: Support for custom endpoints and configurations
- **Capability Detection**: Retrieves provider capabilities and pricing

### 2. Core Methods

#### **`get_api_key(db: Session, ecosystem_id: int, provider: str) -> Optional[str]`**
**Purpose**: Get decrypted API key for a specific ecosystem and provider.

**Implementation**:
```python
@staticmethod
def get_api_key(db: Session, ecosystem_id: int, provider: str) -> Optional[str]:
    """Get decrypted API key for a specific ecosystem and provider."""
    try:
        # Validate provider is supported
        if not provider_registry.is_provider_available(provider):
            logger.warning(f"Provider {provider} is not supported")
            return None

        # Get the API key from the database
        api_key_record = db.query(EcosystemAPIKey).filter(
            EcosystemAPIKey.ecosystem_id == ecosystem_id,
            EcosystemAPIKey.provider == provider,
            EcosystemAPIKey.is_active == True
        ).first()

        if not api_key_record:
            logger.warning(f"No API key found for ecosystem {ecosystem_id} and provider {provider}")
            return None

        # Decrypt the API key
        try:
            decrypted_key = decrypt_api_key(api_key_record.api_key)
            logger.info(f"Successfully retrieved API key for ecosystem {ecosystem_id} and provider {provider}")
            return decrypted_key
        except Exception as e:
            logger.error(f"Failed to decrypt API key for ecosystem {ecosystem_id} and provider {provider}: {e}")
            return None

    except Exception as e:
        logger.error(f"Error retrieving API key for ecosystem {ecosystem_id} and provider {provider}: {e}")
        return None
```

**Features**:
- **Provider Validation**: Checks if provider is supported
- **Database Query**: Retrieves active API key record
- **Decryption**: Decrypts stored API key
- **Error Handling**: Comprehensive error handling and logging
- **Null Safety**: Returns None if no key found

#### **`get_api_key_record(db: Session, ecosystem_id: int, provider: str) -> Optional[EcosystemAPIKey]`**
**Purpose**: Get the full API key record for a specific ecosystem and provider.

**Features**:
- **Full Record Access**: Returns complete database record
- **Provider Validation**: Validates provider support
- **Active Key Filtering**: Only returns active API keys
- **Error Handling**: Comprehensive error handling

#### **`set_api_key(db: Session, ecosystem_id: int, provider: str, api_key: str, custom_endpoint: Optional[str] = None, custom_config: Optional[Dict[str, Any]] = None) -> bool`**
**Purpose**: Set encrypted API key for a specific ecosystem and provider with optional custom configuration.

**Implementation**:
```python
@staticmethod
def set_api_key(db: Session, ecosystem_id: int, provider: str, api_key: str,
               custom_endpoint: Optional[str] = None, custom_config: Optional[Dict[str, Any]] = None) -> bool:
    """Set encrypted API key for a specific ecosystem and provider with optional custom configuration."""
    try:
        # Validate provider is supported
        if not provider_registry.is_provider_available(provider):
            logger.error(f"Provider {provider} is not supported")
            return False

        # Validate API key format if provider requires it
        provider_config = provider_registry.get_provider_config(provider, ecosystem_id)
        if provider_config and provider_config.get("api_key_required", True) and not api_key:
            logger.error(f"API key is required for provider {provider}")
            return False

        # Encrypt the API key
        encrypted_key = encrypt_api_key(api_key) if api_key else ""

        # Check if an API key already exists for this ecosystem/provider
        existing_record = db.query(EcosystemAPIKey).filter(
            EcosystemAPIKey.ecosystem_id == ecosystem_id,
            EcosystemAPIKey.provider == provider
        ).first()

        if existing_record:
            # Update existing record
            existing_record.api_key = encrypted_key
            existing_record.is_active = True
            existing_record.custom_endpoint = custom_endpoint
            existing_record.custom_config = custom_config or {}
            logger.info(f"Updated API key for ecosystem {ecosystem_id} and provider {provider}")
        else:
            # Create new record
            new_record = EcosystemAPIKey(
                ecosystem_id=ecosystem_id,
                provider=provider,
                api_key=encrypted_key,
                is_active=True,
                custom_endpoint=custom_endpoint,
                custom_config=custom_config or {}
            )
            db.add(new_record)
            logger.info(f"Created new API key for ecosystem {ecosystem_id} and provider {provider}")

        db.commit()
        return True

    except Exception as e:
        logger.error(f"Error setting API key for ecosystem {ecosystem_id} and provider {provider}: {e}")
        db.rollback()
        return False
```

**Features**:
- **Provider Validation**: Validates provider support and requirements
- **API Key Validation**: Checks if API key is required and provided
- **Encryption**: Encrypts API key before storage
- **Update/Create Logic**: Updates existing or creates new records
- **Custom Configuration**: Supports custom endpoints and configurations
- **Transaction Safety**: Uses database transactions with rollback

#### **`delete_api_key(db: Session, ecosystem_id: int, provider: str) -> bool`**
**Purpose**: Delete API key for a specific ecosystem and provider.

**Features**:
- **Database Deletion**: Removes API key record from database
- **Transaction Safety**: Uses database transactions with rollback
- **Error Handling**: Comprehensive error handling and logging
- **Existence Check**: Checks if record exists before deletion

#### **`get_ecosystem_api_keys(db: Session, ecosystem_id: int) -> Dict[str, Dict[str, Any]]`**
**Purpose**: Get all API keys for an ecosystem with provider information.

**Implementation**:
```python
@staticmethod
def get_ecosystem_api_keys(db: Session, ecosystem_id: int) -> Dict[str, Dict[str, Any]]:
    """Get all API keys for an ecosystem with provider information."""
    try:
        api_keys = db.query(EcosystemAPIKey).filter(
            EcosystemAPIKey.ecosystem_id == ecosystem_id,
            EcosystemAPIKey.is_active == True
        ).all()

        result = {}
        for api_key in api_keys:
            provider_config = provider_registry.get_provider_config(api_key.provider)
            capabilities = provider_registry.get_provider_capabilities(ecosystem_id, api_key.provider)

            result[api_key.provider] = {
                "has_api_key": True,
                "is_active": api_key.is_active,
                "custom_endpoint": api_key.custom_endpoint,
                "custom_config": api_key.custom_config or {},
                "provider_info": {
                    "display_name": provider_config.get("display_name", api_key.provider.title()) if provider_config else api_key.provider.title(),
                    "provider_type": provider_config.get("provider_type", "unknown") if provider_config else "unknown",
                    "capabilities": capabilities
                }
            }

        # Add supported providers that don't have API keys
        registered_providers = provider_registry.get_registered_providers()
        for provider_name in registered_providers:
            if provider_name not in result:
                provider_config = provider_registry.get_provider_config(provider_name)
                capabilities = provider_registry.get_provider_capabilities(ecosystem_id, provider_name)

                result[provider_name] = {
                    "has_api_key": False,
                    "is_active": False,
                    "custom_endpoint": None,
                    "custom_config": {},
                    "provider_info": {
                        "display_name": provider_config.get("display_name", provider_name.title()) if provider_config else provider_name.title(),
                        "provider_type": provider_config.get("provider_type", "unknown") if provider_config else "unknown",
                        "capabilities": capabilities
                    }
                }

        return result

    except Exception as e:
        logger.error(f"Error getting ecosystem API keys for ecosystem {ecosystem_id}: {e}")
        return {}
```

**Features**:
- **Complete Provider List**: Returns all registered providers
- **API Key Status**: Shows which providers have API keys
- **Provider Information**: Includes display names and types
- **Capabilities**: Retrieves provider capabilities
- **Custom Configuration**: Includes custom endpoints and configs

#### **`has_api_key(db: Session, ecosystem_id: int, provider: str) -> bool`**
**Purpose**: Check if ecosystem has an API key for a specific provider.

**Features**:
- **Simple Boolean Check**: Returns True/False for API key existence
- **Active Key Filtering**: Only checks for active API keys
- **Error Handling**: Returns False on errors

#### **`validate_api_key(provider: str, api_key: str) -> Dict[str, Any]`**
**Purpose**: Validate an API key for a specific provider.

**Implementation**:
```python
@staticmethod
def validate_api_key(provider: str, api_key: str) -> Dict[str, Any]:
    """Validate an API key for a specific provider."""
    try:
        # Basic validation
        if not api_key or not api_key.strip():
            return {"valid": False, "error": "API key is empty"}

        # Provider-specific validation - use ecosystem 1 as default
        provider_config = provider_registry.get_provider_config(provider, 1)
        if not provider_config:
            return {"valid": False, "error": f"Provider {provider} is not supported"}

        # Add provider-specific validation logic here
        # For now, just check if it's not empty
        return {"valid": True, "provider": provider, "capabilities": provider_registry.get_provider_capabilities(1, provider)}

    except Exception as e:
        logger.error(f"Error validating API key for provider {provider}: {e}")
        return {"valid": False, "error": str(e)}
```

**Features**:
- **Basic Validation**: Checks for empty or whitespace-only keys
- **Provider Validation**: Validates provider support
- **Capability Detection**: Returns provider capabilities
- **Error Handling**: Returns validation errors

#### **`get_provider_configuration(provider: str) -> Dict[str, Any]`**
**Purpose**: Get provider configuration and requirements.

**Features**:
- **Provider Information**: Display name, type, base URL
- **Requirements**: API key requirements
- **Capabilities**: Provider capabilities
- **Pricing**: Pricing information
- **Rate Limits**: Rate limit information

#### **`get_provider_full_configuration(db: Session, ecosystem_id: int, provider: str) -> Dict[str, Any]`**
**Purpose**: Get full provider configuration including API key (masked) and custom settings.

**Implementation**:
```python
@staticmethod
def get_provider_full_configuration(db: Session, ecosystem_id: int, provider: str) -> Dict[str, Any]:
    """Get full provider configuration including API key (masked) and custom settings."""
    try:
        # Get provider config from registry
        provider_config = provider_registry.get_provider_config(provider, ecosystem_id)
        if not provider_config:
            return {}

        # Get current API key record
        api_key_record = db.query(EcosystemAPIKey).filter(
            EcosystemAPIKey.ecosystem_id == ecosystem_id,
            EcosystemAPIKey.provider == provider,
            EcosystemAPIKey.is_active == True
        ).first()

        # Get capabilities
        capabilities = provider_registry.get_provider_capabilities(ecosystem_id, provider)

        # Safely handle API key masking
        api_key_masked = None
        if api_key_record and api_key_record.api_key:
            try:
                api_key_masked = "••••••••" + api_key_record.api_key[-4:]
            except (AttributeError, IndexError):
                api_key_masked = "••••••••••••"

        result = {
            "name": provider,
            "display_name": provider_config.get("display_name", provider.title()),
            "provider_type": provider_config.get("provider_type", "unknown"),
            "base_url": provider_config.get("config_data", {}).get("base_url", ""),
            "api_key_required": provider_config.get("api_key_required", True),
            "capabilities": capabilities,
            "pricing": provider_config.get("pricing", {}),
            "rate_limits": provider_config.get("rate_limits", {}),
            "has_api_key": api_key_record is not None,
            "api_key_masked": api_key_masked,
            "custom_endpoint": api_key_record.custom_endpoint if api_key_record else None,
            "custom_config": api_key_record.custom_config if api_key_record else {}
        }

        return result

    except Exception as e:
        logger.error(f"Error getting full provider configuration for {provider}: {e}")
        return {}
```

**Features**:
- **Complete Configuration**: All provider configuration data
- **API Key Masking**: Shows masked API key for security
- **Custom Settings**: Includes custom endpoints and configurations
- **Capability Information**: Full capability details
- **Security**: Masks sensitive API key information

### 3. Global Instance

#### **`ecosystem_api_key_manager`**
**Purpose**: Global instance of the EcosystemAPIKeyManager for use throughout the application.

```python
# Global instance
ecosystem_api_key_manager = EcosystemAPIKeyManager()
```

## Integration with Other Modules

### 1. Database Models
```python
from modules.models import EcosystemAPIKey, Ecosystem
```

**EcosystemAPIKey Model Fields**:
- `ecosystem_id`: Foreign key to Ecosystem
- `provider`: Provider name (e.g., "openai", "anthropic")
- `api_key`: Encrypted API key
- `is_active`: Active status flag
- `custom_endpoint`: Custom provider endpoint
- `custom_config`: Custom provider configuration

### 2. Encryption Module
```python
from modules.encryption import encrypt_api_key, decrypt_api_key
```

**Security Features**:
- **Encryption**: API keys encrypted before storage
- **Decryption**: API keys decrypted when retrieved
- **Secure Storage**: No plaintext API keys in database

### 3. Provider Registry
```python
from modules.providers.registry import provider_registry
```

**Integration Features**:
- **Provider Validation**: Validates provider support
- **Configuration Retrieval**: Gets provider configurations
- **Capability Detection**: Retrieves provider capabilities
- **Registry Integration**: Works with provider registry system

## Usage Examples

### 1. Basic API Key Management
```python
from modules.ecosystem_api_keys import ecosystem_api_key_manager
from modules.database import get_db_session

# Get API key for ecosystem
for db in get_db_session():
    api_key = ecosystem_api_key_manager.get_api_key(db, ecosystem_id=1, provider="openai")
    if api_key:
        print(f"OpenAI API key found: {api_key[:10]}...")
    break

# Set API key for ecosystem
for db in get_db_session():
    success = ecosystem_api_key_manager.set_api_key(
        db, 
        ecosystem_id=1, 
        provider="openai", 
        api_key="sk-1234567890abcdef"
    )
    if success:
        print("API key set successfully")
    break
```

### 2. Provider Configuration
```python
# Get provider configuration
config = ecosystem_api_key_manager.get_provider_configuration("openai")
print(f"Provider: {config['display_name']}")
print(f"Type: {config['provider_type']}")
print(f"API Key Required: {config['api_key_required']}")
print(f"Capabilities: {config['capabilities']}")

# Get full configuration with masked API key
for db in get_db_session():
    full_config = ecosystem_api_key_manager.get_provider_full_configuration(db, 1, "openai")
    print(f"Has API Key: {full_config['has_api_key']}")
    print(f"Masked Key: {full_config['api_key_masked']}")
    print(f"Custom Endpoint: {full_config['custom_endpoint']}")
    break
```

### 3. Ecosystem API Key Overview
```python
# Get all API keys for an ecosystem
for db in get_db_session():
    api_keys = ecosystem_api_key_manager.get_ecosystem_api_keys(db, ecosystem_id=1)
    
    for provider, info in api_keys.items():
        print(f"Provider: {provider}")
        print(f"  Has API Key: {info['has_api_key']}")
        print(f"  Active: {info['is_active']}")
        print(f"  Display Name: {info['provider_info']['display_name']}")
        print(f"  Capabilities: {info['provider_info']['capabilities']}")
        if info['custom_endpoint']:
            print(f"  Custom Endpoint: {info['custom_endpoint']}")
    break
```

### 4. API Key Validation
```python
# Validate API key
validation_result = ecosystem_api_key_manager.validate_api_key("openai", "sk-1234567890abcdef")
if validation_result["valid"]:
    print("API key is valid")
    print(f"Capabilities: {validation_result['capabilities']}")
else:
    print(f"Validation error: {validation_result['error']}")
```

### 5. Custom Configuration
```python
# Set API key with custom configuration
for db in get_db_session():
    success = ecosystem_api_key_manager.set_api_key(
        db,
        ecosystem_id=1,
        provider="openai",
        api_key="sk-1234567890abcdef",
        custom_endpoint="https://api.openai.com/v1",
        custom_config={
            "timeout": 30,
            "max_retries": 3,
            "temperature": 0.7
        }
    )
    if success:
        print("API key with custom config set successfully")
    break
```

## Security Considerations

### 1. API Key Encryption
- **Encryption at Rest**: All API keys encrypted before database storage
- **Decryption on Demand**: API keys decrypted only when needed
- **No Plaintext Storage**: No plaintext API keys stored anywhere

### 2. API Key Masking
- **Display Masking**: API keys masked when displayed (••••••••1234)
- **Logging Safety**: No plaintext API keys in logs
- **Error Handling**: Safe error handling without exposing keys

### 3. Access Control
- **Ecosystem Isolation**: API keys isolated per ecosystem
- **Provider Validation**: Only supported providers allowed
- **Active Status**: Only active API keys retrieved

### 4. Validation
- **Format Validation**: Basic API key format validation
- **Provider Validation**: Provider support validation
- **Required Field Validation**: Required field validation

## Error Handling

### 1. Database Errors
```python
try:
    api_key = ecosystem_api_key_manager.get_api_key(db, ecosystem_id, provider)
except Exception as e:
    logger.error(f"Database error: {e}")
    return None
```

### 2. Encryption Errors
```python
try:
    decrypted_key = decrypt_api_key(api_key_record.api_key)
except Exception as e:
    logger.error(f"Decryption error: {e}")
    return None
```

### 3. Provider Validation Errors
```python
if not provider_registry.is_provider_available(provider):
    logger.warning(f"Provider {provider} is not supported")
    return None
```

## Performance Considerations

### 1. Database Queries
- **Efficient Queries**: Uses indexed queries on ecosystem_id and provider
- **Active Filtering**: Filters for active API keys only
- **Single Queries**: Minimizes database round trips

### 2. Encryption/Decryption
- **On-Demand Decryption**: API keys decrypted only when needed
- **Caching**: Consider implementing caching for frequently accessed keys
- **Batch Operations**: Supports batch operations for multiple providers

### 3. Provider Registry Integration
- **Registry Caching**: Provider registry may cache configurations
- **Capability Caching**: Capabilities may be cached for performance
- **Configuration Caching**: Provider configurations may be cached

## Dependencies

### External Libraries
- **`sqlalchemy`**: Database ORM and session management
- **`logging`**: Error and debug logging

### Internal Modules
- **`modules.models`**: Database models (EcosystemAPIKey, Ecosystem)
- **`modules.encryption`**: API key encryption and decryption
- **`modules.providers.registry`**: Provider registry and configuration

## Testing

### Unit Tests
- Test API key storage and retrieval
- Test encryption and decryption
- Test provider validation
- Test custom configuration handling
- Test error handling scenarios

### Integration Tests
- Test database integration
- Test provider registry integration
- Test encryption module integration
- Test ecosystem isolation

### Security Tests
- Test API key encryption/decryption
- Test API key masking
- Test access control
- Test error handling without information leakage

## Maintenance

### Regular Tasks
- Monitor API key usage patterns
- Review provider configurations
- Update provider validation logic
- Monitor encryption/decryption performance
- Review error handling and logging

### Monitoring
- Track API key retrieval success rates
- Monitor provider validation failures
- Alert on encryption/decryption errors
- Monitor database query performance

## Future Enhancements

### Planned Features
- **API Key Rotation**: Automatic API key rotation
- **Usage Tracking**: API key usage tracking and monitoring
- **Rate Limiting**: Provider-specific rate limiting
- **Audit Logging**: Comprehensive audit logging for API key operations
- **Bulk Operations**: Bulk API key management operations

### Security Improvements
- **Enhanced Encryption**: More sophisticated encryption algorithms
- **Key Derivation**: Key derivation functions for enhanced security
- **Access Logging**: Detailed access logging for API keys
- **Expiration Management**: API key expiration and renewal
