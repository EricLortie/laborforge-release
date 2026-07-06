# Cascading Configuration Module

## Overview

The `modules/cascading_config.py` module provides a hierarchical configuration management system for the LaborForge platform. It implements a cascading configuration pattern where settings flow from system defaults through ecosystem-specific overrides to provide flexible, multi-tenant configuration management.

## Purpose

This module handles:
- Hierarchical configuration management across ecosystems
- System prompt and ecosystem prompt management
- Tool-specific configuration overrides
- API key management and provider configuration
- Vector provider configuration management
- Configuration inheritance and fallback mechanisms

## Key Components

### 1. CascadingConfigManager Class

#### Purpose
**Primary class for managing cascading configuration across the platform.**

**Key Features**:
- Hierarchical configuration resolution
- Ecosystem-specific configuration overrides
- System-wide default configuration
- Configuration inheritance and fallback
- Multi-tenant configuration isolation

#### Configuration Hierarchy
```
1. Ecosystem-specific overrides (ecosystem_tool_configs, ecosystem_api_keys)
2. Ecosystem defaults (ecosystems.system_prompt, ecosystems.ecosystem_prompt, ecosystems.settings)
3. System defaults (ecosystem_id = 1)
4. Hardcoded defaults
```

### 2. Configuration Methods

#### `get_system_prompt(ecosystem_id: int) -> str`
**Purpose**: Get the system prompt for an ecosystem with cascading fallback.

**Resolution Order**:
1. Ecosystem-specific system prompt
2. System ecosystem (id = 1) default
3. Hardcoded default

**Example**:
```python
config_manager = CascadingConfigManager()
system_prompt = config_manager.get_system_prompt(ecosystem_id=2)
```

#### `get_ecosystem_prompt(ecosystem_id: int) -> str`
**Purpose**: Get the ecosystem prompt for an ecosystem with cascading fallback.

**Resolution Order**:
1. Ecosystem-specific ecosystem prompt
2. System ecosystem (id = 1) default
3. Hardcoded default

**Example**:
```python
ecosystem_prompt = config_manager.get_ecosystem_prompt(ecosystem_id=2)
```

#### `get_tool_config(ecosystem_id: int, tool_name: str) -> Dict[str, Any]`
**Purpose**: Get tool-specific configuration with cascading fallback.

**Resolution Order**:
1. Ecosystem-specific tool configuration
2. System ecosystem (id = 1) tool configuration
3. Hardcoded tool defaults

**Example**:
```python
tool_config = config_manager.get_tool_config(ecosystem_id=2, tool_name="web_search")
```

#### `get_provider_config(ecosystem_id: int, provider: str) -> Dict[str, Any]`
**Purpose**: Get provider configuration with cascading fallback.

**Resolution Order**:
1. Ecosystem-specific provider configuration
2. System ecosystem (id = 1) provider configuration
3. Hardcoded provider defaults

**Example**:
```python
provider_config = config_manager.get_provider_config(ecosystem_id=2, provider="openai")
```

#### `get_vector_provider_config(ecosystem_id: int, provider: str) -> Dict[str, Any]`
**Purpose**: Get vector provider configuration with cascading fallback.

**Resolution Order**:
1. Ecosystem-specific vector provider configuration
2. System ecosystem (id = 1) vector provider configuration
3. Hardcoded vector provider defaults

**Example**:
```python
vector_config = config_manager.get_vector_provider_config(ecosystem_id=2, provider="chroma")
```

### 3. Configuration Data Sources

#### Database Tables
- **`ecosystems`**: Ecosystem settings and prompts
- **`ecosystem_tool_configs`**: Tool-specific configurations
- **`ecosystem_api_keys`**: API key management
- **`ecosystem_vector_providers`**: Vector provider configurations

#### Configuration Fields
- **`ecosystems.system_prompt`**: Global system prompt
- **`ecosystems.ecosystem_prompt`**: Ecosystem-specific prompt
- **`ecosystems.settings`**: General ecosystem settings (JSON)
- **`ecosystem_tool_configs.config`**: Tool configuration (JSON)
- **`ecosystem_api_keys.custom_config`**: Provider custom configuration (JSON)

## Configuration Hierarchy

