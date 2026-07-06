# Data Loader

## Overview

The Data Loader module provides functions for loading data from CSV files in imports folders. This module is designed for backward compatibility and data import functionality, with most data loading now handled by the import_data module.

## Key Features

- **CSV Data Loading**: Load data from CSV files in imports folders
- **Backward Compatibility**: Maintain compatibility with legacy data loading
- **Ecosystem Data**: Load ecosystem configuration data
- **Agent Data**: Load agent configuration data
- **Import Integration**: Integration with the import_data module

## Core Functions

### `load_ecosystems_data() -> List[Dict[str, Any]]`
Load ecosystems configuration from CSV files in imports folders.

**Returns:**
- `List[Dict[str, Any]]`: List of ecosystem data dictionaries

**Note:** This function is deprecated and kept for backward compatibility. Ecosystems are now loaded directly from CSV files in imports folders via the import_data module.

**Example:**
```python
from modules.data_loader import load_ecosystems_data

# Load ecosystems data (deprecated)
ecosystems = load_ecosystems_data()
print(f"Loaded {len(ecosystems)} ecosystems")

# This will print a deprecation warning
# "load_ecosystems_data() is deprecated - ecosystems are now loaded from CSV files in imports folders"
```

**Deprecation Notice:**
```python
def load_ecosystems_data() -> List[Dict[str, Any]]:
    """Load ecosystems configuration from CSV files in imports folders."""
    # Ecosystems are now loaded directly from CSV files in imports folders
    # This function is kept for backward compatibility but should not be used
    # The actual ecosystem loading happens in the import_data module
    print("  load_ecosystems_data() is deprecated - ecosystems are now loaded from CSV files in imports folders")
    return []
```

### `load_agents_data() -> List[Dict[str, Any]]`
Load agents from CSV files in imports folders.

**Returns:**
- `List[Dict[str, Any]]`: List of agent data dictionaries

**Note:** This function is deprecated and kept for backward compatibility. All agents are now imported via CSV files through the import_data module.

**Example:**
```python
from modules.data_loader import load_agents_data

# Load agents data (deprecated)
agents = load_agents_data()
print(f"Loaded {len(agents)} agents")

# This will print a deprecation warning
# "load_agents_data() is deprecated - all agents are now imported via CSV files"
```

**Deprecation Notice:**
```python
def load_agents_data() -> List[Dict[str, Any]]:
    """Load agents from CSV files in imports folders."""
    # All agents are now imported via CSV files, so this function returns empty
    # This is kept for backward compatibility but should not be used
    print("  load_agents_data() is deprecated - all agents are now imported via CSV files")
    return []
```

## Usage Examples

### Legacy Data Loading (Deprecated)
```python
from modules.data_loader import load_ecosystems_data, load_agents_data

# Load ecosystems (deprecated)
ecosystems = load_ecosystems_data()
if ecosystems:
    print("Legacy ecosystem loading still works")
    for ecosystem in ecosystems:
        print(f"Ecosystem: {ecosystem.get('name', 'Unknown')}")
else:
    print("No ecosystems loaded (function is deprecated)")

# Load agents (deprecated)
agents = load_agents_data()
if agents:
    print("Legacy agent loading still works")
    for agent in agents:
        print(f"Agent: {agent.get('name', 'Unknown')}")
else:
    print("No agents loaded (function is deprecated)")
```

### Modern Data Import (Recommended)
```python
# Use the modern import_data module instead
from modules.import_data import import_ecosystems, import_agents

# Import ecosystems from CSV files
ecosystems = import_ecosystems()
print(f"Imported {len(ecosystems)} ecosystems")

# Import agents from CSV files
agents = import_agents()
print(f"Imported {len(agents)} agents")
```

### Migration from Legacy to Modern
```python
def migrate_from_legacy_loader():
    """Migrate from legacy data loader to modern import system."""
    print("Migrating from legacy data loader...")
    
    # Check if legacy functions are still being used
    try:
        # This will show deprecation warnings
        legacy_ecosystems = load_ecosystems_data()
        legacy_agents = load_agents_data()
        
        print("Legacy functions are still available but deprecated")
        print("Please update your code to use the import_data module")
        
    except Exception as e:
        print(f"Error with legacy functions: {e}")
    
    # Use modern import system
    try:
        from modules.import_data import import_ecosystems, import_agents
        
        modern_ecosystems = import_ecosystems()
        modern_agents = import_agents()
        
        print(f"Modern import: {len(modern_ecosystems)} ecosystems, {len(modern_agents)} agents")
        
    except Exception as e:
        print(f"Error with modern import: {e}")

# Run migration
migrate_from_legacy_loader()
```

