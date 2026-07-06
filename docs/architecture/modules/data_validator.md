# Data Validator

## Overview

The Data Validator module provides comprehensive validation for YAML data against defined schemas before database import. This module ensures data integrity and consistency by validating imported data against predefined schemas.

## Key Features

- **Schema Validation**: Validate data against defined schemas
- **Multi-Entity Support**: Support for various entity types (ecosystems, agents, users, tools)
- **Comprehensive Validation**: Field validation, type checking, and constraint validation
- **Error Reporting**: Detailed error and warning reporting
- **Flexible Validation**: Support for optional and required fields
- **Custom Validation**: Support for custom validation rules

## Core Classes

### DataValidator

Main class for data validation against schemas.

#### Initialization

```python
def __init__(self):
    self.schemas = SchemaDefinitions.get_all_schemas()
```

**Dependencies:**
- `SchemaDefinitions`: Schema definitions for validation
- `ValidationResult`: Result class for validation outcomes

#### Core Methods

##### `validate_ecosystem(data: Dict[str, Any]) -> ValidationResult`
Validate ecosystem data against schema.

**Parameters:**
- `data` (Dict[str, Any]): Ecosystem data to validate

**Returns:**
- `ValidationResult`: Validation result with success status and details

**Example:**
```python
from modules.data_validator import DataValidator

validator = DataValidator()

# Validate ecosystem data
ecosystem_data = {
    "name": "My Ecosystem",
    "description": "A test ecosystem",
    "is_active": True,
    "settings": {
        "max_users": 100,
        "max_agents": 50
    }
}

result = validator.validate_ecosystem(ecosystem_data)

if result.is_valid:
    print("✅ Ecosystem data is valid")
else:
    print("❌ Ecosystem data validation failed:")
    for error in result.errors:
        print(f"  - {error}")
```

##### `validate_agent(data: Dict[str, Any]) -> ValidationResult`
Validate agent data against schema.

**Parameters:**
- `data` (Dict[str, Any]): Agent data to validate

**Returns:**
- `ValidationResult`: Validation result with success status and details

**Example:**
```python
# Validate agent data
agent_data = {
    "name": "My Agent",
    "description": "A test agent",
    "system_prompt": "You are a helpful assistant",
    "model": "gpt-4",
    "temperature": 0.7,
    "max_tokens": 1000,
    "is_active": True
}

result = validator.validate_agent(agent_data)

if result.is_valid:
    print("✅ Agent data is valid")
else:
    print("❌ Agent data validation failed:")
    for error in result.errors:
        print(f"  - {error}")
```

##### `validate_user(data: Dict[str, Any]) -> ValidationResult`
Validate user data against schema.

**Parameters:**
- `data` (Dict[str, Any]): User data to validate

**Returns:**
- `ValidationResult`: Validation result with success status and details

**Example:**
```python
# Validate user data
user_data = {
    "username": "john_doe",
    "email": "john@example.com",
    "full_name": "John Doe",
    "is_active": True,
    "ecosystem_id": 1
}

result = validator.validate_user(user_data)

if result.is_valid:
    print("✅ User data is valid")
else:
    print("❌ User data validation failed:")
    for error in result.errors:
        print(f"  - {error}")
```

##### `validate_tool_config(data: Dict[str, Any]) -> ValidationResult`
Validate tool configuration data against schema.

**Parameters:**
- `data` (Dict[str, Any]): Tool configuration data to validate

**Returns:**
- `ValidationResult`: Validation result with success status and details

**Example:**
```python
# Validate tool configuration
tool_config_data = {
    "name": "calculator",
    "description": "Basic calculator tool",
    "function_name": "calculate",
    "parameters": {
        "expression": {
            "type": "string",
            "required": True,
            "description": "Mathematical expression to evaluate"
        }
    },
    "is_active": True
}

result = validator.validate_tool_config(tool_config_data)

if result.is_valid:
    print("✅ Tool configuration is valid")
else:
    print("❌ Tool configuration validation failed:")
    for error in result.errors:
        print(f"  - {error}")
```

##### `validate_system_tool(data: Dict[str, Any]) -> ValidationResult`
Validate system tool data against schema.

**Parameters:**
- `data` (Dict[str, Any]): System tool data to validate

**Returns:**
- `ValidationResult`: Validation result with success status and details

**Example:**
```python
# Validate system tool
system_tool_data = {
    "name": "file_manager",
    "description": "File management system tool",
    "category": "system",
    "permissions": ["read", "write"],
    "is_active": True
}

result = validator.validate_system_tool(system_tool_data)

if result.is_valid:
    print("✅ System tool is valid")
else:
    print("❌ System tool validation failed:")
    for error in result.errors:
        print(f"  - {error}")
```

## Usage Examples

### Basic Validation
```python
from modules.data_validator import DataValidator

# Initialize validator
validator = DataValidator()

# Validate different entity types
entities = [
    ("ecosystem", {"name": "Test Ecosystem", "is_active": True}),
    ("agent", {"name": "Test Agent", "model": "gpt-4", "is_active": True}),
    ("user", {"username": "test_user", "email": "test@example.com", "is_active": True}),
    ("tool_config", {"name": "test_tool", "function_name": "test_func", "is_active": True}),
    ("system_tool", {"name": "test_system_tool", "category": "system", "is_active": True})
]

for entity_type, data in entities:
    result = validator._validate_entity(data, entity_type)
    status = "✅ Valid" if result.is_valid else "❌ Invalid"
    print(f"{entity_type}: {status}")
    
    if not result.is_valid:
        for error in result.errors:
            print(f"  Error: {error}")
```