### 1. System Ecosystem (ID = 1)
**Purpose**: Admin ecosystem that provides default configurations.

**Configuration Sources**:
- System-wide settings and prompts
- Default tool configurations
- Default provider configurations
- Default vector provider configurations

**Example**:
```python
# System ecosystem provides defaults
system_ecosystem = {
    "system_prompt": "You are a helpful AI assistant...",
    "ecosystem_prompt": "You are working in the LaborForge ecosystem...",
    "settings": {
        "default_model": "gpt-4",
        "max_tokens": 2000,
        "temperature": 0.7
    }
}
```

### 2. Custom Ecosystems (ID > 1)
**Purpose**: Custom ecosystems that can override system defaults.

**Configuration Sources**:
- Ecosystem-specific settings and prompts
- Custom tool configurations
- Custom provider configurations
- Custom vector provider configurations

**Example**:
```python
# Custom ecosystem overrides defaults
custom_ecosystem = {
    "system_prompt": "You are a specialized research assistant...",
    "ecosystem_prompt": "You are working in the Research ecosystem...",
    "settings": {
        "default_model": "gpt-4-turbo",
        "max_tokens": 4000,
        "temperature": 0.5
    }
}
```

### 3. Configuration Inheritance
**Purpose**: Ecosystems inherit from system defaults and can override specific settings.

**Inheritance Pattern**:
```python
def resolve_config(ecosystem_id: int, config_key: str):
    # 1. Check ecosystem-specific configuration
    ecosystem_config = get_ecosystem_config(ecosystem_id, config_key)
    if ecosystem_config:
        return ecosystem_config
    
    # 2. Fall back to system ecosystem (id = 1)
    system_config = get_ecosystem_config(1, config_key)
    if system_config:
        return system_config
    
    # 3. Use hardcoded default
    return get_hardcoded_default(config_key)
```

## Usage Examples

### 1. Basic Configuration Retrieval
```python
from modules.cascading_config import CascadingConfigManager

# Initialize configuration manager
config_manager = CascadingConfigManager()

# Get system prompt for ecosystem
system_prompt = config_manager.get_system_prompt(ecosystem_id=2)
print(f"System prompt: {system_prompt}")

# Get ecosystem prompt for ecosystem
ecosystem_prompt = config_manager.get_ecosystem_prompt(ecosystem_id=2)
print(f"Ecosystem prompt: {ecosystem_prompt}")

# Get tool configuration
tool_config = config_manager.get_tool_config(ecosystem_id=2, tool_name="web_search")
print(f"Tool config: {tool_config}")
```

### 2. Provider Configuration
```python
# Get provider configuration
provider_config = config_manager.get_provider_config(ecosystem_id=2, provider="openai")
print(f"Provider config: {provider_config}")

# Get vector provider configuration
vector_config = config_manager.get_vector_provider_config(ecosystem_id=2, provider="chroma")
print(f"Vector config: {vector_config}")
```

### 3. Configuration Override Example
```python
# System ecosystem (id = 1) has default configuration
system_config = config_manager.get_tool_config(ecosystem_id=1, tool_name="web_search")
print(f"System tool config: {system_config}")
# Output: {"max_results": 10, "timeout": 30}

# Custom ecosystem (id = 2) overrides specific settings
custom_config = config_manager.get_tool_config(ecosystem_id=2, tool_name="web_search")
print(f"Custom tool config: {custom_config}")
# Output: {"max_results": 20, "timeout": 30, "custom_param": "value"}
```

### 4. Multi-Ecosystem Configuration
```python
# Get configurations for multiple ecosystems
ecosystems = [1, 2, 3]
for ecosystem_id in ecosystems:
    system_prompt = config_manager.get_system_prompt(ecosystem_id)
    tool_config = config_manager.get_tool_config(ecosystem_id, "web_search")
    
    print(f"Ecosystem {ecosystem_id}:")
    print(f"  System prompt: {system_prompt[:50]}...")
    print(f"  Tool config: {tool_config}")
```

## Configuration Management