## Integration with LaborForge

### Import System Integration
```python
# The data loader integrates with LaborForge's import system
from modules.import_data import ImportManager

# Use the import manager for data loading
import_manager = ImportManager()
ecosystems = import_manager.import_ecosystems()
agents = import_manager.import_agents()
```

### CSV File Structure
```python
# CSV files should be placed in the imports folder
# Example structure:
# imports/
#   ├── ecosystems.csv
#   ├── agents.csv
#   ├── users.csv
#   └── tools.csv

# The import_data module reads from these files
# The data_loader module is kept for backward compatibility
```

### Ecosystem Support
```python
# Multi-tenant data loading
def load_data_for_ecosystem(ecosystem_id: int):
    """Load data for a specific ecosystem."""
    # Use modern import system
    from modules.import_data import import_ecosystems, import_agents
    
    # Import data
    ecosystems = import_ecosystems()
    agents = import_agents()
    
    # Filter for specific ecosystem if needed
    ecosystem_data = [e for e in ecosystems if e.get('id') == ecosystem_id]
    agent_data = [a for a in agents if a.get('ecosystem_id') == ecosystem_id]
    
    return ecosystem_data, agent_data
```

## Migration Guide

### From Legacy to Modern
1. **Replace Function Calls:**
   ```python
   # Old (deprecated)
   from modules.data_loader import load_ecosystems_data, load_agents_data
   ecosystems = load_ecosystems_data()
   agents = load_agents_data()
   
   # New (recommended)
   from modules.import_data import import_ecosystems, import_agents
   ecosystems = import_ecosystems()
   agents = import_agents()
   ```

2. **Update Error Handling:**
   ```python
   # Old
   try:
       ecosystems = load_ecosystems_data()
   except Exception as e:
       print(f"Error loading ecosystems: {e}")
   
   # New
   try:
       ecosystems = import_ecosystems()
   except Exception as e:
       print(f"Error importing ecosystems: {e}")
   ```

3. **Update Data Processing:**
   ```python
   # Old
   if ecosystems:
       for ecosystem in ecosystems:
           process_ecosystem(ecosystem)
   
   # New
   if ecosystems:
       for ecosystem in ecosystems:
           process_ecosystem(ecosystem)
   ```

## Performance Considerations

### Legacy Functions
- **Deprecation Overhead**: Legacy functions have minimal overhead
- **Empty Returns**: Functions return empty lists for compatibility
- **Warning Messages**: Deprecation warnings are printed to console

### Modern Import System
- **CSV Processing**: Efficient CSV file processing
- **Batch Import**: Batch import capabilities
- **Error Handling**: Comprehensive error handling
- **Validation**: Data validation during import

## Error Handling

### Legacy Function Errors
```python
try:
    ecosystems = load_ecosystems_data()
    # This will always return empty list with deprecation warning
except Exception as e:
    print(f"Unexpected error with legacy function: {e}")
```

### Modern Import Errors
```python
try:
    from modules.import_data import import_ecosystems
    ecosystems = import_ecosystems()
except ImportError as e:
    print(f"Import module not available: {e}")
except Exception as e:
    print(f"Error importing ecosystems: {e}")
```

## Security Considerations

### Data Validation
- **CSV Validation**: Validate CSV file format and content
- **Data Sanitization**: Sanitize imported data
- **Access Control**: Implement proper access controls for data import

### File Security
- **File Permissions**: Ensure proper file permissions for CSV files
- **Path Validation**: Validate file paths to prevent directory traversal
- **Content Scanning**: Scan CSV content for malicious data

## Dependencies

- `typing.List`: List type hints
- `typing.Dict`: Dictionary type hints
- `typing.Any`: Any type hints

### Related Modules
- `modules.import_data`: Modern data import system
- `modules.import_test_data`: Test data import
- `modules.import_tests`: Test import functionality