### Batch Validation
```python
def validate_batch_data(data_list: List[Dict[str, Any]], entity_type: str) -> List[ValidationResult]:
    """Validate a batch of data entries."""
    results = []
    
    for i, data in enumerate(data_list):
        print(f"Validating {entity_type} {i+1}/{len(data_list)}")
        result = validator._validate_entity(data, entity_type)
        results.append(result)
        
        if not result.is_valid:
            print(f"  Validation failed for {entity_type} {i+1}")
            for error in result.errors:
                print(f"    - {error}")
    
    return results

# Validate multiple ecosystems
ecosystems = [
    {"name": "Ecosystem 1", "is_active": True},
    {"name": "Ecosystem 2", "is_active": False},
    {"name": "Ecosystem 3", "is_active": True}
]

results = validate_batch_data(ecosystems, "ecosystem")
valid_count = sum(1 for r in results if r.is_valid)
print(f"Validated {len(results)} ecosystems: {valid_count} valid, {len(results) - valid_count} invalid")
```

### Validation with Custom Rules
```python
def validate_with_custom_rules(data: Dict[str, Any], entity_type: str) -> ValidationResult:
    """Validate data with custom rules."""
    # First, validate against schema
    result = validator._validate_entity(data, entity_type)
    
    if not result.is_valid:
        return result
    
    # Add custom validation rules
    if entity_type == "ecosystem":
        # Custom rule: ecosystem name must be unique
        if data.get("name") == "Admin Ecosystem":
            result.warnings.append("Admin Ecosystem name is reserved")
    
    elif entity_type == "agent":
        # Custom rule: agent name must not contain special characters
        name = data.get("name", "")
        if not name.replace("_", "").replace("-", "").isalnum():
            result.errors.append("Agent name contains invalid characters")
    
    elif entity_type == "user":
        # Custom rule: email must be from allowed domains
        email = data.get("email", "")
        allowed_domains = ["example.com", "test.com"]
        if "@" in email:
            domain = email.split("@")[1]
            if domain not in allowed_domains:
                result.warnings.append(f"Email domain {domain} is not in allowed domains")
    
    return result

# Use custom validation
ecosystem_data = {"name": "Admin Ecosystem", "is_active": True}
result = validate_with_custom_rules(ecosystem_data, "ecosystem")

if result.is_valid:
    print("✅ Ecosystem is valid")
    if result.warnings:
        print("⚠️ Warnings:")
        for warning in result.warnings:
            print(f"  - {warning}")
```

## Integration with LaborForge

### Import System Integration
```python
# The validator integrates with LaborForge's import system
from modules.import_data import ImportManager

# Use validator with import manager
import_manager = ImportManager()
validator = DataValidator()

# Validate before importing
def safe_import_ecosystem(ecosystem_data):
    """Import ecosystem with validation."""
    result = validator.validate_ecosystem(ecosystem_data)
    
    if result.is_valid:
        return import_manager.import_ecosystem(ecosystem_data)
    else:
        print("Import failed due to validation errors:")
        for error in result.errors:
            print(f"  - {error}")
        return None
```

### Schema Integration
```python
# The validator uses LaborForge's schema definitions
from modules.schema_definitions import SchemaDefinitions

# Access schema definitions
schemas = SchemaDefinitions.get_all_schemas()
print(f"Available schemas: {list(schemas.keys())}")

# Validate against specific schema
ecosystem_schema = schemas.get("ecosystem", {})
if ecosystem_schema:
    print("Ecosystem schema found")
    print(f"Required fields: {ecosystem_schema.get('required', [])}")
```

### Database Integration
```python
# Validate data before database operations
from modules.database import SessionLocal
from modules.models import Ecosystem

def validate_and_create_ecosystem(ecosystem_data):
    """Validate and create ecosystem in database."""
    # Validate first
    result = validator.validate_ecosystem(ecosystem_data)
    
    if not result.is_valid:
        print("Validation failed:")
        for error in result.errors:
            print(f"  - {error}")
        return None
    
    # Create in database
    db = SessionLocal()
    try:
        ecosystem = Ecosystem(**ecosystem_data)
        db.add(ecosystem)
        db.commit()
        return ecosystem
    except Exception as e:
        print(f"Database error: {e}")
        db.rollback()
        return None
    finally:
        db.close()
```

## Performance Considerations

### Validation Efficiency
- **Schema Caching**: Cache schema definitions for better performance
- **Batch Validation**: Validate multiple entries efficiently
- **Early Exit**: Exit validation early on critical errors
- **Memory Management**: Handle large datasets efficiently

### Error Handling
- **Validation Errors**: Handle validation errors gracefully
- **Schema Errors**: Handle missing or invalid schemas
- **Data Errors**: Handle malformed data appropriately

## Error Handling

### Validation Errors
```python
try:
    result = validator.validate_ecosystem(ecosystem_data)
    if not result.is_valid:
        logger.error(f"Ecosystem validation failed: {result.errors}")
except Exception as e:
    logger.error(f"Validation error: {e}")
```

### Schema Errors
```python
try:
    schemas = SchemaDefinitions.get_all_schemas()
    if not schemas:
        logger.error("No schemas available for validation")
except Exception as e:
    logger.error(f"Schema error: {e}")
```

## Security Considerations

### Data Validation
- **Input Sanitization**: Sanitize input data before validation
- **Schema Security**: Ensure schemas are secure and validated
- **Access Control**: Implement proper access controls for validation

### Data Privacy
- **Sensitive Data**: Handle sensitive data appropriately during validation
- **Audit Logging**: Log validation activities for audit purposes

## Dependencies

- `re`: Regular expressions for validation
- `logging`: Logging functionality
- `typing`: Type hints and annotations
- `modules.schema_definitions.SchemaDefinitions`: Schema definitions
- `modules.schema_definitions.ValidationResult`: Validation result class