### 1. Setting Configuration
```python
# Set ecosystem-specific configuration
def set_ecosystem_config(ecosystem_id: int, config_type: str, config_data: Dict[str, Any]):
    if config_type == "system_prompt":
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        ecosystem.system_prompt = config_data["prompt"]
        db.commit()
    
    elif config_type == "tool_config":
        tool_config = EcosystemToolConfig(
            ecosystem_id=ecosystem_id,
            tool_name=config_data["tool_name"],
            config=config_data["config"]
        )
        db.add(tool_config)
        db.commit()
```

### 2. Configuration Validation
```python
def validate_config(config: Dict[str, Any], config_type: str) -> bool:
    """Validate configuration data before saving."""
    if config_type == "tool_config":
        required_fields = ["tool_name", "config"]
        return all(field in config for field in required_fields)
    
    elif config_type == "provider_config":
        required_fields = ["provider", "config"]
        return all(field in config for field in required_fields)
    
    return True
```

### 3. Configuration Backup and Restore
```python
def backup_ecosystem_config(ecosystem_id: int) -> Dict[str, Any]:
    """Backup ecosystem configuration."""
    config_manager = CascadingConfigManager()
    
    backup = {
        "ecosystem_id": ecosystem_id,
        "system_prompt": config_manager.get_system_prompt(ecosystem_id),
        "ecosystem_prompt": config_manager.get_ecosystem_prompt(ecosystem_id),
        "tool_configs": {},
        "provider_configs": {},
        "vector_configs": {}
    }
    
    # Backup tool configurations
    tool_configs = db.query(EcosystemToolConfig).filter(
        EcosystemToolConfig.ecosystem_id == ecosystem_id
    ).all()
    
    for tool_config in tool_configs:
        backup["tool_configs"][tool_config.tool_name] = tool_config.config
    
    return backup
```

## Error Handling

### 1. Configuration Not Found
```python
try:
    config = config_manager.get_tool_config(ecosystem_id=999, tool_name="nonexistent")
except Exception as e:
    print(f"Configuration error: {e}")
    # Handle missing configuration
```

### 2. Invalid Configuration Data
```python
try:
    # Validate configuration before saving
    if not validate_config(config_data, "tool_config"):
        raise ValueError("Invalid configuration data")
    
    # Save configuration
    save_config(ecosystem_id, config_data)
except ValueError as e:
    print(f"Validation error: {e}")
    # Handle validation error
```

### 3. Database Connection Issues
```python
try:
    config_manager = CascadingConfigManager()
    config = config_manager.get_system_prompt(ecosystem_id=1)
except Exception as e:
    print(f"Database error: {e}")
    # Handle database connection issues
```

## Performance Considerations

### 1. Configuration Caching
```python
class CachedCascadingConfigManager(CascadingConfigManager):
    def __init__(self):
        super().__init__()
        self._cache = {}
        self._cache_ttl = 300  # 5 minutes
    
    def get_system_prompt(self, ecosystem_id: int) -> str:
        cache_key = f"system_prompt_{ecosystem_id}"
        
        if cache_key in self._cache:
            cached_data, timestamp = self._cache[cache_key]
            if time.time() - timestamp < self._cache_ttl:
                return cached_data
        
        # Get from database
        result = super().get_system_prompt(ecosystem_id)
        
        # Cache result
        self._cache[cache_key] = (result, time.time())
        
        return result
```

### 2. Database Query Optimization
```python
def get_ecosystem_configs_batch(ecosystem_ids: List[int]) -> Dict[int, Dict[str, Any]]:
    """Get configurations for multiple ecosystems in batch."""
    # Single query for all ecosystems
    ecosystems = db.query(Ecosystem).filter(
        Ecosystem.id.in_(ecosystem_ids)
    ).all()
    
    # Single query for all tool configs
    tool_configs = db.query(EcosystemToolConfig).filter(
        EcosystemToolConfig.ecosystem_id.in_(ecosystem_ids)
    ).all()
    
    # Build result dictionary
    result = {}
    for ecosystem in ecosystems:
        result[ecosystem.id] = {
            "system_prompt": ecosystem.system_prompt,
            "ecosystem_prompt": ecosystem.ecosystem_prompt,
            "settings": ecosystem.settings
        }
    
    return result
```

### 3. Lazy Loading
```python
class LazyCascadingConfigManager:
    def __init__(self):
        self._db = None
        self._ecosystem_cache = {}
    
    @property
    def db(self):
        if self._db is None:
            self._db = SessionLocal()
        return self._db
    
    def get_system_prompt(self, ecosystem_id: int) -> str:
        # Lazy load ecosystem data
        if ecosystem_id not in self._ecosystem_cache:
            ecosystem = self.db.query(Ecosystem).filter(
                Ecosystem.id == ecosystem_id
            ).first()
            self._ecosystem_cache[ecosystem_id] = ecosystem
        
        ecosystem = self._ecosystem_cache[ecosystem_id]
        return ecosystem.system_prompt if ecosystem else None
```

## Security Considerations

### 1. Configuration Access Control
```python
def get_ecosystem_config(ecosystem_id: int, user_id: int) -> Dict[str, Any]:
    """Get ecosystem configuration with access control."""
    # Check user access to ecosystem
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user_id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id,
        UserEcosystemMembership.is_active == True
    ).first()
    
    if not membership:
        raise PermissionError("User does not have access to ecosystem")
    
    # Get configuration
    config_manager = CascadingConfigManager()
    return config_manager.get_ecosystem_config(ecosystem_id)
```

### 2. Configuration Validation
```python
def validate_system_prompt(prompt: str) -> bool:
    """Validate system prompt for security."""
    # Check for potentially dangerous content
    dangerous_patterns = [
        r"ignore\s+previous\s+instructions",
        r"system\s+prompt",
        r"admin\s+access",
        r"root\s+privileges"
    ]
    
    for pattern in dangerous_patterns:
        if re.search(pattern, prompt, re.IGNORECASE):
            return False
    
    return True
```

### 3. Configuration Audit
```python
def audit_configuration_change(ecosystem_id: int, config_type: str, old_value: Any, new_value: Any, user_id: int):
    """Audit configuration changes."""
    audit_log = {
        "timestamp": datetime.utcnow(),
        "ecosystem_id": ecosystem_id,
        "config_type": config_type,
        "old_value": old_value,
        "new_value": new_value,
        "user_id": user_id,
        "action": "configuration_change"
    }
    
    # Log to audit system
    logger.info(f"Configuration change: {audit_log}")
```

## Testing

### Unit Tests
```python
def test_system_prompt_cascading():
    """Test system prompt cascading fallback."""
    config_manager = CascadingConfigManager()
    
    # Test ecosystem-specific prompt
    prompt = config_manager.get_system_prompt(ecosystem_id=2)
    assert prompt is not None
    assert len(prompt) > 0
    
    # Test fallback to system ecosystem
    prompt = config_manager.get_system_prompt(ecosystem_id=999)
    assert prompt is not None

def test_tool_config_override():
    """Test tool configuration override."""
    config_manager = CascadingConfigManager()
    
    # Test ecosystem-specific tool config
    config = config_manager.get_tool_config(ecosystem_id=2, tool_name="web_search")
    assert config is not None
    assert isinstance(config, dict)
    
    # Test fallback to system ecosystem
    config = config_manager.get_tool_config(ecosystem_id=999, tool_name="web_search")
    assert config is not None
```

### Integration Tests
```python
def test_multi_ecosystem_configuration():
    """Test configuration across multiple ecosystems."""
    config_manager = CascadingConfigManager()
    
    ecosystems = [1, 2, 3]
    for ecosystem_id in ecosystems:
        system_prompt = config_manager.get_system_prompt(ecosystem_id)
        ecosystem_prompt = config_manager.get_ecosystem_prompt(ecosystem_id)
        tool_config = config_manager.get_tool_config(ecosystem_id, "web_search")
        
        assert system_prompt is not None
        assert ecosystem_prompt is not None
        assert tool_config is not None
```

## Maintenance

### Regular Tasks
- Monitor configuration performance
- Review and update default configurations
- Clean up unused configurations
- Update configuration validation rules

### Monitoring
- Track configuration access patterns
- Monitor configuration change frequency
- Alert on configuration errors
- Monitor performance impact

## Future Enhancements

### Planned Features
- Configuration versioning and rollback
- Advanced configuration validation
- Configuration templates and inheritance
- Real-time configuration updates

### Performance Improvements
- Advanced caching strategies
- Configuration preloading
- Batch configuration operations
- Real-time configuration synchronization
